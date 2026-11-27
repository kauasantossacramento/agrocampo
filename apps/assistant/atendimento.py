"""Atendimento humano pelo chat do site.

Caminho de uma conversa:

1. O cliente pede uma pessoa, ou a Silvinha não resolve. Ela pergunta qual é
   a situação e encaminha (``[[ATENDENTE resumo=...]]``). Outra entrada é a
   página do pedido ("Falar com um atendente").
2. ``abrir`` cria o Atendimento na fila, copia o que o cliente já conversou
   com a Silvinha (o atendente não precisa perguntar tudo de novo) e avisa a
   equipe no sino do painel.
3. Qualquer atendente ativo, de qualquer loja, assume. A partir daí o chat do
   cliente mostra o nome e a loja de quem está respondendo.
4. Os dois lados conversam por consulta periódica (polling curto): sem
   WebSocket, sem serviço extra no servidor.

A conversa aberta fica guardada na sessão (visitante) e no usuário (logado),
então ela continua de qualquer página e de outro aparelho depois do login.
"""
from datetime import timedelta

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from .models import Atendente, Atendimento, MensagemAtendimento

CHAVE_SESSAO = "atendimento_id"
MAX_TEXTO = 1000
MAX_HISTORICO_COPIADO = 10


# ---------------------------------------------------------------- consulta
def atual(request):
    """Atendimento aberto do visitante/cliente, ou None. Só o dono enxerga."""
    qs = Atendimento.objects.exclude(status=Atendimento.Status.ENCERRADO).select_related(
        "atendente", "pedido",
    )
    pk = request.session.get(CHAVE_SESSAO)
    if pk:
        at = qs.filter(pk=pk).first()
        if at and _e_dono(request, at):
            return at
        request.session.pop(CHAVE_SESSAO, None)
    if request.user.is_authenticated:
        at = qs.filter(cliente=request.user).order_by("-ultima_mensagem_em").first()
        if at:
            request.session[CHAVE_SESSAO] = at.pk
            return at
    return None


def _e_dono(request, at) -> bool:
    if at.cliente_id:
        return request.user.is_authenticated and request.user.pk == at.cliente_id
    return bool(request.session.session_key) and at.sessao == request.session.session_key


# ---------------------------------------------------------------- abertura
@transaction.atomic
def abrir(request, *, assunto, origem=Atendimento.Origem.SILVINHA, historico=None,
          pedido=None, produto=None, nome="", contato=""):
    """Põe o cliente na fila. Se já houver conversa aberta, reaproveita."""
    if not request.session.session_key:
        request.session.save()
    assunto = (assunto or "").strip()[:240] or "Quero falar com um atendente"
    existente = atual(request)
    if existente:
        if pedido and not existente.pedido_id:
            existente.pedido = pedido
            existente.save(update_fields=["pedido", "atualizado_em"])
        existente.registrar(MensagemAtendimento.Autor.SISTEMA, f"Novo assunto: {assunto}")
        return existente, False

    usuario = request.user if request.user.is_authenticated else None
    at = Atendimento.objects.create(
        sessao=request.session.session_key or "",
        cliente=usuario,
        nome=(nome or "").strip()[:80],
        contato=(contato or "").strip()[:120],
        pedido=pedido, produto=produto, origem=origem, assunto=assunto,
    )
    # o que o cliente já disse à Silvinha vai junto: contexto para quem assume
    for m in (historico or [])[-MAX_HISTORICO_COPIADO:]:
        texto = str(m.get("texto") or "").strip()[:MAX_TEXTO]
        if not texto:
            continue
        autor = (MensagemAtendimento.Autor.CLIENTE if m.get("papel") == "usuario"
                 else MensagemAtendimento.Autor.SILVINHA)
        at.mensagens.create(autor=autor, texto=texto)
    at.registrar(MensagemAtendimento.Autor.SISTEMA, _texto_abertura(at))
    request.session[CHAVE_SESSAO] = at.pk
    _avisar_equipe(at)
    return at, True


