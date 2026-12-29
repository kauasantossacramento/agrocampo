"""Painel do lojista: fila de aprovação, métricas, estoque e assinaturas."""
from datetime import timedelta
from functools import wraps
from urllib.parse import quote

from django.contrib import messages
from django.db.models import Avg, Count, F, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from decimal import Decimal, InvalidOperation

from apps.catalog.models import Categoria, Marca, MovimentoEstoque, Produto
from apps.assistant.models import ConversaAssistente
from apps.notifications import whatsapp as canal_whatsapp
from apps.notifications.models import MensagemWhatsApp, Notificacao
from apps.orders.models import Pedido
from apps.orders.services import (
    EstoqueInsuficiente,
    aprovar_pedido,
    marcar_enviado,
    recusar_pedido,
)
from apps.payments.models import Pagamento, ProvedorPagamento
from apps.subscriptions.models import Assinatura

def operador_requerido(view):
    """Exige um operador da loja.

    Anonimo vai para o login. Ja autenticado sem permissao recebe um 403
    explicito — antes ele era devolvido para a tela de login que acabara de
    passar, o que parecia a pagina simplesmente nao carregar.
    """

    @wraps(view)
    def _wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            destino = f"{reverse('accounts:entrar')}?next={quote(request.get_full_path())}"
            return redirect(destino)
        if not request.user.e_operador:
            # atendente de loja: o painel dele é só a fila do chat
            if request.user.pode_atender:
                return redirect("dashboard:atendimento")
            return render(request, "dashboard/sem_permissao.html", status=403)
        return view(request, *args, **kwargs)

    return _wrapper


def _endereco_publico(caminho: str) -> str:
    """Endereço completo de uma rota, para colar no portal do adquirente."""
    from django.conf import settings

    base = (getattr(settings, "SITE_URL", "") or "https://agrocampo.online").rstrip("/")
    return f"{base}{caminho}"


def _metricas():
    hoje = timezone.localdate()
    inicio = timezone.make_aware(
        timezone.datetime.combine(hoje, timezone.datetime.min.time())
    )
    pagos_hoje = Pedido.objects.faturados().filter(pago_em__gte=inicio)
    faturados = Pedido.objects.faturados()
    return {
        "vendas_hoje": pagos_hoje.aggregate(t=Sum("total"))["t"] or 0,
        "pedidos_hoje": pagos_hoje.count(),
        # o que realmente pede gente hoje: pedido com item em falta
        "contato_pendente": Pedido.objects.filter(
            contato_pendente=True, status__in=Pedido.STATUS_ABERTOS
        ).count(),
        "em_separacao": Pedido.objects.filter(status=Pedido.Status.EM_SEPARACAO).count(),
        "ticket_medio": faturados.aggregate(t=Avg("total"))["t"] or 0,
        "assinaturas_ativas": Assinatura.objects.filter(
            status=Assinatura.Status.ATIVA
        ).count(),
        "estoque_critico": Produto.objects.filter(
            publicado=True, sem_controle_estoque=False, estoque__lte=F("estoque_minimo")
        ).count(),
    }


@operador_requerido
def painel(request):
    pedidos = (
        Pedido.objects.faturados()
        .select_related("usuario")
        .prefetch_related("itens")[:15]
    )
    numero = request.GET.get("pedido")
    selecionado = (
        Pedido.objects.filter(numero=numero).first()
        if numero
        else (
            Pedido.objects.filter(contato_pendente=True, status__in=Pedido.STATUS_ABERTOS).first()
            or (pedidos[0] if pedidos else None)
        )
    )
    return render(
        request,
        "dashboard/painel.html",
        {
            "secao": "painel",
            "metricas": _metricas(),
            "pedidos": pedidos,
            "selecionado": selecionado,
            "estoque_baixo": Produto.objects.filter(
                publicado=True, sem_controle_estoque=False,
                estoque__lte=F("estoque_minimo"),
            ).order_by("estoque")[:8],
        },
    )


@operador_requerido
def nao_finalizados(request):
    """Pedidos não pagos e carrinhos esquecidos, com o contato de cada pessoa."""
    from . import nao_finalizados as nf

    mostrar_equipe = request.GET.get("equipe") == "1"
    pessoas, da_equipe = nf.pedidos_nao_pagos(mostrar_equipe)
    return render(request, "dashboard/nao_finalizados.html", {
        "secao": "nao_finalizados",
        "pessoas": pessoas,
        "da_equipe": da_equipe,
        "mostrar_equipe": mostrar_equipe,
        "carrinhos": nf.carrinhos_esquecidos(mostrar_equipe),
        "dias_carrinho": nf.DIAS_CARRINHO,
        "metricas": _metricas(),
    })


@operador_requerido
def pedidos(request):
    qs = Pedido.objects.select_related("usuario").prefetch_related("itens")
    status = request.GET.get("status")
    busca = request.GET.get("q", "").strip()
    if status:
        qs = qs.filter(status=status)
    if busca:
        qs = qs.filter(numero__icontains=busca) | qs.filter(nome_cliente__icontains=busca)
    return render(
        request,
        "dashboard/pedidos.html",
        {
            "secao": "painel",
            "pedidos": qs[:100],
            "status_escolhido": status,
            "busca": busca,
            "status_opcoes": Pedido.Status.choices,
            "metricas": _metricas(),
        },
    )


@operador_requerido
def detalhe_pedido(request, numero):
    pedido = get_object_or_404(
        Pedido.objects.select_related("usuario")
        .prefetch_related("itens__produto", "itens__variacao", "eventos", "pagamentos"),
        numero=numero,
    )
    return render(
        request,
        "dashboard/pedido_detalhe.html",
        {
            "secao": "painel",
            "pedido": pedido,
            "pagamento": pedido.pagamento_atual,
            "faltantes": pedido.itens_indisponiveis,
            "link_whatsapp": _whatsapp_do_pedido(pedido),
            "estorno_pendente": pedido.estorno_pendente,
        },
    )


