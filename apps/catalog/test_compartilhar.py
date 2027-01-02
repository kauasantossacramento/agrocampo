"""Compartilhar produto: caixa na página do produto e botão no cartão da vitrine."""
from decimal import Decimal

from django.test import TestCase


class CompartilharProdutoTests(TestCase):
    def setUp(self):
        from apps.catalog.models import Categoria, Produto

        categoria = Categoria.objects.create(nome="Ração", exibir_no_menu=True)
        self.produto = Produto.objects.create(
            sku="C-1", nome="Ração Golden 15kg", categoria=categoria,
            preco=Decimal("289.90"), sem_controle_estoque=True, publicado=True,
        )

    def test_pagina_do_produto_tem_link_copiar_e_redes(self):
        r = self.client.get(self.produto.get_absolute_url())
        self.assertContains(r, "Compartilhe este produto")
        self.assertContains(r, "data-compartilhar-copiar")
        link = f"{self.produto.get_absolute_url()}"
        self.assertContains(r, f'value="https://')
        self.assertContains(r, link)
        self.assertContains(r, "https://wa.me/?text=")
        self.assertContains(r, "facebook.com/sharer/sharer.php?u=https%3A//")
        self.assertContains(r, 'id="i-compartilhar"')

    def test_cartao_da_vitrine_tem_botao_de_compartilhar(self):
        r = self.client.get("/catalogo/")
        self.assertContains(r, 'class="product__share"')
        self.assertContains(r, f"{self.produto.get_absolute_url()}\" data-titulo=\"Ração Golden 15kg\"")