def abrir_pela_loja(pedido, assunto, aviso, origem=Atendimento.Origem.PEDIDO):
    """A loja precisa falar com o cliente sobre o pedido: a conversa já nasce na fila."""
    if not pedido.usuario_id:
        return None
    aberto = Atendimento.objects.filter(
        pedido=pedido, origem=origem,
    ).exclude(status=Atendimento.Status.ENCERRADO).first()
    if aberto:
        return aberto
    at = Atendimento.objects.create(
        cliente=pedido.usuario, pedido=pedido, origem=origem, assunto=assunto[:240],
    )
    at.registrar(MensagemAtendimento.Autor.SISTEMA, aviso)
    _avisar_equipe(at)
    return at


def abrir_para_frete(pedido):
    """Pedido pago com frete a combinar: a conversa já nasce na fila."""
    local = pedido._localidade_texto() or "a localidade do pedido"
    return abrir_pela_loja(
        pedido,
        f"Combinar o frete para {local} (pedido {pedido.numero})",
        f"Pedido {pedido.numero} pago com frete a combinar para {local}. "
        "Um atendente vai falar com você aqui para acertar o valor e o dia da entrega.",
        origem=Atendimento.Origem.FRETE,
    )


def _texto_abertura(at) -> str:
    base = f"Assunto: {at.assunto}"
    if at.pedido_id:
        base += f" · pedido {at.pedido.numero}"
    return base + ". Já chamei um atendente da loja; ele responde aqui mesmo."


def _avisar_equipe(at):
    from apps.notifications.models import Notificacao
    from apps.notifications.services import notificar_lojistas

    notificar_lojistas(
        tipo=Notificacao.Tipo.GERAL,
        titulo="Cliente aguardando atendimento",
        mensagem=f"{at.nome_cliente}: {at.assunto}",
        link=reverse("dashboard:atendimento") + f"?c={at.pk}",
        pedido=at.pedido,
        nivel=Notificacao.Nivel.ALERTA,
    )


# ---------------------------------------------------------------- mensagens
def enviar_do_cliente(at, texto):
    texto = (texto or "").strip()[:MAX_TEXTO]
    if not texto or not at.aberto:
        return None
    return at.registrar(MensagemAtendimento.Autor.CLIENTE, texto)


def enviar_do_atendente(at, atendente, texto):
    texto = (texto or "").strip()[:MAX_TEXTO]
    if not texto or not at.aberto:
        return None
    if at.status == Atendimento.Status.AGUARDANDO or at.atendente_id is None:
        assumir(at, atendente)
    msg = at.registrar(MensagemAtendimento.Autor.ATENDENTE, texto, atendente=atendente)
    _avisar_cliente(at, atendente, texto)
    return msg


def _avisar_cliente(at, atendente, texto):
    """Cliente logado fora do site recebe no sino (e por e-mail, se houver)."""
    if not at.cliente_id:
        return
    from apps.notifications.models import Notificacao
    from apps.notifications.services import notificar

    # uma notificação por conversa a cada 10 min basta: não vira spam
    recente = Notificacao.objects.filter(
        destinatario_id=at.cliente_id, titulo__startswith="Resposta do atendimento",
        criado_em__gte=timezone.now() - timedelta(minutes=10),
    ).exists()
    if recente:
        return
    notificar(
        destinatario=at.cliente,
        titulo=f"Resposta do atendimento · {atendente.nome} ({atendente.loja})",
        mensagem=texto[:200],
        link=at.pedido.get_absolute_url() if at.pedido_id else "/",
        pedido=at.pedido,
    )


@transaction.atomic
def assumir(at, atendente):
    anterior = at.atendente
    at.atendente = atendente
    at.status = Atendimento.Status.EM_ATENDIMENTO
    at.assumido_em = at.assumido_em or timezone.now()
    at.save(update_fields=["atendente", "status", "assumido_em", "atualizado_em"])
    if anterior and anterior.pk != atendente.pk:
        texto = f"{atendente.nome}, da {atendente.loja}, continuou o seu atendimento."
    elif anterior:
        return
    else:
        texto = f"{atendente.nome}, da {atendente.loja}, entrou na conversa."
    at.registrar(MensagemAtendimento.Autor.SISTEMA, texto)


