"""Cidade fora da lista: frete a combinar, nunca um valor genérico (29/12/2026)."""
from decimal import Decimal
from types import SimpleNamespace

from django.test import TestCase

from apps.accounts.forms import CompraRapidaForm
from apps.shipping.models import Cidade, calcular_frete


class ForaDaListaTests(TestCase):
    def setUp(self):
        Cidade.objects.update_or_create(nome="Valença", uf="BA", defaults=dict(
            sede=True, frete=Decimal("0"), frete_gratis_acima_de=Decimal("0")))
        Cidade.objects.update_or_create(nome="Guaibim", uf="BA", defaults=dict(
            frete=Decimal("10"), frete_gratis_acima_de=Decimal("0"), dias_entrega="2"))

    def test_fora_da_lista_fica_a_combinar_sem_valor(self):
        for subtotal in (Decimal("60"), Decimal("250")):
            r = calcular_frete(SimpleNamespace(cidade_atendida=None, localidade=None), subtotal)
            self.assertTrue(r["a_combinar"])
            self.assertEqual(r["valor"], Decimal("0"))
            self.assertFalse(r["atendida"])

    def test_cidades_da_lista_seguem_a_tabela(self):
        guaibim = Cidade.objects.get(nome="Guaibim")
        valenca = Cidade.objects.get(nome="Valença")
        for subtotal in (Decimal("60"), Decimal("250")):
            self.assertEqual(calcular_frete(SimpleNamespace(cidade_atendida=guaibim, localidade=None),
                                            subtotal)["valor"], Decimal("10"))
            self.assertEqual(calcular_frete(SimpleNamespace(cidade_atendida=valenca, localidade=None),
                                            subtotal)["valor"], Decimal("0"))


class TelefoneComPaisTests(TestCase):
    def _limpo(self, telefone):
        form = CompraRapidaForm(data={"nome": "Ana", "telefone": telefone})
        form.is_valid()
        return form.cleaned_data.get("telefone"), form.errors.get("telefone")

    def test_tira_o_55_do_pais(self):
        self.assertEqual(self._limpo("+55 75 98818-4812")[0], "(75) 98818-4812")
        self.assertEqual(self._limpo("5575988184812")[0], "(75) 98818-4812")

    def test_numero_normal_e_fixo(self):
        self.assertEqual(self._limpo("75988184812")[0], "(75) 98818-4812")
        self.assertEqual(self._limpo("(75) 3641-1234")[0], "(75) 3641-1234")

    def test_numero_incompleto_ou_longo_demais(self):
        self.assertIsNotNone(self._limpo("98818-48")[1])
        self.assertIsNotNone(self._limpo("7598818481299")[1])
