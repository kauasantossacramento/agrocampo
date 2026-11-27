"""Endpoint do chat da Silvinha. JSON puro, sem página."""
import json

from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.catalog.models import Produto
from apps.core.models import SiteConfig

from . import services

MAX_PERGUNTA = 600


def _limite_estourado(request) -> bool:
    """Contador simples na sessão: N perguntas por hora."""
    agora = timezone.now().timestamp()
    janela = request.session.get("silvinha_janela") or [agora, 0]
    inicio, quantidade = janela
    if agora - inicio > 3600:
        inicio, quantidade = agora, 0
    if quantidade >= services.LIMITE_POR_HORA:
        return True
    request.session["silvinha_janela"] = [inicio, quantidade + 1]
    return False


@require_POST
def conversar(request):
    config = SiteConfig.load()
    if not config.assistente_ativo:
        return JsonResponse({"erro": "Assistente desligada."}, status=404)

    try:
        dados = json.loads(request.body or b"{}")
    except ValueError:
        return JsonResponse({"erro": "JSON inválido."}, status=400)

    pergunta = (dados.get("pergunta") or "").strip()[:MAX_PERGUNTA]
    if not pergunta:
        return JsonResponse({"erro": "Pergunta vazia."}, status=400)

    if _limite_estourado(request):
        return JsonResponse(
            {"texto": "Você já fez muitas perguntas por agora. Se precisar, chame um atendente "
                      "da loja aqui no chat.", "ok": False, "oferecer_atendente": True},
            status=429,
        )

    historico = [
        {"papel": m.get("papel"), "texto": str(m.get("texto", ""))[:MAX_PERGUNTA]}
        for m in (dados.get("historico") or [])
        if m.get("papel") in ("usuario", "assistente")
    ]

    produto = None
    if dados.get("produto"):
        produto = get_object_or_404(Produto.objects.vitrine(), slug=dados["produto"])

    if not request.session.session_key:
        request.session.save()

    resultado = services.responder(
        sessao=request.session.session_key,
        pergunta=pergunta,
        historico=historico,
        produto=produto,
        usuario=request.user,
    )
    return JsonResponse(resultado)


@require_POST
def acao(request):
    """Ações da compra pelo chat: entrar, cadastrar e comprar (adiciona e manda ao checkout)."""
    from django.contrib.auth import authenticate, login
    from django.middleware.csrf import get_token
    from django.urls import reverse

    from apps.accounts.forms import CadastroForm
    from apps.cart.services import mesclar_apos_login, obter_carrinho

    config = SiteConfig.load()
    if not config.assistente_ativo:
        return JsonResponse({"erro": "Assistente desligada."}, status=404)
    try:
        dados = json.loads(request.body or b"{}")
    except ValueError:
        return JsonResponse({"erro": "JSON inválido."}, status=400)
    tipo = dados.get("tipo")

    if tipo == "entrar":
        usuario = authenticate(
            request, username=(dados.get("email") or "").strip().lower(), password=dados.get("senha") or ""
        )
        if not usuario:
            return JsonResponse({"ok": False, "erro": "E-mail ou senha não conferem."})
        mesclar_apos_login(request, usuario)
        login(request, usuario)
        # o login gira o token CSRF: o chat precisa do novo para a próxima ação
        return JsonResponse({"ok": True, "nome": usuario.primeiro_nome, "csrf": get_token(request)})

    if tipo == "cadastrar":
        senha = dados.get("senha") or ""
        form = CadastroForm({
            "first_name": (dados.get("nome") or "").strip().split(" ")[0],
            "last_name": " ".join((dados.get("nome") or "").strip().split(" ")[1:]),
            "email": (dados.get("email") or "").strip().lower(),
            "telefone": dados.get("telefone") or "",
            "password1": senha, "password2": senha,
            "aceita_contato_whatsapp": True,
        })
        if not form.is_valid():
            erros = {campo: " ".join(msgs) for campo, msgs in form.errors.items()}
            return JsonResponse({"ok": False, "erros": erros})
        usuario = form.save()
        mesclar_apos_login(request, usuario)
        login(request, usuario, backend="apps.accounts.backends.EmailOrUsernameBackend")
        return JsonResponse({"ok": True, "nome": usuario.primeiro_nome, "criado": True, "csrf": get_token(request)})

    if tipo == "comprar":
        if not request.user.is_authenticated:
            return JsonResponse({"ok": False, "precisa_login": True})
        produto = get_object_or_404(Produto.objects.vitrine(), slug=dados.get("produto") or "")
        quantidade = max(1, min(int(dados.get("quantidade") or 1), 50))
        variacao = None
        if produto.tem_variacoes:
            variacao = produto.variacoes.filter(pk=dados.get("variacao") or 0, ativo=True).first() or produto.variacao_padrao
        disponivel = variacao.estoque if variacao else produto.estoque
        if not produto.sem_controle_estoque and disponivel < quantidade:
            return JsonResponse({"ok": False, "erro": f"Só temos {max(disponivel, 0)} em estoque."})
        assinar = int(dados.get("assinar") or 0)
        recorrente = assinar in (30, 60, 90) and produto.permite_assinatura and config.assinatura_visivel
        carrinho = obter_carrinho(request)
        carrinho.adicionar(produto, quantidade, recorrente, assinar if recorrente else None, variacao=variacao)
        como = f"assinatura a cada {assinar} dias" if recorrente else "no carrinho"
        return JsonResponse({
            "ok": True, "checkout": reverse("cart:checkout"),
            "quantidade_carrinho": carrinho.quantidade_itens,
            "mensagem": f"{quantidade}x {produto.nome} ({como}). Vamos para a entrega e o pagamento.",
        })

    return JsonResponse({"erro": "Ação desconhecida."}, status=400)


