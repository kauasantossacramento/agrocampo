"""Endereço sem cidade escolhida na lista: a loja reconhece pelo que foi escrito."""
from decimal import Decimal

from django.test import TestCase

from apps.accounts.models import Endereco, User
from apps.shipping.models import Cidade, calcular_frete


class ReconhecerCidadeTests(TestCase):
    def setUp(self):
        Cidade.objects.all().delete()
        self.valenca = Cidade.objects.create(nome="Valença", uf="BA", sede=True,
                                             frete=Decimal("0"))
        self.guaibim = Cidade.objects.create(nome="Guaibim", uf="BA", frete=Decimal("10"),
                                             somente_centro=True)
        self.morro = Cidade.objects.create(nome="Morro de São Paulo", uf="BA",
                                           frete=Decimal("0"))
        self.cliente = User.objects.create_user(email="c@teste.com", password="senha-forte-123")

    def _endereco(self, **dados):
        base = dict(usuario=self.cliente, destinatario="Cliente", cep="45400-000",
                    logradouro="Rua A", numero="1", bairro="Centro", cidade="Valença", uf="BA")
        base.update(dados)
        return Endereco.objects.create(**base)

    def test_caso_de_29_12_guaibim_escrito_na_rua(self):
        e = self._endereco(logradouro="Rua da torre( centro Guaibim Valença)")
        self.assertEqual(e.cidade_atendida, self.guaibim)
        self.assertEqual(calcular_frete(e, Decimal("69.90"))["valor"], Decimal("10"))

    def test_so_valenca_vai_para_a_sede(self):
        e = self._endereco(bairro="sao felix")
        self.assertEqual(e.cidade_atendida, self.valenca)

    def test_sem_acento_e_minusculo(self):
        e = self._endereco(bairro="morro de sao paulo", cidade="cairu")
        self.assertEqual(e.cidade_atendida, self.morro)

    def test_cep_de_fora_da_regiao_nao_e_reconhecido(self):
        e = self._endereco(cep="46850-000", logradouro="R Manoel Garrincha - Boa Vista do Tupim")
        self.assertIsNone(e.cidade_atendida)

    def test_cep_de_fora_escrito_na_rua_tambem_conta(self):
        e = self._endereco(cep="45400-000",
                           logradouro="R Manoel Garrincha, 26 - Boa Vista do Tupim, BA, 46850-000")
        self.assertIsNone(e.cidade_atendida)

    def test_escolha_do_cliente_e_mantida(self):
        e = self._endereco(cidade_atendida=self.valenca, logradouro="Rua do Guaibim")
        self.assertEqual(e.cidade_atendida, self.valenca)

    def test_cidade_desconhecida_fica_sem(self):
        e = self._endereco(cidade="Salvador", cep="40000-000")
        self.assertIsNone(e.cidade_atendida)
