"""Compra rápida (sem cadastro), login por CPF e acompanhamento pelo código."""
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import TestCase

from apps.accounts.compra_rapida import COOKIE
from apps.accounts.models import User
from apps.catalog.models import Categoria, Produto
from apps.orders.models import Pedido
from apps.payments.models import CartaoTokenizado, ProvedorPagamento

CPF = "529.982.247-25"


def _endereco(**extra):
    dados = {
        "nome": "Maria Souza", "telefone": "(75) 98888-1234",
        "cep": "45400-000", "logradouro": "Rua das Flores", "numero": "10",
        "complemento": "", "bairro": "Centro", "cidade": "Valença", "uf": "BA",
        "referencia": "", "lembrar": "on",
        # Valença não existe na base de teste: endereço fora da lista de cidades
        "fora_da_lista": "on",
    }
    dados.update(extra)
    return dados


class LoginPorCpfTests(TestCase):
    def setUp(self):
        self.usuario = User.objects.create_user(
            email="ana@exemplo.com", password="senha-forte-123", username="ana", cpf=CPF,
        )

    def test_entra_com_cpf_com_ou_sem_pontuacao(self):
        for cpf in (CPF, "52998224725"):
            resposta = self.client.post("/conta/entrar/", {"username": cpf, "password": "senha-forte-123"})
            self.assertEqual(resposta.status_code, 302, cpf)
            self.client.logout()

    def test_continua_entrando_com_email(self):
        resposta = self.client.post("/conta/entrar/", {"username": "ANA@exemplo.com", "password": "senha-forte-123"})
        self.assertEqual(resposta.status_code, 302)

    def test_cpf_com_senha_errada_nao_entra(self):
        resposta = self.client.post("/conta/entrar/", {"username": CPF, "password": "errada"})
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "E-mail, CPF ou senha incorretos.")

    def test_campo_aceita_cpf(self):
        html = self.client.get("/conta/entrar/").content.decode()
        self.assertIn("E-mail ou CPF", html)
        self.assertNotIn('type="email" name="username"', html)


