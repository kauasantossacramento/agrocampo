"""Área do cliente: histórico de pedidos, status e pedido de estorno."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.payments.models import Estorno
from apps.payments.services import estornar

from .models import Pedido
from .services import devolver_estoque


TENTATIVAS_ACOMPANHAR = 8          # por aparelho/IP a cada 15 minutos
JANELA_ACOMPANHAR = 15 * 60


def _ip(request) -> str:
    encaminhado = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return (encaminhado.split(",")[0].strip() or request.META.get("HTTP_X_REAL_IP")
            or request.META.get("REMOTE_ADDR", ""))


def _tentativas_esgotadas(request) -> bool:
    """Código + celular são a "senha" da compra rápida: limita o chute."""
    from django.core.cache import cache

    chave = f"acompanhar:{_ip(request)}"
    usadas = cache.get(chave, 0)
    if usadas >= TENTATIVAS_ACOMPANHAR:
        return True
    cache.set(chave, usadas + 1, JANELA_ACOMPANHAR)
    return False


def _normalizar_codigo(texto) -> str:
    codigo = "".join(c for c in str(texto or "").upper() if c.isalnum())
    if codigo.startswith("PED"):
        codigo = codigo[3:]
    return f"PED-{codigo}" if codigo else ""


def acompanhar(request):
    """Volta da compra rápida em qualquer aparelho: código do pedido + WhatsApp.

    Pedido da compra rápida: confere e entra na conta-convidado daquele
    pedido, com acesso completo (pagar, ver status). Pedido de conta comum:
    mostra só a situação e pede para entrar na conta para o resto.
    """
    from django.contrib.auth import login

    from apps.accounts.compra_rapida import mesmo_telefone

    resultado = None
    codigo = telefone = ""
    if request.method == "POST":
        codigo = _normalizar_codigo(request.POST.get("codigo"))
        telefone = request.POST.get("telefone", "")
        if _tentativas_esgotadas(request):
            messages.error(request, "Muitas tentativas. Aguarde alguns minutos e tente de novo.")
        else:
            pedido = (Pedido.objects.select_related("usuario")
                      .exclude(status=Pedido.Status.RASCUNHO)
                      .filter(numero=codigo).first())
            confere = pedido and (
                mesmo_telefone(pedido.telefone_cliente, telefone)
                or mesmo_telefone(pedido.usuario.telefone, telefone)
            )
            if not confere:
                messages.error(
                    request,
                    "Não encontramos um pedido com esse código e esse WhatsApp. "
                    "Confira os dois e tente de novo.",
                )
            elif pedido.usuario == request.user:
                return redirect(pedido.get_absolute_url())
            elif pedido.usuario.convidado and not (
                request.user.is_authenticated and not request.user.convidado
            ):
                login(request, pedido.usuario,
                      backend="apps.accounts.backends.EmailOrUsernameBackend")
                return redirect(pedido.get_absolute_url())
            else:
                resultado = pedido

    return render(request, "orders/acompanhar.html", {
        "resultado": resultado, "codigo": codigo, "telefone": telefone,
    })


@login_required
def lista(request):
    pedidos = (
        Pedido.objects.do_usuario(request.user)
        .exclude(status=Pedido.Status.RASCUNHO)
        .prefetch_related("itens__produto__imagens")
    )
    pagina = Paginator(pedidos, 10).get_page(request.GET.get("pagina"))
    return render(request, "orders/lista.html", {"pagina": pagina, "pedidos": pagina.object_list,
                                                 "mostrar_assistente": True})


@login_required
def detalhe(request, numero):
    pedido = get_object_or_404(
        Pedido.objects.prefetch_related("itens__produto__imagens", "eventos__autor"),
        numero=numero,
        usuario=request.user,
    )
    similares = []
    if pedido.status == Pedido.Status.RECUSADO:
        # sugestões para substituir o item que faltou
        for item in pedido.itens.select_related("produto")[:2]:
            similares.extend(item.produto.similares(3))

    return render(
        request,
        "orders/detalhe.html",
        {
            "pedido": pedido,
            "pagamento": pedido.pagamento_atual,
            "eventos": pedido.eventos.all(),
            "similares": similares[:3],
            "estorno": Estorno.objects.filter(pagamento__pedido=pedido).first(),
            "motivos_estorno": [
                (m.value, m.label) for m in Estorno.MOTIVOS_DO_CLIENTE
            ],
            # chat com a Silvinha e com o atendente da loja, já ligado a este pedido
            "mostrar_assistente": True,
            "pedido_chat": pedido,
        },
    )


@login_required
@require_POST
def solicitar_estorno(request, numero):
    pedido = get_object_or_404(Pedido, numero=numero, usuario=request.user)
    pagamento = pedido.pagamento_atual

    if not pedido.pode_ser_estornado:
        messages.error(request, "Este pedido não tem valor disponível para estorno.")
        return redirect(pedido.get_absolute_url())

    if pedido.status != Pedido.Status.RECUSADO:
        # Pedido de estorno vai para a loja decidir, com o motivo: o estorno
        # direto devolvia dinheiro de pedido já separado sem ninguém ver.
        # (Recusado pela loja segue automático: quem recusou foi ela.)
        from apps.payments.services import solicitar_estorno_cliente

        if pedido.estorno_pendente:
            messages.info(request, "Seu pedido de estorno já está com a loja.")
            return redirect(pedido.get_absolute_url())
        motivo = request.POST.get("motivo", "")
        detalhe = request.POST.get("detalhe", "").strip()
        if motivo not in Estorno.MOTIVOS_DO_CLIENTE:
            messages.error(request, "Escolha o motivo do estorno.")
            return redirect(pedido.get_absolute_url())
        if motivo == Estorno.Motivo.OUTRO and not detalhe:
            messages.error(request, "Conte em poucas palavras o motivo do estorno.")
            return redirect(pedido.get_absolute_url())
        solicitar_estorno_cliente(pedido, motivo, detalhe, request.user)
        messages.success(
            request,
            "Pedido de estorno enviado. A loja analisa e você recebe a resposta por aqui e por e-mail.",
        )
        return redirect(pedido.get_absolute_url())

    motivo = Estorno.Motivo.PEDIDO_RECUSADO
    resultado = estornar(pagamento, motivo=motivo, autor=request.user)

    if resultado.status == Estorno.Status.CONCLUIDO:
        devolver_estoque(pedido, motivo="Estorno solicitado pelo cliente")
        if pedido.pode_ir_para(Pedido.Status.ESTORNADO):
            pedido.mudar_status(
                Pedido.Status.ESTORNADO,
                autor=request.user,
                titulo="Estorno solicitado",
                descricao=f"R$ {resultado.valor} retornam em até 5 dias úteis.",
            )
        messages.success(
            request,
            f"Estorno de R$ {resultado.valor} solicitado. "
            "O valor retorna ao seu meio de pagamento em até 5 dias úteis.",
        )
    else:
        messages.error(request, "Não conseguimos processar o estorno. Fale com o suporte.")
    return redirect(pedido.get_absolute_url())


@login_required
@require_POST
def cancelar(request, numero):
    pedido = get_object_or_404(Pedido, numero=numero, usuario=request.user)
    if not pedido.pode_ir_para(Pedido.Status.CANCELADO):
        messages.error(request, "Este pedido não pode mais ser cancelado.")
        return redirect(pedido.get_absolute_url())

    devolver_estoque(pedido, motivo="Cancelamento pelo cliente")
    pedido.mudar_status(
        Pedido.Status.CANCELADO,
        autor=request.user,
        titulo="Pedido cancelado",
        descricao="Cancelado pelo cliente.",
    )
    messages.success(request, "Pedido cancelado.")
    return redirect("orders:lista")
