"""Assistente virtual (Silvinha): registro das conversas.

Guardar o que os clientes perguntam vale mais do que parece — é a lista de
dúvidas reais da loja, de graça. O lojista vê as últimas no painel.
"""
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel


class ConversaAssistente(TimeStampedModel):
    sessao = models.CharField(max_length=64, db_index=True)
    usuario = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="conversas_assistente",
    )
    produto = models.ForeignKey(
        "catalog.Produto", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="conversas_assistente",
        help_text="Página em que a pergunta foi feita, se era de produto.",
    )
    pergunta = models.TextField()
    resposta = models.TextField()
    modelo = models.CharField(max_length=60, blank=True)
    falhou = models.BooleanField(default=False)
    erro = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-criado_em"]
        verbose_name = "conversa da assistente"
        verbose_name_plural = "conversas da assistente"

    def __str__(self):
        return self.pergunta[:60]


# ══════════════════════════════════════════════ atendimento humano pelo chat
# Pedido de 27/11/2026: o WhatsApp sai de cena e o cliente fala com uma
# pessoa da loja dentro do próprio site. A Silvinha entende a situação e
# encaminha; a conversa cai numa fila no painel e qualquer atendente
# cadastrado — de qualquer loja da rede Agrocampo — pode assumir.
ONLINE_ATE = timedelta(minutes=2)   # sem sinal do painel há mais que isso = ausente


class Atendente(TimeStampedModel):
    """Pessoa que responde aos clientes pelo chat. Cada uma ligada a uma loja."""

    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="atendente",
    )
    nome = models.CharField("nome que o cliente vê", max_length=60)
    loja = models.CharField(
        "loja / unidade", max_length=80, default="Agrocampo",
        help_text="Ex.: Agrocampo Valença, Agrocampo Taperoá. Aparece para o cliente.",
    )
    ativo = models.BooleanField("pode atender", default=True)
    ultimo_sinal = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["loja", "nome"]
        verbose_name = "atendente"
        verbose_name_plural = "atendentes"

    def __str__(self):
        return f"{self.nome} · {self.loja}"

    @property
    def online(self) -> bool:
        return bool(self.ultimo_sinal and timezone.now() - self.ultimo_sinal < ONLINE_ATE)

    @classmethod
    def online_agora(cls):
        return cls.objects.filter(ativo=True, ultimo_sinal__gte=timezone.now() - ONLINE_ATE)

    @classmethod
    def do_usuario(cls, usuario):
        """Atendente do usuário; operador da loja sem cadastro ganha um na hora."""
        at = cls.objects.filter(usuario=usuario).first()
        if at or not usuario.e_operador:
            return at
        from apps.core.models import SiteConfig

        return cls.objects.create(
            usuario=usuario, nome=usuario.first_name or "Equipe",
            loja=SiteConfig.load().nome_loja or "Agrocampo",
        )


class Atendimento(TimeStampedModel):
    class Status(models.TextChoices):
        AGUARDANDO = "aguardando", "Aguardando atendente"
        EM_ATENDIMENTO = "em_atendimento", "Em atendimento"
        ENCERRADO = "encerrado", "Encerrado"

    class Origem(models.TextChoices):
        SILVINHA = "silvinha", "Encaminhado pela Silvinha"
        PEDIDO = "pedido", "Página do pedido"
        FRETE = "frete", "Frete a combinar"

    sessao = models.CharField(max_length=64, blank=True, db_index=True)
    cliente = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="atendimentos",
    )
    nome = models.CharField("nome do cliente", max_length=80, blank=True)
    contato = models.CharField("telefone ou e-mail", max_length=120, blank=True)
    pedido = models.ForeignKey(
        "orders.Pedido", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="atendimentos",
    )
    produto = models.ForeignKey(
        "catalog.Produto", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="atendimentos",
    )
    origem = models.CharField(max_length=20, choices=Origem.choices, default=Origem.SILVINHA)
    assunto = models.CharField(max_length=240)
    status = models.CharField(max_length=20, choices=Status.choices,
                              default=Status.AGUARDANDO, db_index=True)
    atendente = models.ForeignKey(
        Atendente, null=True, blank=True, on_delete=models.SET_NULL, related_name="atendimentos",
    )
    assumido_em = models.DateTimeField(null=True, blank=True)
    encerrado_em = models.DateTimeField(null=True, blank=True)
    ultima_mensagem_em = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-ultima_mensagem_em"]
        verbose_name = "atendimento"
        verbose_name_plural = "atendimentos"

    def __str__(self):
        return f"#{self.pk} {self.nome_cliente}: {self.assunto[:40]}"

    @property
    def aberto(self) -> bool:
        return self.status != self.Status.ENCERRADO

    @property
    def nome_cliente(self) -> str:
        if self.cliente_id:
            nome = self.cliente.get_full_name() or self.cliente.primeiro_nome
            return nome
        return self.nome or "Visitante"

    def registrar(self, autor, texto, atendente=None):
        msg = self.mensagens.create(autor=autor, texto=texto[:2000], atendente=atendente)
        self.ultima_mensagem_em = msg.criado_em
        self.save(update_fields=["ultima_mensagem_em", "atualizado_em"])
        return msg


class MensagemAtendimento(models.Model):
    class Autor(models.TextChoices):
        CLIENTE = "cliente", "Cliente"
        ATENDENTE = "atendente", "Atendente"
        SILVINHA = "silvinha", "Silvinha"
        SISTEMA = "sistema", "Sistema"

    atendimento = models.ForeignKey(Atendimento, on_delete=models.CASCADE, related_name="mensagens")
    autor = models.CharField(max_length=12, choices=Autor.choices)
    atendente = models.ForeignKey(Atendente, null=True, blank=True, on_delete=models.SET_NULL)
    texto = models.TextField()
    criado_em = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["id"]
        verbose_name = "mensagem do atendimento"
        verbose_name_plural = "mensagens do atendimento"
