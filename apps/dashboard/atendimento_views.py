"""Fila de atendimento no painel: onde os atendentes conversam com os clientes.

Acesso: operadores da loja e usuários com papel "Atendente" (que só enxergam
esta tela). A página consulta a fila e a conversa aberta a cada poucos
segundos; cada consulta também marca o atendente como "online", e é isso que
o cliente vê ("atendente online" x "deixe sua mensagem").
"""
import json
from functools import wraps
from urllib.parse import quote

from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.assistant import atendimento as servico
from apps.assistant.models import Atendente, Atendimento


def atendente_requerido(view):
    @wraps(view)
    def _wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect(f"{reverse('accounts:entrar')}?next={quote(request.get_full_path())}")
        if not request.user.pode_atender:
            return render(request, "dashboard/sem_permissao.html", status=403)
        request.atendente = Atendente.do_usuario(request.user)
        if request.atendente:
            Atendente.objects.filter(pk=request.atendente.pk).update(ultimo_sinal=timezone.now())
        return view(request, *args, **kwargs)

    return _wrapper


@atendente_requerido
def atendimento(request):
    return render(request, "dashboard/atendimento.html", {
        "secao": "atendimento",
        "atendente": request.atendente,
        "aberto_id": request.GET.get("c", ""),
        "online": Atendente.online_agora().select_related("usuario"),
    })


@atendente_requerido
def atendimento_fila(request):
    return JsonResponse({
        "itens": servico.fila(request.atendente),
        "aguardando": Atendimento.objects.filter(status=Atendimento.Status.AGUARDANDO).count(),
        "online": [str(a) for a in Atendente.online_agora()],
    })


@atendente_requerido
def atendimento_conversa(request, pk):
    at = get_object_or_404(Atendimento.objects.select_related("atendente", "cliente", "pedido", "produto"), pk=pk)
    try:
        depois = int(request.GET.get("depois") or 0)
    except ValueError:
        depois = 0
    return JsonResponse(servico.detalhe_painel(at, depois))


@atendente_requerido
@require_POST
def atendimento_assumir(request, pk):
    at = get_object_or_404(Atendimento, pk=pk)
    if not at.aberto:
        return JsonResponse({"ok": False, "erro": "Conversa encerrada."}, status=400)
    servico.assumir(at, request.atendente)
    return JsonResponse({"ok": True})


@atendente_requerido
@require_POST
def atendimento_enviar(request, pk):
    at = get_object_or_404(Atendimento, pk=pk)
    try:
        texto = json.loads(request.body or b"{}").get("texto")
    except ValueError:
        texto = ""
    msg = servico.enviar_do_atendente(at, request.atendente, texto)
    if not msg:
        return JsonResponse({"ok": False, "erro": "Mensagem vazia ou conversa encerrada."}, status=400)
    return JsonResponse({"ok": True, "id": msg.id})


@atendente_requerido
@require_POST
def atendimento_encerrar(request, pk):
    at = get_object_or_404(Atendimento, pk=pk)
    servico.encerrar(at, por=f" por {request.atendente.nome}" if request.atendente else "")
    return JsonResponse({"ok": True})
