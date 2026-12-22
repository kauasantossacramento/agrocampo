"""Cupom que vale só para alguns produtos, sobre a mesma estrutura de cupons."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.cart.models import Carrinho
from apps.catalog.models import Categoria, Produto
from apps.orders.models import Cupom
from apps.orders.services import criar_pedido_do_carrinho

User = get_user_model()


class CupomPorProdutoTests(TestCase):
    def setUp(self):
        self.cliente = User.objects.create_user(
            email="maria@exemplo.com", password="senha-forte-123", first_name="Maria"
        )
        categoria = Categoria.objects.create(nome="Ração")
        self.racao = Produto.objects.create(
            sku="R-1", nome="Ração Golden 15kg", categoria=categoria,
            preco=Decimal("200.00"), estoque=10,
        )
        self.coleira = Produto.objects.create(
            sku="C-1", nome="Coleira", categoria=categoria,
            preco=Decimal("50.00"), estoque=10,
        )
        self.carrinho = Carrinho.objects.create(usuario=self.cliente)
        self.cupom = Cupom.objects.create(codigo="RACAO10", valor=Decimal("10"))
        self.cupom.produtos.add(self.racao)

    def _aplicar(self, codigo):
        self.client.force_login(self.cliente)
        return self.client.post(
            reverse("cart:cupom"), {"cupom": codigo},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        ).json()

    def test_desconta_so_sobre_o_produto_do_cupom(self):
        self.carrinho.adicionar(self.racao, 1)
        self.carrinho.adicionar(self.coleira, 2)
        self.carrinho.cupom = self.cupom
        self.carrinho.save()
        self.assertEqual(self.carrinho.desconto_cupom, Decimal("20.00"))  # 10% de 200
        self.assertEqual(self.carrinho.total - self.carrinho.frete, Decimal("280.00"))

    def test_cupom_sem_produtos_continua_valendo_no_carrinho_inteiro(self):
        geral = Cupom.objects.create(codigo="TUDO10", valor=Decimal("10"))
        self.carrinho.adicionar(self.racao, 1)
        self.carrinho.adicionar(self.coleira, 2)
        self.carrinho.cupom = geral
        self.carrinho.save()
        self.assertEqual(self.carrinho.desconto_cupom, Decimal("30.00"))

    def test_valor_fixo_nao_passa_do_valor_dos_produtos_do_cupom(self):
        fixo = Cupom.objects.create(codigo="COLEIRA80", tipo="fixo", valor=Decimal("80"))
        fixo.produtos.add(self.coleira)
        self.carrinho.adicionar(self.racao, 1)
        self.carrinho.adicionar(self.coleira, 1)
        self.carrinho.cupom = fixo
        self.carrinho.save()
        self.assertEqual(self.carrinho.desconto_cupom, Decimal("50.00"))

    def test_minimo_conta_so_os_produtos_do_cupom(self):
        self.cupom.valor_minimo = Decimal("300")
        self.cupom.save()
        self.carrinho.adicionar(self.racao, 1)       # 200 no cupom
        self.carrinho.adicionar(self.coleira, 4)     # +200 fora dele
        resposta = self._aplicar("racao10")
        self.assertFalse(resposta["ok"])
        self.assertIn("produtos do cupom", resposta["mensagem"])

    def test_recusa_quando_nenhum_produto_do_cupom_esta_no_carrinho(self):
        self.carrinho.adicionar(self.coleira, 1)
        resposta = self._aplicar("racao10")
        self.assertFalse(resposta["ok"])
        self.assertIn("Ração Golden 15kg", resposta["mensagem"])
        self.carrinho.refresh_from_db()
        self.assertIsNone(self.carrinho.cupom)

    def test_aplica_e_o_pedido_sai_com_o_desconto(self):
        self.carrinho.adicionar(self.racao, 1)
        self.carrinho.adicionar(self.coleira, 1)
        resposta = self._aplicar("racao10")
        self.assertTrue(resposta["ok"])
        self.carrinho.refresh_from_db()
        pedido = criar_pedido_do_carrinho(self.carrinho, self.cliente)
        self.assertEqual(pedido.desconto, Decimal("20.00"))
        self.assertEqual(pedido.cupom, "RACAO10")
        self.cupom.refresh_from_db()
        self.assertEqual(self.cupom.usos, 1)

    def test_lojista_escolhe_os_produtos_pelo_painel(self):
        lojista = User.objects.create_user(
            email="lojista@exemplo.com", password="senha-forte-123",
            papel=User.Papel.LOJISTA, is_staff=True,
        )
        self.client.force_login(lojista)
        self.client.post(
            reverse("dashboard:gestao_salvar_novo", args=["cupons"]),
            {"codigo": "coleira5", "tipo": "fixo", "valor": "5", "valor_minimo": "0",
             "usos_maximos": "0", "produtos": [self.coleira.pk], "ativo": "on"},
        )
        cupom = Cupom.objects.get(codigo="COLEIRA5")
        self.assertEqual(list(cupom.produtos.all()), [self.coleira])
        lista = self.client.get(reverse("dashboard:gestao", args=["cupons"])).content.decode()
        self.assertIn("1 produto", lista)


class CriarCupomNoProdutoTests(TestCase):
    """O botão "Criar cupom" dentro de Editar produto."""

    def setUp(self):
        self.lojista = User.objects.create_user(
            email="lojista@exemplo.com", password="senha-forte-123",
            papel=User.Papel.LOJISTA, is_staff=True,
        )
        self.client.force_login(self.lojista)
        categoria = Categoria.objects.create(nome="Antiparasitário")
        self.produto = Produto.objects.create(
            sku="L-1", nome="Lepecid Br Spray 400ml", categoria=categoria,
            preco=Decimal("40.00"), estoque=10,
        )
        self.url = reverse("dashboard:produto_cupom", args=[self.produto.pk])

    def test_cria_cupom_percentual_ligado_ao_produto(self):
        r = self.client.post(self.url, {"percentual": "10", "codigo": "simparic10",
                                        "valido_ate": "2099-12-31"}).json()
        self.assertTrue(r["ok"])
        cupom = Cupom.objects.get(codigo="SIMPARIC10")
        self.assertEqual(cupom.tipo, "percentual")
        self.assertEqual(cupom.valor, Decimal("10"))
        self.assertEqual(list(cupom.produtos.all()), [self.produto])
        from django.utils import timezone
        self.assertEqual(timezone.localtime(cupom.valido_ate).date().isoformat(), "2099-12-31")

    def test_sem_codigo_a_loja_gera_um(self):
        r = self.client.post(self.url, {"percentual": "15"}).json()
        self.assertEqual(r["codigo"], "LEPECID15")
        r = self.client.post(self.url, {"percentual": "15"}).json()
        self.assertEqual(r["codigo"], "LEPECID152")

    def test_recusa_percentual_invalido_e_codigo_repetido(self):
        self.assertFalse(self.client.post(self.url, {"percentual": "0"}).json()["ok"])
        self.assertFalse(self.client.post(self.url, {"percentual": "150"}).json()["ok"])
        self.client.post(self.url, {"percentual": "10", "codigo": "DEZ10"})
        r = self.client.post(self.url, {"percentual": "5", "codigo": "dez10"}).json()
        self.assertFalse(r["ok"])
        self.assertEqual(Cupom.objects.get(codigo="DEZ10").valor, Decimal("10"))

    def test_cliente_nao_cria_cupom(self):
        cliente = User.objects.create_user(email="c@exemplo.com", password="senha-forte-123")
        self.client.force_login(cliente)
        self.client.post(self.url, {"percentual": "50", "codigo": "GRATIS50"})
        self.assertFalse(Cupom.objects.filter(codigo="GRATIS50").exists())

    def test_formulario_do_produto_mostra_o_botao_e_os_cupons(self):
        self.client.post(self.url, {"percentual": "10", "codigo": "LEP10"})
        html = self.client.get(
            reverse("dashboard:produto_form", args=[self.produto.pk])
        ).content.decode()
        self.assertIn("data-cupom-abrir", html)
        self.assertIn("LEP10", html)
