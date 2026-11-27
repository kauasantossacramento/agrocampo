"""Frete por localidade, ilhas a combinar, pedido mínimo e WhatsApp pós-pedido."""
from decimal import Decimal
from urllib.parse import parse_qs, unquote, urlparse

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import Endereco, User
from apps.cart.models import Carrinho
from apps.catalog.models import Categoria, Produto
from apps.core.models import SiteConfig
from apps.orders.models import Pedido
from apps.orders.services import PedidoAbaixoDoMinimo, criar_pedido_do_carrinho
from apps.shipping.models import AVISO_CENTRO, Cidade

# a tabela combinada com a loja (valores provisórios)
TABELA = {
    "Cajaíba – Centro": Decimal("10.00"),
    "Guaibim – Centro": Decimal("10.00"),
    "Graciosa – Centro": Decimal("12.00"),
    "Taperoá – Centro": Decimal("15.00"),
    "Nilo Peçanha – Centro": Decimal("15.00"),
    "Ituberá – Centro": Decimal("20.00"),
    "Cairu – Centro": Decimal("20.00"),
}
ILHAS = ["Galeão", "Gamboa", "Morro de São Paulo", "Garapuá", "Boipeba"]


class BaseLocalidade(TestCase):
    def setUp(self):
        config = SiteConfig.load()
        config.frete_gratis_acima_de = Decimal("199.00")
        config.pedido_minimo_entrega = Decimal("50.00")
        config.whatsapp = ""
        # estes testes cobrem o WhatsApp ligado; o desligado (padrão desde
        # 27/11/2026) está em apps/assistant/test_atendimento.py
        config.whatsapp_contato_ativo = True
        config.save()
        # Valença como em produção: sede, frete grátis
        self.valenca = Cidade.objects.create(
            nome="Valença", uf="BA", sede=True, frete=Decimal("0"),
            frete_gratis_acima_de=Decimal("0"),
        )
        self.cliente = User.objects.create_user(
            email="cliente@teste.com", password="senha-forte-123", first_name="Ana"
        )
        categoria = Categoria.objects.create(nome="Ração")
        self.racao = Produto.objects.create(
            sku="R-1", nome="Ração Teste 10kg", categoria=categoria,
            preco=Decimal("30.00"), estoque=50, sem_controle_estoque=False,
        )

    def cidade(self, rotulo):
        return next(c for c in Cidade.objects.atendidas() if c.rotulo == rotulo)

    def endereco(self, cidade):
        return Endereco.objects.create(
            usuario=self.cliente, destinatario="Ana", cep="45400-000",
            logradouro="Rua A", numero="1", bairro="Centro",
            cidade=cidade.nome, uf="BA", cidade_atendida=cidade, padrao=True,
        )

    def carrinho(self, quantidade=2):
        carrinho = Carrinho.objects.create(usuario=self.cliente)
        carrinho.adicionar(self.racao, quantidade)
        return carrinho

    def calcular(self, cidade, quantidade=2):
        return self.client.get(reverse("shipping:calcular"), {
            "cidade": cidade.pk, "subtotal": str(self.racao.preco * quantidade),
            "produto": self.racao.pk, "quantidade": quantidade,
        }).json()


class TabelaTests(BaseLocalidade):
    def test_seletor_tem_exatamente_as_opcoes_da_tabela(self):
        rotulos = [c.rotulo for c in Cidade.objects.atendidas()]
        self.assertEqual(rotulos[0], "Valença/BA")
        self.assertEqual(set(rotulos[1:]), set(TABELA) | set(ILHAS))
        self.assertNotIn("Igrapiúna", " ".join(rotulos))

    def test_pagina_do_produto_lista_as_opcoes(self):
        r = self.client.get(self.racao.get_absolute_url())
        for rotulo in ["Valença/BA", *TABELA, *ILHAS]:
            self.assertContains(r, f">{rotulo}</option>")

    def test_cada_cidade_calcula_o_frete_da_tabela(self):
        for rotulo, valor in TABELA.items():
            with self.subTest(rotulo):
                d = self.calcular(self.cidade(rotulo))
                self.assertFalse(d["a_combinar"])
                self.assertEqual(d["valor"], f"{valor:.2f}".replace(".", ","))
                # nem o frete grátis global (R$ 199) muda o valor da tabela
                d = self.calcular(self.cidade(rotulo), quantidade=10)
                self.assertEqual(d["valor"], f"{valor:.2f}".replace(".", ","))

    def test_valenca_mantem_a_regra_atual(self):
        d = self.calcular(self.valenca)
        self.assertTrue(d["gratis"])
        self.assertFalse(d["somente_centro"])
        self.assertNotIn(AVISO_CENTRO, d["avisos"])

    def test_cidades_do_centro_mostram_o_aviso(self):
        for rotulo in TABELA:
            with self.subTest(rotulo):
                d = self.calcular(self.cidade(rotulo))
                self.assertTrue(d["somente_centro"])
                self.assertEqual(d["avisos"][0], AVISO_CENTRO)

    def test_ilhas_mostram_frete_a_combinar_e_o_whatsapp(self):
        for ilha in ILHAS:
            with self.subTest(ilha):
                d = self.calcular(self.cidade(ilha), quantidade=3)
                self.assertTrue(d["a_combinar"])
                self.assertFalse(d["gratis"])
                url = urlparse(d["whatsapp"])
                self.assertEqual(f"{url.scheme}://{url.netloc}{url.path}",
                                 "https://wa.me/5575999796559")
                self.assertEqual(
                    parse_qs(url.query)["text"][0],
                    f"Olá! Quero combinar o frete para {ilha}. "
                    "Produto: Ração Teste 10kg, quantidade 3.",
                )


