"""Dados estruturados (JSON-LD) para o Google: loja, produto e trilha.

Montados em Python e serializados com escape: texto do lojista com aspas ou
"</script>" não quebra a página nem vira injeção.
"""
import json

from django import template
from django.utils.html import strip_tags
from django.utils.safestring import mark_safe

register = template.Library()


def _script(dados) -> str:
    # indent=0 põe cada chave numa linha: sem "}}" colado, que o teste de
    # "template vazado" (com razão) acusaria
    bruto = json.dumps(dados, ensure_ascii=False, indent=0)
    bruto = bruto.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return mark_safe(f'<script type="application/ld+json">{bruto}</script>')


def _absoluta(request, url: str) -> str:
    if not url:
        return ""
    if url.startswith("http"):
        return url
    return f"https://{request.get_host()}{url}"


def _texto(valor, limite=5000) -> str:
    return " ".join(strip_tags(str(valor or "")).split())[:limite]


@register.simple_tag(takes_context=True)
def seo_loja(context):
    """Loja física + site: nome, logo, contato, endereço e a caixa de busca."""
    request, site = context["request"], context.get("site")
    if not site:
        return ""
    base = f"https://{request.get_host()}"
    loja = {
        "@type": "PetStore",
        "@id": f"{base}/#loja",
        "name": site.nome_loja,
        "url": f"{base}/",
        "description": _texto(site.descricao, 300),
        "priceRange": "R$",
        "currenciesAccepted": "BRL",
        "paymentAccepted": "Pix, Cartão de crédito",
    }
    if site.logo:
        loja["logo"] = _absoluta(request, site.logo.url)
        loja["image"] = loja["logo"]
    if site.imagem_capa:
        loja["image"] = _absoluta(request, site.imagem_capa.url)
    telefone = site.telefone or (f"+{site.whatsapp}" if site.whatsapp else "")
    if telefone:
        loja["telephone"] = telefone
    if site.email_contato:
        loja["email"] = site.email_contato
    if site.endereco or site.cidade_uf:
        cidade, _, uf = (site.cidade_uf or "").partition("/")
        endereco = {"@type": "PostalAddress", "addressCountry": "BR"}
        if site.endereco:
            endereco["streetAddress"] = site.endereco
        if cidade.strip():
            endereco["addressLocality"] = cidade.strip()
        if uf.strip():
            endereco["addressRegion"] = uf.strip()
        if site.cep:
            endereco["postalCode"] = site.cep
        loja["address"] = endereco
    if getattr(site, "razao_social", ""):
        loja["legalName"] = site.razao_social
    if site.cnpj:
        loja["taxID"] = site.cnpj
    redes = [u for u in (site.instagram, site.facebook, site.youtube) if u]
    if redes:
        loja["sameAs"] = redes

    site_web = {
        "@type": "WebSite",
        "@id": f"{base}/#site",
        "url": f"{base}/",
        "name": site.nome_loja,
        "inLanguage": "pt-BR",
        "publisher": {"@id": f"{base}/#loja"},
        "potentialAction": {
            "@type": "SearchAction",
            "target": {"@type": "EntryPoint", "urlTemplate": f"{base}/busca/?q={{q}}"},
            "query-input": "required name=q",
        },
    }
    return _script({"@context": "https://schema.org", "@graph": [loja, site_web]})


@register.simple_tag(takes_context=True)
def seo_produto(context, produto):
    """Produto com preço, disponibilidade, marca e nota — vira o "rich result"."""
    request, site = context["request"], context.get("site")
    url = _absoluta(request, produto.get_absolute_url())
    imagens = [_absoluta(request, i.imagem.url) for i in produto.imagens.all()[:6] if i.imagem]
    dados = {
        "@context": "https://schema.org",
        "@type": "Product",
        "@id": f"{url}#produto",
        "name": produto.nome,
        "url": url,
        "sku": produto.sku,
        "description": _texto(produto.descricao or produto.resumo or produto.nome, 5000),
        "category": produto.categoria.nome if produto.categoria_id else "",
        "offers": {
            "@type": "Offer",
            "url": url,
            "priceCurrency": "BRL",
            "price": f"{produto.preco_atual:.2f}",
            "availability": "https://schema.org/InStock" if produto.em_estoque
            else "https://schema.org/OutOfStock",
            "itemCondition": "https://schema.org/NewCondition",
            "seller": {"@type": "Organization", "name": site.nome_loja if site else ""},
        },
    }
    if imagens:
        dados["image"] = imagens
    if produto.marca_id:
        dados["brand"] = {"@type": "Brand", "name": produto.marca.nome}
    gtin = "".join(c for c in str(getattr(produto, "codigo_barras", "") or "") if c.isdigit())
    if len(gtin) in (8, 12, 13, 14):
        dados[f"gtin{len(gtin)}"] = gtin

    aprovadas = [a for a in produto.avaliacoes.all() if a.aprovada]
    if aprovadas:
        media = sum(a.nota for a in aprovadas) / len(aprovadas)
        dados["aggregateRating"] = {
            "@type": "AggregateRating",
            "ratingValue": f"{media:.1f}",
            "reviewCount": len(aprovadas),
            "bestRating": "5",
            "worstRating": "1",
        }
    return _script(dados)


@register.simple_tag(takes_context=True)
def seo_trilha(context, *pares):
    """Trilha de navegação: seo_trilha "Início" "/" "Rações" url ... """
    request = context["request"]
    itens = []
    for i in range(0, len(pares) - 1, 2):
        nome, url = pares[i], pares[i + 1]
        if not nome:
            continue
        itens.append({
            "@type": "ListItem", "position": len(itens) + 1,
            "name": _texto(nome, 120), "item": _absoluta(request, str(url)),
        })
    if not itens:
        return ""
    return _script({"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": itens})