def _whatsapp_do_pedido(pedido) -> str:
    """Conversa com o cliente já com o assunto escrito.

    Vazio quando não há número ou o cliente não autorizou — a tela então
    oferece o e-mail em vez de um botão que não leva a lugar nenhum.
    """
    from urllib.parse import quote

    base = pedido.usuario.whatsapp_url
    if not base:
        return ""

    texto = (
        f"Olá, {pedido.usuario.primeiro_nome}! Aqui é da AgroCampo, "
        f"sobre o seu pedido {pedido.numero}."
    )
    if pedido.itens_em_falta:
        texto += (
            f" Infelizmente ficou faltando: {pedido.itens_em_falta}. "
            "Podemos trocar por outro item ou devolver o valor — o que prefere?"
        )
    return f"{base}?text={quote(texto)}"


@operador_requerido
@require_POST
def aprovar(request, numero):
    pedido = get_object_or_404(Pedido, numero=numero)
    try:
        aprovar_pedido(pedido, request.user)
        messages.success(request, f"{pedido.numero} aprovado. Cliente notificado.")
    except (EstoqueInsuficiente, ValueError) as exc:
        messages.error(request, str(exc))
    return redirect(request.META.get("HTTP_REFERER", "dashboard:painel"))


@operador_requerido
@require_POST
def recusar(request, numero):
    pedido = get_object_or_404(Pedido, numero=numero)
    motivo = request.POST.get("motivo") or "Produto sem estoque no momento da conferência"
    try:
        recusar_pedido(pedido, request.user, motivo)
        messages.info(
            request,
            f"{pedido.numero} recusado. O cliente recebeu sugestões e a opção de estorno.",
        )
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect(request.META.get("HTTP_REFERER", "dashboard:painel"))


@operador_requerido
@require_POST
def decidir_estorno(request, numero):
    """Aprova (dinheiro volta) ou recusa (com resposta ao cliente)."""
    from apps.payments.models import Estorno
    from apps.payments.services import aprovar_estorno, recusar_estorno

    pedido = get_object_or_404(Pedido, numero=numero)
    estorno = get_object_or_404(
        Estorno, pk=request.POST.get("estorno"), pagamento__pedido=pedido,
    )
    try:
        if request.POST.get("decisao") == "aprovar":
            aprovar_estorno(estorno, request.user)
            if estorno.status == Estorno.Status.CONCLUIDO:
                messages.success(request, f"Estorno de R$ {estorno.valor} aprovado e devolvido ao cliente.")
            else:
                messages.error(
                    request,
                    "O banco não concluiu o estorno. Tente de novo em alguns minutos; "
                    "se persistir, entre em contato com o suporte KS TEC.",
                )
        else:
            recusar_estorno(estorno, request.user, request.POST.get("resposta", ""))
            messages.success(request, "Estorno recusado. O cliente recebeu a sua resposta.")
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect("dashboard:pedido", numero=pedido.numero)


@operador_requerido
@require_POST
def separado(request, numero):
    from apps.orders.services import marcar_separado

    pedido = get_object_or_404(Pedido, numero=numero)
    try:
        marcar_separado(pedido, request.user)
        messages.success(request, f"{pedido.numero} marcado como separado. O cliente foi avisado.")
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect(request.META.get("HTTP_REFERER", "dashboard:painel"))


@operador_requerido
@require_POST
def enviar(request, numero):
    pedido = get_object_or_404(Pedido, numero=numero)
    try:
        marcar_enviado(pedido, request.user, request.POST.get("rastreio", ""))
        messages.success(request, f"{pedido.numero} marcado como enviado.")
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect(request.META.get("HTTP_REFERER", "dashboard:painel"))


@operador_requerido
def itinerario(request):
    """Lista de entregas do dia, agrupada por cidade e localidade, para imprimir."""
    from datetime import date

    from apps.shipping.models import Cidade

    from .itinerario import montar_itinerario

    filtro = request.GET.get("status", "separacao")
    cidade_id = request.GET.get("cidade") or None
    dia = None
    if request.GET.get("dia"):
        try:
            dia = date.fromisoformat(request.GET["dia"])
        except ValueError:
            dia = None

    grupos, total = montar_itinerario(filtro=filtro, cidade_id=cidade_id, dia=dia)
    return render(
        request,
        "dashboard/itinerario.html",
        {
            "secao": "itinerario",
            "grupos": grupos,
            "total": total,
            "filtro": filtro,
            "cidade_id": str(cidade_id or ""),
            "dia": dia,
            "hoje": date.today(),
            "cidades": Cidade.objects.all(),
            "metricas": _metricas(),
        },
    )


@operador_requerido
def estoque(request):
    """Lista o catálogo inteiro. Quem não controla estoque aparece como ∞."""
    produtos = Produto.objects.na_loja().select_related("categoria").order_by(
        "sem_controle_estoque", "estoque", "nome"
    )
    filtro = request.GET.get("critico")
    if filtro == "1":
        produtos = produtos.filter(sem_controle_estoque=False, estoque__lte=F("estoque_minimo"))
    elif filtro == "contados":
        produtos = produtos.filter(sem_controle_estoque=False)
    return render(
        request,
        "dashboard/estoque.html",
        {
            "secao": "estoque",
            "produtos": produtos,
            "filtro": filtro or "",
            "total": Produto.objects.count(),
            "sem_controle": Produto.objects.filter(sem_controle_estoque=True).count(),
            "metricas": _metricas(),
        },
    )


@operador_requerido
@require_POST
def repor_estoque(request, produto_id):
    produto = get_object_or_404(Produto, pk=produto_id)
    quantidade = int(request.POST.get("quantidade", 0))
    if quantidade > 0:
        produto.repor_estoque(quantidade, motivo="Reposição manual pelo painel")
        messages.success(request, f"{quantidade} un adicionadas a {produto.nome}.")
    return redirect("dashboard:estoque")


ORDENS_PRODUTO = {
    # padrão: o que acabou de ser cadastrado aparece em cima. Em ordem
    # alfabética o produto novo caía no meio da lista e a loja achava que
    # o cadastro tinha se perdido (relato de 09/12/2026)
    "recentes": ["-criado_em", "-pk"],
    "nome": ["nome"],
    "categoria": ["categoria__nome", "nome"],
    "preco": ["preco", "nome"],
    "estoque": ["sem_controle_estoque", "estoque", "nome"],
    "publicado": ["publicado", "nome"],
    "destaque": ["destaque", "nome"],
}


