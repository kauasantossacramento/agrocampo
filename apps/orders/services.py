"""Regras de negócio dos pedidos: criação a partir do carrinho e decisão do lojista."""
from django.db import transaction

from apps.notifications.models import Notificacao
from apps.notifications.services import (
    alertar_estoque_baixo,
    notificar,
    notificar_lojistas,
)

from .models import EventoPedido, ItemPedido, Pedido


class EstoqueInsuficiente(Exception):
    def __init__(self, itens):
        self.itens = itens
        nomes = ", ".join(i.produto.nome for i in itens)
        super().__init__(f"Sem estoque suficiente para: {nomes}")


class PedidoAbaixoDoMinimo(ValueError):
    """Subtotal menor que o pedido mínimo para entrega."""

    def __init__(self, minimo):
        self.minimo = minimo
        valor = f"{minimo:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        super().__init__(f"Pedido mínimo para entrega: R$ {valor}.")


@transaction.atomic
def criar_pedido_do_carrinho(carrinho, usuario, endereco=None, observacoes="") -> Pedido:
    """Congela o carrinho em um pedido. O estoque só é baixado na separação."""
    if carrinho.vazio:
        raise ValueError("Carrinho vazio.")

    # a mesma regra que o carrinho e o checkout mostram, conferida aqui para
    # que nenhum caminho (formulário antigo, requisição montada) escape dela
    if carrinho.abaixo_do_minimo:
        raise PedidoAbaixoDoMinimo(carrinho.pedido_minimo)

    indisponiveis = [i for i in carrinho.linhas if not i.disponivel]
    if indisponiveis:
        raise EstoqueInsuficiente(indisponiveis)

    endereco = endereco or usuario.endereco_padrao
    entrega = carrinho.entrega(endereco)
    pedido = Pedido.objects.create(
        usuario=usuario,
        status=Pedido.Status.AGUARDANDO_PAGAMENTO,
        nome_cliente=usuario.get_full_name() or usuario.primeiro_nome,
        # a conta da compra rápida tem e-mail fictício: no pedido, fica vazio
        email_cliente=getattr(usuario, "email_de_verdade", usuario.email),
        telefone_cliente=usuario.telefone,
        endereco_entrega=endereco,
        endereco_texto=endereco.linha_unica if endereco else "",
        frete=entrega["valor"],
        frete_a_combinar=bool(entrega.get("a_combinar")),
        localidade_entrega=(
            entrega["cidade"].rotulo if entrega.get("cidade")
            else f"{endereco.cidade}/{endereco.uf}" if endereco else ""
        ),
        desconto=carrinho.desconto_cupom,
        cupom=carrinho.cupom.codigo if carrinho.cupom else "",
        observacoes=observacoes,
    )

    for linha in carrinho.linhas:
        ItemPedido.objects.create(
            pedido=pedido,
            produto=linha.produto,
            variacao=linha.variacao,
            nome_produto=linha.produto.nome,
            variacao_rotulo=linha.variacao.rotulo if linha.variacao else "",
            sku=(linha.variacao.sku if linha.variacao and linha.variacao.sku
                 else linha.produto.sku),
            quantidade=linha.quantidade,
            preco_unitario=linha.preco_unitario,
            preco_cheio=linha.preco_cheio,
            recorrente=linha.recorrente,
            frequencia_dias=linha.frequencia_dias,
        )

    pedido.recalcular()
    if carrinho.cupom:
        type(carrinho.cupom).objects.filter(pk=carrinho.cupom.pk).update(
            usos=carrinho.cupom.usos + 1
        )

    EventoPedido.objects.create(
        pedido=pedido,
        status_novo=pedido.status,
        titulo="Pedido criado",
        descricao="Aguardando o pagamento.",
        autor=usuario,
    )
    return pedido


