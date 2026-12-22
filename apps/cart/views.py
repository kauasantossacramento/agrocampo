"""Carrinho e checkout."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import JsonResponse
from django.urls import reverse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from apps.core.models import SiteConfig
from apps.catalog.models import Produto
from apps.orders.models import Cupom
from apps.orders.services import (
    EstoqueInsuficiente,
    PedidoAbaixoDoMinimo,
    criar_pedido_do_carrinho,
)
from apps.payments.models import ProvedorPagamento

from apps.shipping.models import Cidade

from .models import ItemCarrinho
from .services import obter_carrinho


def _resposta(request, carrinho, mensagem, ok=True, destino="cart:detalhe"):
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse(
            {
                "ok": ok,
                "mensagem": mensagem,
                "quantidade": carrinho.quantidade_itens if carrinho else 0,
                "total": str(carrinho.total) if carrinho else "0",
            }
        )
    (messages.success if ok else messages.error)(request, mensagem)
    return redirect(request.META.get("HTTP_REFERER", destino) if ok else destino)


def _pedidos_esperando_pagamento(request):
    """Pedidos fechados que o cliente ainda não pagou.

    Ao fechar o pedido o carrinho se esvazia: os itens passam para o pedido.
    Quem volta ao carrinho antes de pagar encontrava "seu carrinho está
    vazio" e achava que tinha perdido tudo — os itens estavam no pedido,
    sem nada que levasse até ele.
    """
    if not request.user.is_authenticated:
        return []
    from datetime import timedelta

    from django.utils import timezone

    from apps.orders.models import Pedido

    return list(
        Pedido.objects.filter(
            usuario=request.user,
            status=Pedido.Status.AGUARDANDO_PAGAMENTO,
            criado_em__gte=timezone.now() - timedelta(days=7),
        ).order_by("-criado_em")[:3]
    )


def _pedido_recem_fechado(request):
    """O pedido que este cliente fechou há pouco e ainda não pagou.

    Meia hora basta para cobrir o "voltar" e não arrasta para um pedido
    esquecido de ontem quem quer, de fato, começar uma compra nova.
    """
    from datetime import timedelta

    from django.utils import timezone

    for pedido in _pedidos_esperando_pagamento(request):
        if pedido.criado_em >= timezone.now() - timedelta(minutes=30):
            return pedido
    return None


@never_cache
def detalhe(request):
    from apps.shipping.models import RegraEntrega

    carrinho = obter_carrinho(request)
    provedor = ProvedorPagamento.ativo_padrao()
    entrega = carrinho.entrega()

    avisos = RegraEntrega.objects.filter(
        ativo=True, momento=RegraEntrega.Momento.CARRINHO
    ).filter(Q(cidade__isnull=True) | Q(cidade=entrega["cidade"]))

    return render(
        request,
        "cart/carrinho.html",
        {
            "pedidos_pendentes": _pedidos_esperando_pagamento(request),
            "carrinho": carrinho,
            "provedor": provedor,
            "metodos": provedor.metodos_disponiveis(),
            "parcelas": provedor.parcelas_disponiveis(carrinho.total) if carrinho else [],
            "entrega": entrega,
            "avisos_entrega": avisos,
            "cidades_frete": Cidade.objects.atendidas(),
            "whatsapp_frete": _whatsapp_frete(carrinho, entrega),
            # a Silvinha (e o atendente) também no carrinho: dúvida de frete antes de fechar
            "mostrar_assistente": True,
        },
    )


def _whatsapp_frete(carrinho, entrega):
    """Link "Combinar frete pelo WhatsApp" com os itens do carrinho."""
    from apps.shipping.models import link_whatsapp, texto_combinar_frete

    if not entrega.get("a_combinar") or not entrega.get("cidade"):
        return ""
    return link_whatsapp(
        texto_combinar_frete(entrega["cidade"].rotulo, carrinho.itens_para_mensagem())
    )


@require_POST
def escolher_frete(request):
    """Seletor de localidade do carrinho: guarda a escolha no carrinho."""
    carrinho = obter_carrinho(request)
    cidade = Cidade.objects.atendidas().filter(pk=request.POST.get("cidade") or 0).first()
    carrinho.cidade_frete = cidade
    carrinho.save(update_fields=["cidade_frete", "atualizado_em"])
    return redirect("cart:detalhe")


@require_POST
def adicionar(request, slug):
    produto = get_object_or_404(Produto.objects.publicados(), slug=slug)
    carrinho = obter_carrinho(request)

    quantidade = max(1, int(request.POST.get("quantidade", 1)))
    recorrente = (
        request.POST.get("recorrente") == "1" and produto.permite_assinatura
        and SiteConfig.load().assinatura_visivel
    )
    frequencia = int(request.POST.get("frequencia", 30)) if recorrente else None

    variacao = None
    if produto.tem_variacoes:
        escolhida = request.POST.get("variacao")
        variacao = produto.variacoes.filter(pk=escolhida, ativo=True).first() if escolhida else None
        if variacao is None:
            variacao = produto.variacao_padrao
        if variacao is None:
            return _resposta(
                request, carrinho,
                f"Escolha o tamanho de {produto.nome} antes de adicionar.", ok=False,
            )

    disponivel = variacao.estoque if variacao else produto.estoque
    if not produto.sem_controle_estoque and disponivel < quantidade:
        nome = f"{produto.nome} {variacao.rotulo}" if variacao else produto.nome
        return _resposta(request, carrinho, f"{nome} está sem estoque.", ok=False)

    carrinho.adicionar(produto, quantidade, recorrente, frequencia, variacao=variacao)
    rotulo = f"{produto.nome} {variacao.rotulo}" if variacao else produto.nome

    # "Comprar agora": mesmo caminho, mas segue direto para o checkout
    if request.POST.get("comprar_agora"):
        destino = reverse("cart:checkout")
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse({
                "ok": True, "mensagem": f"{rotulo} adicionado. Indo para o pagamento…",
                "quantidade": carrinho.quantidade_itens, "total": str(carrinho.total),
                "redirecionar": destino,
            })
        return redirect(destino)
    return _resposta(request, carrinho, f"{rotulo} foi para o carrinho.")


@require_POST
def atualizar(request, item_id):
    carrinho = obter_carrinho(request)
    item = get_object_or_404(ItemCarrinho, pk=item_id, carrinho=carrinho)

    # `ajuste` (-1/+1) vem dos botões; `quantidade` vem de quem digitou.
    # O ajuste parte do valor no banco, não do campo enviado — assim dois
    # cliques rápidos não se anulam por causa de um valor desatualizado.
    ajuste = request.POST.get("ajuste")
    if ajuste is not None:
        try:
            quantidade = item.quantidade + int(ajuste)
        except ValueError:
            quantidade = item.quantidade
    else:
        try:
            quantidade = int(request.POST.get("quantidade", 1))
        except ValueError:
            return _resposta(request, carrinho, "Quantidade inválida.", ok=False)

    if quantidade <= 0:
        item.delete()
        return _resposta(request, carrinho, "Item removido do carrinho.")
    if not item.produto.sem_controle_estoque and quantidade > item.estoque_disponivel:
        return _resposta(
            request, carrinho,
            f"Temos apenas {item.estoque_disponivel} unidades em estoque.", ok=False,
        )

    item.quantidade = quantidade
    item.save(update_fields=["quantidade"])
    return _resposta(request, carrinho, "Carrinho atualizado.")


@require_POST
def remover(request, item_id):
    carrinho = obter_carrinho(request)
    get_object_or_404(ItemCarrinho, pk=item_id, carrinho=carrinho).delete()
    return _resposta(request, carrinho, "Item removido do carrinho.")


@require_POST
def aplicar_cupom(request):
    carrinho = obter_carrinho(request)
    codigo = (request.POST.get("cupom") or "").strip().upper()

    if not codigo:
        carrinho.cupom = None
        carrinho.save(update_fields=["cupom"])
        return _resposta(request, carrinho, "Cupom removido.")

    cupom = Cupom.objects.filter(codigo=codigo).first()
    if not cupom or not cupom.vigente():
        return _resposta(request, carrinho, "Cupom inválido ou expirado.", ok=False)
    linhas = list(carrinho.linhas)
    if cupom.por_produto and not cupom.linhas_elegiveis(linhas):
        nomes = list(cupom.produtos.order_by("nome").values_list("nome", flat=True)[:3])
        resto = cupom.produtos.count() - len(nomes)
        lista = ", ".join(nomes) + (f" e mais {resto}" if resto > 0 else "")
        return _resposta(
            request, carrinho,
            f"Este cupom vale só para: {lista}. Coloque um deles no carrinho.", ok=False,
        )
    if cupom.calcular_carrinho(linhas) <= 0:
        alvo = "nos produtos do cupom" if cupom.por_produto else "em compras"
        return _resposta(
            request, carrinho,
            f"Este cupom vale {alvo} acima de R$ {cupom.valor_minimo}.", ok=False,
        )

    carrinho.cupom = cupom
    carrinho.save(update_fields=["cupom"])
    return _resposta(request, carrinho, f"Cupom {codigo} aplicado!")


@never_cache
@login_required
def checkout(request):
    carrinho = obter_carrinho(request)
    if carrinho.vazio:
        # Quem confirma de novo numa tela de entrega antiga (o "voltar" do
        # celular) chega aqui com o carrinho já convertido em pedido. Em vez
        # de "carrinho vazio", leva ao pedido que acabou de ser fechado.
        recente = _pedido_recem_fechado(request)
        if recente:
            messages.info(
                request,
                f"O pedido {recente.numero} já foi fechado com esses itens — "
                "falta só o pagamento.",
            )
            return redirect("payments:checkout", numero=recente.numero)
        messages.info(request, "Seu carrinho está vazio.")
        return redirect("catalog:catalogo")

    provedor = ProvedorPagamento.ativo_padrao()

    # assinatura cobra o cartão todo mês: precisa de cadastro, não de compra rápida
    if request.user.convidado and carrinho.tem_recorrencia:
        messages.error(
            request,
            "Assinatura precisa de cadastro. Crie sua conta para assinar — seu "
            "carrinho vai junto — ou troque o item para compra avulsa.",
        )
        return redirect("cart:detalhe")

    if request.method == "POST":
        endereco_id = request.POST.get("endereco")
        endereco = request.user.enderecos.filter(pk=endereco_id).first()
        if not endereco:
            messages.error(request, "Escolha um endereço de entrega.")
            return redirect("cart:checkout")
        try:
            pedido = criar_pedido_do_carrinho(
                carrinho, request.user, endereco, request.POST.get("observacoes", "")
            )
        except (EstoqueInsuficiente, PedidoAbaixoDoMinimo) as exc:
            messages.error(request, str(exc))
            return redirect("cart:detalhe")

        carrinho.finalizado = True
        carrinho.save(update_fields=["finalizado"])
        return redirect("payments:checkout", numero=pedido.numero)

    from apps.shipping.models import RegraEntrega

    enderecos = list(request.user.enderecos.select_related("cidade_atendida", "localidade"))

    # o endereço que vem marcado é o da localidade escolhida no carrinho; sem
    # escolha (ou sem endereço lá), o padrão do cliente
    escolhida = carrinho.cidade_frete if carrinho.cidade_frete_id else None
    na_escolhida = [e for e in enderecos if escolhida and e.cidade_atendida_id == escolhida.pk]
    padrao = (
        (na_escolhida[0] if na_escolhida else None)
        or next((e for e in enderecos if e.padrao), None)
        or (enderecos[0] if enderecos else None)
    )

    # frete de cada endereço: trocar o endereço troca o resumo na hora (JS),
    # e o pedido é fechado com o frete do endereço marcado
    base = carrinho.subtotal - carrinho.desconto_assinatura - carrinho.desconto_cupom
    for e in enderecos:
        e.entrega = carrinho.entrega(e)
        e.total_com_frete = base + e.entrega["valor"]
        e.whatsapp_frete = _whatsapp_frete(carrinho, e.entrega)
        e.marcado = e is padrao
    entrega = padrao.entrega if padrao else carrinho.entrega()

    avisos = RegraEntrega.objects.filter(
        ativo=True, momento=RegraEntrega.Momento.CHECKOUT
    ).filter(Q(cidade__isnull=True) | Q(cidade=entrega["cidade"]))

    return render(
        request,
        "cart/checkout.html",
        {
            "carrinho": carrinho,
            "enderecos": enderecos,
            "endereco_padrao": padrao,
            "entrega": entrega,
            "total": padrao.total_com_frete if padrao else carrinho.total,
            "escolhida_sem_endereco": escolhida if escolhida and not na_escolhida else None,
            "avisos_entrega": avisos,
            "provedor": provedor,
            "whatsapp_frete": _whatsapp_frete(carrinho, entrega),
        },
    )
