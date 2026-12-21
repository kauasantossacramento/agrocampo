"""O que o cliente vê quando o código de segurança (CSRF) do formulário não confere.

A página 403 crua do Django é um beco sem saída. Em 21/12/2026 um cliente
tocou duas vezes em "Entrar": o primeiro envio fez o login (e o login troca o
código), o segundo chegou com o código velho e ele viu "Proibido" estando
já dentro da conta. Formulário de navegador ganha um caminho de volta;
nada é executado, só se redireciona.
"""
from urllib.parse import urlsplit

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme

from apps.accounts.redirects import destino_seguro

# telas de entrada: quem já está dentro só precisa seguir em frente
TELAS_DE_ENTRADA = ("/conta/entrar/", "/conta/cadastrar/", "/conta/compra-rapida/")


def _seguro(request, url):
    return bool(url) and url_has_allowed_host_and_scheme(
        url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )


def falha_csrf(request, reason=""):
    pede_json = (
        request.headers.get("x-requested-with") == "XMLHttpRequest"
        or "application/json" in request.headers.get("accept", "")
        or request.content_type == "application/json"
    )
    if pede_json:
        return JsonResponse(
            {"ok": False, "erro": "A página ficou desatualizada. Recarregue e tente de novo."},
            status=403,
        )

    usuario = getattr(request, "user", None)
    logado = bool(usuario and usuario.is_authenticated and not getattr(usuario, "convidado", False))
    if logado and request.path in TELAS_DE_ENTRADA:
        # o primeiro envio já deu certo: não há o que refazer
        return redirect(destino_seguro(request))

    messages.warning(
        request,
        "Essa página estava aberta havia algum tempo e precisou ser atualizada. "
        "Confira os dados e tente de novo.",
    )
    volta = request.headers.get("referer", "")
    if _seguro(request, volta):
        partes = urlsplit(volta)
        volta = partes.path + (f"?{partes.query}" if partes.query else "")
    else:
        volta = request.get_full_path() if request.method == "GET" else request.path
    return redirect(volta or "/")
