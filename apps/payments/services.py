"""Orquestração de pagamentos: inicia cobranças, trata webhooks e estorna.

Todo o resto do sistema fala com este módulo, nunca com o driver da Stone
diretamente.
"""
from __future__ import annotations

import logging
import uuid
from decimal import Decimal

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.notifications.models import Notificacao
from apps.notifications.services import notificar, notificar_lojistas

from .gateways import DadosCartao, ErroGateway, get_gateway
from .models import Estorno, EventoWebhook, Pagamento, ProvedorPagamento

log = logging.getLogger(__name__)


def _novo_pagamento(pedido, metodo, provedor=None, parcelas=1) -> Pagamento:
    provedor = provedor or ProvedorPagamento.ativo_padrao()
    return Pagamento.objects.create(
        pedido=pedido,
        provedor=provedor,
        metodo=metodo,
        valor=pedido.total,
        parcelas=parcelas,
        status=Pagamento.Status.PROCESSANDO,
        idempotency_key=uuid.uuid4().hex,
    )


# O que o adquirente responde vai inteiro para a trilha de auditoria; o
# cliente lê outra coisa. "The customer Document is required." na tela de
# quem só queria pagar um Pix não ajuda — e mensagem técnica para o lojista
# também está fora do combinado.
MOTIVOS_CONHECIDOS = (
    ("document", "Para gerar o pagamento, o banco exige o CPF de quem compra. "
                 "Confira o CPF e tente de novo."),
    ("expired", "O cartão está vencido. Confira a validade ou use outro cartão."),
    ("card number", "O número do cartão não confere. Confira e tente de novo."),
    ("cvv", "O código de segurança do cartão não confere."),
    ("insufficient", "O cartão não tem limite para esta compra."),
    ("limite", "O cartão não tem limite para esta compra."),
)

RECUSA_GENERICA = {
    Pagamento.Metodo.PIX: "Não foi possível gerar o Pix agora. Tente de novo "
                          "ou escolha outra forma de pagamento.",
    Pagamento.Metodo.CARTAO: "O banco não aprovou o pagamento. Confira os dados "
                             "do cartão ou use outro.",
    Pagamento.Metodo.BOLETO: "Não foi possível gerar o boleto agora. Tente de novo "
                             "ou escolha outra forma de pagamento.",
}


def mensagem_ao_cliente(texto: str, metodo: str) -> str:
    """Traduz a recusa do adquirente para quem está comprando."""
    minusculo = (texto or "").lower()
    for trecho, frase in MOTIVOS_CONHECIDOS:
        if trecho in minusculo:
            return frase
    return RECUSA_GENERICA.get(metodo, "Pagamento não aprovado.")


def _aplicar_resultado(pagamento: Pagamento, resultado) -> Pagamento:
    """Copia a resposta normalizada do adquirente para o model."""
    pagamento.status = resultado.status or pagamento.status
    pagamento.referencia_externa = resultado.referencia_externa or pagamento.referencia_externa
    pagamento.mensagem = (
        resultado.mensagem
        if resultado.sucesso
        else mensagem_ao_cliente(resultado.mensagem, pagamento.metodo)
    )
    pagamento.codigo_retorno = resultado.codigo_retorno
    pagamento.codigo_autorizacao = resultado.codigo_autorizacao
    pagamento.nsu = resultado.nsu
    pagamento.tid = resultado.tid
    pagamento.bandeira = resultado.bandeira
    pagamento.ultimos_digitos = resultado.ultimos_digitos
    if resultado.pix_qrcode:
        pagamento.pix_qrcode = resultado.pix_qrcode
        pagamento.pix_qrcode_imagem = resultado.pix_qrcode_imagem
        pagamento.pix_expira_em = resultado.pix_expira_em
    if resultado.boleto_linha_digitavel:
        pagamento.boleto_linha_digitavel = resultado.boleto_linha_digitavel
        pagamento.boleto_url = resultado.boleto_url
    if pagamento.status == Pagamento.Status.PAGO:
        pagamento.valor_capturado = pagamento.valor
        pagamento.pago_em = timezone.now()
    pagamento.save()
    return pagamento