# ═══════════════════════════════════════════════ atendimento humano (cliente)
def _json(request):
    try:
        return json.loads(request.body or b"{}")
    except ValueError:
        return None


def atendimento_estado(request):
    """GET: conversa aberta do cliente (ou nenhuma) + mensagens novas."""
    from . import atendimento

    at = atendimento.atual(request)
    if not at:
        return JsonResponse({"aberto": False})
    try:
        depois = int(request.GET.get("depois") or 0)
    except ValueError:
        depois = 0
    return JsonResponse(atendimento.estado_cliente(at, depois))


@require_POST
def atendimento_abrir(request):
    """Põe o cliente na fila. Vem da Silvinha ou da página do pedido."""
    from apps.orders.models import Pedido

    from . import atendimento
    from .models import Atendimento

    dados = _json(request)
    if dados is None:
        return JsonResponse({"erro": "JSON inválido."}, status=400)
    nome = (dados.get("nome") or "").strip()
    if not request.user.is_authenticated and not nome:
        return JsonResponse({"ok": False, "precisa_nome": True})

    pedido = None
    if dados.get("pedido"):
        if not request.user.is_authenticated:
            return JsonResponse({"ok": False, "erro": "Entre na sua conta para falar sobre o pedido."}, status=403)
        pedido = Pedido.objects.filter(numero=dados["pedido"], usuario=request.user).first()
    produto = None
    if dados.get("produto"):
        produto = Produto.objects.vitrine().filter(slug=dados["produto"]).first()

    historico = [
        {"papel": m.get("papel"), "texto": str(m.get("texto", ""))[:MAX_PERGUNTA]}
        for m in (dados.get("historico") or [])[-10:]
        if m.get("papel") in ("usuario", "assistente")
    ]
    origem = Atendimento.Origem.PEDIDO if pedido and not historico else Atendimento.Origem.SILVINHA
    at, _novo = atendimento.abrir(
        request, assunto=dados.get("assunto") or "", origem=origem, historico=historico,
        pedido=pedido, produto=produto, nome=nome, contato=dados.get("contato") or "",
    )
    # a primeira mensagem do cliente (vinda da página do pedido) entra na conversa
    if dados.get("mensagem"):
        atendimento.enviar_do_cliente(at, dados["mensagem"])
    return JsonResponse({"ok": True, **atendimento.estado_cliente(at)})


@require_POST
def atendimento_enviar(request):
    from . import atendimento

    at = atendimento.atual(request)
    if not at:
        return JsonResponse({"ok": False, "erro": "Este atendimento já foi encerrado."}, status=404)
    dados = _json(request) or {}
    msg = atendimento.enviar_do_cliente(at, dados.get("texto"))
    if not msg:
        return JsonResponse({"ok": False, "erro": "Mensagem vazia."}, status=400)
    return JsonResponse({"ok": True, "id": msg.id})


@require_POST
def atendimento_encerrar(request):
    from . import atendimento

    at = atendimento.atual(request)
    if at:
        atendimento.encerrar(at, por=" pelo cliente")
    request.session.pop(atendimento.CHAVE_SESSAO, None)
    return JsonResponse({"ok": True})
