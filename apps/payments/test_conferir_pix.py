"""Pix pago com a página fechada não pode deixar o pedido parado."""
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.utils import timezone

from apps.payments.gateways.base import ResultadoPagamento
from apps.payments.models import Pagamento

from . import tests as _t


class ConferirPixTests(_t.BaseCheckout):
    def _pix(self, **extra):
        dados = dict(
            pedido=self.pedido, provedor=self.provedor, metodo=Pagamento.Metodo.PIX,
            valor=self.pedido.total, status=Pagamento.Status.PENDENTE,
            referencia_externa="ref-1",
        )
        dados.update(extra)
        return Pagamento.objects.create(**dados)

    def _rodar(self, status_na_operadora):
        resultado = ResultadoPagamento(
            sucesso=True, status=status_na_operadora, referencia_externa="ref-1"
        )
        with patch("apps.payments.services.get_gateway") as gw:
            gw.return_value.consultar.return_value = resultado
            saida = StringIO()
            call_command("conferir_pix", stdout=saida)
        return gw, saida.getvalue()

    def test_pix_pago_com_a_pagina_fechada_confirma_o_pedido(self):
        pix = self._pix()
        _, saida = self._rodar("pago")
        pix.refresh_from_db()
        self.assertEqual(pix.status, Pagamento.Status.PAGO)
        self.assertIn(self.pedido.numero, saida)

    def test_pix_ainda_aberto_continua_pendente(self):
        pix = self._pix()
        self._rodar("processando")
        pix.refresh_from_db()
        self.assertEqual(pix.status, Pagamento.Status.PENDENTE)

    def test_nao_consulta_antigos_nem_recusados(self):
        antigo = self._pix()
        Pagamento.objects.filter(pk=antigo.pk).update(
            criado_em=timezone.now() - timedelta(days=3)
        )
        self._pix(status=Pagamento.Status.RECUSADO, referencia_externa="ref-2")
        gw, _ = self._rodar("pago")
        gw.return_value.consultar.assert_not_called()
