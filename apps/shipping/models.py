"""Entrega: cidades atendidas, localidades especiais e cálculo do frete.

A loja entrega numa região concreta, não no Brasil inteiro. Em vez de
adivinhar por CEP, o lojista cadastra as cidades que atende, cada uma com
seu frete, seus dias e seu horário. Localidades de acesso difícil — ilha,
travessia de barco, povoado que o mapa não conhece — entram como um
acréscimo em cima da cidade.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.core.models import TimeStampedModel

# Texto fixo das cidades em que a loja só chega até o centro
AVISO_CENTRO = (
    "Entregamos apenas no centro da cidade. "
    "Moradores da zona rural retiram o pedido no centro."
)

# Número usado quando o painel ainda não tem o WhatsApp da loja preenchido
WHATSAPP_PADRAO = "5575999796559"

DIAS_SEMANA = [
    (0, "Segunda"), (1, "Terça"), (2, "Quarta"), (3, "Quinta"),
    (4, "Sexta"), (5, "Sábado"), (6, "Domingo"),
]


class CidadeQuerySet(models.QuerySet):
    def atendidas(self):
        return self.filter(ativo=True)


class Cidade(TimeStampedModel):
    """Uma cidade onde a loja entrega."""

    nome = models.CharField(max_length=90)
    uf = models.CharField("UF", max_length=2, default="BA")
    sede = models.BooleanField(
        "cidade sede",
        default=False,
        help_text="A cidade da loja. Costuma ter frete e prazo próprios.",
    )

    frete = models.DecimalField(
        "valor do frete", max_digits=10, decimal_places=2, default=Decimal("0.00")
    )
    frete_gratis_acima_de = models.DecimalField(
        "frete grátis acima de",
        max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Vazio usa o valor global da loja. 0 desliga o frete grátis aqui.",
    )

    dias_entrega = models.CharField(
        "dias de viagem / entrega",
        max_length=20,
        blank=True,
        help_text=(
            "Os dias em que o carro vai para esta cidade, separados por vírgula "
            "(0=segunda … 6=domingo). Ex.: 4 = só às sextas. Vazio = todos os dias úteis."
        ),
    )
    horario_a_partir_de = models.TimeField(
        "entregas a partir de",
        null=True, blank=True,
        help_text="Vazio usa o horário padrão da loja.",
    )
    prazo_dias = models.PositiveIntegerField(
        "antecedência (dias)", default=1,
        help_text=(
            "Dias entre o pedido e a viagem. 0 = sai no mesmo dia se o pedido "
            "entrar antes da hora de corte; 1 = no dia seguinte, e assim por diante. "
            "Depois disso a data cai no próximo dia de viagem."
        ),
    )

    somente_centro = models.BooleanField(
        "entrega só no centro",
        default=False,
        help_text=(
            "Aparece como \"Cidade – Centro\" e avisa que a zona rural retira "
            "o pedido no centro."
        ),
    )
    frete_a_combinar = models.BooleanField(
        "frete a combinar",
        default=False,
        help_text=(
            "Ilhas e lugares sem preço fixo: o cliente vê \"Frete a combinar\" "
            "e um botão para combinar pelo WhatsApp. O pedido fecha sem o frete."
        ),
    )

    observacao = models.CharField(
        max_length=200, blank=True,
        help_text="Aviso exibido ao cliente no checkout.",
    )
    ordem = models.PositiveIntegerField(default=0)
    ativo = models.BooleanField("atende esta cidade", default=True)

    objects = CidadeQuerySet.as_manager()

    class Meta:
        ordering = ["-sede", "ordem", "nome"]
        unique_together = [("nome", "uf")]
        verbose_name = "cidade atendida"
        verbose_name_plural = "cidades atendidas"

    def __str__(self):
        return self.rotulo

    @property
    def rotulo(self) -> str:
        """Como a opção aparece no seletor de frete e no endereço."""
        if self.somente_centro:
            return f"{self.nome} – Centro"
        if self.sede:
            return f"{self.nome}/{self.uf}"
        return self.nome

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.sede:
            Cidade.objects.exclude(pk=self.pk).update(sede=False)

    # ------------------------------------------------------------ dias
    @property
    def dias(self) -> list[int]:
        """Dias da semana em que entrega. Lista vazia = dias úteis."""
        if not self.dias_entrega.strip():
            return [0, 1, 2, 3, 4]
        dias = []
        for parte in self.dias_entrega.split(","):
            parte = parte.strip()
            if parte.isdigit() and 0 <= int(parte) <= 6:
                dias.append(int(parte))
        return sorted(set(dias)) or [0, 1, 2, 3, 4]

    @property
    def dias_legivel(self) -> str:
        nomes = dict(DIAS_SEMANA)
        dias = self.dias
        if dias == [0, 1, 2, 3, 4]:
            return "de segunda a sexta"
        if len(dias) == 1:
            return f"somente às {nomes[dias[0]].lower()}s"
        return "às " + ", ".join(nomes[d].lower() for d in dias)

    def proxima_entrega(self, a_partir_de: date | None = None, agora=None) -> date:
        """Primeira data de entrega possível.

        Regra, na ordem: (1) pedido depois da hora de corte da loja conta como
        do dia seguinte; (2) soma a antecedência da cidade; (3) cai no próximo
        dia de viagem — o dia em que o carro vai para lá. Cidade sem dias
        marcados = dias úteis.
        """
        from django.utils import timezone

        from apps.core.models import SiteConfig

        agora = agora or timezone.localtime()
        base = a_partir_de or agora.date()
        corte = SiteConfig.load().entrega_hora_limite
        if a_partir_de is None and corte and agora.time() > corte:
            base += timedelta(days=1)
        referencia = base + timedelta(days=self.prazo_dias)
        dias = self.dias
        for adiante in range(14):
            candidato = referencia + timedelta(days=adiante)
            if candidato.weekday() in dias:
                return candidato
        return referencia

    # ----------------------------------------------------------- frete
    def calcular_frete(self, subtotal: Decimal) -> Decimal:
        """Frete da cidade, já considerando a regra de frete grátis."""
        from apps.core.models import SiteConfig

        limite = self.frete_gratis_acima_de
        if limite is None:
            limite = SiteConfig.load().frete_gratis_acima_de
        if limite and subtotal >= limite:
            return Decimal("0")
        return self.frete


class Localidade(TimeStampedModel):
    """Bairro, povoado ou ilha com custo próprio dentro de uma cidade."""

    cidade = models.ForeignKey(
        Cidade, on_delete=models.CASCADE, related_name="localidades"
    )
    nome = models.CharField(
        max_length=120,
        help_text="Como o cliente conhece o lugar — mesmo que não exista no mapa.",
    )
    frete_adicional = models.DecimalField(
        "acréscimo no frete",
        max_digits=10, decimal_places=2, default=Decimal("10.00"),
        help_text="Somado ao frete da cidade.",
    )
    acesso_por_barco = models.BooleanField(
        "acesso por barco / travessia",
        default=False,
        help_text="Ilhas e localidades que dependem de travessia.",
    )
    prazo_extra_dias = models.PositiveIntegerField(
        "dias a mais no prazo", default=0
    )
    observacao = models.CharField(max_length=200, blank=True)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["cidade__nome", "nome"]
        unique_together = [("cidade", "nome")]
        verbose_name = "localidade"
        verbose_name_plural = "localidades"

    def __str__(self):
        sufixo = " 🚤" if self.acesso_por_barco else ""
        return f"{self.nome} — {self.cidade.nome}{sufixo}"


class RegraEntrega(TimeStampedModel):
    """Avisos e janelas de entrega exibidos durante a compra.

    Fica separado da cidade porque são recados gerais — "entregamos a partir
    das 15h", "pedidos de sexta saem na segunda" — que o lojista quer poder
    escrever e mudar sozinho.
    """

    class Momento(models.TextChoices):
        CARRINHO = "carrinho", "No carrinho"
        CHECKOUT = "checkout", "Na escolha do endereço"
        PAGAMENTO = "pagamento", "Na tela de pagamento"
        CONFIRMACAO = "confirmacao", "Depois de finalizar"

    titulo = models.CharField(max_length=120)
    mensagem = models.TextField()
    momento = models.CharField(
        max_length=20, choices=Momento.choices, default=Momento.CHECKOUT
    )
    icone = models.CharField(
        max_length=30, default="caminhao",
        help_text="caminhao, relogio, info, alerta, escudo.",
    )
    destaque = models.BooleanField(
        "destacar em amarelo", default=False,
        help_text="Use para avisos que o cliente precisa mesmo ler.",
    )
    cidade = models.ForeignKey(
        Cidade, null=True, blank=True, on_delete=models.CASCADE,
        related_name="regras",
        help_text="Vazio mostra para todas as cidades.",
    )
    ordem = models.PositiveIntegerField(default=0)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["ordem", "id"]
        verbose_name = "aviso de entrega"
        verbose_name_plural = "avisos de entrega"

    def __str__(self):
        return self.titulo


def _sem_acento(texto: str) -> str:
    import unicodedata

    texto = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in texto if not unicodedata.combining(c)).lower()


def reconhecer_cidade(*, cidade="", bairro="", logradouro="", complemento="", cep=""):
    """A cidade atendida que o cliente escreveu mas não escolheu na lista.

    Em 29/12 um cliente de Guaibim deixou "Não está na lista", escreveu
    "Valença / Centro" e "Guaibim" na rua, e pagou o frete genérico
    (R$ 24,90) no lugar dos R$ 10 de Guaibim. Aqui o lugar mais específico
    citado (Guaibim, Cajaíba, Morro de São Paulo…) vence a cidade sede, e
    o campo cidade sozinho ("Valença") leva à sede. CEP de fora da região
    (não começa com 45) não é reconhecido: a loja confirma com o cliente.
    """
    import re

    # o CEP do campo e qualquer CEP escrito no endereço ("…Boa Vista do
    # Tupim, BA, 46850-000" com 45400-000 no campo): um de fora, e não reconhece
    texto_todo = " ".join([cep or "", logradouro or "", complemento or "", bairro or "", cidade or ""])
    ceps = [re.sub(r"\D", "", c) for c in re.findall(r"\b\d{5}-?\d{3}\b", texto_todo)]
    if any(not c.startswith("45") for c in ceps):
        return None
    cidades = sorted(Cidade.objects.atendidas(), key=lambda c: -len(c.nome))
    if not cidades:
        return None

    def cita(texto, c):
        return re.search(rf"\b{re.escape(_sem_acento(c.nome))}\b", _sem_acento(texto))

    detalhe = " ".join([logradouro or "", complemento or "", bairro or ""])
    for c in cidades:
        if not c.sede and cita(detalhe, c):
            return c
    for c in cidades:
        if cita(cidade, c):
            return c
    return None


def calcular_frete(endereco, subtotal: Decimal) -> dict:
    """Frete de um endereço. Devolve valor, prazo e avisos.

    A loja só cobra frete de tabela das cidades da lista. Endereço fora
    dela fica com frete a combinar depois da compra (decisão de 29/12/2026):
    antes caía num valor genérico de R$ 24,90, que já cobrou a mais de
    quem mora em Guaibim e em Valença.
    """
    from apps.core.models import SiteConfig

    config = SiteConfig.load()
    cidade = getattr(endereco, "cidade_atendida", None) if endereco else None
    localidade = getattr(endereco, "localidade", None) if endereco else None

    if not cidade:
        return {
            "valor": Decimal("0"),
            "cidade": None,
            "localidade": None,
            "atendida": False,
            "a_combinar": True,
            "somente_centro": False,
            "prazo": None,
            "avisos": [
                "Esta cidade não está na nossa lista de entrega. O pedido fecha "
                "sem o frete e a loja combina o valor e o dia com você "
                + ("pelo WhatsApp." if whatsapp_visivel() else "pelo chat do site, depois da compra.")
            ],
        }

    if cidade.frete_a_combinar:
        # sem preço fixo: o pedido fecha sem frete e a loja combina o valor
        # e o dia da travessia pelo WhatsApp
        avisos = ["O valor e o dia da entrega são combinados com a loja "
                  + ("pelo WhatsApp." if whatsapp_visivel() else "pelo chat do site, depois da compra.")]
        if cidade.observacao:
            avisos.append(cidade.observacao)
        return {
            "valor": Decimal("0"),
            "cidade": cidade,
            "localidade": None,
            "atendida": True,
            "a_combinar": True,
            "somente_centro": cidade.somente_centro,
            "prazo": None,
            "avisos": avisos,
        }

    valor = cidade.calcular_frete(subtotal)
    avisos = [AVISO_CENTRO] if cidade.somente_centro else []

    if localidade and localidade.ativo:
        # o acréscimo entra mesmo com frete grátis: é custo de travessia,
        # não margem sobre o pedido
        valor += localidade.frete_adicional
        if localidade.acesso_por_barco:
            avisos.append(
                f"{localidade.nome} depende de travessia — "
                f"acréscimo de R$ {localidade.frete_adicional:.2f} no frete."
            )
        else:
            avisos.append(
                f"{localidade.nome}: acréscimo de R$ {localidade.frete_adicional:.2f}."
            )

    prazo = cidade.proxima_entrega()
    if localidade and localidade.prazo_extra_dias:
        prazo += timedelta(days=localidade.prazo_extra_dias)

    if not cidade.sede:
        avisos.append(f"Entregamos em {cidade.nome} {cidade.dias_legivel}.")

    horario = cidade.horario_a_partir_de or config.entrega_a_partir_de
    if horario:
        avisos.append(f"As entregas saem a partir das {horario:%H:%M}.")

    if cidade.observacao:
        avisos.append(cidade.observacao)

    return {
        "valor": valor,
        "cidade": cidade,
        "localidade": localidade,
        "atendida": True,
        "a_combinar": False,
        "somente_centro": cidade.somente_centro,
        "prazo": prazo,
        "avisos": avisos,
    }


# ------------------------------------------------------------- WhatsApp
def numero_whatsapp_loja() -> str:
    """Número da loja no formato do wa.me (só dígitos, com o 55)."""
    from apps.core.models import SiteConfig

    numero = "".join(c for c in SiteConfig.load().whatsapp if c.isdigit())
    if not numero:
        return WHATSAPP_PADRAO
    return numero if numero.startswith("55") else "55" + numero


def whatsapp_visivel() -> bool:
    """O lojista pode desligar o WhatsApp do site inteiro (Configurações → Entrega)."""
    from apps.core.models import SiteConfig

    return SiteConfig.load().whatsapp_contato_ativo


def link_whatsapp(texto: str) -> str:
    """Link wa.me com a mensagem pronta; vazio quando o WhatsApp está desligado."""
    from urllib.parse import quote

    if not whatsapp_visivel():
        return ""
    return f"https://wa.me/{numero_whatsapp_loja()}?text={quote(texto)}"


def texto_combinar_frete(local: str, itens) -> str:
    """Mensagem para combinar o frete. `itens` = [(nome, quantidade), ...]."""
    texto = f"Olá! Quero combinar o frete para {local}."
    partes = "; ".join(f"{nome}, quantidade {qtd}" for nome, qtd in itens)
    return f"{texto} Produto: {partes}." if partes else texto