@operador_requerido
def produtos(request):
    """Lista de produtos com edição rápida de estoque, preço e publicação.

    As colunas filtram e ordenam: clicar no título ordena (e inverte na
    segunda vez), clicar no valor de uma célula — categoria, marca, linha —
    deixa só os produtos daquele item. É assim que o lojista acha "todas as
    rações da Golden" sem precisar pensar em busca.
    """
    qs = Produto.objects.select_related("categoria", "marca", "linha").prefetch_related("imagens")
    busca = request.GET.get("q", "").strip()
    filtro = request.GET.get("filtro", "")

    # a lixeira é uma vista à parte: no dia a dia ela não polui a listagem
    na_lixeira = filtro == "lixeira"
    qs = qs.na_lixeira() if na_lixeira else qs.na_loja()

    if busca:
        # sem acento e no singular, como na loja: "racao" acha "Ração".
        # Cada palavra precisa aparecer (nome, SKU, palavras-chave ou marca)
        from apps.catalog.models import normalizar_busca

        for palavra in normalizar_busca(busca).split():
            qs = qs.filter(
                Q(busca_normalizada__icontains=palavra)
                | Q(sku__icontains=palavra)
                | Q(marca__nome__icontains=palavra)
            )
        qs = qs.distinct()
    if filtro == "sem-imagem":
        qs = qs.filter(imagens__isnull=True)
    elif filtro == "despublicados":
        qs = qs.filter(publicado=False)
    elif filtro == "sem-estoque":
        qs = qs.filter(sem_controle_estoque=False, estoque__lte=0)

    # filtros vindos do clique numa célula
    recorte = {
        "categoria": request.GET.get("categoria", ""),
        "marca": request.GET.get("marca", ""),
        "linha": request.GET.get("linha", ""),
    }
    if recorte["categoria"]:
        qs = qs.filter(categoria__slug=recorte["categoria"])
    if recorte["marca"]:
        qs = qs.filter(marca__slug=recorte["marca"])
    if recorte["linha"]:
        qs = qs.filter(linha__slug=recorte["linha"])

    ordem = request.GET.get("ordem", "recentes")
    if ordem.lstrip("-") not in ORDENS_PRODUTO:
        ordem = "recentes"
    campos = ORDENS_PRODUTO[ordem.lstrip("-")]
    if ordem.startswith("-"):
        campos = [f"-{c}" if not c.startswith("-") else c[1:] for c in campos]

    from django.core.paginator import Paginator

    pagina = Paginator(qs.order_by(*campos), 100).get_page(request.GET.get("page"))

    return render(
        request,
        "dashboard/produtos.html",
        {
            "secao": "produtos",
            # em páginas: o corte fixo em 300 escondia, sem aviso, tudo o que
            # passasse disso
            "produtos": pagina,
            "pagina": pagina,
            "total": pagina.paginator.count,
            "busca": busca,
            "filtro": filtro,
            "ordem": ordem,
            "recorte": recorte,
            "tem_recorte": any(recorte.values()),
            "sem_imagem": Produto.objects.na_loja().filter(imagens__isnull=True).count(),
            "na_lixeira": na_lixeira,
            # o chip "Todos" conta a loja, não o recorte aberto
            "total_loja": Produto.objects.na_loja().count(),
            "total_lixeira": Produto.objects.na_lixeira().count(),
            "metricas": _metricas(),
        },
    )


@operador_requerido
@require_POST
def produto_lixeira(request, produto_id):
    """Manda o produto para a lixeira ou traz de volta.

    Nada é apagado: pedido antigo e assinatura continuam apontando para o
    produto. O que muda é que ele some da loja.
    """
    produto = get_object_or_404(Produto, pk=produto_id)
    if produto.na_lixeira:
        produto.restaurar()
        messages.success(request, f"{produto.nome} voltou para a loja.")
    else:
        produto.mandar_para_lixeira()
        messages.success(
            request,
            f"{produto.nome} foi para a lixeira. O cadastro continua guardado — "
            f"dá para restaurar quando quiser.",
        )
    destino = request.POST.get("voltar_para") or reverse("dashboard:produtos")
    return redirect(destino)


@operador_requerido
@require_POST
def salvar_produto_rapido(request, produto_id):
    """Edição em linha: preço, estoque e publicação, sem sair da listagem."""
    produto = get_object_or_404(Produto, pk=produto_id)
    try:
        if (preco := request.POST.get("preco")) not in (None, ""):
            produto.preco = Decimal(preco.replace(",", "."))
        if (prioridade := request.POST.get("prioridade_busca")) not in (None, ""):
            produto.prioridade_busca = max(0, min(100, int(prioridade)))
        if (estoque := request.POST.get("estoque")) not in (None, ""):
            novo = int(estoque)
            if novo != produto.estoque:
                diferenca = novo - produto.estoque
                MovimentoEstoque.objects.create(
                    produto=produto,
                    tipo=MovimentoEstoque.Tipo.AJUSTE,
                    quantidade=diferenca,
                    motivo=f"Ajuste manual pelo painel ({request.user.primeiro_nome})",
                )
                produto.estoque = novo
        produto.publicado = request.POST.get("publicado") == "1"
        produto.destaque = request.POST.get("destaque") == "1"
        produto.save(update_fields=["preco", "estoque", "publicado", "destaque", "atualizado_em"])
        messages.success(request, f"{produto.nome[:40]} atualizado.")
    except (InvalidOperation, ValueError):
        messages.error(request, "Preço ou estoque inválido.")
    return redirect(request.META.get("HTTP_REFERER", "dashboard:produtos"))


