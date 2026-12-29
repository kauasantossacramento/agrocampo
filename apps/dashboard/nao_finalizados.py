"""Compras não finalizadas: quem chegou a fechar o pedido e não pagou, e quem
deixou produtos no carrinho — com o contato de cada pessoa (pedido de
29/12/2026). A loja chama o cliente pelo WhatsApp a partir daqui.
"""
from datetime import timedelta
from urllib.parse import quote

from django.db.models import Q
from django.utils import timezone

from apps.cart.models import Carrinho
from apps.orders.models import Pedido

DIAS_CARRINHO = 30


def _digitos(texto) -> str:
    d = "".join(c for c in str(texto or "") if c.isdigit())
    if d.startswith("55") and len(d) > 11:
        d = d[2:]
    return d


def _telefone(texto) -> dict:
    """Número formatado e um alerta se ele parece cortado.

    Até 29/12/2026 o campo cortava em 11 dígitos o "+55" que o celular
    preenche: "(55) 75988-1848" é, na verdade, (75) 9881-848?, sem o final.
    """
    d = _digitos(texto)
    if len(d) not in (10, 11):
        return {"texto": texto or "", "digitos": d, "duvidoso": bool(d)}
    meio = 7 if len(d) == 11 else 6
    formatado = f"({d[:2]}) {d[2:meio]}-{d[meio:]}"
    # a loja atende a região de Valença (DDD 75); DDD 55 aqui é quase sempre
    # o código do país que ficou no lugar do DDD
    return {"texto": formatado, "digitos": d, "duvidoso": d.startswith("55")}


def _whatsapp(digitos: str, texto: str) -> str:
    # número cortado abriria conversa com outra pessoa
    if len(digitos) not in (10, 11) or digitos.startswith("55"):
        return ""
    return f"https://wa.me/55{digitos}?text={quote(texto)}"


def _email(usuario, pedido=None) -> str:
    email = (pedido.email_cliente if pedido else "") or getattr(usuario, "email_de_verdade", "")
    return "" if email.endswith(".invalid") else email


def _equipe(usuario) -> bool:
    return bool(usuario and (usuario.is_staff or usuario.papel in {"lojista", "admin", "atendente"}))


def pedidos_nao_pagos(mostrar_equipe=False):
    """Pedidos aguardando pagamento, agrupados por pessoa (mesmo telefone)."""
    qs = (
        Pedido.objects.filter(status=Pedido.Status.AGUARDANDO_PAGAMENTO)
        .select_related("usuario", "endereco_entrega__cidade_atendida")
        .prefetch_related("itens", "pagamentos")
        .order_by("-criado_em")
    )
    grupos, ordem, da_equipe = {}, [], 0
    for p in qs:
        if _equipe(p.usuario) and not mostrar_equipe:
            da_equipe += 1
            continue
        tel = _telefone(p.telefone_cliente or getattr(p.usuario, "telefone", ""))
        chave = tel["digitos"] or f"u{p.usuario_id}"
        if chave not in grupos:
            primeiro = (p.nome_cliente or "").split(" ")[0].title() or "tudo bem"
            valor = f"{p.total:.2f}".replace(".", ",")
            texto = (
                f"Olá, {primeiro}! Aqui é da AgroCampo. Vi que o seu pedido "
                f"{p.numero} (R$ {valor}) ficou aguardando pagamento. "
                "Posso ajudar a finalizar?"
            )
            grupos[chave] = {
                "nome": p.nome_cliente,
                "telefone": tel,
                "whatsapp": _whatsapp(tel["digitos"], texto),
                "aceita_whatsapp": getattr(p.usuario, "aceita_contato_whatsapp", True),
                "email": _email(p.usuario, p),
                "endereco": p.endereco_texto,
                "pedidos": [],
                "equipe": _equipe(p.usuario),
            }
            ordem.append(chave)
        g = grupos[chave]
        if not g["email"]:
            g["email"] = _email(p.usuario, p)
        pagamento = p.pagamento_atual
        g["pedidos"].append({
            "pedido": p,
            "itens": ", ".join(f"{i.quantidade}x {i.nome_produto}" for i in p.itens.all()),
            "tentativas": p.pagamentos.count(),
            "ultimo_pagamento": pagamento,
        })
    lista = [grupos[k] for k in ordem]
    for g in lista:
        g["total"] = sum(x["pedido"].total for x in g["pedidos"])
    return lista, da_equipe


def carrinhos_esquecidos(mostrar_equipe=False):
    """Carrinhos com produtos, de quem tem contato e não fechou o pedido."""
    desde = timezone.now() - timedelta(days=DIAS_CARRINHO)
    qs = (
        Carrinho.objects.filter(finalizado=False, usuario__isnull=False,
                                atualizado_em__gte=desde, itens__isnull=False)
        .exclude(Q(usuario__telefone="") & Q(usuario__convidado=True))
        .select_related("usuario").distinct().order_by("-atualizado_em")
    )
    lista = []
    for c in qs:
        u = c.usuario
        if _equipe(u) and not mostrar_equipe:
            continue
        tel = _telefone(u.telefone)
        nome = u.get_full_name() or u.primeiro_nome
        texto = (f"Olá, {u.primeiro_nome}! Aqui é da AgroCampo. Vi que você deixou "
                 "uns produtos no carrinho do site. Posso ajudar a finalizar a compra?")
        lista.append({
            "nome": nome,
            "telefone": tel,
            "whatsapp": _whatsapp(tel["digitos"], texto),
            "aceita_whatsapp": u.aceita_contato_whatsapp,
            "email": _email(u),
            "itens": ", ".join(f"{l.quantidade}x {l.nome_exibicao}" for l in c.linhas),
            "subtotal": c.subtotal,
            "atualizado_em": c.atualizado_em,
        })
    return lista


def contar_pessoas_com_pedido_nao_pago() -> int:
    return len(pedidos_nao_pagos()[0])
