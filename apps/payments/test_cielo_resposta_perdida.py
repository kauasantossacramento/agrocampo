"""Conexão que cai no meio da compra não pode virar cobrança em dobro."""
from unittest.mock import MagicMock, patch

import requests

from apps.payments.models import Pagamento, ProvedorPagamento
from apps.payments.services import cobrar_cartao

from . import tests as _t

CARTAO = {
    "numero": "4111111111111111", "nome": "MARIA SILVA",
    "validade_mes": 12, "validade_ano": 2030, "cvv": "123",
}
LISTA = (200, {"Payments": [{"PaymentId": "id-1"}]})


class CieloRespostaPerdidaTests(_t.BaseCheckout):
    def setUp(self):
        super().setUp()
        self.provedor.driver = ProvedorPagamento.Driver.CIELO
        self.provedor.cielo_merchant_id = "merchant-de-teste"
        self.provedor.cielo_merchant_key = "chave-de-teste"
        self.provedor.save()

    def _cobrar(self, *respostas):
        """`respostas`, na ordem das chamadas: exceção ou (status, corpo)."""
        efeitos = []
        for r in respostas:
            if isinstance(r, Exception):
                efeitos.append(r)
            else:
                falsa = MagicMock(status_code=r[0])
                falsa.json.return_value = r[1]
                efeitos.append(falsa)
        with patch("apps.payments.gateways.cielo.requests.request", side_effect=efeitos) as req:
            pagamento = cobrar_cartao(self.pedido, CARTAO)
        self.assertEqual(req.call_count, len(respostas))
        metodos = [c.args[0] for c in req.call_args_list]
        self.assertEqual(metodos.count("POST"), 1, "tentou cobrar de novo")
        return pagamento

    def _venda(self, **extra):
        return (200, {"Payment": {
            "PaymentId": "id-1", "Type": "CreditCard", "Status": 2,
            "Amount": int(self.pedido.total * 100), **extra,
        }})

    def test_cobranca_aprovada_e_encontrada_na_consulta(self):
        pagamento = self._cobrar(requests.ReadTimeout("caiu"), LISTA, self._venda())
        self.assertEqual(pagamento.status, Pagamento.Status.PAGO)
        self.assertEqual(pagamento.referencia_externa, "id-1")

    def test_cielo_sem_a_venda_libera_nova_tentativa(self):
        pagamento = self._cobrar(requests.ReadTimeout("caiu"), (404, {}))
        self.assertEqual(pagamento.status, Pagamento.Status.RECUSADO)
        self.assertIn("nenhum valor foi cobrado", pagamento.mensagem)

    def test_sem_conseguir_consultar_pede_para_nao_repetir(self):
        pagamento = self._cobrar(requests.ReadTimeout("caiu"), requests.ReadTimeout("caiu"))
        self.assertEqual(pagamento.status, Pagamento.Status.PROCESSANDO)
        self.assertIn("antes de tentar de novo", pagamento.mensagem)

    def test_proxy_fora_do_ar_nem_consulta(self):
        pagamento = self._cobrar(requests.exceptions.ProxyError("sem proxy"))
        self.assertEqual(pagamento.status, Pagamento.Status.RECUSADO)

    def test_pix_do_mesmo_pedido_nao_vale_como_cartao(self):
        pagamento = self._cobrar(requests.ReadTimeout("caiu"), LISTA, self._venda(Type="Pix"))
        self.assertEqual(pagamento.status, Pagamento.Status.RECUSADO)