@operador_requerido
@require_POST
def limpar_catalogo_view(request):
    """Zona de risco: apaga produtos para o lojista recomeçar do zero."""
    from apps.catalog.management.commands.limpar_catalogo import limpar

    acao = request.POST.get("acao")
    confirmacao = (request.POST.get("confirmacao") or "").strip().upper()

    if confirmacao != "LIMPAR":
        messages.error(request, 'Digite LIMPAR no campo de confirmação para prosseguir.')
        return redirect("dashboard:configuracoes")

    acoes = {
        "sem-imagem": {"sem_imagem": True},
        "produtos": {"produtos": True},
        "tudo": {"tudo": True},
        "zerar-estoque": {"zerar_estoque": True},
    }
    if acao not in acoes:
        messages.error(request, "Ação de limpeza desconhecida.")
        return redirect("dashboard:configuracoes")

    resumo = limpar(**acoes[acao])
    partes = []
    if resumo["apagados"]:
        partes.append(f"{resumo['apagados']} produto(s) apagado(s)")
    if resumo["despublicados"]:
        partes.append(
            f"{resumo['despublicados']} despublicado(s) por estarem em pedidos "
            "(o histórico é preservado)"
        )
    if resumo["zerados"]:
        partes.append(f"{resumo['zerados']} com estoque zerado")
    if resumo["auxiliares"]:
        partes.append(f"{resumo['auxiliares']} categoria/marca/espécie órfã(s) removida(s)")

    messages.success(request, "Catálogo limpo: " + (", ".join(partes) or "nada a fazer") + ".")
    return redirect("dashboard:produtos")


@operador_requerido
def metricas(request):
    trinta_dias = timezone.now() - timedelta(days=30)
    return render(
        request,
        "dashboard/metricas.html",
        {
            "secao": "metricas",
            "metricas": _metricas(),
            "por_status": Pedido.objects.values("status").annotate(
                quantidade=Count("id"), total=Sum("total")
            ),
            "por_metodo": Pagamento.objects.filter(status=Pagamento.Status.PAGO)
            .values("metodo")
            .annotate(quantidade=Count("id"), total=Sum("valor")),
            "mais_vendidos": Produto.objects.filter(vendas__gt=0).order_by("-vendas")[:10],
            "receita_30d": Pedido.objects.faturados()
            .filter(pago_em__gte=trinta_dias)
            .aggregate(t=Sum("total"))["t"]
            or 0,
        },
    )


@operador_requerido
def assinaturas(request):
    return render(
        request,
        "dashboard/assinaturas.html",
        {
            "secao": "assinaturas",
            "assinaturas": Assinatura.objects.select_related("usuario", "produto")[:100],
            "metricas": _metricas(),
        },
    )


@operador_requerido
def configuracoes(request):
    """Tudo que o lojista edita, sem passar pelo admin do Django."""
    from apps.core.models import SiteConfig

    from . import forms as formularios

    config = SiteConfig.load()
    provedor = ProvedorPagamento.ativo_padrao()
    santander = ProvedorPagamento.santander()
    return render(
        request,
        "dashboard/configuracoes.html",
        {
            "secao": "config",
            "aba": request.GET.get("aba", "aparencia"),
            "config": config,
            "form_aparencia": formularios.AparenciaForm(instance=config),
            "form_contato": formularios.ContatoForm(instance=config),
            "form_regras": formularios.RegrasForm(instance=config),
            "form_entrega": formularios.EntregaForm(instance=config),
            "form_vitrines": formularios.VitrinesForm(instance=config),
            # já na ordem salva, para a lista do painel refletir a home
            "secoes_home_opcoes": [
                (c, dict(SiteConfig.SECOES_HOME)[c]) for c in config.secoes_home()
            ],
            "form_firebase": formularios.FirebaseForm(instance=config),
            "form_whatsapp": formularios.WhatsAppAutoForm(instance=config),
            "form_assistente": formularios.AssistenteForm(instance=config),
            "whatsapp_configurado": canal_whatsapp.configurado(),
            "mensagens_whatsapp": MensagemWhatsApp.objects.select_related("pedido")[:20],
            "conversas_assistente": ConversaAssistente.objects.order_by("-criado_em")[:15],
            "form_provedor": formularios.ProvedorPagamentoForm(instance=provedor),
            # o lojista precisa colar isto no portal da Cielo; montar à mão
            # erra o domínio quando a loja troca de endereço
            "url_webhook_cielo": _endereco_publico(reverse("payments:webhook_cielo")),
            "url_webhook_pagarme": _endereco_publico(reverse("payments:webhook_pagarme")),
            "santander": santander,
            "form_santander": formularios.SantanderPixForm(instance=santander),
            "url_webhook_santander": _endereco_publico(
                reverse("payments:webhook_santander", args=[santander.santander_webhook_token])
            ),
            "provedores": ProvedorPagamento.objects.all(),
            "provedor": provedor,
            "metricas": _metricas(),
        },
    )


@operador_requerido
def pedidos_novos(request):
    """Pedidos pagos desde o último aviso — o painel toca o som com isto.

    `inicio=1` (a primeira consulta da página) só devolve o ponto de
    partida, para não tocar som de pedido antigo.
    """
    qs = Notificacao.objects.filter(
        publico=Notificacao.Publico.LOJISTA, tipo=Notificacao.Tipo.PEDIDO_NOVO
    )
    ultimo = qs.order_by("-id").values_list("id", flat=True).first() or 0
    try:
        depois = int(request.GET.get("depois") or 0)
    except ValueError:
        depois = 0
    novos = []
    if request.GET.get("inicio") != "1":
        novos = [
            {"titulo": n.titulo, "mensagem": n.mensagem, "link": n.link}
            for n in qs.filter(id__gt=depois).order_by("id")[:10]
        ]
    return JsonResponse({"ultimo": ultimo, "novos": novos})


@operador_requerido
@require_POST
def marcar_notificacoes_lidas(request):
    Notificacao.objects.filter(
        publico=Notificacao.Publico.LOJISTA, lida_em__isnull=True
    ).update(lida_em=timezone.now())
    return redirect(request.META.get("HTTP_REFERER", "dashboard:painel"))


# ═══════════════════════════════════════════════ produto: wizard em modal
@operador_requerido
def produto_form(request, produto_id=None):
    """Devolve o formulário do wizard (fragmento carregado dentro do modal)."""
    from .forms import ProdutoForm

    produto = get_object_or_404(Produto, pk=produto_id) if produto_id else None
    return render(
        request,
        "dashboard/_produto_form.html",
        _contexto_wizard(ProdutoForm(instance=produto), produto),
    )