def encerrar(at, por=""):
    if not at.aberto:
        return
    at.status = Atendimento.Status.ENCERRADO
    at.encerrado_em = timezone.now()
    at.save(update_fields=["status", "encerrado_em", "atualizado_em"])
    at.registrar(MensagemAtendimento.Autor.SISTEMA, f"Atendimento encerrado{por}.")


# ---------------------------------------------------------------- serialização
def _hora(dt):
    return timezone.localtime(dt).strftime("%H:%M")


def mensagens(at, depois=0, para="cliente"):
    qs = at.mensagens.select_related("atendente").filter(id__gt=depois or 0)
    saida = []
    for m in qs:
        item = {"id": m.id, "autor": m.autor, "texto": m.texto, "hora": _hora(m.criado_em)}
        if m.autor == MensagemAtendimento.Autor.ATENDENTE and m.atendente_id:
            item["nome"] = m.atendente.nome
            item["loja"] = m.atendente.loja
        saida.append(item)
    return saida


def estado_cliente(at, depois=0):
    from apps.core.models import SiteConfig

    config = SiteConfig.load()
    online = Atendente.online_agora().exists()
    dados = {
        "id": at.pk,
        "status": at.status,
        "aberto": at.aberto,
        "assunto": at.assunto,
        "pedido": at.pedido.numero if at.pedido_id else "",
        "atendente": (
            {"nome": at.atendente.nome, "loja": at.atendente.loja, "online": at.atendente.online}
            if at.atendente_id else None
        ),
        "equipe_online": online,
        "horario": config.horario_atendimento or "",
        "mensagens": mensagens(at, depois),
    }
    return dados


def fila(atendente=None):
    """Conversas para o painel: abertas primeiro (aguardando no topo), depois as últimas encerradas."""
    base = Atendimento.objects.select_related("atendente", "cliente", "pedido")
    abertas = list(base.exclude(status=Atendimento.Status.ENCERRADO).order_by("status", "-ultima_mensagem_em")[:80])
    encerradas = list(base.filter(status=Atendimento.Status.ENCERRADO).order_by("-ultima_mensagem_em")[:20])
    itens = []
    for at in abertas + encerradas:
        ultima = at.mensagens.order_by("-id").first()
        itens.append({
            "id": at.pk,
            "status": at.status,
            "status_rotulo": at.get_status_display(),
            "cliente": at.nome_cliente,
            "assunto": at.assunto,
            "origem": at.get_origem_display(),
            "pedido": at.pedido.numero if at.pedido_id else "",
            "atendente": str(at.atendente) if at.atendente_id else "",
            "meu": bool(atendente and at.atendente_id == atendente.pk),
            "ultima": (ultima.texto[:90] if ultima else ""),
            "ultima_autor": ultima.autor if ultima else "",
            "quando": _hora(at.ultima_mensagem_em),
        })
    return itens


def detalhe_painel(at, depois=0):
    cliente = at.cliente
    return {
        "id": at.pk,
        "status": at.status,
        "status_rotulo": at.get_status_display(),
        "aberto": at.aberto,
        "assunto": at.assunto,
        "origem": at.get_origem_display(),
        "cliente": {
            "nome": at.nome_cliente,
            "email": cliente.email if cliente else "",
            "telefone": (cliente.telefone if cliente else "") or at.contato,
            "logado": bool(cliente),
        },
        "pedido": (
            {"numero": at.pedido.numero, "url": reverse("dashboard:pedido", args=[at.pedido.numero]),
             "status": at.pedido.get_status_display(), "total": f"{at.pedido.total:.2f}".replace(".", ",")}
            if at.pedido_id else None
        ),
        "produto": at.produto.nome if at.produto_id else "",
        "atendente": str(at.atendente) if at.atendente_id else "",
        "mensagens": mensagens(at, depois, para="painel"),
    }
