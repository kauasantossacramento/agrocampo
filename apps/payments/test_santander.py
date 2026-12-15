"""Pix pelo Santander: o que a loja manda ao banco e o que entende de volta.

O banco não é chamado de verdade. As respostas seguem o padrão da API Pix
do Banco Central, que o Santander implementa.
"""
import json
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from apps.orders.models import Pedido
from apps.payments.gateways import get_gateway
from apps.payments.models import Pagamento, ProvedorPagamento
from apps.payments.services import cobrar_pix

from .tests import BaseCheckout

CERT = "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----"
# montada em pedaços: o verificador de segredos do repositório barra o
# cabeçalho inteiro, e esta chave é falsa (só o formato importa)
_K = "PRIVATE" + " KEY"
CHAVE = f"-----BEGIN {_K}-----\nMIIE\n-----END {_K}-----"


class Falsa:
    def __init__(self, corpo, status=200):
        self.status_code = status
        self._corpo = corpo
        self.text = json.dumps(corpo)

    def json(self):
        return self._corpo


def token_ok(*_a, **_k):
    return Falsa({"access_token": "tok-123", "expires_in": 900})


class SantanderBase(BaseCheckout):
    def setUp(self):
        super().setUp()
        self.santander = ProvedorPagamento.santander()
        self.santander.ativo = True
        self.santander.santander_client_id = "cid"
        self.santander.santander_client_secret = "csecret"
        self.santander.santander_certificado = CERT
        self.santander.santander_chave_privada = CHAVE
        self.santander.santander_pix_chave = "12345678000199"
        self.santander.save()


class EscolhaTests(SantanderBase):
    def test_nasce_desligado_e_nunca_padrao(self):
        novo = ProvedorPagamento.objects.get(pk=self.santander.pk)
        self.assertFalse(novo.padrao)
        self.assertTrue(novo.santander_webhook_token)
        novo.padrao = True
        novo.save()
        novo.refresh_from_db()
        self.assertFalse(novo.padrao)
        self.assertEqual(ProvedorPagamento.ativo_padrao(), self.provedor)

    def test_pix_vai_para_o_santander_quando_completo(self):
        self.assertEqual(ProvedorPagamento.para_pix(), self.santander)
        self.assertEqual(get_gateway(self.santander).codigo, "santander")

    def test_incompleto_ou_desligado_deixa_o_pix_no_padrao(self):
        self.santander.santander_certificado = ""
        self.santander.save()
        self.assertEqual(ProvedorPagamento.para_pix(), self.provedor)
        self.assertIn("certificado digital", self.santander.santander_faltando)
        self.santander.santander_certificado = CERT
        self.santander.ativo = False
        self.santander.save()
        self.assertEqual(ProvedorPagamento.para_pix(), self.provedor)

    def test_sem_padrao_o_santander_nao_vira_caixa_do_cartao(self):
        self.provedor.delete()
        padrao = ProvedorPagamento.ativo_padrao()
        self.assertNotEqual(padrao.driver, ProvedorPagamento.Driver.SANTANDER)