def _contexto_wizard(form, produto):
    from apps.catalog.models import (Categoria, Especie, LinhaProduto, Marca,
                                     Produto, VariacaoProduto)

    return {
        "form": form,
        "produto": produto,
        "variacoes": (produto.variacoes.order_by("ordem", "preco") if produto else []),
        "unidades_variacao": VariacaoProduto.Unidade.choices,
        # alimentam os <datalist> dos campos digitáveis do cadastro
        "marcas_existentes": Marca.objects.order_by("nome"),
        "categorias_existentes": Categoria.objects.order_by("nome"),
        "linhas_existentes": LinhaProduto.objects.order_by("ordem", "nome"),
        "especies_existentes": Especie.objects.order_by("nome"),
        "unidades_existentes": Produto.UNIDADES_SUGERIDAS,
        "cupons_produto": (produto.cupons.order_by("-criado_em") if produto else []),
    }


def _salvar_variacoes(request, produto):
    """Grava os tamanhos vindos do wizard.

    As linhas chegam indexadas (`var-0-preco`, `var-1-preco`…) porque o índice
    é o que amarra o arquivo de imagem à linha certa. Linhas sem quantidade ou
    sem preço são descartadas em silêncio — no celular é fácil tocar em
    "adicionar" sem querer.
    """
    from decimal import Decimal, InvalidOperation
    import re

    from apps.catalog.models import VariacaoProduto

    indices = sorted(
        {int(m.group(1)) for chave in request.POST
         if (m := re.fullmatch(r"var-(\d+)-quantidade", chave))}
    )
    padrao = request.POST.get("var_padrao", "")
    mantidos = []

    for ordem, i in enumerate(indices):
        def campo(nome, vazio=""):
            return (request.POST.get(f"var-{i}-{nome}") or vazio).strip()

        try:
            quantidade = Decimal(campo("quantidade").replace(",", "."))
            preco = Decimal(campo("preco").replace(",", "."))
        except (InvalidOperation, ValueError):
            continue
        if quantidade <= 0 or preco <= 0:
            continue

        try:
            promocional = Decimal(campo("preco_promocional").replace(",", "."))
        except (InvalidOperation, ValueError):
            promocional = None
        if promocional is not None and promocional >= preco:
            promocional = None   # promoção maior que o preço não é promoção

        dados = {
            "quantidade": quantidade,
            "unidade": campo("unidade", "kg"),
            "preco": preco,
            "preco_promocional": promocional,
            "estoque": int(campo("estoque", "0") or 0),
            "padrao": str(i) == padrao,
            "ordem": ordem,
            "ativo": True,
        }

        existente_id = campo("id")
        variacao = None
        if existente_id:
            variacao = produto.variacoes.filter(pk=existente_id).first()
        if variacao:
            for atributo, valor in dados.items():
                setattr(variacao, atributo, valor)
        else:
            variacao = VariacaoProduto(produto=produto, **dados)

        imagem = request.FILES.get(f"var-{i}-imagem")
        if imagem:
            variacao.imagem = imagem
        variacao.save()
        mantidos.append(variacao.pk)

    # o que sumiu da tela sai do banco
    produto.variacoes.exclude(pk__in=mantidos).delete()

    # sem nenhuma marcada, a primeira vira a padrão: a vitrine precisa
    # de um preço para mostrar
    if mantidos and not produto.variacoes.filter(padrao=True).exists():
        produto.variacoes.filter(pk=mantidos[0]).update(padrao=True)


@operador_requerido
@require_POST
def produto_salvar(request, produto_id=None):
    """Salva o wizard. Responde JSON — o modal não recarrega a página."""
    from django.template.loader import render_to_string

    from apps.catalog.models import ProdutoImagem

    from .forms import ProdutoForm

    produto = get_object_or_404(Produto, pk=produto_id) if produto_id else None
    form = ProdutoForm(request.POST, instance=produto)

    if not form.is_valid():
        return JsonResponse(
            {
                "ok": False,
                "erros": {c: [str(e) for e in erros] for c, erros in form.errors.items()},
                "html": render_to_string(
                    "dashboard/_produto_form.html",
                    _contexto_wizard(form, produto),
                    request=request,
                ),
            },
            status=400,
        )

    produto = form.save()

    # fotos vêm no mesmo POST — câmera do celular ou galeria
    for arquivo in request.FILES.getlist("fotos"):
        ProdutoImagem.objects.create(produto=produto, imagem=arquivo)

    remover = request.POST.getlist("remover_imagem")
    if remover:
        ProdutoImagem.objects.filter(produto=produto, pk__in=remover).delete()

    _salvar_variacoes(request, produto)

    return JsonResponse({
        "ok": True,
        "id": produto.pk,
        "nome": produto.nome,
        "criado": produto_id is None,
        "url": produto.get_absolute_url(),
    })


@operador_requerido
@require_POST
def produto_remover_foto(request, imagem_id):
    from apps.catalog.models import ProdutoImagem

    ProdutoImagem.objects.filter(pk=imagem_id).delete()
    return JsonResponse({"ok": True})


# ═══════════════════════════════════════════════ configurações por seção
SECOES_CONFIG = {
    "aparencia": ("AparenciaForm", "Aparência da loja"),
    "contato": ("ContatoForm", "Contato e rodapé"),
    "regras": ("RegrasForm", "Regras da loja"),
    "entrega": ("EntregaForm", "Entrega e WhatsApp"),
    "vitrines": ("VitrinesForm", "Vitrines da home"),
    "firebase": ("FirebaseForm", "Notificações push"),
    "whatsapp": ("WhatsAppAutoForm", "WhatsApp automático"),
    "assistente": ("AssistenteForm", "Assistente virtual"),
}


@operador_requerido
@require_POST
def salvar_config(request, secao):
    """Salva uma seção da configuração da loja."""
    from apps.core.models import SiteConfig

    from . import forms as formularios

    if secao not in SECOES_CONFIG:
        messages.error(request, "Seção desconhecida.")
        return redirect("dashboard:configuracoes")

    nome_form, rotulo = SECOES_CONFIG[secao]
    form = getattr(formularios, nome_form)(
        request.POST, request.FILES, instance=SiteConfig.load()
    )

    if form.is_valid():
        form.save()
        messages.success(request, f"{rotulo} atualizada.")
    else:
        for campo, erros in form.errors.items():
            prefixo = "" if campo == "__all__" else f"{form.fields[campo].label}: "
            messages.error(request, f"{prefixo}{' '.join(erros)}")

    return redirect(f"{reverse('dashboard:configuracoes')}?aba={secao}")