@transaction.atomic
def cobrar_cartao(pedido, dados_cartao: dict, parcelas=1, salvar_cartao=False) -> Pagamento:
    """Autoriza (e captura, se configurado) um pagamento com cartão."""
    # se o cliente tinha escolhido Pix e voltou, o abatimento sai
    pedido.limpar_desconto_pix()
    provedor = ProvedorPagamento.ativo_padrao()
    pagamento = _novo_pagamento(pedido, Pagamento.Metodo.CARTAO, provedor, parcelas)
    cartao = DadosCartao(**dados_cartao)
    gateway = get_gateway(provedor)

    try:
        resultado = gateway.autorizar_cartao(pagamento, cartao, parcelas)
    except ErroGateway as exc:
        log.warning("cartão do pedido %s sem resposta: %s", pedido.numero, exc.mensagem)
        if exc.incerto:
            # pode ter cobrado: segue "processando" e o cliente é avisado
            pagamento.mensagem = (
                "Não conseguimos confirmar se o pagamento foi aprovado. Para não pagar "
                "duas vezes, fale com a loja pelo chat antes de tentar de novo."
            )
            pagamento.save(update_fields=["mensagem", "atualizado_em"])
        else:
            pagamento.marcar_recusado(
                "Não conseguimos falar com a operadora agora e nenhum valor foi "
                "cobrado. Tente de novo em instantes."
            )
        return pagamento

    _aplicar_resultado(pagamento, resultado)

    if salvar_cartao and resultado.sucesso and pedido.usuario:
        _tokenizar(pedido.usuario, cartao, provedor, gateway)

    if pagamento.status in {Pagamento.Status.PAGO, Pagamento.Status.AUTORIZADO}:
        _confirmar_pedido(pedido, pagamento)
    else:
        _pagamento_recusado(pedido, pagamento)
    return pagamento


@transaction.atomic
def cobrar_pix(pedido) -> Pagamento:
    """Gera o QR Code. O pedido só avança quando o webhook confirmar.

    O desconto de Pix é aplicado aqui, antes de calcular o valor cobrado —
    prometer o abatimento na vitrine e cobrar o total cheio seria propaganda
    enganosa.
    """
    pedido.aplicar_desconto_pix()
    # o Pix pode sair por outro banco (Santander) enquanto o cartão segue
    # no adquirente padrão
    provedor = ProvedorPagamento.para_pix()
    pagamento = _novo_pagamento(pedido, Pagamento.Metodo.PIX, provedor)
    gateway = get_gateway(provedor)
    try:
        resultado = gateway.criar_pix(pagamento)
    except ErroGateway:
        pagamento.marcar_recusado(RECUSA_GENERICA[Pagamento.Metodo.PIX])
        return pagamento
    _aplicar_resultado(pagamento, resultado)
    # Pix que o adquirente recusou não tem código para pagar: marcar como
    # "aguardando" deixava o cliente esperando um QR Code que nunca viria
    if not resultado.sucesso or not resultado.pix_qrcode:
        pagamento.marcar_recusado(
            pagamento.mensagem or RECUSA_GENERICA[Pagamento.Metodo.PIX]
        )
        return pagamento
    pagamento.status = Pagamento.Status.PENDENTE
    pagamento.save(update_fields=["status"])
    return pagamento


@transaction.atomic
def cobrar_boleto(pedido) -> Pagamento:
    # se o cliente tinha escolhido Pix e voltou, o abatimento sai
    pedido.limpar_desconto_pix()
    provedor = ProvedorPagamento.ativo_padrao()
    pagamento = _novo_pagamento(pedido, Pagamento.Metodo.BOLETO, provedor)
    try:
        resultado = get_gateway(provedor).criar_boleto(pagamento)
    except ErroGateway as exc:
        pagamento.marcar_recusado(f"Falha ao gerar boleto: {exc.mensagem}")
        return pagamento
    _aplicar_resultado(pagamento, resultado)
    pagamento.status = Pagamento.Status.PENDENTE
    pagamento.save(update_fields=["status"])
    return pagamento


def cobrar_assinatura(pedido, cartao_tokenizado) -> Pagamento:
    """Cobrança recorrente de um ciclo de assinatura."""
    provedor = ProvedorPagamento.ativo_padrao()
    pagamento = _novo_pagamento(pedido, Pagamento.Metodo.CARTAO, provedor)
    try:
        resultado = get_gateway(provedor).cobrar_com_token(pagamento, cartao_tokenizado.token)
    except ErroGateway as exc:
        pagamento.marcar_recusado(f"Falha na cobrança recorrente: {exc.mensagem}")
        return pagamento
    _aplicar_resultado(pagamento, resultado)
    if pagamento.liquidado:
        _confirmar_pedido(pedido, pagamento)
    return pagamento


