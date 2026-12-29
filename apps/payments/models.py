"""Gateway de pagamento próprio da AgroCampo, conectado à Stone.

O desenho separa três camadas:

1. `ProvedorPagamento` — guarda **no banco** as credenciais e o comportamento
   do adquirente (Stone). É a fonte de verdade em runtime; as variáveis de
   ambiente servem só para o bootstrap inicial.
2. `Pagamento` — a intenção de pagamento de um pedido, com o ciclo de vida
   próprio da loja (pendente, autorizado, pago, recusado, estornado).
3. `TransacaoPagamento` / `EventoWebhook` — o rastro bruto de tudo que foi
   trocado com a Stone, para auditoria e conciliação.
"""
import secrets
from decimal import Decimal

from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel


class ProvedorPagamento(TimeStampedModel):
    """Configuração do adquirente. Cadastrável pelo painel, sem deploy.

    Os campos `stone_*` são os espaços reservados para a integração com a
    Stone. Enquanto estiverem vazios (ou com `ambiente=sandbox`), o driver
    de simulação assume, permitindo desenvolver o fluxo completo antes de
    ter as chaves em mãos.
    """

    class Driver(models.TextChoices):
        # "Stone" e "Pagar.me" eram o mesmo item até aqui, e não são a mesma
        # API: a Stone autentica por OAuth em api.stone.com.br, a Pagar.me
        # por Basic em api.pagar.me/core/v5. Separados, cada um com o seu.
        PAGARME = "pagarme", "Pagar.me (API v5)"
        STONE = "stone", "Stone (API própria)"
        CIELO = "cielo", "Cielo (API e-Commerce 3.0)"
        # Só Pix: o Santander não passa cartão por aqui. Fica num provedor
        # à parte, ao lado do adquirente padrão, e só recebe os Pix.
        SANTANDER = "santander", "Santander (Pix · API do Banco Central)"
        SIMULADO = "simulado", "Simulado (desenvolvimento)"

    class Ambiente(models.TextChoices):
        SANDBOX = "sandbox", "Sandbox"
        PRODUCAO = "producao", "Produção"

    nome = models.CharField(max_length=80, default="Stone")
    driver = models.CharField(max_length=20, choices=Driver.choices, default=Driver.SIMULADO)
    ambiente = models.CharField(
        max_length=20, choices=Ambiente.choices, default=Ambiente.SANDBOX
    )
    ativo = models.BooleanField(default=True)
    padrao = models.BooleanField(
        "provedor padrão", default=False, help_text="Usado no checkout da loja."
    )

    # ------------------------------------------------------------------
    # CREDENCIAIS STONE — preencher no painel (Pagamentos > Provedores)
    # ------------------------------------------------------------------
    stone_client_id = models.CharField(
        "Stone · Client ID", max_length=200, blank=True,
        help_text="Identificador da aplicação OAuth fornecido pela Stone.",
    )
    stone_client_secret = models.CharField(
        "Stone · Client Secret", max_length=300, blank=True,
        help_text="Segredo OAuth. Nunca exibido no storefront.",
    )
    stone_api_key = models.CharField(
        "Stone · API Key", max_length=300, blank=True,
        help_text="Chave de API usada no header Authorization das chamadas.",
    )
    stone_merchant_id = models.CharField(
        "Stone · Merchant ID", max_length=120, blank=True,
        help_text="Identificador do estabelecimento (EC) na Stone.",
    )
    stone_affiliation_code = models.CharField(
        "Stone · Código de afiliação", max_length=120, blank=True,
        help_text="Stone Code / código de afiliação do lojista.",
    )
    stone_webhook_secret = models.CharField(
        "Stone · Segredo do webhook", max_length=300, blank=True,
        help_text="Usado para validar a assinatura HMAC das notificações.",
    )
    stone_pix_chave = models.CharField(
        "Stone · Chave Pix", max_length=200, blank=True,
        help_text="Chave Pix do recebedor, usada na geração do QR Code.",
    )
    stone_base_url_sandbox = models.URLField(
        "Stone · URL base (sandbox)",
        default="https://sandbox-api.stone.com.br",
        blank=True,
    )
    stone_base_url_producao = models.URLField(
        "Stone · URL base (produção)", default="https://api.stone.com.br", blank=True
    )

    # ------------------------------------------------------------------
    # CREDENCIAIS CIELO — API e-Commerce 3.0
    # A Cielo não usa OAuth: autentica por dois cabeçalhos em toda chamada,
    # MerchantId e MerchantKey. E separa os endereços: um host recebe o que
    # muda dinheiro (autorizar, capturar, cancelar) e outro só responde
    # consulta. Por isso são dois pares de URL, não um.
    # ------------------------------------------------------------------
    cielo_merchant_id = models.CharField(
        "Cielo · MerchantId", max_length=120, blank=True,
        help_text="Identificador da loja na Cielo (formato GUID).",
    )
    cielo_merchant_key = models.CharField(
        "Cielo · MerchantKey", max_length=300, blank=True,
        help_text="Chave de autenticação. Vai no cabeçalho de toda requisição.",
    )
    cielo_base_url_sandbox = models.URLField(
        "Cielo · URL de transação (sandbox)",
        default="https://apisandbox.cieloecommerce.cielo.com.br", blank=True,
    )
    cielo_base_url_producao = models.URLField(
        "Cielo · URL de transação (produção)",
        default="https://api.cieloecommerce.cielo.com.br", blank=True,
    )
    cielo_query_url_sandbox = models.URLField(
        "Cielo · URL de consulta (sandbox)",
        default="https://apiquerysandbox.cieloecommerce.cielo.com.br", blank=True,
    )
    cielo_query_url_producao = models.URLField(
        "Cielo · URL de consulta (produção)",
        default="https://apiquery.cieloecommerce.cielo.com.br", blank=True,
    )

    # ------------------------------------------------------------------
    # CREDENCIAIS PAGAR.ME — API v5
    # A Pagar.me não tem host de teste: `api.pagar.me/core/v5` atende os
    # dois ambientes e quem separa é a chave. Por isso aqui são dois pares
    # de chave em vez de duas URLs, e o campo "ambiente" do provedor
    # escolhe qual par usar.
    # ------------------------------------------------------------------
    pagarme_account_id = models.CharField(
        "Pagar.me · ID da conta", max_length=120, blank=True,
        help_text="Começa com acc_. Aparece no painel, em Configurações.",
    )
    pagarme_secret_key_sandbox = models.CharField(
        "Pagar.me · Chave secreta (teste)", max_length=300, blank=True,
        help_text="Chave de teste. Não gera cobrança real.",
    )
    pagarme_secret_key_producao = models.CharField(
        "Pagar.me · Chave secreta (produção)", max_length=300, blank=True,
        help_text="Cobra de verdade. Nunca exibida no site.",
    )
    pagarme_public_key_sandbox = models.CharField(
        "Pagar.me · Chave pública (teste)", max_length=300, blank=True,
    )
    pagarme_public_key_producao = models.CharField(
        "Pagar.me · Chave pública (produção)", max_length=300, blank=True,
        help_text="Usada para cifrar o cartão no navegador. Pode ser pública.",
    )
    pagarme_webhook_usuario = models.CharField(
        "Pagar.me · Usuário do webhook", max_length=120, blank=True,
        help_text="Opcional. Se preenchido, a loja recusa notificação sem este Basic.",
    )
    pagarme_webhook_senha = models.CharField(
        "Pagar.me · Senha do webhook", max_length=200, blank=True,
    )
    pagarme_base_url = models.URLField(
        "Pagar.me · URL da API", default="https://api.pagar.me/core/v5", blank=True,
        help_text="Mesma URL para teste e produção — quem separa é a chave.",
    )

    # ------------------------------------------------------------------
    # PIX PELO SANTANDER — API Pix no padrão do Banco Central
    # Autentica por OAuth (client_id + client_secret) e, além disso, por
    # certificado digital (mTLS): sem o certificado da empresa o banco nem
    # abre a conexão. O certificado e a chave ficam aqui, no banco, nunca no
    # repositório.
    # ------------------------------------------------------------------
    santander_client_id = models.CharField(
        "Santander · Client ID", max_length=200, blank=True,
        help_text="Gerado no Portal do Desenvolvedor Santander, na aplicação do Pix.",
    )
    santander_client_secret = models.CharField(
        "Santander · Client Secret", max_length=300, blank=True,
        help_text="Segredo da aplicação. Nunca aparece no site.",
    )
    santander_certificado = models.TextField(
        "Santander · Certificado (PEM)", blank=True,
        help_text="Certificado digital da empresa, em texto (-----BEGIN CERTIFICATE-----).",
    )
    santander_chave_privada = models.TextField(
        "Santander · Chave privada do certificado (PEM)", blank=True,
        help_text="Chave do certificado em texto (arquivo .pem), sem senha.",
    )
    santander_pix_chave = models.CharField(
        "Santander · Chave Pix", max_length=120, blank=True,
        help_text="Chave Pix cadastrada na conta Santander da loja (CNPJ, e-mail, telefone ou aleatória).",
    )
    santander_token_url_sandbox = models.URLField(
        "Santander · URL do token (homologação)", max_length=300, blank=True,
        default="https://trust-pix-h.santander.com.br/oauth/token?grant_type=client_credentials",
    )
    santander_token_url_producao = models.URLField(
        "Santander · URL do token (produção)", max_length=300, blank=True,
        default="https://trust-pix.santander.com.br/oauth/token?grant_type=client_credentials",
    )
    santander_base_url_sandbox = models.URLField(
        "Santander · URL da API Pix (homologação)", max_length=300, blank=True,
        default="https://trust-pix-h.santander.com.br/api/v1",
    )
    santander_base_url_producao = models.URLField(
        "Santander · URL da API Pix (produção)", max_length=300, blank=True,
        default="https://trust-pix.santander.com.br/api/v1",
    )
    santander_webhook_token = models.CharField(
        "Santander · código do endereço de aviso", max_length=64, blank=True,
        help_text="Parte secreta do endereço que o banco chama ao receber um Pix.",
    )
    santander_webhook_cadastrado_em = models.DateTimeField(null=True, blank=True)

    # cache do token OAuth — preenchido pelo driver, não editar à mão
    access_token = models.TextField(blank=True, editable=False)
    access_token_expira_em = models.DateTimeField(null=True, blank=True, editable=False)

    # ------------------------------------------------------------------
    # CAPACIDADES E COMPORTAMENTO
    # ------------------------------------------------------------------
    aceita_cartao = models.BooleanField("aceita cartão de crédito", default=True)
    aceita_pix = models.BooleanField(default=True)
    aceita_boleto = models.BooleanField(default=False)

    parcelas_maximas = models.PositiveIntegerField(default=12)
    parcelas_sem_juros = models.PositiveIntegerField(default=3)
    valor_minimo_parcela = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("30.00")
    )
    faixas_parcelas = models.CharField(
        "parcelas por valor da compra", max_length=120, blank=True,
        help_text="Ex.: 50=2, 250=3 — a partir de R$ 50 até 2x; a partir de R$ 250 "
                  "até 3x; abaixo de R$ 50, só à vista. Vazio = usa o valor mínimo "
                  "da parcela.",
    )

    captura_automatica = models.BooleanField(
        default=True,
        help_text="Se desmarcado, a loja apenas autoriza e captura após a aprovação do lojista.",
    )
    soft_descriptor = models.CharField(
        max_length=22, default="AGROCAMPO",
        help_text="Texto exibido na fatura do cartão (máx. 22 caracteres).",
    )
    pix_expira_em_minutos = models.PositiveIntegerField(default=30)
    timeout_segundos = models.PositiveIntegerField(default=30)

    class Meta:
        ordering = ["-padrao", "nome"]
        verbose_name = "provedor de pagamento"
        verbose_name_plural = "provedores de pagamento"

    def __str__(self):
        return f"{self.nome} ({self.get_ambiente_display()})"

    def save(self, *args, **kwargs):
        # o endereço de aviso do Santander leva um código secreto: sem ele,
        # qualquer um que adivinhasse a URL poderia bater na porta
        if self.driver == self.Driver.SANTANDER:
            if not self.santander_webhook_token:
                self.santander_webhook_token = secrets.token_urlsafe(24)
            # só Pix: não pode virar o provedor do checkout inteiro
            self.padrao = False
        super().save(*args, **kwargs)
        if self.padrao:
            ProvedorPagamento.objects.exclude(pk=self.pk).update(padrao=False)

    @classmethod
    def ativo_padrao(cls):
        """Provedor usado pelo checkout. Cria um simulado se não houver nenhum."""
        provedor = cls.objects.filter(ativo=True, padrao=True).first()
        if provedor:
            return provedor
        # o Santander só recebe Pix: nunca pode virar o caixa do cartão
        provedor = cls.objects.filter(ativo=True).exclude(driver=cls.Driver.SANTANDER).first()
        if provedor:
            return provedor
        return cls.objects.create(
            nome="Stone", driver=cls.Driver.SIMULADO, padrao=True, ativo=True
        )

    @classmethod
    def santander(cls):
        """O provedor do Pix pelo Santander. Criado desligado na 1ª vez."""
        provedor = cls.objects.filter(driver=cls.Driver.SANTANDER).first()
        if provedor:
            return provedor
        return cls.objects.create(
            nome="Santander (Pix)", driver=cls.Driver.SANTANDER, ativo=False,
            padrao=False, aceita_cartao=False, aceita_pix=True, aceita_boleto=False,
        )

    @classmethod
    def para_pix(cls):
        """Quem gera o Pix: o Santander quando ligado e completo; senão o padrão."""
        santander = cls.objects.filter(driver=cls.Driver.SANTANDER, ativo=True).first()
        if santander and santander.credenciais_completas:
            return santander
        return cls.ativo_padrao()

    @property
    def santander_base_url(self):
        return (
            self.santander_base_url_producao
            if self.ambiente == self.Ambiente.PRODUCAO
            else self.santander_base_url_sandbox
        ).rstrip("/")

    @property
    def santander_token_url(self):
        return (
            self.santander_token_url_producao
            if self.ambiente == self.Ambiente.PRODUCAO
            else self.santander_token_url_sandbox
        )

    @property
    def santander_faltando(self):
        """O que ainda falta para o Pix do Santander funcionar (rótulos simples)."""
        campos = (
            ("santander_client_id", "Client ID"),
            ("santander_client_secret", "Client Secret"),
            ("santander_certificado", "certificado digital"),
            ("santander_chave_privada", "chave do certificado"),
            ("santander_pix_chave", "chave Pix"),
        )
        return [rotulo for campo, rotulo in campos if not (getattr(self, campo) or "").strip()]

    @property
    def base_url(self):
        return (
            self.stone_base_url_producao
            if self.ambiente == self.Ambiente.PRODUCAO
            else self.stone_base_url_sandbox
        )

    @property
    def pagarme_secret_key(self):
        """A chave do ambiente escolhido. É ela que cobra — ou não."""
        return (
            self.pagarme_secret_key_producao
            if self.ambiente == self.Ambiente.PRODUCAO
            else self.pagarme_secret_key_sandbox
        )

    @property
    def pagarme_public_key(self):
        return (
            self.pagarme_public_key_producao
            if self.ambiente == self.Ambiente.PRODUCAO
            else self.pagarme_public_key_sandbox
        )

    @property
    def cielo_url(self):
        """Host que recebe autorização, captura e cancelamento."""
        return (
            self.cielo_base_url_producao
            if self.ambiente == self.Ambiente.PRODUCAO
            else self.cielo_base_url_sandbox
        )

    @property
    def cielo_url_consulta(self):
        """Host só de leitura — a Cielo separa os dois de propósito."""
        return (
            self.cielo_query_url_producao
            if self.ambiente == self.Ambiente.PRODUCAO
            else self.cielo_query_url_sandbox
        )

    @property
    def credenciais_completas(self):
        """True quando há o mínimo para falar com o adquirente escolhido.

        Sem isso a loja cai no driver simulado: é melhor o checkout seguir
        fingindo do que quebrar na frente do cliente por falta de cadastro.
        """
        if self.driver == self.Driver.PAGARME:
            # só a chave secreta cobra; a pública e o id da conta são para
            # o navegador e para o suporte
            return bool(self.pagarme_secret_key)
        if self.driver == self.Driver.CIELO:
            return bool(self.cielo_merchant_id and self.cielo_merchant_key)
        if self.driver == self.Driver.SANTANDER:
            return not self.santander_faltando
        return bool(self.stone_api_key and self.stone_merchant_id)

    @property
    def token_valido(self):
        return bool(
            self.access_token
            and self.access_token_expira_em
            and self.access_token_expira_em > timezone.now()
        )

    def metodos_disponiveis(self):
        metodos = []
        if self.aceita_cartao:
            metodos.append(Pagamento.Metodo.CARTAO)
        if self.aceita_pix:
            metodos.append(Pagamento.Metodo.PIX)
        if self.aceita_boleto:
            metodos.append(Pagamento.Metodo.BOLETO)
        return metodos

    def faixas(self) -> list[tuple[Decimal, int]]:
        """ "50=2, 250=3" → [(50, 2), (250, 3)]; o que não entende, ignora."""
        import re

        faixas = []
        for valor, vezes in re.findall(r"(\d+(?:[.,]\d{1,2})?)\s*[=:]\s*(\d+)",
                                       self.faixas_parcelas or ""):
            faixas.append((Decimal(valor.replace(",", ".")), int(vezes)))
        return sorted(faixas)

    def maximo_parcelas(self, total: Decimal) -> int:
        faixas = self.faixas()
        if not faixas:
            return self.parcelas_maximas
        vezes = max([n for limite, n in faixas if total >= limite] or [1])
        return max(1, min(vezes, self.parcelas_maximas))

    @property
    def resumo_parcelas(self) -> str:
        """O texto da vitrine: "Até 3x sem juros a partir de R$ 250"."""
        faixas = self.faixas()
        maior = min(self.parcelas_sem_juros, self.parcelas_maximas)
        if not faixas:
            return f"Até {maior}x sem juros"
        limite, vezes = max(faixas, key=lambda f: (min(f[1], self.parcelas_maximas), -f[0]))
        vezes = min(vezes, self.parcelas_maximas)
        juros = " sem juros" if vezes <= self.parcelas_sem_juros else ""
        return f"Até {vezes}x{juros} a partir de R$ {limite:.0f}"

    def parcelas_disponiveis(self, total: Decimal):
        """Opções de parcelamento válidas para um total, respeitando o mínimo
        (ou as faixas por valor da compra, quando a loja definiu)."""
        opcoes = []
        maximo = self.maximo_parcelas(total)
        por_faixa = bool(self.faixas())
        for n in range(1, maximo + 1):
            valor = (total / n).quantize(Decimal("0.01"))
            if n > 1 and not por_faixa and valor < self.valor_minimo_parcela:
                break
            opcoes.append(
                {"parcelas": n, "valor": valor, "sem_juros": n <= self.parcelas_sem_juros}
            )
        return opcoes


