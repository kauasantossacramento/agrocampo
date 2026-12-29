"""Estorno parcial não pode "confirmar" o pedido de novo (PED-26652634, 29/12/2026)."""
from decimal import Decimal
from unittest.mock import patch

from apps.notifications.models import Notificacao
from apps.payments.gateways.base import ResultadoPagamento
from apps.payments.models import Pagamento
from apps.payments.services import sincronizar

from . import tests as _t


class EstornoParcialTests(_t.BaseCheckout):
    def test_consulta_pago_depois_do_estorno_parcial_nao_repete_nada(self):
        pix = Pagamento.objects.create(
            pedido=self.pedido, provedor=self.provedor, metodo=Pagamento.Metodo.PIX,
            valor=Decimal("94.80"), valor_capturado=Decimal("94.80"),
            status=Pagamento.Status.PAGO, referencia_externa="ref-9",
        )
        pix.registrar_estorno(Decimal("14.90"))
        avisos = Notificacao.objects.count()

        resultado = ResultadoPagamento(sucesso=True, status="pago", referencia_externa="ref-9")
        with patch("apps.payments.services.get_gateway") as gw:
            gw.return_value.consultar.return_value = resultado
            sincronizar(pix)

        pix.refresh_from_db()
        self.assertEqual(pix.status, Pagamento.Status.ESTORNO_PARCIAL)
        self.assertEqual(pix.valor_estornado, Decimal("14.90"))
        self.assertEqual(Notificacao.objects.count(), avisos)