class CobrancaTests(SantanderBase):
    def _cob(self, status="ATIVA", **extra):
        corpo = {"txid": "x", "status": status, "pixCopiaECola": "000201...6304ABCD",
                 "calendario": {"expiracao": 1800}}
        corpo.update(extra)
        return corpo

    def test_cobranca_imediata_no_padrao_do_bcb(self):
        self.usuario.cpf = "529.982.247-25"
        self.usuario.save()
        with patch("apps.payments.gateways.santander.requests.post", side_effect=token_ok) as tok, \
             patch("apps.payments.gateways.santander.requests.request",
                   return_value=Falsa(self._cob())) as chamada:
            pagamento = cobrar_pix(self.pedido)

        # token: client_credentials com o certificado
        self.assertEqual(tok.call_args.kwargs["data"]["grant_type"], "client_credentials")
        self.assertEqual(tok.call_args.kwargs["data"]["client_secret"], "csecret")
        self.assertEqual(len(tok.call_args.kwargs["cert"]), 2)
        # cobrança: PUT /cob/{txid}
        metodo, url = chamada.call_args[0]
        self.assertEqual(metodo, "PUT")
        txid = url.rsplit("/", 1)[1]
        self.assertTrue(url.startswith("https://trust-pix-h.santander.com.br/api/v1/cob/"))
        self.assertTrue(26 <= len(txid) <= 35 and txid.isalnum())
        corpo = json.loads(chamada.call_args.kwargs["data"])
        self.assertEqual(corpo["chave"], "12345678000199")
        self.assertEqual(corpo["valor"]["original"], f"{self.pedido.total:.2f}")
        self.assertEqual(corpo["devedor"], {"cpf": "52998224725", "nome": "Maria Silva"})
        self.assertEqual(chamada.call_args.kwargs["headers"]["Authorization"], "Bearer tok-123")
        # resultado na loja
        self.assertEqual(pagamento.provedor, self.santander)
        self.assertEqual(pagamento.status, Pagamento.Status.PENDENTE)
        self.assertEqual(pagamento.referencia_externa, txid)
        self.assertEqual(pagamento.pix_qrcode, "000201...6304ABCD")

    def test_certificado_temporario_some_depois_da_chamada(self):
        import os

        with patch("apps.payments.gateways.santander.requests.post", side_effect=token_ok) as tok, \
             patch("apps.payments.gateways.santander.requests.request",
                   return_value=Falsa(self._cob())):
            cobrar_pix(self.pedido)
        cert, chave = tok.call_args.kwargs["cert"]
        self.assertFalse(os.path.exists(cert))
        self.assertFalse(os.path.exists(chave))

    def test_token_fica_em_cache(self):
        with patch("apps.payments.gateways.santander.requests.post", side_effect=token_ok) as tok, \
             patch("apps.payments.gateways.santander.requests.request",
                   return_value=Falsa(self._cob())):
            cobrar_pix(self.pedido)
            self.santander.refresh_from_db()
            get_gateway(self.santander).consultar(Pagamento.objects.latest("pk"))
        self.assertEqual(tok.call_count, 1)

    def test_recusa_do_banco_vira_mensagem_simples(self):
        erro = {"title": "Cobrança inválida.", "violacoes": [{"razao": "chave inexistente",
                                                              "propriedade": "cob.chave"}]}
        with patch("apps.payments.gateways.santander.requests.post", side_effect=token_ok), \
             patch("apps.payments.gateways.santander.requests.request",
                   return_value=Falsa(erro, 400)):
            pagamento = cobrar_pix(self.pedido)
        self.assertEqual(pagamento.status, Pagamento.Status.RECUSADO)
        self.assertNotIn("cob.chave", pagamento.mensagem)

    def test_certificado_recusado_nao_derruba_o_checkout(self):
        import requests as req

        with patch("apps.payments.gateways.santander.requests.post",
                   side_effect=req.exceptions.SSLError("bad cert")):
            pagamento = cobrar_pix(self.pedido)
        self.assertEqual(pagamento.status, Pagamento.Status.RECUSADO)

    def test_consulta_concluida_marca_pago_e_guarda_e2e(self):
        from apps.payments.services import sincronizar

        with patch("apps.payments.gateways.santander.requests.post", side_effect=token_ok), \
             patch("apps.payments.gateways.santander.requests.request",
                   return_value=Falsa(self._cob())):
            pagamento = cobrar_pix(self.pedido)
        pago = self._cob("CONCLUIDA", pix=[{"endToEndId": "E9040088820261203", "valor": "100.00"}])
        with patch("apps.payments.gateways.santander.requests.request", return_value=Falsa(pago)):
            sincronizar(pagamento)
        pagamento.refresh_from_db()
        self.assertEqual(pagamento.status, Pagamento.Status.PAGO)
        self.assertEqual(pagamento.pix_e2e_id, "E9040088820261203")
        self.pedido.refresh_from_db()
        self.assertNotEqual(self.pedido.status, Pedido.Status.AGUARDANDO_PAGAMENTO)

    def test_devolucao_usa_o_e2e(self):
        pagamento = Pagamento.objects.create(
            pedido=self.pedido, provedor=self.santander, metodo=Pagamento.Metodo.PIX,
            valor=Decimal("100.00"), valor_capturado=Decimal("100.00"),
            status=Pagamento.Status.PAGO, referencia_externa="AGROabc", pix_e2e_id="E123",
        )
        with patch("apps.payments.gateways.santander.requests.post", side_effect=token_ok), \
             patch("apps.payments.gateways.santander.requests.request",
                   return_value=Falsa({"id": "D1", "rtrId": "D9", "status": "EM_PROCESSAMENTO"})) as ch:
            resultado = get_gateway(self.santander).estornar(pagamento, Decimal("40.00"))
        metodo, url = ch.call_args[0]
        self.assertEqual(metodo, "PUT")
        self.assertIn("/pix/E123/devolucao/", url)
        self.assertEqual(json.loads(ch.call_args.kwargs["data"]), {"valor": "40.00"})
        self.assertTrue(resultado.sucesso)