@transaction.atomic
def separar_pedido(pedido: Pedido, autor=None) -> Pedido:
    """Pedido pago entra em separação na hora, sem esperar o lojista.

    Se o estoque não cobre algum item, o pedido **não** trava: a loja baixa o
    que tem, marca o pedido para contato e um atendente combina com o cliente
    o que fazer. Segurar a compra numa fila de aprovação era pior para os dois
    lados — o cliente ficava sem resposta e o lojista sem venda.
    """
    faltantes = pedido.itens_indisponiveis

    if pedido.status == Pedido.Status.PAGO:
        pedido.mudar_status(
            Pedido.Status.EM_SEPARACAO,
            autor=autor,
            titulo="Em separação",
            descricao="Seu pedido já está sendo preparado.",
        )

    for item in pedido.itens.select_related("produto", "variacao"):
        if item.baixado_do_estoque:
            continue
        if item.produto.sem_controle_estoque:
            # não há quantidade para baixar; o item sai do depósito ou é encomendado
            item.baixado_do_estoque = True
            item.save(update_fields=["baixado_do_estoque"])
            continue
        # baixa só o que existe: estoque negativo mente para o lojista
        disponivel = min(item.quantidade, max(item.estoque_disponivel, 0))
        if disponivel:
            alvo = item.variacao or item.produto
            alvo.baixar_estoque(disponivel, motivo="Venda", pedido=pedido.numero)
        if disponivel >= item.quantidade:
            item.baixado_do_estoque = True
            item.save(update_fields=["baixado_do_estoque"])
        if item.produto.estoque <= item.produto.estoque_minimo:
            alertar_estoque_baixo(item.produto)

    if faltantes:
        pedido.contato_pendente = True
        pedido.itens_em_falta = "; ".join(
            f"{i.descricao_completa} (pedido {i.quantidade}, "
            f"disponível {max(i.estoque_disponivel, 0)})"
            for i in faltantes
        )
        pedido.save(update_fields=["contato_pendente", "itens_em_falta"])

        from apps.shipping.models import whatsapp_visivel

        notificar(
            destinatario=pedido.usuario,
            tipo=Notificacao.Tipo.PEDIDO_APROVADO,
            nivel=Notificacao.Nivel.INFO,
            titulo="Estamos separando seu pedido",
            mensagem=(
                "Um item pode estar em falta. Nossa equipe vai falar com você "
                + ("pelo WhatsApp" if whatsapp_visivel() else "pelo chat do site, na página do pedido,")
                + " para combinar a troca ou a devolução do valor."
            ),
            link=pedido.get_absolute_url(),
            pedido=pedido,
            email=True,
            whatsapp=True,
        )
        notificar_lojistas(
            tipo=Notificacao.Tipo.PEDIDO_NOVO,
            nivel=Notificacao.Nivel.ALERTA,
            titulo="Falar com o cliente — item em falta",
            mensagem=f"{pedido.numero} · {pedido.itens_em_falta}",
            link=f"/painel/pedidos/{pedido.numero}/",
            pedido=pedido,
        )
        # sem WhatsApp, a conversa com o cliente já fica aberta na fila do chat
        if not whatsapp_visivel():
            from apps.assistant.atendimento import abrir_pela_loja

            abrir_pela_loja(
                pedido, f"Item em falta no pedido {pedido.numero}: {pedido.itens_em_falta}"[:240],
                "Um item do seu pedido pode estar em falta. Um atendente vai falar com você "
                "aqui para combinar a troca ou a devolução do valor.",
            )
    else:
        notificar(
            destinatario=pedido.usuario,
            tipo=Notificacao.Tipo.PEDIDO_APROVADO,
            nivel=Notificacao.Nivel.SUCESSO,
            titulo="Pedido confirmado!",
            mensagem=f"Seu pedido {pedido.numero} está em separação.",
            link=pedido.get_absolute_url(),
            pedido=pedido,
            email=True,
            whatsapp=True,
        )

    _criar_assinaturas(pedido)
    return pedido


