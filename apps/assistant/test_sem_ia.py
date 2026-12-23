"""Silvinha com a IA fora do ar (ex.: limite de gasto do Gemini): a busca do
site responde as perguntas de produto."""
import json
from decimal import Decimal
from unittest import mock

from django.test import TestCase

from apps.catalog.models import Categoria, Produto
from apps.core.models import SiteConfig


def _limite_de_gasto():
    r = mock.Mock()
    r.status_code = 429
    r.text = "Your project has exceeded its monthly spending cap."
    r.json.return_value = {"error": {"message": r.text}}
    return r


class SilvinhaSemIATests(TestCase):
    def setUp(self):
        categoria = Categoria.objects.create(nome="Ração")
        Produto.objects.create(sku="G-1", nome="Ração Golden Cães Adultos 15kg",
                               categoria=categoria, preco=Decimal("289.90"), estoque=3)
        Produto.objects.create(sku="V-1", nome="Vitagold Potenciado Frasco 20ml",
                               categoria=categoria, preco=Decimal("30.00"), estoque=3)
        config = SiteConfig.load()
        config.assistente_ativo = True
        config.gemini_api_key = "chave-teste"
        config.whatsapp_contato_ativo = False
        config.save()

    def _perguntar(self, pergunta):
        with mock.patch("apps.assistant.gemini.requests.post", return_value=_limite_de_gasto()):
            r = self.client.post("/assistente/conversar/", data=json.dumps({"pergunta": pergunta}),
                                 content_type="application/json")
        self.assertEqual(r.status_code, 200)
        return r.json()

    def test_pergunta_de_produto_mostra_os_produtos_da_loja(self):
        d = self._perguntar("tem golden?")
        self.assertFalse(d["ok"])
        self.assertEqual([p["nome"] for p in d["produtos"]], ["Ração Golden Cães Adultos 15kg"])
        self.assertTrue(d["oferecer_atendente"])
        self.assertNotIn("dificuldade", d["texto"])

    def test_vitagold(self):
        d = self._perguntar("Tem Vitagold")
        self.assertEqual(d["produtos"][0]["nome"], "Vitagold Potenciado Frasco 20ml")

    def test_saudacao_nao_vira_busca(self):
        d = self._perguntar("bom dia, tudo bem?")
        self.assertNotIn("produtos", d)
        self.assertIn("dificuldade", d["texto"])
        self.assertTrue(d["oferecer_atendente"])

    def test_pedir_atendente_continua_indo_para_a_fila(self):
        d = self._perguntar("quero falar com um atendente sobre a golden")
        self.assertEqual(d["acao"]["tipo"], "atendente")
