"""Cadastro, login, perfil e endereços."""
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from apps.cart.services import mesclar_apos_login
from apps.catalog.models import ListaDesejos

from . import compra_rapida as rapida
from .forms import CadastroForm, CompraRapidaForm, EnderecoForm, PerfilForm
from .redirects import destino_seguro
from .models import Endereco


def _indo_para_a_compra(destino: str) -> bool:
    """O destino é o fechamento do pedido (carrinho, checkout, pagamento)?"""
    return any(p in destino for p in ("carrinho", "pagamento", "checkout"))


def _conta_de_verdade(request) -> bool:
    """Logado com conta comum (a da compra rápida não conta: pode entrar ou se cadastrar)."""
    return request.user.is_authenticated and not request.user.convidado


def _convidado_atual(request):
    return request.user if request.user.is_authenticated and request.user.convidado else None


# sem cache: o "voltar" do navegador não pode reexibir um formulário com código vencido
@never_cache
def entrar(request):
    destino = destino_seguro(request)
    if _conta_de_verdade(request):
        return redirect(destino)

    # Quem clicou em "Comprar agora" e ainda não tem conta caía direto num
    # formulário de login, sem saber que podia se cadastrar ali mesmo. Antes
    # do formulário vem a escolha, com as duas portas do mesmo tamanho.
    if (request.method == "GET" and _indo_para_a_compra(destino)
            and request.GET.get("acao") != "entrar"):
        return render(request, "accounts/continuar.html", {"destino": destino})

    form = AuthenticationForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        usuario = form.get_user()
        rapida.mesclar_carrinho_do_convidado(_convidado_atual(request), usuario)
        mesclar_apos_login(request, usuario)
        login(request, usuario)
        messages.success(request, f"Bem-vindo de volta, {usuario.primeiro_nome}!")
        return redirect(destino)

    if request.method == "POST":
        messages.error(request, "E-mail, CPF ou senha incorretos.")
    return render(request, "accounts/entrar.html", {
        "form": form, "destino": destino,
        # o "Esqueci minha senha" chama a loja pelo chat
        "mostrar_assistente": True,
    })


@never_cache
def cadastrar(request):
    destino = destino_seguro(request)
    if _conta_de_verdade(request):
        return redirect(destino)

    form = CadastroForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        usuario = form.save()
        rapida.mesclar_carrinho_do_convidado(_convidado_atual(request), usuario)
        mesclar_apos_login(request, usuario)
        login(request, usuario, backend="apps.accounts.backends.EmailOrUsernameBackend")
        # quem criou conta no meio da compra volta para o checkout, nao para a home
        voltando_para_compra = "carrinho" in destino or "pagamento" in destino
        messages.success(
            request,
            "Conta criada! Vamos concluir seu pedido."
            if voltando_para_compra
            else "Conta criada! Bem-vindo à AgroCampo.",
        )
        return redirect(destino)
    return render(request, "accounts/cadastrar.html", {"form": form, "destino": destino})


def sair(request):
    logout(request)
    messages.info(request, "Você saiu da sua conta.")
    # quem sai num computador compartilhado não quer o endereço lembrado ali
    return rapida.esquecer_aparelho(redirect("core:home"))


@never_cache
def compra_rapida(request):
    """Comprar sem cadastro: nome, WhatsApp e endereço, e segue para o pagamento."""
    destino = destino_seguro(request, padrao="cart:checkout")
    if _conta_de_verdade(request):
        return redirect(destino)

    convidado = _convidado_atual(request) or rapida.convidado_do_aparelho(request)
    endereco = convidado.enderecos.order_by("-padrao", "-pk").first() if convidado else None
    inicial = {"lembrar": True}
    if convidado:
        inicial.update(nome=convidado.get_full_name(), telefone=convidado.telefone)

    form = CompraRapidaForm(request.POST or None, instance=endereco, initial=inicial)
    if request.method == "POST" and form.is_valid():
        nome = form.cleaned_data["nome"].strip()
        telefone = form.cleaned_data["telefone"]
        with transaction.atomic():
            if convidado:
                primeiro, _, resto = nome.partition(" ")
                convidado.first_name, convidado.last_name = primeiro[:150], resto.strip()[:150]
                convidado.telefone = telefone
                convidado.save(update_fields=["first_name", "last_name", "telefone"])
            else:
                convidado = rapida.criar_convidado(nome, telefone)
            endereco = form.save(commit=False)
            endereco.usuario = convidado
            endereco.destinatario = nome[:120]
            endereco.padrao = True
            if not endereco.apelido:
                endereco.apelido = "Entrega"
            endereco.save()

        if request.user != convidado:
            mesclar_apos_login(request, convidado)
            login(request, convidado, backend="apps.accounts.backends.EmailOrUsernameBackend")
        resposta = redirect(destino)
        if form.cleaned_data.get("lembrar"):
            return rapida.lembrar_aparelho(resposta, convidado)
        return rapida.esquecer_aparelho(resposta)

    return render(request, "accounts/compra_rapida.html", {
        "form": form, "destino": destino, "voltou": bool(endereco),
    })


@login_required
def perfil(request):
    form = PerfilForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Dados atualizados.")
        return redirect("accounts:perfil")
    return render(
        request,
        "accounts/perfil.html",
        {
            "form": form,
            "enderecos": request.user.enderecos.all(),
            "cartoes": request.user.cartoes.filter(ativo=True),
        },
    )


@login_required
def enderecos(request):
    destino = destino_seguro(request, padrao="accounts:enderecos")
    form = EnderecoForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        endereco = form.save(commit=False)
        endereco.usuario = request.user
        primeiro = not request.user.enderecos.exists()
        if primeiro:
            endereco.padrao = True
        endereco.save()
        # quem veio do checkout so para cadastrar endereco volta direto para la
        if destino != reverse("accounts:enderecos"):
            messages.success(request, "Endereço salvo. Vamos continuar seu pedido.")
            return redirect(destino)
        messages.success(request, "Endereço salvo.")
        return redirect("accounts:enderecos")
    return render(
        request,
        "accounts/enderecos.html",
        {
            "form": form,
            "enderecos": request.user.enderecos.all(),
            "destino": destino,
        },
    )


@login_required
@require_POST
def remover_endereco(request, pk):
    get_object_or_404(Endereco, pk=pk, usuario=request.user).delete()
    messages.info(request, "Endereço removido.")
    return redirect("accounts:enderecos")


@login_required
@require_POST
def definir_endereco_padrao(request, pk):
    endereco = get_object_or_404(Endereco, pk=pk, usuario=request.user)
    endereco.padrao = True
    endereco.save()
    messages.success(request, f"{endereco.apelido} agora é o endereço padrão.")
    return redirect("accounts:enderecos")


@login_required
def desejos(request):
    itens = ListaDesejos.objects.filter(usuario=request.user).select_related(
        "produto__categoria"
    ).prefetch_related("produto__imagens")
    return render(request, "accounts/desejos.html", {"itens": itens})