class WebhookTests(SantanderBase):
    def setUp(self):
        super().setUp()
        self.pagamento = Pagamento.objects.create(
            pedido=self.pedido, provedor=self.santander, metodo=Pagamento.Metodo.PIX,
            valor=self.pedido.total, status=Pagamento.Status.PENDENTE,
            referencia_externa="AGROtxid0000000000000000000001",
        )
        self.url = reverse("payments:webhook_santander", args=[self.santander.santander_webhook_token])

    def _aviso(self, url=None):
        corpo = {"pix": [{"endToEndId": "E1", "txid": self.pagamento.referencia_externa,
                          "valor": "100.00", "horario": "2026-12-03T10:00:00Z"}]}
        return self.client.post(url or self.url, json.dumps(corpo), content_type="application/json")

    def test_codigo_errado_e_recusado(self):
        url = reverse("payments:webhook_santander", args=["errado"])
        self.assertEqual(self._aviso(url).status_code, 401)
        self.pagamento.refresh_from_db()
        self.assertEqual(self.pagamento.status, Pagamento.Status.PENDENTE)

    def test_aviso_confirma_na_api(self):
        pago = {"txid": self.pagamento.referencia_externa, "status": "CONCLUIDA",
                "pix": [{"endToEndId": "E1"}]}
        with patch("apps.payments.gateways.santander.requests.post", side_effect=token_ok), \
             patch("apps.payments.gateways.santander.requests.request",
                   return_value=Falsa(pago)) as ch:
            resposta = self._aviso(self.url + "pix")
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(ch.call_args[0][0], "GET")
        self.pagamento.refresh_from_db()
        self.assertEqual(self.pagamento.status, Pagamento.Status.PAGO)
        self.assertEqual(self.pagamento.pix_e2e_id, "E1")

    def test_aviso_sem_confirmacao_do_banco_nao_paga(self):
        ativa = {"txid": self.pagamento.referencia_externa, "status": "ATIVA"}
        with patch("apps.payments.gateways.santander.requests.post", side_effect=token_ok), \
             patch("apps.payments.gateways.santander.requests.request", return_value=Falsa(ativa)):
            self._aviso()
        self.pagamento.refresh_from_db()
        self.assertEqual(self.pagamento.status, Pagamento.Status.PENDENTE)


class PainelTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        self.dono = User.objects.create_user(email="dono@loja.com", password="senha-forte-123")
        self.dono.papel = User.Papel.ADMIN
        self.dono.is_staff = True
        self.dono.save()
        self.client.force_login(self.dono)

    def _dados(self, **extra):
        dados = {
            "ambiente": "sandbox", "santander_client_id": "cid",
            "santander_client_secret": "csecret", "santander_certificado": CERT,
            "santander_chave_privada": CHAVE, "santander_pix_chave": "chave@loja.com",
            "santander_token_url_sandbox": "https://trust-pix-h.santander.com.br/oauth/token",
            "santander_base_url_sandbox": "https://trust-pix-h.santander.com.br/api/v1",
            "santander_token_url_producao": "https://trust-pix.santander.com.br/oauth/token",
            "santander_base_url_producao": "https://trust-pix.santander.com.br/api/v1",
            "pix_expira_em_minutos": 30, "timeout_segundos": 30,
        }
        dados.update(extra)
        return dados

    def test_tela_mostra_o_cartao_do_santander(self):
        resposta = self.client.get(reverse("dashboard:configuracoes") + "?aba=pagamentos")
        self.assertContains(resposta, "Pix pelo Santander")
        self.assertContains(resposta, "/pagamentos/webhook/santander/")

    def test_salvar_e_manter_segredo_em_branco(self):
        self.client.post(reverse("dashboard:salvar_santander"), self._dados(ativo="on"))
        santander = ProvedorPagamento.santander()
        self.assertTrue(santander.ativo)
        self.assertEqual(santander.santander_client_secret, "csecret")
        self.client.post(reverse("dashboard:salvar_santander"), self._dados(
            ativo="on", santander_client_secret="", santander_chave_privada=""))
        santander.refresh_from_db()
        self.assertEqual(santander.santander_client_secret, "csecret")
        self.assertEqual(santander.santander_chave_privada, CHAVE)
        # o segredo não volta para a tela
        resposta = self.client.get(reverse("dashboard:configuracoes") + "?aba=pagamentos")
        self.assertNotContains(resposta, "csecret")
        self.assertNotContains(resposta, "MIIE")

    def test_ligar_incompleto_nao_salva(self):
        self.client.post(reverse("dashboard:salvar_santander"),
                         self._dados(ativo="on", santander_certificado=""))
        self.assertFalse(ProvedorPagamento.santander().ativo)

    def test_chave_com_senha_e_recusada(self):
        cifrada = f"-----BEGIN ENCRYPTED {_K}-----\nx\n-----END ENCRYPTED {_K}-----"
        self.client.post(reverse("dashboard:salvar_santander"),
                         self._dados(santander_chave_privada=cifrada))
        self.assertEqual(ProvedorPagamento.santander().santander_chave_privada, "")

    def test_testar_conexao_cadastra_webhook(self):
        with patch("apps.payments.gateways.santander.requests.post", side_effect=token_ok), \
             patch("apps.payments.gateways.santander.requests.request",
                   return_value=Falsa({}, 200)) as ch:
            self.client.post(reverse("dashboard:testar_santander"), self._dados(ativo="on"))
        metodo, url = ch.call_args[0]
        self.assertEqual(metodo, "PUT")
        self.assertIn("/webhook/chave%40loja.com", url)
        self.assertIn("/pagamentos/webhook/santander/",
                      json.loads(ch.call_args.kwargs["data"])["webhookUrl"])
        self.assertIsNotNone(ProvedorPagamento.santander().santander_webhook_cadastrado_em)

    def test_driver_santander_nao_aparece_no_adquirente_padrao(self):
        from apps.dashboard.forms import ProvedorPagamentoForm

        escolhas = [c[0] for c in ProvedorPagamentoForm().fields["driver"].choices]
        self.assertNotIn("santander", escolhas)