class CompraRapidaTests(TestCase):
    def setUp(self):
        cache.clear()
        ProvedorPagamento.objects.create(
            nome="Teste", driver=ProvedorPagamento.Driver.SIMULADO, padrao=True, ativo=True,
        )
        categoria = Categoria.objects.create(nome="Ração")
        self.produto = Produto.objects.create(
            sku="R-1", nome="Ração Teste 10kg", categoria=categoria, preco=Decimal("150.00"),
        )

    def _comprar(self, **extra):
        resposta = self.client.post("/conta/compra-rapida/?next=/carrinho/checkout/", _endereco(**extra))
        self.assertEqual(resposta.status_code, 302, getattr(resposta, "context", None) and resposta.context["form"].errors)
        return resposta

    def _fechar_pedido(self):
        self.client.post(f"/carrinho/adicionar/{self.produto.slug}/", {"quantidade": 1})
        usuario = User.objects.get(convidado=True, is_active=True)
        endereco = usuario.enderecos.get()
        resposta = self.client.post("/carrinho/checkout/", {"endereco": endereco.pk})
        self.assertEqual(resposta.status_code, 302)
        return Pedido.objects.get(usuario=usuario)

    def test_escolha_mostra_criar_cadastro_e_compra_rapida(self):
        html = self.client.get("/conta/entrar/?next=/carrinho/checkout/").content.decode()
        self.assertIn("Criar cadastro", html)
        self.assertIn("Compra rápida", html)
        self.assertIn("/conta/compra-rapida/", html)
        self.assertIn("Entrar na sua conta", html)

    def test_compra_rapida_cria_convidado_sem_senha_e_entra(self):
        resposta = self._comprar()
        self.assertEqual(resposta["Location"], "/carrinho/checkout/")
        convidado = User.objects.get(convidado=True)
        self.assertFalse(convidado.has_usable_password())
        self.assertEqual(convidado.first_name, "Maria")
        self.assertEqual(convidado.email_de_verdade, "")
        self.assertEqual(convidado.enderecos.get().destinatario, "Maria Souza")
        self.assertIn(COOKIE, resposta.cookies)
        self.assertEqual(int(self.client.session["_auth_user_id"]), convidado.pk)

    def test_endereco_fica_salvo_no_aparelho(self):
        self._comprar()
        # a sessão acabou (dias depois), mas o aparelho é o mesmo
        from django.conf import settings
        del self.client.cookies[settings.SESSION_COOKIE_NAME]
        html = self.client.get("/conta/compra-rapida/").content.decode()
        self.assertIn("Rua das Flores", html)
        self.assertIn("guardado neste aparelho", html)
        # a segunda compra reaproveita a mesma conta e atualiza o endereço
        self._comprar(numero="22")
        self.assertEqual(User.objects.filter(convidado=True).count(), 1)
        self.assertEqual(User.objects.get(convidado=True).enderecos.get().numero, "22")

    def test_sem_lembrar_o_aparelho_esquece(self):
        resposta = self._comprar(lembrar="")
        self.assertEqual(resposta.cookies[COOKIE].value, "")

    def test_sair_esquece_o_aparelho(self):
        self._comprar()
        resposta = self.client.get("/conta/sair/")
        self.assertEqual(resposta.cookies[COOKIE].value, "")

    def test_pedido_sem_email_ficticio_e_com_aviso_do_codigo(self):
        self._comprar()
        pedido = self._fechar_pedido()
        self.assertEqual(pedido.email_cliente, "")
        self.assertEqual(pedido.telefone_cliente, "(75) 98888-1234")
        html = self.client.get(pedido.get_absolute_url()).content.decode()
        self.assertIn(f"Guarde o código {pedido.numero}", html)

    def test_cartao_da_compra_rapida_nunca_e_guardado(self):
        self._comprar()
        pedido = self._fechar_pedido()
        html = self.client.get(f"/pagamentos/checkout/{pedido.numero}/").content.decode()
        self.assertNotIn('name="salvar_cartao"', html)
        with mock.patch("apps.payments.views.cobrar_cartao") as cobrar:
            cobrar.return_value = mock.Mock(status="recusado", mensagem="x")
            self.client.post(f"/pagamentos/checkout/{pedido.numero}/", {
                "metodo": "cartao", "cartao_numero": "4111111111111111", "cartao_nome": "MARIA",
                "cartao_validade": "12/30", "cartao_mes": "12", "cartao_ano": "30",
                "cartao_cvv": "123", "salvar_cartao": "1", "parcelas": "1", "comprador_cpf": CPF,
            })
        if cobrar.called:
            self.assertFalse(cobrar.call_args.kwargs["salvar_cartao"])
        self.assertFalse(CartaoTokenizado.objects.exists())

    def test_cielo_nao_guarda_cartao_na_venda(self):
        import inspect

        from apps.payments.gateways import cielo
        self.assertIn('"SaveCard": False', inspect.getsource(cielo.CieloGateway.autorizar_cartao))

    def test_acompanhar_pelo_codigo_e_whatsapp_em_outro_aparelho(self):
        self._comprar()
        pedido = self._fechar_pedido()
        self.client.logout()
        self.client.cookies.clear()

        errado = self.client.post("/pedidos/acompanhar/", {"codigo": pedido.numero, "telefone": "75 90000-0000"})
        self.assertContains(errado, "Não encontramos")

        certo = self.client.post("/pedidos/acompanhar/", {
            "codigo": pedido.numero.replace("PED-", "").lower(), "telefone": "+55 75 98888-1234",
        })
        self.assertRedirects(certo, pedido.get_absolute_url(), fetch_redirect_response=False)
        self.assertEqual(self.client.get(pedido.get_absolute_url()).status_code, 200)

    def test_acompanhar_limita_tentativas(self):
        for _ in range(8):
            self.client.post("/pedidos/acompanhar/", {"codigo": "PED-1", "telefone": "75988881234"})
        resposta = self.client.post("/pedidos/acompanhar/", {"codigo": "PED-1", "telefone": "75988881234"})
        self.assertContains(resposta, "Muitas tentativas")

    def test_pedido_de_conta_comum_nao_abre_pelo_codigo(self):
        cliente = User.objects.create_user(email="joao@exemplo.com", password="senha-forte-123",
                                           username="joao", telefone="(75) 97777-0000")
        pedido = Pedido.objects.create(usuario=cliente, nome_cliente="João", email_cliente="joao@exemplo.com",
                                       telefone_cliente="(75) 97777-0000", status=Pedido.Status.AGUARDANDO_PAGAMENTO)
        resposta = self.client.post("/pedidos/acompanhar/", {"codigo": pedido.numero, "telefone": "75977770000"})
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "entre na conta")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_quem_se_cadastra_depois_leva_pedidos_e_endereco(self):
        self._comprar()
        pedido = self._fechar_pedido()
        resposta = self.client.post("/conta/cadastrar/", {
            "first_name": "Maria", "last_name": "Souza", "email": "maria@exemplo.com",
            "telefone": "(75) 98888-1234", "cpf": "", "aceita_contato_whatsapp": "on",
            "password1": "senha-forte-123", "password2": "senha-forte-123", "next": "/",
        })
        self.assertEqual(resposta.status_code, 302)
        conta = User.objects.get(email="maria@exemplo.com")
        pedido.refresh_from_db()
        self.assertEqual(pedido.usuario, conta)
        self.assertEqual(conta.enderecos.count(), 1)
        self.assertFalse(User.objects.get(convidado=True).is_active)

    def test_assinatura_exige_cadastro(self):
        self._comprar()
        from apps.cart.models import Carrinho
        usuario = User.objects.get(convidado=True)
        carrinho, _ = Carrinho.objects.get_or_create(usuario=usuario, finalizado=False)
        carrinho.adicionar(self.produto, 1, True, 30)
        resposta = self.client.get("/carrinho/checkout/")
        self.assertRedirects(resposta, "/carrinho/", fetch_redirect_response=False)