class Pagamento(TimeStampedModel):
    """Intenção de pagamento de um pedido."""

    class Metodo(models.TextChoices):
        CARTAO = "cartao", "Cartão de crédito"
        PIX = "pix", "Pix"
        BOLETO = "boleto", "Boleto"

    class Status(models.TextChoices):
        PENDENTE = "pendente", "Aguardando pagamento"
        PROCESSANDO = "processando", "Processando"
        AUTORIZADO = "autorizado", "Autorizado (não capturado)"
        PAGO = "pago", "Pago"
        RECUSADO = "recusado", "Recusado"
        CANCELADO = "cancelado", "Cancelado"
        ESTORNADO = "estornado", "Estornado"
        ESTORNO_PARCIAL = "estorno_parcial", "Estornado parcialmente"

    STATUS_FINAIS = {Status.PAGO, Status.RECUSADO, Status.CANCELADO, Status.ESTORNADO}

    pedido = models.ForeignKey(
        "orders.Pedido", on_delete=models.CASCADE, related_name="pagamentos"
    )
    provedor = models.ForeignKey(
        ProvedorPagamento, on_delete=models.PROTECT, related_name="pagamentos"
    )

    metodo = models.CharField(max_length=20, choices=Metodo.choices)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDENTE)

    valor = models.DecimalField(max_digits=10, decimal_places=2)
    valor_capturado = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    valor_estornado = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    parcelas = models.PositiveIntegerField(default=1)

    # ------------------------- identificadores devolvidos pela Stone -----
    referencia_externa = models.CharField(
        "ID na Stone", max_length=120, blank=True, db_index=True,
        help_text="charge_id / transaction_id retornado pelo adquirente.",
    )
    codigo_autorizacao = models.CharField(max_length=60, blank=True)
    nsu = models.CharField("NSU", max_length=60, blank=True)
    tid = models.CharField("TID", max_length=60, blank=True)
    bandeira = models.CharField(max_length=30, blank=True)
    ultimos_digitos = models.CharField(max_length=4, blank=True)

    # --------------------------------------------------------------- Pix
    pix_qrcode = models.TextField(blank=True, help_text="Payload copia-e-cola (BR Code).")
    pix_qrcode_imagem = models.URLField(blank=True, max_length=500)
    pix_expira_em = models.DateTimeField(null=True, blank=True)
    pix_e2e_id = models.CharField("Pix EndToEndId", max_length=60, blank=True)

    # ------------------------------------------------------------ boleto
    boleto_url = models.URLField(blank=True, max_length=500)
    boleto_linha_digitavel = models.CharField(max_length=60, blank=True)
    boleto_vencimento = models.DateField(null=True, blank=True)

    # --------------------------------------------------------- resultado
    mensagem = models.CharField(max_length=250, blank=True)
    codigo_retorno = models.CharField(max_length=40, blank=True)
    pago_em = models.DateTimeField(null=True, blank=True)

    idempotency_key = models.CharField(max_length=64, blank=True, db_index=True)

    class Meta:
        ordering = ["-criado_em"]
        verbose_name = "pagamento"
        verbose_name_plural = "pagamentos"
        indexes = [models.Index(fields=["status", "metodo"])]

    def __str__(self):
        return f"{self.get_metodo_display()} · {self.valor} · {self.get_status_display()}"

    @property
    def liquidado(self):
        return self.status == self.Status.PAGO

    @property
    def ja_confirmado(self):
        """Já foi pago alguma vez — com ou sem devolução depois.

        Depois de um estorno parcial a Cielo continua dizendo "pago"; sem
        esta guarda o site confirmava o pedido de novo, repetia os avisos e
        apagava o "estornado parcialmente" (PED-26652634, 29/12/2026).
        """
        return self.status in {self.Status.PAGO, self.Status.ESTORNO_PARCIAL,
                               self.Status.ESTORNADO} or bool(self.valor_estornado)

    @property
    def valor_estornavel(self) -> Decimal:
        return (self.valor_capturado or self.valor) - self.valor_estornado

    @property
    def pix_expirado(self):
        return bool(self.pix_expira_em and self.pix_expira_em < timezone.now())

    def marcar_pago(self, referencia="", mensagem=""):
        self.status = self.Status.PAGO
        self.valor_capturado = self.valor
        self.pago_em = timezone.now()
        if referencia:
            self.referencia_externa = referencia
        if mensagem:
            self.mensagem = mensagem
        self.save(
            update_fields=[
                "status", "valor_capturado", "pago_em",
                "referencia_externa", "mensagem", "atualizado_em",
            ]
        )

    def marcar_recusado(self, mensagem="", codigo=""):
        self.status = self.Status.RECUSADO
        self.mensagem = mensagem or "Pagamento recusado pelo emissor."
        self.codigo_retorno = codigo
        self.save(
            update_fields=["status", "mensagem", "codigo_retorno", "atualizado_em"]
        )

    def registrar_estorno(self, valor: Decimal):
        self.valor_estornado = (self.valor_estornado or Decimal("0")) + valor
        self.status = (
            self.Status.ESTORNADO
            if self.valor_estornado >= (self.valor_capturado or self.valor)
            else self.Status.ESTORNO_PARCIAL
        )
        self.save(update_fields=["valor_estornado", "status", "atualizado_em"])