def _tokenizar(usuario, cartao: DadosCartao, provedor, gateway):
    from .models import CartaoTokenizado

    try:
        resultado = gateway.tokenizar_cartao(usuario, cartao)
    except ErroGateway:
        return None
    if not resultado.sucesso:
        return None
    return CartaoTokenizado.objects.create(
        usuario=usuario,
        provedor=provedor,
        token=resultado.referencia_externa,
        bandeira=resultado.bandeira or cartao.bandeira,
        ultimos_digitos=resultado.ultimos_digitos or cartao.ultimos_digitos,
        nome_impresso=cartao.nome,
        validade_mes=cartao.validade_mes,
        validade_ano=cartao.validade_ano,
        padrao=not usuario.cartoes.exists(),
    )


# ---------------------------------------------------------------- pos-pagamento
def _confirmar_pedido(pedido, pagamento):
    """Pagamento aprovado → pedido entra direto em separação."""
    from apps.orders.models import Pedido as PedidoModel
    from apps.orders.services import separar_pedido

    if pedido.status in {PedidoModel.Status.RASCUNHO, PedidoModel.Status.AGUARDANDO_PAGAMENTO}:
        pedido.mudar_status(
            PedidoModel.Status.PAGO,
            titulo="Pagamento confirmado",
            descricao=f"{pagamento.get_metodo_display()} aprovado.",
        )
    if pedido.status == PedidoModel.Status.PAGO:
        separar_pedido(pedido)

    link_whats = pedido.link_whatsapp_loja
    contato = (
        f"\n\nFalar com a loja no WhatsApp: {link_whats}" if link_whats
        else "\n\nDúvidas sobre o pedido? Fale com um atendente pelo chat, na página do pedido."
    )
    notificar(
        destinatario=pedido.usuario,
        tipo=Notificacao.Tipo.PAGAMENTO_CONFIRMADO,
        nivel=Notificacao.Nivel.SUCESSO,
        titulo="Pagamento confirmado",
        mensagem=(
            f"Pedido {pedido.numero} · {pagamento.get_metodo_display()}"
            + (" · frete a combinar" if pedido.frete_a_combinar else "")
            + contato
        ),
        link=pedido.get_absolute_url(),
        pedido=pedido,
        email=True,
    )
    notificar_lojistas(
        tipo=Notificacao.Tipo.PEDIDO_NOVO,
        titulo="Novo pedido recebido",
        mensagem=f"{pedido.numero} · {pedido.nome_cliente} · R$ {pedido.total}",
        link=reverse("dashboard:pedido", args=[pedido.numero]),
        pedido=pedido,
    )
    # ilha / frete a combinar: a conversa com o atendente já nasce na fila,
    # para a loja chamar o cliente sem esperar que ele procure
    if pedido.frete_a_combinar:
        from apps.assistant.atendimento import abrir_para_frete

        abrir_para_frete(pedido)


def _pagamento_recusado(pedido, pagamento):
    notificar(
        destinatario=pedido.usuario,
        tipo=Notificacao.Tipo.PAGAMENTO_RECUSADO,
        nivel=Notificacao.Nivel.ERRO,
        titulo="Pagamento não aprovado",
        mensagem=pagamento.mensagem or "Tente outro cartão ou pague com Pix.",
        link=pedido.get_absolute_url(),
        pedido=pedido,
        email=True,
    )


# ---------------------------------------------------------------------- estorno
@transaction.atomic
def estornar(pagamento: Pagamento, valor=None, motivo=Estorno.Motivo.OUTRO, autor=None,
             observacao="") -> Estorno:
    """Faz o estorno no adquirente agora e devolve o registro criado."""
    valor = Decimal(valor) if valor is not None else pagamento.valor_estornavel
    estorno = Estorno.objects.create(
        pagamento=pagamento,
        valor=valor,
        motivo=motivo,
        observacao=observacao,
        solicitado_por=autor,
        status=Estorno.Status.PROCESSANDO,
    )
    return _executar_estorno(estorno)


