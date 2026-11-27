"""Frete por localidade: cidades só no centro, ilhas com frete a combinar.

Os valores são provisórios e ficam no banco, editáveis pelo painel
(Conteúdo → Entrega → Cidades atendidas). Valença não é tocada: segue com a
regra que já tem. Nas cidades novas o frete grátis fica desligado
(`frete_gratis_acima_de = 0`) para o cliente ver exatamente o valor da tabela.
"""
from decimal import Decimal

from django.db import migrations, models

# (nome, frete, só no centro, a combinar)
TABELA = [
    ("Cajaíba", "10.00", True, False),
    ("Guaibim", "10.00", True, False),
    ("Graciosa", "12.00", True, False),
    ("Taperoá", "15.00", True, False),
    ("Nilo Peçanha", "15.00", True, False),   # a confirmar: pode ser R$ 18,00
    ("Ituberá", "20.00", True, False),
    ("Cairu", "20.00", True, False),
    ("Galeão", "0.00", False, True),
    ("Gamboa", "0.00", False, True),
    ("Morro de São Paulo", "0.00", False, True),
    ("Garapuá", "0.00", False, True),
    ("Boipeba", "0.00", False, True),
]


def carregar(apps, schema_editor):
    Cidade = apps.get_model("shipping", "Cidade")
    for ordem, (nome, frete, centro, combinar) in enumerate(TABELA, start=10):
        Cidade.objects.update_or_create(
            nome=nome, uf="BA",
            defaults={
                "frete": Decimal(frete),
                "frete_gratis_acima_de": Decimal("0"),
                "somente_centro": centro,
                "frete_a_combinar": combinar,
                "ordem": ordem,
                "ativo": True,
            },
        )


def descarregar(apps, schema_editor):
    Cidade = apps.get_model("shipping", "Cidade")
    Cidade.objects.filter(nome__in=[t[0] for t in TABELA], uf="BA", sede=False).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("shipping", "0002_hora_de_corte"),
    ]

    operations = [
        migrations.AddField(
            model_name="cidade",
            name="somente_centro",
            field=models.BooleanField(
                default=False,
                help_text='Aparece como "Cidade – Centro" e avisa que a zona rural retira o pedido no centro.',
                verbose_name="entrega só no centro",
            ),
        ),
        migrations.AddField(
            model_name="cidade",
            name="frete_a_combinar",
            field=models.BooleanField(
                default=False,
                help_text='Ilhas e lugares sem preço fixo: o cliente vê "Frete a combinar" e um botão para combinar pelo WhatsApp. O pedido fecha sem o frete.',
                verbose_name="frete a combinar",
            ),
        ),
        migrations.RunPython(carregar, descarregar),
    ]