@transaction.atomic
def aprovar_pedido(pedido: Pedido, lojista) -> Pedido:
    """Encerra à mão um pedido antigo que ficou parado na fila de aprovação."""
    if pedido.status == Pedido.Status.AGUARDANDO_APROVACAO:
        pedido.mudar_status(
            Pedido.Status.EM_SEPARACAO,
            autor=lojista,
            titulo="Pedido liberado",
            descricao="Disponibilidade confirmada pelo lojista.",
        )
    return separar_pedido(pedido, autor=lojista)


@transaction.atomic
def recusar_pedido(pedido: Pedido, lojista, motivo="Produto sem estoque") -> Pedido:
    """Recusa por indisponibilidade: notifica e habilita sugestões/estorno."""
    pedido.motivo_recusa = motivo
    pedido.save(update_fields=["motivo_recusa"])
    pedido.mudar_status(
        Pedido.Status.RECUSADO,
        autor=lojista,
        titulo="Pedido não confirmado",
        descricao=motivo,
    )
    notificar(
        destinatario=pedido.usuario,
        tipo=Notificacao.Tipo.PEDIDO_RECUSADO,
        nivel=Notificacao.Nivel.ERRO,
        titulo="Não conseguimos confirmar seu pedido",
        mensagem=f"{motivo}. Veja produtos similares ou solicite o estorno.",
        link=pedido.get_absolute_url(),
        pedido=pedido,
        email=True,
    )
    return pedido


@transaction.atomic
def marcar_separado(pedido: Pedido, lojista) -> Pedido:
    """A loja terminou de separar: o cliente vê o selo verde e recebe aviso."""
    pedido.mudar_status(
        Pedido.Status.SEPARADO,
        autor=lojista,
        titulo="Pedido separado",
        descricao="Os produtos já estão separados e o pedido sai para entrega em breve.",
    )
    notificar(
        destinatario=pedido.usuario,
        tipo=Notificacao.Tipo.GERAL,
        nivel=Notificacao.Nivel.SUCESSO,
        titulo="Seu pedido foi separado",
        mensagem=f"Pedido {pedido.numero} pronto. Avisamos quando sair para entrega.",
        link=pedido.get_absolute_url(),
        pedido=pedido,
        email=True,
    )
    return pedido


@transaction.atomic
def marcar_enviado(pedido: Pedido, lojista, codigo_rastreio="") -> Pedido:
    pedido.codigo_rastreio = codigo_rastreio
    pedido.save(update_fields=["codigo_rastreio"])
    pedido.mudar_status(
        Pedido.Status.ENVIADO,
        autor=lojista,
        titulo="Pedido enviado",
        descricao=f"Rastreio: {codigo_rastreio}" if codigo_rastreio else "",
    )
    notificar(
        destinatario=pedido.usuario,
        tipo=Notificacao.Tipo.PEDIDO_ENVIADO,
        nivel=Notificacao.Nivel.INFO,
        titulo="Seu pedido saiu para entrega",
        mensagem=f"Pedido {pedido.numero} a caminho.",
        link=pedido.get_absolute_url(),
        pedido=pedido,
        email=True,
        whatsapp=True,
    )
    return pedido


def devolver_estoque(pedido: Pedido, motivo="Pedido cancelado"):
    """Repõe as unidades já baixadas — usado em cancelamento e estorno."""
    for item in pedido.itens.select_related("produto").filter(baixado_do_estoque=True):
        item.produto.repor_estoque(item.quantidade, motivo=motivo, pedido=pedido.numero)
        item.baixado_do_estoque = False
        item.save(update_fields=["baixado_do_estoque"])


def _criar_assinaturas(pedido: Pedido):
    """Itens recorrentes viram assinaturas quando o primeiro pedido é aprovado."""
    from apps.subscriptions.services import criar_assinatura

    if pedido.assinatura_id:  # pedido gerado por um ciclo: não recria
        return
    for item in pedido.itens.filter(recorrente=True).select_related("produto"):
        criar_assinatura(
            usuario=pedido.usuario,
            produto=item.produto,
            quantidade=item.quantidade,
            frequencia_dias=item.frequencia_dias or 30,
            preco_unitario=item.preco_unitario,
            endereco=pedido.endereco_entrega,
        )
