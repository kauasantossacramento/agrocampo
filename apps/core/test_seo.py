"""SEO: robots.txt, sitemap.xml, canônico, noindex e dados estruturados."""
import json
import re
from decimal import Decimal

from django.conf import settings
from django.test import TestCase

from apps.catalog.models import Categoria, Marca, Produto


def _jsonld(html):
    return [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)]


class SeoTests(TestCase):
    def setUp(self):
        self.categoria = Categoria.objects.create(nome="Rações para cães", descricao="As melhores rações.")
        self.marca = Marca.objects.create(nome="Golden")
        self.produto = Produto.objects.create(
            sku="G-1", nome='Ração "Golden" Adulto </script> 15kg', categoria=self.categoria,
            marca=self.marca, preco=Decimal("199.90"), resumo="Ração completa para cães adultos.",
        )
        self.oculto = Produto.objects.create(
            sku="X-1", nome="Rascunho", categoria=self.categoria, preco=Decimal("1"), publicado=False,
        )

    def test_robots_txt(self):
        texto = self.client.get("/robots.txt").content.decode()
        self.assertIn("Disallow: /painel/", texto)
        self.assertIn("Disallow: /carrinho/", texto)
        self.assertIn("Sitemap: https://", texto)
        # o caminho do admin é segredo: não vai para arquivo público
        self.assertNotIn(settings.ADMIN_PATH.strip("/"), texto.replace("/painel/", ""))

    def test_sitemap_lista_o_que_e_publico(self):
        xml = self.client.get("/sitemap.xml").content.decode()
        self.assertIn(self.produto.get_absolute_url(), xml)
        self.assertIn(self.categoria.get_absolute_url(), xml)
        self.assertIn(self.marca.get_absolute_url(), xml)
        self.assertNotIn(self.oculto.get_absolute_url(), xml)
        self.assertIn("https://", xml)

    def test_produto_tem_canonico_og_e_jsonld(self):
        html = self.client.get(self.produto.get_absolute_url()).content.decode()
        self.assertIn(f'rel="canonical" href="https://testserver{self.produto.get_absolute_url()}"', html)
        self.assertIn('property="og:type" content="product"', html)
        self.assertIn('content="index, follow', html)
        blocos = _jsonld(html)
        produto = next(b for b in blocos if b.get("@type") == "Product")
        self.assertEqual(produto["offers"]["price"], "199.90")
        self.assertEqual(produto["offers"]["priceCurrency"], "BRL")
        self.assertEqual(produto["brand"]["name"], "Golden")
        self.assertIn("</script>", produto["name"])   # chegou inteiro, sem quebrar a página
        self.assertTrue(any(b.get("@type") == "BreadcrumbList" for b in blocos))

    def test_home_tem_dados_da_loja(self):
        html = self.client.get("/").content.decode()
        tipos = [n["@type"] for b in _jsonld(html) for n in b.get("@graph", [])]
        self.assertIn("PetStore", tipos)
        self.assertIn("WebSite", tipos)

    def test_paginas_privadas_e_buscas_nao_sao_indexadas(self):
        self.assertIn('content="noindex, nofollow"', self.client.get("/conta/entrar/").content.decode())
        self.assertIn('content="noindex, nofollow"', self.client.get("/carrinho/").content.decode())
        self.assertIn('content="noindex', self.client.get("/catalogo/?ordem=menor-preco").content.decode())

    def test_categoria_usa_a_descricao(self):
        html = self.client.get(self.categoria.get_absolute_url()).content.decode()
        self.assertIn('name="description" content="As melhores rações."', html)
        self.assertIn('content="index, follow', html)
