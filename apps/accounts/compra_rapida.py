"""Compra rápida: comprar sem cadastro.

O cliente informa nome, WhatsApp e endereço. Por trás, uma conta-convidado
sem senha (``User.convidado``) recebe o carrinho, o endereço e os pedidos —
assim carrinho, pagamento e "meus pedidos" funcionam igual ao da conta
comum, sem um segundo caminho para manter.

"Salvo naquela máquina": um cookie assinado e de longa duração guarda qual
conta-convidado é daquele aparelho. Quem volta e escolhe compra rápida de
novo encontra o endereço preenchido. Em outro aparelho, o cliente volta
pelo código do pedido + o celular informado.
"""
import secrets

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing

COOKIE = "agro_compra_rapida"
SAL = "compra-rapida"
UM_ANO = 60 * 60 * 24 * 365
DOMINIO_FICTICIO = "convidado.invalid"   # .invalid é reservado: nunca recebe e-mail


def convidado_do_aparelho(request):
    """A conta-convidado guardada neste aparelho, se ainda existir."""
    valor = request.COOKIES.get(COOKIE)
    if not valor:
        return None
    try:
        pk = signing.loads(valor, salt=SAL, max_age=UM_ANO)
    except signing.BadSignature:
        return None
    return get_user_model().objects.filter(pk=pk, convidado=True, is_active=True).first()


def lembrar_aparelho(resposta, usuario):
    resposta.set_cookie(
        COOKIE, signing.dumps(usuario.pk, salt=SAL), max_age=UM_ANO,
        httponly=True, samesite="Lax",
        secure=getattr(settings, "SESSION_COOKIE_SECURE", False),
    )
    return resposta


def esquecer_aparelho(resposta):
    resposta.delete_cookie(COOKIE, samesite="Lax")
    return resposta


def criar_convidado(nome: str, telefone: str):
    User = get_user_model()
    marca = secrets.token_hex(8)
    primeiro, _, resto = (nome or "").strip().partition(" ")
    usuario = User(
        username=f"convidado-{marca}",
        email=f"compra-{marca}@{DOMINIO_FICTICIO}",
        first_name=primeiro[:150],
        last_name=resto.strip()[:150],
        telefone=telefone,
        convidado=True,
        aceita_marketing=False,
    )
    usuario.set_unusable_password()
    usuario.save()
    return usuario


def so_digitos(texto) -> str:
    return "".join(c for c in str(texto or "") if c.isdigit())


def mesmo_telefone(a, b) -> bool:
    """Compara celulares ignorando máscara e o 55 do Brasil."""
    x, y = so_digitos(a), so_digitos(b)
    if x.startswith("55") and len(x) > 11:
        x = x[2:]
    if y.startswith("55") and len(y) > 11:
        y = y[2:]
    return len(x) >= 10 and x == y


def mesclar_carrinho_do_convidado(convidado, usuario):
    """Quem fez compra rápida e depois entra (ou se cadastra) leva tudo junto:
    carrinho, endereços, pedidos e avisos. A conta-convidado fica desativada."""
    from django.db import transaction

    from apps.cart.models import Carrinho
    from apps.notifications.models import Notificacao
    from apps.orders.models import Pedido

    if not convidado or not getattr(convidado, "convidado", False) or convidado.pk == usuario.pk:
        return
    with transaction.atomic():
        do_convidado = Carrinho.objects.filter(usuario=convidado, finalizado=False).first()
        if do_convidado and not do_convidado.vazio:
            do_usuario = Carrinho.objects.filter(usuario=usuario, finalizado=False).first()
            if not do_usuario:
                do_convidado.usuario = usuario
                do_convidado.save(update_fields=["usuario"])
            else:
                do_usuario.mesclar(do_convidado)
        tem_padrao = usuario.enderecos.filter(padrao=True).exists()
        if tem_padrao:
            convidado.enderecos.update(usuario=usuario, padrao=False)
        else:
            convidado.enderecos.update(usuario=usuario)
        Pedido.objects.filter(usuario=convidado).update(usuario=usuario)
        Notificacao.objects.filter(destinatario=convidado).update(destinatario=usuario)
        if not usuario.telefone and convidado.telefone:
            usuario.telefone = convidado.telefone
            usuario.save(update_fields=["telefone"])
        convidado.is_active = False
        convidado.save(update_fields=["is_active"])