class MesmoFreteTests(BaseLocalidade):
    def test_escolha_na_calculadora_vale_no_carrinho_e_no_checkout(self):
        self.client.force_login(self.cliente)
        carrinho = self.carrinho()
        graciosa = self.cidade("Graciosa – Centro")
        self.calcular(graciosa)
        carrinho.refresh_from_db()
        self.assertEqual(carrinho.cidade_frete, graciosa)

        r = self.client.get(reverse("cart:detalhe"))
        self.assertContains(r, "Frete · Graciosa – Centro")
        self.assertContains(r, "R$ 12,00")
        self.assertContains(r, AVISO_CENTRO)

        self.endereco(graciosa)
        r = self.client.get(reverse("cart:checkout"))
        self.assertContains(r, "Graciosa – Centro")
        self.assertContains(r, '<span data-resumo-frete>R$ 12,00</span>', html=False)
        self.assertContains(r, "R$ 72,00")  # 2 × 30 + 12

    def test_seletor_do_carrinho_troca_a_localidade(self):
        self.client.force_login(self.cliente)
        self.carrinho()
        itubera = self.cidade("Ituberá – Centro")
        self.client.post(reverse("cart:frete"), {"cidade": itubera.pk})
        r = self.client.get(reverse("cart:detalhe"))
        self.assertContains(r, "Frete · Ituberá – Centro")
        self.assertContains(r, "R$ 80,00")  # 60 + 20

    def test_pedido_fecha_com_o_frete_do_endereco(self):
        carrinho = self.carrinho()
        cairu = self.cidade("Cairu – Centro")
        pedido = criar_pedido_do_carrinho(carrinho, self.cliente, self.endereco(cairu))
        self.assertEqual(pedido.frete, Decimal("20.00"))
        self.assertEqual(pedido.total, Decimal("80.00"))
        self.assertEqual(pedido.localidade_entrega, "Cairu – Centro")


class IlhaTests(BaseLocalidade):
    def test_carrinho_mostra_a_combinar_e_o_botao(self):
        self.client.force_login(self.cliente)
        carrinho = self.carrinho()
        carrinho.cidade_frete = self.cidade("Boipeba")
        carrinho.save()
        r = self.client.get(reverse("cart:detalhe"))
        self.assertContains(r, "<strong>A combinar</strong>", html=True)
        self.assertContains(r, "Combinar frete pelo WhatsApp")
        self.assertContains(r, "https://wa.me/5575999796559?text=")
        texto = unquote(r.content.decode().split("wa.me/5575999796559?text=")[1].split('"')[0])
        self.assertEqual(
            texto,
            "Olá! Quero combinar o frete para Boipeba. Produto: Ração Teste 10kg, quantidade 2.",
        )

    def test_pedido_fecha_com_frete_pendente(self):
        """Decisão: a ilha não trava a compra — paga os produtos e combina o frete."""
        carrinho = self.carrinho()
        morro = self.cidade("Morro de São Paulo")
        pedido = criar_pedido_do_carrinho(carrinho, self.cliente, self.endereco(morro))
        self.assertTrue(pedido.frete_a_combinar)
        self.assertEqual(pedido.frete, Decimal("0"))
        self.assertEqual(pedido.total, Decimal("60.00"))

        self.client.force_login(self.cliente)
        r = self.client.get(reverse("payments:checkout", args=[pedido.numero]))
        self.assertContains(r, "A combinar")