def solicitar_estorno_cliente(pedido, motivo: str, detalhe: str, autor) -> Estorno:
    """O cliente pede o estorno; quem decide é a loja.

    Pedido de 04/11/2026: o estorno saía direto no adquirente, sem motivo e
    sem a loja ver — inclusive de pedido já em separação. Agora fica
    registrado como solicitação, entra na linha do tempo e avisa a equipe.
    """
    from apps.orders.models import EventoPedido

    pagamento = pedido.pagamento_atual
    rotulo = Estorno.Motivo(motivo).label
    estorno = Estorno.objects.create(
        pagamento=pagamento,
        valor=pagamento.valor_estornavel,
        motivo=motivo,
        observacao=(detalhe or "")[:250],
        solicitado_por=autor,
        status=Estorno.Status.SOLICITADO,
    )
    EventoPedido.objects.create(
        pedido=pedido, status_anterior=pedido.status, status_novo=pedido.status,
        titulo="Estorno solicitado",
        descricao=f"Motivo: {rotulo}" + (f" — {detalhe}" if detalhe else "")[:280],
        autor=autor,
    )
    notificar_lojistas(
        tipo=Notificacao.Tipo.ESTORNO,
        nivel=Notificacao.Nivel.ALERTA,
        titulo=f"Pedido de estorno · {pedido.numero}",
        mensagem=f"R$ {estorno.valor:.2f} · {rotulo}".replace(".", ",")
        + (f" — {detalhe[:120]}" if detalhe else ""),
        link=f"/painel/pedidos/{pedido.numero}/",
        pedido=pedido,
    )
    return estorno


@transaction.atomic
def aprovar_estorno(estorno: Estorno, autor) -> Estorno:
    """A loja aprovou: o dinheiro volta e o pedido vira "estornado"."""
    from apps.orders.models import Pedido
    from apps.orders.services import devolver_estoque

    if estorno.status != Estorno.Status.SOLICITADO:
        raise ValueError("Este estorno já foi decidido.")
    estorno.status = Estorno.Status.PROCESSANDO
    estorno.save(update_fields=["status"])
    _executar_estorno(estorno)
    if estorno.status == Estorno.Status.FALHOU:
        # o banco não concluiu: a solicitação volta para a fila, para a loja
        # tentar de novo em vez de o pedido ficar sem resposta
        estorno.status = Estorno.Status.SOLICITADO
        estorno.save(update_fields=["status"])
        return estorno
    if estorno.status == Estorno.Status.CONCLUIDO:
        pedido = estorno.pagamento.pedido
        # o que ainda não saiu da loja volta para a prateleira
        if pedido.status not in {Pedido.Status.ENVIADO, Pedido.Status.ENTREGUE}:
            devolver_estoque(pedido, motivo="Estorno aprovado pela loja")
        if pedido.pode_ir_para(Pedido.Status.ESTORNADO):
            pedido.mudar_status(
                Pedido.Status.ESTORNADO, autor=autor, titulo="Estorno aprovado",
                descricao=f"R$ {estorno.valor:.2f} retornam em até 5 dias úteis.".replace(".", ","),
            )
    return estorno


def recusar_estorno(estorno: Estorno, autor, resposta: str) -> Estorno:
    """A loja recusou, com o porquê — o cliente lê no pedido e no aviso."""
    from apps.orders.models import EventoPedido

    if estorno.status != Estorno.Status.SOLICITADO:
        raise ValueError("Este estorno já foi decidido.")
    resposta = (resposta or "").strip()[:250]
    if not resposta:
        raise ValueError("Escreva ao cliente o motivo da recusa.")
    estorno.status = Estorno.Status.RECUSADO
    estorno.resposta_loja = resposta
    estorno.save(update_fields=["status", "resposta_loja"])
    pedido = estorno.pagamento.pedido
    EventoPedido.objects.create(
        pedido=pedido, status_anterior=pedido.status, status_novo=pedido.status,
        titulo="Estorno não aprovado", descricao=resposta, autor=autor,
    )
    notificar(
        destinatario=pedido.usuario,
        tipo=Notificacao.Tipo.ESTORNO,
        nivel=Notificacao.Nivel.ALERTA,
        titulo="Seu pedido de estorno não foi aprovado",
        mensagem=resposta,
        link=pedido.get_absolute_url(),
        pedido=pedido,
        email=True,
    )
    return estorno


