"""Parcelas por valor da compra: a partir de R$ 50 até 2x, a partir de R$ 250 até 3x."""
from decimal import Decimal

from django.test import TestCase

from apps.payments.models import ProvedorPagamento


class FaixasParcelasTests(TestCase):
    def setUp(self):
        self.p = ProvedorPagamento(
            nome="Teste", parcelas_maximas=3, parcelas_sem_juros=3,
            valor_minimo_parcela=Decimal("30"), faixas_parcelas="50=2, 250=3",
        )

    def vezes(self, total):
        return [o["parcelas"] for o in self.p.parcelas_disponiveis(Decimal(total))]

    def test_regra_da_loja(self):
        self.assertEqual(self.vezes("49.99"), [1])
        self.assertEqual(self.vezes("50"), [1, 2])
        self.assertEqual(self.vezes("249.99"), [1, 2])
        self.assertEqual(self.vezes("250"), [1, 2, 3])
        self.assertEqual(self.vezes("900"), [1, 2, 3])   # o máximo do provedor segura

    def test_parcela_de_25_vale_na_faixa(self):
        # sem as faixas, R$ 50 em 2x (R$ 25) seria barrado pelo mínimo de R$ 30
        self.assertEqual(self.p.parcelas_disponiveis(Decimal("50"))[-1]["valor"], Decimal("25.00"))

    def test_sem_faixas_continua_o_valor_minimo(self):
        self.p.faixas_parcelas = ""
        self.assertEqual(self.vezes("90"), [1, 2, 3])
        self.assertEqual(self.vezes("50"), [1])

    def test_resumo_da_vitrine(self):
        self.assertEqual(self.p.resumo_parcelas, "Até 3x sem juros a partir de R$ 250")

    def test_maximo_para_o_servidor(self):
        self.assertEqual(self.p.maximo_parcelas(Decimal("120")), 2)
        self.assertEqual(self.p.maximo_parcelas(Decimal("30")), 1)