class TransacaoPagamento(TimeStampedModel):
    """Registro bruto de cada chamada ao adquirente — trilha de auditoria."""

    class Operacao(models.TextChoices):
        AUTORIZACAO = "autorizacao", "Autorização"
        CAPTURA = "captura", "Captura"
        CONSULTA = "consulta", "Consulta"
        ESTORNO = "estorno", "Estorno"
        CANCELAMENTO = "cancelamento", "Cancelamento"
        TOKENIZACAO = "tokenizacao", "Tokenização de cartão"
        RECORRENCIA = "recorrencia", "Cobrança recorrente"

    pagamento = models.ForeignKey(
        Pagamento, on_delete=models.CASCADE, related_name="transacoes"
    )
    operacao = models.CharField(max_length=20, choices=Operacao.choices)
    sucesso = models.BooleanField(default=False)
    http_status = models.PositiveIntegerField(null=True, blank=True)
    endpoint = models.CharField(max_length=250, blank=True)
    requisicao = models.JSONField(default=dict, blank=True)
    resposta = models.JSONField(default=dict, blank=True)
    duracao_ms = models.PositiveIntegerField(null=True, blank=True)
    erro = models.TextField(blank=True)

    class Meta:
        ordering = ["-criado_em"]
        verbose_name = "transação com o adquirente"
        verbose_name_plural = "transações com o adquirente"

    def __str__(self):
        return f"{self.get_operacao_display()} · {'ok' if self.sucesso else 'falha'}"