def _executar_estorno(estorno: Estorno) -> Estorno:
    """Chama o adquirente para um estorno já registrado."""
    pagamento, valor = estorno.pagamento, estorno.valor
    try:
        resultado = get_gateway(pagamento.provedor).estornar(pagamento, valor)
    except ErroGateway as exc:
        estorno.status = Estorno.Status.FALHOU
        estorno.observacao = (estorno.observacao + f" | {exc.mensagem}")[:250]
        estorno.save(update_fields=["status", "observacao"])
        return estorno

    if resultado.sucesso:
        estorno.status = Estorno.Status.CONCLUIDO
        estorno.referencia_externa = resultado.referencia_externa
        estorno.concluido_em = timezone.now()
        pagamento.registrar_estorno(valor)
        pedido = pagamento.pedido
        notificar(
            destinatario=pedido.usuario,
            tipo=Notificacao.Tipo.ESTORNO,
            nivel=Notificacao.Nivel.SUCESSO,
            titulo="Estorno aprovado",
            mensagem=(
                f"R$ {valor} retorna ao seu meio de pagamento em até 5 dias úteis."
            ),
            link=pedido.get_absolute_url(),
            pedido=pedido,
            email=True,
        )
    else:
        estorno.status = Estorno.Status.FALHOU
        estorno.observacao = (estorno.observacao + f" | {resultado.mensagem}")[:250]
    estorno.save()
    return estorno


# --------------------------------------------------------------------- webhooks
def registrar_webhook(corpo: bytes, payload: dict, assinatura: str, provedor=None) -> EventoWebhook:
    """Persiste o evento cru antes de qualquer processamento."""
    provedor = provedor or ProvedorPagamento.ativo_padrao()
    gateway = get_gateway(provedor)
    valida = gateway.validar_webhook(corpo, assinatura)
    dados = gateway.interpretar_webhook(payload)
    return EventoWebhook.objects.create(
        provedor=provedor,
        tipo=dados.get("tipo", ""),
        referencia_externa=dados.get("referencia_externa", ""),
        assinatura=assinatura[:300],
        assinatura_valida=valida,
        payload=payload,
    )


@transaction.atomic
def processar_webhook(evento: EventoWebhook) -> EventoWebhook:
    """Aplica o efeito do evento no pagamento e no pedido correspondentes."""
    gateway = get_gateway(evento.provedor)
    dados = gateway.interpretar_webhook(evento.payload)
    referencia = dados.get("referencia_externa")

    pagamento = Pagamento.objects.filter(referencia_externa=referencia).first()
    if not pagamento:
        evento.erro = f"Pagamento não encontrado para a referência {referencia}."
        evento.processado = True
        evento.processado_em = timezone.now()
        evento.save(update_fields=["erro", "processado", "processado_em"])
        return evento

    novo_status = dados.get("status")
    if novo_status == Pagamento.Status.PAGO and not pagamento.ja_confirmado:
        pagamento.marcar_pago(referencia, "Confirmado pelo adquirente.")
        if dados.get("e2e_id"):
            pagamento.pix_e2e_id = dados["e2e_id"]
            pagamento.save(update_fields=["pix_e2e_id"])
        _confirmar_pedido(pagamento.pedido, pagamento)
    elif novo_status == Pagamento.Status.RECUSADO:
        # a recusa costuma chegar duas vezes: na resposta da cobrança e no
        # webhook logo depois. Quem já foi avisado não recebe outro e-mail.
        if pagamento.status != Pagamento.Status.RECUSADO:
            pagamento.marcar_recusado(
                pagamento.mensagem or RECUSA_GENERICA.get(pagamento.metodo, "")
            )
            _pagamento_recusado(pagamento.pedido, pagamento)
    elif novo_status in {Pagamento.Status.ESTORNADO, Pagamento.Status.ESTORNO_PARCIAL}:
        valor = dados.get("valor") or pagamento.valor_estornavel
        pagamento.registrar_estorno(valor)
    elif novo_status:
        pagamento.status = novo_status
        pagamento.save(update_fields=["status", "atualizado_em"])

    evento.processado = True
    evento.processado_em = timezone.now()
    evento.save(update_fields=["processado", "processado_em"])
    return evento


def sincronizar(pagamento: Pagamento) -> Pagamento:
    """Consulta ativa — usada pelo polling da tela de Pix."""
    if not pagamento.referencia_externa:
        return pagamento
    try:
        resultado = get_gateway(pagamento.provedor).consultar(pagamento)
    except ErroGateway:
        return pagamento
    if resultado.status == Pagamento.Status.PAGO and not pagamento.ja_confirmado:
        pagamento.marcar_pago(resultado.referencia_externa)
        if resultado.pix_e2e_id and not pagamento.pix_e2e_id:
            pagamento.pix_e2e_id = resultado.pix_e2e_id
            pagamento.save(update_fields=["pix_e2e_id"])
        _confirmar_pedido(pagamento.pedido, pagamento)
    return pagamento