@operador_requerido
@require_POST
def salvar_provedor(request, provedor_id):
    """Credenciais da Stone e regras de cobrança, direto no painel."""
    from .forms import ProvedorPagamentoForm

    provedor = get_object_or_404(ProvedorPagamento, pk=provedor_id)
    form = ProvedorPagamentoForm(request.POST, instance=provedor)

    if form.is_valid():
        form.save()
        messages.success(request, "Provedor de pagamento atualizado.")
    else:
        for campo, erros in form.errors.items():
            prefixo = "" if campo == "__all__" else f"{form.fields[campo].label}: "
            messages.error(request, f"{prefixo}{' '.join(erros)}")

    return redirect(f"{reverse('dashboard:configuracoes')}?aba=pagamentos")


@operador_requerido
@require_POST
def salvar_santander(request):
    """Pix pelo Santander: credenciais, certificado e chave Pix."""
    from .forms import SantanderPixForm

    form = SantanderPixForm(request.POST, instance=ProvedorPagamento.santander())
    if form.is_valid():
        provedor = form.save()
        if provedor.ativo:
            messages.success(
                request,
                "Santander salvo. Use “Testar conexão” para conferir com o banco "
                "antes de vender.",
            )
        else:
            messages.success(request, "Santander salvo, ainda desligado. O Pix segue pelo provedor atual.")
    else:
        for campo, erros in form.errors.items():
            prefixo = "" if campo == "__all__" else f"{form.fields[campo].label}: "
            messages.error(request, f"{prefixo}{' '.join(erros)}")
    return redirect(f"{reverse('dashboard:configuracoes')}?aba=pagamentos#santander")


@operador_requerido
@require_POST
def testar_santander(request):
    """Pede um token ao banco e cadastra o endereço de aviso do Pix."""
    from apps.payments.gateways import ErroGateway, SantanderGateway

    from .forms import SantanderPixForm

    destino = f"{reverse('dashboard:configuracoes')}?aba=pagamentos#santander"
    # o botão fica dentro do formulário: testa o que está na tela, já salvo
    form = SantanderPixForm(request.POST, instance=ProvedorPagamento.santander())
    if not form.is_valid():
        for campo, erros in form.errors.items():
            prefixo = "" if campo == "__all__" else f"{form.fields[campo].label}: "
            messages.error(request, f"{prefixo}{' '.join(erros)}")
        return redirect(destino)
    provedor = form.save()
    if provedor.santander_faltando:
        messages.error(
            request, "Falta preencher: " + ", ".join(provedor.santander_faltando) + "."
        )
        return redirect(destino)

    gateway = SantanderGateway(provedor)
    try:
        gateway.testar_conexao()
    except ErroGateway as exc:
        # só os motivos que o lojista consegue resolver aparecem; o resto
        # (falha de rede, resposta estranha) vira um "tente de novo"
        motivo = exc.mensagem if exc.codigo in {"certificado", "credenciais"} else (
            "O banco não respondeu agora. Tente de novo em alguns minutos."
        )
        messages.error(request, f"A conexão com o Santander não funcionou. {motivo}")
        return redirect(destino)

    url = _endereco_publico(
        reverse("payments:webhook_santander", args=[provedor.santander_webhook_token])
    )
    try:
        resultado = gateway.cadastrar_webhook(url)
    except ErroGateway:
        resultado = None
    if resultado and resultado.sucesso:
        provedor.santander_webhook_cadastrado_em = timezone.now()
        provedor.save(update_fields=["santander_webhook_cadastrado_em"])
        messages.success(
            request,
            "Conexão com o Santander funcionando e aviso de pagamento cadastrado no banco.",
        )
    else:
        messages.warning(
            request,
            "Conexão com o Santander funcionando, mas o banco não aceitou o endereço "
            "de aviso de pagamento. Os Pix ainda são confirmados enquanto o cliente "
            "está na tela de pagamento; peça ao Santander a liberação do aviso (webhook).",
        )
    return redirect(destino)


# ═══════════════════════════════════ conteúdo da loja (telas nativas)
def _secao_ou_404(slug):
    from django.http import Http404

    from .gestao import SECOES

    if slug not in SECOES:
        raise Http404("Seção desconhecida.")
    return SECOES[slug]


@operador_requerido
def gestao(request, slug):
    """Listagem genérica de uma seção de conteúdo."""
    from django.db.models import Q

    from .gestao import ConfiguracaoBannersForm, secoes_agrupadas
    from apps.core.models import SiteConfig

    secao = _secao_ou_404(slug)
    form_banners = None
    if slug == "banners":
        form_banners = ConfiguracaoBannersForm(
            request.POST if request.method == "POST" else None, instance=SiteConfig.load(),
        )
        if request.method == "POST" and form_banners.is_valid():
            form_banners.save()
            messages.success(request, "Exibição dos banners atualizada.")
            return redirect("dashboard:gestao", slug=slug)
    qs = secao.queryset()

    busca = request.GET.get("q", "").strip()
    if busca and secao.busca:
        filtro = Q()
        for campo in secao.busca:
            filtro |= Q(**{f"{campo}__icontains": busca})
        qs = qs.filter(filtro)

    # pares (rótulo, valor): o template não faz aritmética de índice.
    # Com `slice:forloop.counter0` os rótulos saíam deslocados uma coluna —
    # slice:"0" devolve lista vazia.
    linhas = [
        {"obj": obj, "celulas": [(rotulo, funcao(obj)) for rotulo, funcao in secao.colunas]}
        for obj in qs[:300]
    ]

    return render(
        request,
        "dashboard/gestao.html",
        {
            "secao_atual": secao,
            "form_banners": form_banners,
            "grupos": secoes_agrupadas().items(),
            "colunas": [c[0] for c in secao.colunas],
            "linhas": linhas,
            "total": qs.count(),
            "busca": busca,
            # a barra lateral acende "Entrega" para cidades/localidades/avisos
            "secao": {"Entrega": "entrega", "Atendimento": "atendimento"}.get(secao.grupo, "conteudo"),
            "metricas": _metricas(),
        },
    )


@operador_requerido
def gestao_form(request, slug, pk=None):
    """Fragmento do formulário, carregado no modal."""
    secao = _secao_ou_404(slug)
    obj = get_object_or_404(secao.model, pk=pk) if pk else None
    return render(
        request,
        "dashboard/_gestao_form.html",
        _contexto_gestao(secao.form(instance=obj), secao, obj),
    )