class EventoWebhook(TimeStampedModel):
    """Notificação recebida da Stone. Guardada antes de ser processada."""

    provedor = models.ForeignKey(
        ProvedorPagamento, on_delete=models.CASCADE, related_name="webhooks", null=True, blank=True
    )
    tipo = models.CharField(max_length=80, blank=True)
    referencia_externa = models.CharField(max_length=120, blank=True, db_index=True)
    assinatura = models.CharField(max_length=300, blank=True)
    assinatura_valida = models.BooleanField(default=False)
    payload = models.JSONField(default=dict)
    processado = models.BooleanField(default=False)
    processado_em = models.DateTimeField(null=True, blank=True)
    erro = models.TextField(blank=True)

    class Meta:
        ordering = ["-criado_em"]
        verbose_name = "evento de webhook"
        verbose_name_plural = "eventos de webhook"

    def __str__(self):
        return f"{self.tipo or 'evento'} · {self.referencia_externa}"


class Estorno(TimeStampedModel):
    class Status(models.TextChoices):
        SOLICITADO = "solicitado", "Solicitado"
        PROCESSANDO = "processando", "Processando"
        CONCLUIDO = "concluido", "Concluído"
        FALHOU = "falhou", "Falhou"
        RECUSADO = "recusado", "Recusado pela loja"

    class Motivo(models.TextChoices):
        SEM_ESTOQUE = "sem_estoque", "Produto sem estoque"
        PEDIDO_RECUSADO = "pedido_recusado", "Pedido recusado pelo lojista"
        DESISTENCIA = "desistencia", "Desistência do cliente"
        DUPLICIDADE = "duplicidade", "Cobrança em duplicidade"
        ATRASO = "atraso", "Demora na entrega"
        PRODUTO_ERRADO = "produto_errado", "Produto errado ou com defeito"
        OUTRO = "outro", "Outro"

    MOTIVOS_DO_CLIENTE = (
        Motivo.DESISTENCIA, Motivo.ATRASO, Motivo.PRODUTO_ERRADO,
        Motivo.DUPLICIDADE, Motivo.OUTRO,
    )

    pagamento = models.ForeignKey(Pagamento, on_delete=models.CASCADE, related_name="estornos")
    valor = models.DecimalField(max_digits=10, decimal_places=2)
    motivo = models.CharField(max_length=30, choices=Motivo.choices, default=Motivo.OUTRO)
    observacao = models.CharField(max_length=250, blank=True)
    # o que a loja respondeu ao recusar — o cliente lê isto no pedido
    resposta_loja = models.CharField("resposta da loja", max_length=250, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SOLICITADO)
    referencia_externa = models.CharField(max_length=120, blank=True)
    solicitado_por = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="estornos_solicitados",
    )
    concluido_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-criado_em"]
        verbose_name = "estorno"
        verbose_name_plural = "estornos"

    def __str__(self):
        return f"Estorno de {self.valor} · {self.get_status_display()}"


class CartaoTokenizado(TimeStampedModel):
    """Cartão salvo na Stone (apenas o token trafega/persiste aqui).

    Nenhum dado sensível (PAN completo, CVV) é gravado no banco da loja —
    a tokenização acontece no adquirente e guardamos só a referência.
    """

    usuario = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="cartoes"
    )
    provedor = models.ForeignKey(
        ProvedorPagamento, on_delete=models.CASCADE, related_name="cartoes"
    )
    token = models.CharField(max_length=250, help_text="Token/card_id devolvido pela Stone.")
    bandeira = models.CharField(max_length=30, blank=True)
    ultimos_digitos = models.CharField(max_length=4)
    nome_impresso = models.CharField(max_length=120, blank=True)
    validade_mes = models.PositiveSmallIntegerField()
    validade_ano = models.PositiveSmallIntegerField()
    padrao = models.BooleanField(default=False)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["-padrao", "-criado_em"]
        verbose_name = "cartão tokenizado"
        verbose_name_plural = "cartões tokenizados"

    def __str__(self):
        return f"{self.bandeira} •••• {self.ultimos_digitos}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.padrao:
            CartaoTokenizado.objects.filter(usuario=self.usuario).exclude(pk=self.pk).update(
                padrao=False
            )
