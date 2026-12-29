"""Painel › Não finalizadas: pedidos não pagos e carrinhos, com o contato."""
from django.urls import reverse

from apps.cart.models import Carrinho
from apps.dashboard.nao_finalizados import _telefone
from apps.orders.tests import BasePedido


class NaoFinalizadasTests(BasePedido):
    def setUp(self):
        super().setUp()
        self.cliente.telefone = "(75) 98818-4812"
        self.cliente.save()

    def test_lista_pedido_nao_pago_com_contato_e_whatsapp(self):
        pedido = self._pedido()
        self.client.force_login(self.lojista)
        r = self.client.get(reverse("dashboard:nao_finalizados"))
        self.assertContains(r, pedido.numero)
        self.assertContains(r, "(75) 98818-4812")
        self.assertContains(r, "https://wa.me/5575988184812?text=")
        self.assertContains(r, "joao@exemplo.com")

    def test_pedido_pago_nao_aparece(self):
        pedido = self._pedido()
        pedido.status = pedido.Status.EM_SEPARACAO
        pedido.save()
        self.client.force_login(self.lojista)
        r = self.client.get(reverse("dashboard:nao_finalizados"))
        self.assertNotContains(r, pedido.numero)

    def test_carrinho_esquecido_aparece(self):
        self.carrinho.adicionar(self.produto, 2)
        self.client.force_login(self.lojista)
        r = self.client.get(reverse("dashboard:nao_finalizados"))
        self.assertContains(r, "2x Ração Golden 15kg")

    def test_cliente_nao_entra(self):
        self.client.force_login(self.cliente)
        r = self.client.get(reverse("dashboard:nao_finalizados"))
        self.assertNotEqual(r.status_code, 200)

    def test_numero_cortado_e_sinalizado(self):
        self.assertTrue(_telefone("(55) 75988-1848")["duvidoso"])
        self.assertFalse(_telefone("(75) 98818-4812")["duvidoso"])
        self.assertEqual(_telefone("+55 75 98818-4812")["texto"], "(75) 98818-4812")

    def test_whatsapp_do_cliente_sempre_com_55(self):
        self.cliente.telefone = "(55) 99999-1234"   # DDD 55 de verdade
        self.assertEqual(self.cliente.whatsapp_url, "https://wa.me/5555999991234")