def _contexto_gestao(form, secao, obj):
    from apps.catalog.models import LinhaProduto

    return {
        "form": form, "secao_atual": secao, "obj": obj,
        # sugestões do seletor de cor das linhas; a escolha segue livre
        "cores_sugeridas": LinhaProduto.CORES_SUGERIDAS,
    }


@operador_requerido
@require_POST
def gestao_salvar(request, slug, pk=None):
    from django.template.loader import render_to_string

    secao = _secao_ou_404(slug)
    obj = get_object_or_404(secao.model, pk=pk) if pk else None
    form = secao.form(request.POST, request.FILES, instance=obj)

    if not form.is_valid():
        return JsonResponse(
            {
                "ok": False,
                "erros": {c: [str(e) for e in erros] for c, erros in form.errors.items()},
                "html": render_to_string(
                    "dashboard/_gestao_form.html",
                    {"form": form, "secao_atual": secao, "obj": obj},
                    request=request,
                ),
            },
            status=400,
        )

    salvo = form.save()
    return JsonResponse({"ok": True, "id": salvo.pk, "criado": pk is None})


@operador_requerido
@require_POST
def gestao_excluir(request, slug, pk):
    from django.db.models import ProtectedError

    secao = _secao_ou_404(slug)
    obj = get_object_or_404(secao.model, pk=pk)
    rotulo = str(obj)

    try:
        obj.delete()
        messages.success(request, f"{rotulo} removido.")
    except ProtectedError:
        # o registro está em uso; apagar quebraria histórico
        messages.error(
            request,
            f"{rotulo} está em uso e não pode ser apagado. "
            "Desmarque “no ar” para tirá-lo do site sem perder o histórico.",
        )
    return redirect("dashboard:gestao", slug=slug)


# ═══════════════════════════════════════════ auditoria de pagamentos
AUDITORIA = {
    "pagamentos": {
        "titulo": "Pagamentos",
        "descricao": "Cada cobrança enviada ao adquirente.",
        "colunas": ["Pedido", "Método", "Valor", "Status", "ID na Stone", "Quando"],
    },
    "webhooks": {
        "titulo": "Eventos de webhook",
        "descricao": "Notificações recebidas da Stone, na ordem em que chegaram.",
        "colunas": ["Tipo", "Referência", "Assinatura", "Processado", "Quando"],
    },
    "estornos": {
        "titulo": "Estornos",
        "descricao": "Devoluções solicitadas e o desfecho de cada uma.",
        "colunas": ["Pedido", "Valor", "Motivo", "Status", "Quando"],
    },
    "transacoes": {
        "titulo": "Transações com a Stone",
        "descricao": "Trilha bruta: cada chamada, com duração e resposta.",
        "colunas": ["Pedido", "Operação", "Resultado", "HTTP", "Duração", "Quando"],
    },
}


@operador_requerido
def auditoria(request, tipo):
    """Listagens somente leitura do rastro de pagamentos."""
    from django.http import Http404

    from apps.payments.models import (
        Estorno,
        EventoWebhook,
        Pagamento,
        TransacaoPagamento,
    )

    if tipo not in AUDITORIA:
        raise Http404("Seção desconhecida.")

    busca = request.GET.get("q", "").strip()

    if tipo == "pagamentos":
        qs = Pagamento.objects.select_related("pedido")
        if busca:
            qs = qs.filter(pedido__numero__icontains=busca) | qs.filter(
                referencia_externa__icontains=busca
            )
        colunas = AUDITORIA[tipo]["colunas"]
        linhas = [
            {
                "obj": p,
                "celulas": list(zip(colunas, [
                    p.pedido.numero, p.get_metodo_display(), f"R$ {p.valor:.2f}",
                    p.get_status_display(), p.referencia_externa or "—", p.criado_em,
                ])),
            }
            for p in qs[:200]
        ]
    elif tipo == "webhooks":
        qs = EventoWebhook.objects.all()
        if busca:
            qs = qs.filter(referencia_externa__icontains=busca)
        colunas = AUDITORIA[tipo]["colunas"]
        linhas = [
            {
                "obj": e,
                "celulas": list(zip(colunas, [
                    e.tipo or "—", e.referencia_externa or "—",
                    "válida" if e.assinatura_valida else "INVÁLIDA",
                    "sim" if e.processado else "pendente", e.criado_em,
                ])),
            }
            for e in qs[:200]
        ]
    elif tipo == "estornos":
        qs = Estorno.objects.select_related("pagamento__pedido")
        colunas = AUDITORIA[tipo]["colunas"]
        linhas = [
            {
                "obj": x,
                "celulas": list(zip(colunas, [
                    x.pagamento.pedido.numero, f"R$ {x.valor:.2f}",
                    x.get_motivo_display(), x.get_status_display(), x.criado_em,
                ])),
            }
            for x in qs[:200]
        ]
    else:
        qs = TransacaoPagamento.objects.select_related("pagamento__pedido")
        colunas = AUDITORIA[tipo]["colunas"]
        linhas = [
            {
                "obj": t,
                "celulas": list(zip(colunas, [
                    t.pagamento.pedido.numero, t.get_operacao_display(),
                    "sucesso" if t.sucesso else "falha", t.http_status or "—",
                    f"{t.duracao_ms} ms" if t.duracao_ms else "—", t.criado_em,
                ])),
            }
            for t in qs[:200]
        ]

    return render(
        request,
        "dashboard/auditoria.html",
        {
            "tipo": tipo,
            "info": AUDITORIA[tipo],
            "abas": AUDITORIA,
            "linhas": linhas,
            "total": qs.count(),
            "busca": busca,
            "secao": "auditoria",
            "metricas": _metricas(),
        },
    )


# ═══════════════════════════════════════════ WhatsApp automático (ações)
@operador_requerido
def whatsapp_status(request):
    """Estado da sessão + QR, consultado pelo painel a cada poucos segundos."""
    return JsonResponse(canal_whatsapp.status_sessao())


@operador_requerido
@require_POST
def whatsapp_desconectar(request):
    if canal_whatsapp.desconectar():
        messages.success(request, "Sessão do WhatsApp encerrada. Leia o QR de novo para parear.")
    else:
        messages.error(request, "Não consegui falar com o serviço do WhatsApp.")
    return redirect(f"{reverse('dashboard:configuracoes')}?aba=whatsapp")