class PedidoMinimoTests(BaseLocalidade):
    def test_carrinho_abaixo_do_minimo_bloqueia_e_avisa(self):
        self.client.force_login(self.cliente)
        self.carrinho(quantidade=1)  # R$ 30
        r = self.client.get(reverse("cart:detalhe"))
        self.assertContains(r, "Pedido mínimo para entrega: R$ 50,00.")
        self.assertNotContains(r, f'href="{reverse("cart:checkout")}"')
        self.assertContains(r, 'disabled aria-disabled="true"')

    def test_checkout_abaixo_do_minimo_desabilita_o_botao(self):
        self.client.force_login(self.cliente)
        self.carrinho(quantidade=1)
        self.endereco(self.valenca)
        r = self.client.get(reverse("cart:checkout"))
        self.assertContains(r, "Pedido mínimo para entrega: R$ 50,00.")

    def test_backend_recusa_mesmo_com_post_direto(self):
        self.client.force_login(self.cliente)
        self.carrinho(quantidade=1)
        endereco = self.endereco(self.valenca)
        r = self.client.post(reverse("cart:checkout"), {"endereco": endereco.pk})
        self.assertRedirects(r, reverse("cart:detalhe"), fetch_redirect_response=False)
        self.assertFalse(Pedido.objects.exists())
        with self.assertRaises(PedidoAbaixoDoMinimo):
            criar_pedido_do_carrinho(
                Carrinho.objects.get(usuario=self.cliente), self.cliente, endereco
            )

    def test_a_partir_do_minimo_passa(self):
        self.client.force_login(self.cliente)
        self.carrinho(quantidade=2)  # R$ 60
        endereco = self.endereco(self.valenca)
        r = self.client.post(reverse("cart:checkout"), {"endereco": endereco.pk})
        pedido = Pedido.objects.get()
        self.assertRedirects(r, reverse("payments:checkout", args=[pedido.numero]),
                             fetch_redirect_response=False)

    def test_minimo_zero_desliga(self):
        config = SiteConfig.load()
        config.pedido_minimo_entrega = Decimal("0")
        config.save()
        carrinho = self.carrinho(quantidade=1)
        self.assertFalse(carrinho.abaixo_do_minimo)


class PosPedidoTests(BaseLocalidade):
    def _pedido_confirmado(self, cidade):
        pedido = criar_pedido_do_carrinho(self.carrinho(), self.cliente, self.endereco(cidade))
        Pedido.objects.filter(pk=pedido.pk).update(status=Pedido.Status.EM_SEPARACAO)
        pedido.refresh_from_db()
        return pedido

    def test_botao_whatsapp_na_tela_de_pedido_confirmado(self):
        pedido = self._pedido_confirmado(self.cidade("Taperoá – Centro"))
        self.client.force_login(self.cliente)
        r = self.client.get(reverse("orders:detalhe", args=[pedido.numero]))
        self.assertContains(r, "data-whatsapp-pedido")
        html = r.content.decode()
        link = html.split("data-whatsapp-pedido")[0].rsplit('href="', 1)[1].split('"')[0]
        url = urlparse(link.replace("&amp;", "&"))
        self.assertEqual(url.netloc + url.path, "wa.me/5575999796559")
        texto = parse_qs(url.query)["text"][0]
        self.assertIn(pedido.numero, texto)
        self.assertIn("2x Ração Teste 10kg", texto)
        self.assertIn("Total: R$ 75,00", texto)  # 60 + 15
        self.assertIn("Entrega: Taperoá – Centro", texto)

    def test_botao_aparece_logo_depois_do_pagamento(self):
        """Entre o pagamento e a separação o pedido fica como "pago": o botão já vale."""
        pedido = criar_pedido_do_carrinho(self.carrinho(), self.cliente, self.endereco(self.valenca))
        Pedido.objects.filter(pk=pedido.pk).update(status=Pedido.Status.PAGO)
        self.client.force_login(self.cliente)
        r = self.client.get(reverse("orders:detalhe", args=[pedido.numero]))
        self.assertContains(r, "data-whatsapp-pedido")

    def test_mensagem_de_confirmacao_leva_o_mesmo_link(self):
        from apps.notifications.models import Notificacao
        from apps.payments.services import _confirmar_pedido

        pedido = criar_pedido_do_carrinho(
            self.carrinho(), self.cliente, self.endereco(self.cidade("Gamboa"))
        )

        class Pg:  # só o que a notificação lê
            def get_metodo_display(self):
                return "Pix"

        _confirmar_pedido(pedido, Pg())
        aviso = Notificacao.objects.filter(
            destinatario=self.cliente, tipo=Notificacao.Tipo.PAGAMENTO_CONFIRMADO
        ).get()
        self.assertIn(pedido.link_whatsapp_loja, aviso.mensagem)
        self.assertIn("frete a combinar", aviso.mensagem)

    def test_numero_do_painel_tem_prioridade(self):
        config = SiteConfig.load()
        config.whatsapp = "(75) 98888-7777"
        config.save()
        pedido = self._pedido_confirmado(self.valenca)
        self.assertTrue(pedido.link_whatsapp_loja.startswith("https://wa.me/5575988887777?text="))


class SilvinhaSabeAsRegrasTests(BaseLocalidade):
    def test_instrucoes_trazem_o_frete_de_cada_localidade(self):
        from apps.assistant.services import montar_instrucoes

        texto = montar_instrucoes("Vocês entregam em Cajaíba?", None, [])
        linha = next(l for l in texto.splitlines() if l.startswith("- Cajaíba – Centro"))
        self.assertIn("R$ 10,00", linha)
        self.assertIn("sem frete grátis", linha)
        self.assertIn("apenas no centro", linha)
        ilha = next(l for l in texto.splitlines() if l.startswith("- Boipeba"))
        self.assertIn("A COMBINAR", ilha)
        self.assertIn("Pedido mínimo para entrega: R$ 50,00.", texto)
