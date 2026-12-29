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


class SomPedidoNovoTests(BasePedido):
    def test_primeira_consulta_so_marca_e_depois_avisa(self):
        from apps.notifications.services import notificar_lojistas
        from apps.notifications.models import Notificacao

        self.client.force_login(self.lojista)
        url = reverse("dashboard:pedidos_novos")
        d = self.client.get(url, {"inicio": "1"}).json()
        self.assertEqual(d["novos"], [])
        notificar_lojistas(tipo=Notificacao.Tipo.PEDIDO_NOVO, titulo="Novo pedido recebido", mensagem="PED-1")
        d2 = self.client.get(url, {"depois": d["ultimo"]}).json()
        self.assertEqual([n["mensagem"] for n in d2["novos"]], ["PED-1"])
        self.assertEqual(self.client.get(url, {"depois": d2["ultimo"]}).json()["novos"], [])


class SeparadoTests(BasePedido):
    def test_loja_marca_separado_e_cliente_ve_selo_verde(self):
        pedido = self._pedido()
        pedido.mudar_status(pedido.Status.PAGO, forcar=True)
        pedido.mudar_status(pedido.Status.EM_SEPARACAO)
        self.client.force_login(self.lojista)
        self.client.post(reverse("dashboard:separado", args=[pedido.numero]))
        pedido.refresh_from_db()
        self.assertEqual(pedido.status, pedido.Status.SEPARADO)
        self.assertTrue(pedido.eventos.filter(titulo="Pedido separado").exists())

        self.client.force_login(self.cliente)
        r = self.client.get(pedido.get_absolute_url())
        self.assertContains(r, "Pedido separado!")
        self.assertContains(r, "selo-separado")
        self.assertContains(r, "passos-pedido")
        # e dá para seguir para "enviado"
        self.client.force_login(self.lojista)
        self.client.post(reverse("dashboard:enviar", args=[pedido.numero]))
        pedido.refresh_from_db()
        self.assertEqual(pedido.status, pedido.Status.ENVIADO)

    def test_cliente_nao_marca_separado(self):
        pedido = self._pedido()
        self.client.force_login(self.cliente)
        self.client.post(reverse("dashboard:separado", args=[pedido.numero]))
        pedido.refresh_from_db()
        self.assertNotEqual(pedido.status, pedido.Status.SEPARADO)


class BalaoWhatsappTests(BasePedido):
    def test_balao_aparece_com_numero_mesmo_com_whatsapp_desligado(self):
        from apps.core.models import SiteConfig

        c = SiteConfig.load()
        c.whatsapp, c.whatsapp_contato_ativo, c.whatsapp_flutuante = "557599796559", False, True
        c.save()
        r = self.client.get("/")
        self.assertContains(r, 'class="zap" href="https://wa.me/557599796559?text=')
        # o resto do WhatsApp continua desligado
        self.assertEqual(SiteConfig.load().whatsapp_url, "")

    def test_numero_cortado_fica_sem_botao(self):
        from apps.dashboard.nao_finalizados import _whatsapp

        self.assertEqual(_whatsapp("55759881848", "oi"), "")
        self.assertTrue(_whatsapp("75988184812", "oi"))


class AvisoEntradaTests(BasePedido):
    def test_aviso_aparece_na_loja_com_whatsapp_e_some_no_checkout(self):
        from apps.core.models import SiteConfig

        c = SiteConfig.load()
        c.whatsapp = "557599796559"
        c.save()
        r = self.client.get("/")
        self.assertContains(r, "data-aviso-entrada")
        self.assertContains(r, "Não achei o produto: chamar no WhatsApp")
        self.assertContains(r, "aos poucos")

    def test_lojista_desliga(self):
        from apps.core.models import SiteConfig

        c = SiteConfig.load()
        c.aviso_entrada_ativo = False
        c.save()
        self.assertNotContains(self.client.get("/"), "data-aviso-entrada")