@operador_requerido
@require_POST
def whatsapp_teste(request):
    """Manda uma mensagem de teste para o número digitado, ignorando o interruptor."""
    numero = request.POST.get("numero", "").strip()
    registro = canal_whatsapp.enviar(
        numero,
        f"Teste do AgroCampo: se você leu isto, o WhatsApp automático está funcionando. "
        f"({timezone.localtime():%d/%m %H:%M})",
        ignorar_interruptor=True,
    )
    if registro.status == MensagemWhatsApp.Status.ENVIADA:
        messages.success(request, f"Mensagem de teste enviada para {registro.numero}.")
    else:
        messages.error(request, f"Não enviou: {registro.erro}")
    return redirect(f"{reverse('dashboard:configuracoes')}?aba=whatsapp")


def _modelos_do_cadastro_rapido():
    """O que o lojista pode criar digitando, sem sair do cadastro de produto."""
    from apps.catalog.models import Categoria, Especie, LinhaProduto, Marca

    return {
        "marcas": (Marca, "marca"),
        "categorias": (Categoria, "categoria"),
        "linhas": (LinhaProduto, "linha"),
        "especies": (Especie, "animal"),
    }


@operador_requerido
@require_POST
def produto_cupom(request, produto_id):
    """Cria, de dentro do cadastro do produto, um cupom em % só para ele.

    Usa o mesmo Cupom do carrinho: o código aparece também na aba Cupons,
    onde dá para editar limite de usos, mínimo e incluir outros produtos.
    """
    from datetime import datetime, time

    from django.utils.text import slugify

    from apps.orders.models import Cupom

    produto = get_object_or_404(Produto, pk=produto_id)

    try:
        percentual = Decimal((request.POST.get("percentual") or "").replace(",", "."))
    except InvalidOperation:
        percentual = Decimal("0")
    if not (Decimal("0") < percentual <= Decimal("100")):
        return JsonResponse({"ok": False, "erro": "Informe um desconto entre 1% e 100%."},
                            status=400)
    percentual = percentual.quantize(Decimal("0.01"))

    codigo = "".join(c for c in (request.POST.get("codigo") or "").upper() if c.isalnum())[:40]
    if codigo and len(codigo) < 3:
        return JsonResponse({"ok": False, "erro": "Use um código com pelo menos 3 letras."},
                            status=400)
    if codigo and Cupom.objects.filter(codigo=codigo).exists():
        return JsonResponse({"ok": False, "erro": f"Já existe um cupom {codigo}. Escolha outro código."},
                            status=400)
    if not codigo:
        # sem código digitado: a primeira palavra do produto + o desconto
        raiz = (slugify(produto.nome).split("-")[0] or "CUPOM").upper()[:12]
        base = f"{raiz}{percentual.normalize():f}".replace(".", "")
        codigo, n = base, 2
        while Cupom.objects.filter(codigo=codigo).exists():
            codigo, n = f"{base}{n}", n + 1

    valido_ate = None
    data = request.POST.get("valido_ate") or ""
    if data:
        try:
            dia = datetime.strptime(data, "%Y-%m-%d").date()
        except ValueError:
            return JsonResponse({"ok": False, "erro": "Data de validade inválida."}, status=400)
        if dia < timezone.localdate():
            return JsonResponse({"ok": False, "erro": "A validade já passou."}, status=400)
        valido_ate = timezone.make_aware(datetime.combine(dia, time(23, 59, 59)))

    cupom = Cupom.objects.create(
        codigo=codigo, tipo=Cupom.Tipo.PERCENTUAL, valor=percentual,
        descricao=f"{percentual.normalize():f}% em {produto.nome}"[:160],
        valido_ate=valido_ate,
    )
    cupom.produtos.add(produto)
    return JsonResponse({
        "ok": True, "codigo": cupom.codigo, "percentual": f"{percentual.normalize():f}",
        "validade": (f"até {timezone.localtime(valido_ate):%d/%m/%Y}" if valido_ate
                     else "sem data para acabar"),
    })


@operador_requerido
@require_POST
def cadastro_rapido(request, tipo):
    """Cria (ou reaproveita) marca, categoria, linha ou animal pelo nome.

    O lojista digita e aperta Enter: o que não existe passa a existir na hora,
    sem sair do formulário e sem abrir outra tela. Nenhuma lista do cadastro de
    produto é fechada — tudo que ele precisa, ele cria aqui.
    """
    escolha = _modelos_do_cadastro_rapido().get(tipo)
    if not escolha:
        return JsonResponse({"ok": False, "erro": "Tipo desconhecido."}, status=404)
    modelo, rotulo = escolha

    nome = " ".join((request.POST.get("nome") or "").split())[:180]
    if len(nome) < 2:
        return JsonResponse(
            {"ok": False, "erro": f"Escreva o nome d{'a' if rotulo != 'animal' else 'o'} {rotulo}."},
            status=400,
        )

    item = modelo.objects.filter(nome__iexact=nome).first()
    criada = item is None
    if criada:
        item = modelo.objects.create(nome=nome)
    return JsonResponse({"ok": True, "id": item.id, "nome": item.nome, "criada": criada})


@operador_requerido
def manual_stone(request):
    """Manual privado de configuração da Stone, pronto para imprimir em A4.

    Fica atrás do login do painel de propósito: o documento mostra o caminho
    das credenciais de pagamento e o endereço do webhook da loja.
    """
    from django.conf import settings

    provedor = ProvedorPagamento.ativo_padrao()
    site_url = (getattr(settings, "SITE_URL", "") or "https://agrocampo.online").rstrip("/")
    return render(
        request,
        "dashboard/manual_stone.html",
        {
            "secao": "configuracoes",
            "provedor": provedor,
            "site_url": site_url,
            "url_webhook": f"{site_url}{reverse('payments:webhook')}",
            "url_webhook_pagarme": f"{site_url}{reverse('payments:webhook_pagarme')}",
            "hoje": timezone.localdate(),
        },
    )


@operador_requerido
@require_POST
def marca_criar(request):
    """Rota antiga do campo de marca — segue valendo para links já salvos."""
    return cadastro_rapido(request, "marcas")
