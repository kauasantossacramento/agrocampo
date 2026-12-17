"""SEO: robots.txt, sitemap.xml, link canônico e regra de indexação.

O Google só deve indexar o que um cliente acharia útil vindo de uma busca:
produtos, categorias, marcas, espécies, blog e páginas institucionais.
Carrinho, conta, pagamento, painel e resultados de busca/filtro ficam de
fora — são páginas pessoais ou combinações infinitas da mesma vitrine.
"""
from django.conf import settings
from django.contrib.sitemaps import Sitemap
from django.db.models import Q
from django.http import HttpResponse
from django.urls import reverse
from django.views.decorators.cache import cache_page

# páginas pessoais ou de operação: nunca no Google
PRIVADOS = (
    "/conta/", "/carrinho/", "/pedidos/", "/pagamentos/", "/assinaturas/",
    "/notificacoes/", "/painel/", "/assistente/", "/api/", "/entrega/",
    "/busca/", "/offline/", "/newsletter/",
)
# parâmetros que só mudam a ordem/recorte da mesma lista
PARAMETROS_DE_PAGINA = {"page", "pagina"}


def _admin() -> str:
    return "/" + str(getattr(settings, "ADMIN_PATH", "admin/")).strip("/") + "/"


def privado(caminho: str) -> bool:
    return caminho.startswith(PRIVADOS) or caminho.startswith(_admin())


def seo_context(request):
    """`seo_canonical` e `seo_robots` para o <head> de todas as páginas."""
    caminho = request.path
    host = request.get_host()
    canonico = f"https://{host}{caminho}"
    for parametro in ("pagina", "page"):
        pagina = request.GET.get(parametro, "")
        if pagina.isdigit() and pagina != "1":
            canonico += f"?{parametro}={pagina}"
            break

    if privado(caminho):
        robots = "noindex, nofollow"
    elif set(request.GET) - PARAMETROS_DE_PAGINA:
        # filtro, ordem ou busca: a página "limpa" é a que vale no Google
        robots = "noindex, follow"
    else:
        robots = "index, follow, max-image-preview:large"
    return {"seo_canonical": canonico, "seo_robots": robots, "seo_host": host}


@cache_page(60 * 60)
def robots_txt(request):
    # o caminho do admin é segredo de propósito: não vai para um arquivo público
    linhas = ["User-agent: *"]
    for caminho in PRIVADOS:
        linhas.append(f"Disallow: {caminho}")
    linhas += ["Allow: /", "", f"Sitemap: https://{request.get_host()}/sitemap.xml", ""]
    return HttpResponse("\n".join(linhas), content_type="text/plain; charset=utf-8")


# ------------------------------------------------------------------ sitemaps
class _Base(Sitemap):
    protocol = "https"
    limit = 5000


class EstaticasSitemap(_Base):
    changefreq = "daily"

    def items(self):
        return ["core:home", "catalog:catalogo", "catalog:marcas", "catalog:especies", "blog:lista"]

    def location(self, item):
        return reverse(item)

    def priority(self, item):
        return 1.0 if item == "core:home" else 0.8


class ProdutosSitemap(_Base):
    changefreq = "weekly"
    priority = 0.9

    def items(self):
        from apps.catalog.models import Produto

        return Produto.objects.publicados().order_by("-prioridade_busca", "pk")

    def lastmod(self, obj):
        return obj.atualizado_em


class _ComProdutos(_Base):
    changefreq = "weekly"
    priority = 0.7
    modelo = None

    def items(self):
        return (
            self.modelo.objects.filter(publicado=True)
            .filter(produtos__publicado=True, produtos__excluido_em__isnull=True)
            .distinct().order_by("pk")
        )

    def lastmod(self, obj):
        return obj.atualizado_em


class CategoriasSitemap(_ComProdutos):
    def items(self):
        from apps.catalog.models import Categoria

        # a categoria-mãe vale se ela ou alguma filha tem produto
        return (
            Categoria.objects.filter(publicado=True)
            .filter(
                Q(produtos__publicado=True, produtos__excluido_em__isnull=True)
                | Q(filhas__produtos__publicado=True, filhas__produtos__excluido_em__isnull=True)
            )
            .distinct().order_by("pk")
        )


class MarcasSitemap(_ComProdutos):
    priority = 0.6

    @property
    def modelo(self):
        from apps.catalog.models import Marca
        return Marca


class EspeciesSitemap(_ComProdutos):
    @property
    def modelo(self):
        from apps.catalog.models import Especie
        return Especie


class BlogSitemap(_Base):
    changefreq = "monthly"
    priority = 0.6

    def items(self):
        from apps.blog.models import Post

        return Post.objects.visiveis().order_by("-publicado_em")

    def lastmod(self, obj):
        return obj.atualizado_em


class PaginasSitemap(_Base):
    changefreq = "monthly"
    priority = 0.4

    def items(self):
        from apps.core.models import Pagina

        return Pagina.objects.filter(publicado=True).order_by("pk")

    def lastmod(self, obj):
        return obj.atualizado_em


SITEMAPS = {
    "paginas-principais": EstaticasSitemap,
    "produtos": ProdutosSitemap,
    "categorias": CategoriasSitemap,
    "marcas": MarcasSitemap,
    "especies": EspeciesSitemap,
    "blog": BlogSitemap,
    "institucional": PaginasSitemap,
}
