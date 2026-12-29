"""Modelos-base reutilizaveis e conteudo institucional da loja."""
import datetime
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import (
    FileExtensionValidator,
    MaxValueValidator,
    MinValueValidator,
)
from django.db import models
from django.urls import reverse
from django.utils.text import slugify


class TimeStampedModel(models.Model):
    criado_em = models.DateTimeField("criado em", auto_now_add=True)
    atualizado_em = models.DateTimeField("atualizado em", auto_now=True)

    class Meta:
        abstract = True


class SluggedModel(models.Model):
    """Gera slug a partir de `slug_source` quando nao informado."""

    slug_source = "nome"

    nome = models.CharField("nome", max_length=180)
    slug = models.SlugField("slug", max_length=200, unique=True, blank=True)

    class Meta:
        abstract = True

    def __str__(self):
        return self.nome

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(getattr(self, self.slug_source) or "")[:190] or "item"
            candidato, i = base, 2
            Model = type(self)
            while Model.objects.filter(slug=candidato).exclude(pk=self.pk).exists():
                sufixo = f"-{i}"
                candidato = f"{base[: 190 - len(sufixo)]}{sufixo}"
                i += 1
            self.slug = candidato
        super().save(*args, **kwargs)


class PublicadoQuerySet(models.QuerySet):
    def publicados(self):
        return self.filter(publicado=True)


class SiteConfig(TimeStampedModel):
    """Configuracao editavel da loja (singleton, pk=1)."""

    nome_loja = models.CharField(max_length=120, default="Veterinária AgroCampo")
    chamada = models.CharField(
        max_length=200,
        default="Tudo para o campo e para quem você ama cuidar.",
        help_text="Frase principal exibida no hero da home.",
    )
    descricao = models.TextField(
        default=(
            "Ração, suplementos e equipamentos rurais com entrega rápida — e "
            "assinatura recorrente para nunca faltar o essencial."
        )
    )
    logo = models.ImageField(upload_to="site/", blank=True)
    logo_claro = models.ImageField(
        upload_to="site/", blank=True, help_text="Versão para fundos escuros."
    )
    favicon = models.ImageField(upload_to="site/", blank=True)

    imagem_capa = models.ImageField(
        "imagem de capa",
        upload_to="site/",
        blank=True,
        help_text=(
            "Figura recortada exibida no banner da home. Use PNG com fundo "
            "transparente. Vale como padrão quando o banner não tem imagem própria."
        ),
    )

    # ------------------------------------------------------------- topo
    topbar_mensagem = models.CharField(
        "mensagem da faixa do topo",
        max_length=120,
        blank=True,
        default="Frete facilitado para toda a zona rural",
        help_text="Texto em destaque na barra escura acima do cabeçalho. Vazio esconde a barra.",
    )
    topbar_icone = models.CharField(
        "emoji da faixa do topo", max_length=8, blank=True, default="🚚"
    )
    topbar_link_texto = models.CharField(
        max_length=40, blank=True, default="Rastrear meu pedido"
    )
    topbar_link_url = models.CharField(max_length=200, blank=True, default="/pedidos/")

    telefone = models.CharField(max_length=40, blank=True)
    whatsapp = models.CharField(
        max_length=40, blank=True, help_text="Só números com DDI, ex.: 5575900000000"
    )
    email_contato = models.EmailField(blank=True)
    endereco = models.CharField(max_length=250, blank=True)
    cidade_uf = models.CharField("cidade / UF", max_length=90, blank=True)
    cep = models.CharField("CEP", max_length=9, blank=True)
    cnpj = models.CharField(max_length=20, blank=True)
    razao_social = models.CharField(
        "razão social", max_length=160, blank=True,
        help_text="Como está no cartão CNPJ da Receita. Aparece no rodapé, junto ao CNPJ.",
    )
    horario_atendimento = models.CharField(
        max_length=160,
        blank=True,
        default="Seg a sex, 8h às 18h · Sáb, 8h às 12h",
    )

    instagram = models.URLField(blank=True)
    # ------------------------------------------- seção do Instagram na home
    instagram_usuario = models.CharField(
        "@ do Instagram", max_length=60, blank=True,
        help_text="Só o nome, sem @. Usado no botão “Seguir no Instagram”.",
    )
    instagram_secao_ativa = models.BooleanField(
        "mostrar os vídeos do Instagram na home", default=True,
    )
    instagram_token = models.CharField(
        "token da Graph API", max_length=400, blank=True,
        help_text="Opcional. Com ele a loja busca os reels sozinha; sem ele, "
                  "valem os vídeos cadastrados à mão.",
    )
    instagram_conta_id = models.CharField(
        "ID da conta comercial", max_length=60, blank=True,
    )
    facebook = models.URLField(blank=True)
    youtube = models.URLField(blank=True)

    rodape_sobre = models.TextField(
        "texto do rodapé",
        blank=True,
        help_text="Se vazio, usa a descrição da loja.",
    )

    ano_fundacao = models.PositiveIntegerField(
        "ano de fundação",
        default=2012,
        help_text="Conforme o CNPJ. O site calcula os anos de mercado a partir daqui.",
    )
    logo_altura = models.PositiveIntegerField(
        "altura da logo (px)",
        default=64,
        validators=[MinValueValidator(24), MaxValueValidator(120)],
        help_text="No celular ela encolhe sozinha. Entre 24 e 120.",
    )

    # ------------------------------------------------------ estilo da home
    # Dois desenhos convivem para o lojista poder voltar sem deploy:
    # "classico" é o original (hero com texto grande sobre vermelho);
    # "vitrine" segue a estrutura de lojas como a Terra dos Pássaros —
    # barra superior fixa, menu escuro, carrossel de imagens, seções com
    # título + linha + "ver todos".
    class LayoutHome(models.TextChoices):
        VITRINE = "vitrine", "Vitrine (carrossel de imagens, menu escuro)"
        CLASSICO = "classico", "Clássico (hero com texto sobre vermelho)"

    layout_home = models.CharField(
        "estilo da home",
        max_length=12, choices=LayoutHome.choices, default=LayoutHome.VITRINE,
        help_text="Trocar aqui muda o cabeçalho e a ordem dos blocos da home na hora.",
    )

    # -------------------------------------------------------------- capa
    # Dois blocos podem abrir a home: o carrossel de slides (cartazes com
    # link) e a apresentação (vídeo/foto grande). O lojista liga um, outro
    # ou os dois. Por padrão só o carrossel.
    capa_slides_ativa = models.BooleanField(
        "mostrar o carrossel de slides", default=True,
    )
    capa_apresentacao_ativa = models.BooleanField(
        "mostrar o banner de apresentação (vídeo/foto)", default=False,
        help_text="O bloco grande de vídeo. Desligado, o carrossel abre a home sozinho.",
    )

    banners_padronizar = models.BooleanField(
        "padronizar tamanho (modo faixa)", default=True,
        help_text="Sim (padrão): todos os banners entram na mesma moldura, do "
                  "mesmo tamanho — o carrossel não muda de altura a cada slide. "
                  "Não: cada arte sai no próprio tamanho, e a altura varia "
                  "conforme a peça. A escolha abaixo decide se a arte preenche "
                  "a moldura ou aparece inteira.",
    )
    banners_ajuste = models.CharField(
        "como a arte ocupa a moldura", max_length=10, default="preencher",
        choices=[
            ("preencher", "Preencher a moldura (pode cortar as bordas da arte)"),
            ("inteira", "Mostrar a arte inteira (pode sobrar fundo nas laterais)"),
        ],
        help_text="Preencher deixa o banner sem sobra de fundo, que é como a "
                  "maioria das lojas usa. Mostrar inteira serve a cartaz com "
                  "preço escrito perto da borda, que não pode ser cortado.",
    )
    banners_formato = models.CharField(
        "tamanho da faixa", max_length=10, default="16/5",
        choices=[("16/5", "Faixa — 1600 × 500 px (recomendado)"),
                 ("16/9", "Paisagem — 1600 × 900 px"),
                 ("2/1", "Intermediário — 1600 × 800 px")],
        help_text="Medidas sugeridas para criar a arte. A faixa se adapta à largura do computador e do celular.",
    )

    # ---------------------------------------------- ordem das seções da home
    # Chaves separadas por vírgula, na ordem em que os blocos aparecem. O
    # painel edita com setas; quem faltar aqui entra no fim, quem não existir
    # é ignorado — assim uma seção nova nunca some por causa de config velha.
    home_ordem = models.CharField(
        "ordem das seções da home", max_length=400, blank=True,
        default="sucessos,linhas,especies,categorias,faixas,oferta,"
                "promocoes,destaques,lancamentos,assinatura,porque,faixa_banner,"
                "instagram,newsletter,marcas,blog",
    )

    # ------------------------------------------------------- entrega
    entrega_a_partir_de = models.TimeField(
        "entregas a partir de",
        null=True, blank=True,
        help_text="Horário padrão. Cada cidade pode ter o seu.",
    )
    entrega_hora_limite = models.TimeField(
        "pedidos até (hora de corte)",
        null=True, blank=True, default=datetime.time(14, 0),
        help_text=(
            "Pedido pago depois desta hora conta como do dia seguinte. "
            "Vazio: o dia do pedido conta inteiro."
        ),
    )
    aviso_entrega = models.TextField(
        "aviso geral de entrega",
        blank=True,
        help_text="Aparece no carrinho e no checkout.",
    )

    # -------------------------------------------------- balão do WhatsApp
    # Interruptor geral (pedido de 27/11/2026): com ele desligado, nenhum
    # botão ou link de WhatsApp aparece para o cliente — o contato com a loja
    # passa a ser o chat do site (Silvinha + atendentes). Religar devolve
    # tudo como era, sem mexer em número nem mensagem.
    whatsapp_contato_ativo = models.BooleanField(
        "mostrar o WhatsApp para os clientes", default=False,
        help_text=(
            "Desligado, os botões e links de WhatsApp somem do site e o cliente "
            "fala com a loja pelo chat (Silvinha e atendentes)."
        ),
    )
    whatsapp_flutuante = models.BooleanField(
        "botão flutuante do WhatsApp", default=True
    )
    whatsapp_mensagem = models.CharField(
        max_length=200,
        blank=True,
        default="Olá! Vim pelo site e gostaria de tirar uma dúvida.",
        help_text="Texto já preenchido quando o cliente abre a conversa.",
    )
    # aviso ao entrar no site (29/12/2026): catálogo ainda sendo completado
    aviso_entrada_ativo = models.BooleanField("mostrar aviso ao entrar no site", default=True)
    aviso_entrada_titulo = models.CharField(
        "título do aviso", max_length=80, blank=True, default="Nossa loja está crescendo!",
    )
    aviso_entrada_texto = models.TextField(
        "texto do aviso", blank=True,
        default=(
            "Estamos colocando os produtos no site aos poucos — a loja recebe "
            "novidades todos os dias. Se não encontrar o que procura, fale com a "
            "gente pelo WhatsApp: a gente confere e separa para você."
        ),
        help_text="Aparece uma vez por dia para cada visitante. Mudou o texto, aparece de novo para todos.",
    )


    # ------------------------------------ WhatsApp automático (WhatsApp Web)
    # Interruptor do envio automático de avisos de pedido pelo serviço
    # `whatsapp` do compose (whatsapp-web.js). O endereço e o token do
    # serviço vêm do ambiente, porque são infraestrutura; aqui fica só a
    # decisão do lojista de ligar ou não.
    whatsapp_auto_ativo = models.BooleanField(
        "enviar avisos de pedido pelo WhatsApp automaticamente",
        default=False,
        help_text=(
            "Usa uma sessão do WhatsApp Web controlada pelo servidor. Esse "
            "formato não é oficial e o número pode ser banido pelo WhatsApp."
        ),
    )

    # ------------------------------------------ assistente virtual (Silvinha)
    assistente_ativo = models.BooleanField("assistente virtual ligada", default=False)
    assistente_nome = models.CharField(
        "nome da assistente", max_length=40, default="Silvinha"
    )
    assistente_imagem = models.ImageField(
        "foto / avatar", upload_to="site/", blank=True,
        help_text="Quadrada, de preferência. Sem imagem aparece a inicial do nome.",
    )
    assistente_boas_vindas = models.CharField(
        "primeira mensagem", max_length=200, blank=True,
        default="Oi! Eu sou a Silvinha, da AgroCampo. Posso ajudar a escolher um produto ou tirar dúvida sobre entrega?",
    )
    assistente_instrucoes = models.TextField(
        "orientações extras", blank=True,
        help_text=(
            "O que ela deve saber ou evitar. Ex.: 'não prometa prazo para "
            "cidades fora da lista', 'sugira ração Golden para cães adultos'."
        ),
    )
    gemini_api_key = models.CharField(
        "Gemini · chave da API", max_length=200, blank=True,
        help_text="aistudio.google.com › Get API key. Fica só no servidor.",
    )
    gemini_modelo = models.CharField(
        "Gemini · modelo", max_length=60, default="gemini-3.6-flash", blank=True,
    )
    # Aparições da Silvinha pela loja. As imagens ficam em static/img/silvinha/
    # (geradas por tools/silvinha); aqui o lojista liga, desliga e escreve
    # o que ela diz no balão — texto em imagem gerada não dá para trocar.
    silvinha_espiar = models.BooleanField(
        "balão de convite ao lado da Silvinha", default=True,
        help_text="Alguns segundos depois de a pessoa começar a rolar a página, o balão aparece ao lado dela, com um X para fechar.",
    )
    silvinha_frase_espiar = models.CharField(
        "frase do balão de convite", max_length=90, blank=True,
        default="Clique em mim para tirar suas dúvidas!",
    )
    silvinha_espiar_segundos = models.PositiveSmallIntegerField(
        "esperar antes do balão (segundos)", default=4,
    )
    silvinha_apontar = models.BooleanField(
        "Silvinha aponta para a primeira vitrine", default=True,
        help_text="Na página inicial, ela se debruça sobre a primeira linha de produtos.",
    )
    silvinha_frase_apontar = models.CharField(
        "frase de quando ela aponta", max_length=90, blank=True,
        default="Os mais vendidos estão aqui!",
    )

    # --------------------------- nomes e vitrines das linhas (histórico)
    # As linhas viraram cadastro (Painel › Conteúdo › Linhas de produto):
    # nome, cor do selo, título e liga/desliga da vitrine ficam em
    # catalog.LinhaProduto. Estes campos saíram de tela, mas seguem no banco
    # guardando o que o lojista tinha configurado — é por eles que a migração
    # volta atrás se precisar.
    linha_ouro_nome = models.CharField(max_length=40, blank=True, default="Super Premium", editable=False)
    linha_prata_nome = models.CharField(max_length=40, blank=True, default="Premium", editable=False)
    linha_bronze_nome = models.CharField(max_length=40, blank=True, default="Especial", editable=False)
    vitrine_ouro_titulo = models.CharField(max_length=60, blank=True, default="Mais vendidos — Super Premium", editable=False)
    vitrine_prata_titulo = models.CharField(max_length=60, blank=True, default="Mais vendidos — Premium", editable=False)
    vitrine_bronze_titulo = models.CharField(max_length=60, blank=True, default="Mais vendidos — Especial", editable=False)
    vitrine_ouro_ativa = models.BooleanField(default=True, editable=False)
    vitrine_prata_ativa = models.BooleanField(default=True, editable=False)
    vitrine_bronze_ativa = models.BooleanField(default=True, editable=False)

    # ------------------------------------------------------------- PWA
    pwa_convite_ativo = models.BooleanField(
        "convidar a instalar o app",
        default=True,
        help_text="Mostra o convite de instalação para quem ainda não instalou.",
    )
    pwa_convite_segundos = models.PositiveIntegerField(
        "esperar antes de convidar (segundos)",
        default=30,
        help_text="Tempo de navegação antes de o convite aparecer.",
    )
    pwa_convite_texto = models.CharField(
        max_length=160,
        blank=True,
        default="Instale o app da AgroCampo e compre em dois toques.",
    )

    # --------------------------------------------- Firebase (notificações push)
    # Espaços reservados: enquanto vazios, o push fica desligado e o site
    # opera normalmente com as notificações in-app.
    firebase_api_key = models.CharField("Firebase · apiKey", max_length=200, blank=True)
    firebase_auth_domain = models.CharField("Firebase · authDomain", max_length=200, blank=True)
    firebase_project_id = models.CharField("Firebase · projectId", max_length=120, blank=True)
    firebase_storage_bucket = models.CharField("Firebase · storageBucket", max_length=200, blank=True)
    firebase_messaging_sender_id = models.CharField(
        "Firebase · messagingSenderId", max_length=80, blank=True
    )
    firebase_app_id = models.CharField("Firebase · appId", max_length=200, blank=True)
    firebase_vapid_key = models.CharField(
        "Firebase · chave VAPID (par de chaves da Web Push)",
        max_length=250,
        blank=True,
        help_text="Console do Firebase › Cloud Messaging › Certificados push da Web.",
    )
    firebase_service_account = models.TextField(
        "Firebase · JSON da conta de serviço",
        blank=True,
        help_text="Credencial do Admin SDK, usada pelo servidor para disparar o push. "
                  "Guardada só no banco e nunca exposta ao navegador.",
    )

    blog_ativo = models.BooleanField(
        "blog ativo",
        default=False,
        help_text="Começa desligado: a loja posta no Instagram, e o blog ficou "
                  "parado. Marque para trazer de volta ao menu, ao rodapé e à "
                  "home — desmarcado, as URLs respondem 404 e os textos ficam "
                  "guardados, sem se perder.",
    )
    frete_valor = models.DecimalField(
        "valor do frete",
        max_digits=10,
        decimal_places=2,
        default=Decimal("24.90"),
        help_text="Cobrado quando o pedido não atinge o mínimo do frete grátis.",
    )
    frete_gratis_acima_de = models.DecimalField(
        "frete grátis acima de",
        max_digits=10,
        decimal_places=2,
        default=199,
        help_text="Deixe 0 para nunca dar frete grátis.",
    )
    pedido_minimo_entrega = models.DecimalField(
        "pedido mínimo para entrega",
        max_digits=10,
        decimal_places=2,
        default=50,
        help_text="Subtotal mínimo para fechar um pedido com entrega. 0 desliga.",
    )
    assinatura_visivel = models.BooleanField(
        "mostrar a assinatura na loja", default=True,
        help_text="Desligado, some do menu, dos cards, do produto e da home. "
                  "As assinaturas já feitas continuam sendo processadas.",
    )
    desconto_assinatura_padrao = models.PositiveIntegerField(
        "desconto padrão da assinatura (%)", default=0,
        help_text="0 desliga o desconto: a assinatura vira só comodidade de entrega.",
    )
    desconto_pix = models.PositiveIntegerField(
        "desconto no Pix (%)",
        default=0,
        help_text=(
            "Abatido do total quando o cliente escolhe Pix. Só prometa o que "
            "for cumprir: o valor aparece no checkout e é cobrado a menos."
        ),
    )

    class Meta:
        verbose_name = "configuração da loja"
        verbose_name_plural = "configuração da loja"

    def __str__(self):
        return self.nome_loja

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def save(self, *args, **kwargs):
        # logo nova: corta a sobra transparente em volta da arte
        from .midia import aparar_margens

        for campo in (self.logo, self.logo_claro):
            if campo and not getattr(campo, "_committed", True):
                aparar_margens(campo)
        super().save(*args, **kwargs)

    @property
    def texto_rodape(self):
        return self.rodape_sobre or self.descricao

    @property
    def endereco_completo(self):
        partes = [p for p in (self.endereco, self.cidade_uf, self.cep) if p]
        return " · ".join(partes)

    @property
    def anos_de_mercado(self):
        """Calculado, nunca digitado: um número fixo envelhece errado."""
        from django.utils import timezone

        return max(0, timezone.localdate().year - self.ano_fundacao)

    @property
    def firebase_configurado(self):
        """True quando dá para inicializar o SDK no navegador."""
        return bool(
            self.firebase_api_key
            and self.firebase_project_id
            and self.firebase_messaging_sender_id
            and self.firebase_app_id
        )

    @property
    def firebase_web_config(self):
        """Config que vai para o cliente. A conta de serviço nunca entra aqui."""
        if not self.firebase_configurado:
            return None
        return {
            "apiKey": self.firebase_api_key,
            "authDomain": self.firebase_auth_domain,
            "projectId": self.firebase_project_id,
            "storageBucket": self.firebase_storage_bucket,
            "messagingSenderId": self.firebase_messaging_sender_id,
            "appId": self.firebase_app_id,
        }

    @property
    def whatsapp_url(self):
        # vazio = nenhum botão de WhatsApp no site (rodapé, balão, páginas)
        if not self.whatsapp_contato_ativo:
            return ""
        numero = "".join(c for c in self.whatsapp if c.isdigit())
        return f"https://wa.me/{numero}" if numero else ""

    @property
    def whatsapp_balao_url(self):
        """Botão flutuante "dúvidas": vale só com número e o balão ligado.

        Independe de `whatsapp_contato_ativo` (29/12/2026): a loja quis o
        botão para dúvidas, mas o resto (frete a combinar, avisos do pedido)
        continua pelo chat do site.
        """
        from urllib.parse import quote

        numero = "".join(c for c in self.whatsapp if c.isdigit())
        if not (self.whatsapp_flutuante and numero):
            return ""
        base = f"https://wa.me/{numero}"
        return f"{base}?text={quote(self.whatsapp_mensagem)}" if self.whatsapp_mensagem else base

    @property
    def whatsapp_url_com_mensagem(self):
        from urllib.parse import quote

        base = self.whatsapp_url
        if not base:
            return ""
        return f"{base}?text={quote(self.whatsapp_mensagem)}" if self.whatsapp_mensagem else base

    # (chave, rótulo no painel) — a ordem aqui é a padrão
    SECOES_HOME = [
        ("sucessos", "Maiores sucessos"),
        ("linhas", "Vitrines das linhas (Premium, Super Premium…)"),
        ("especies", "Navegue pelo seu animal"),
        ("categorias", "Compre por categoria"),
        ("faixas", "Faixas de produtos (banners com fotos)"),
        ("oferta", "Oferta especial do dia"),
        ("promocoes", "Em promoção"),
        ("destaques", "Ofertas em destaque (4 cartazes)"),
        ("lancamentos", "Lançamentos do mês"),
        ("assinatura", "Assinatura"),
        ("porque", "Por que comprar"),
        ("faixa_banner", "Faixa promocional (cartaz entre as seções)"),
        ("instagram", "Instagram da loja (vídeos)"),
        ("blog", "Blog"),
        ("newsletter", "Newsletter"),
        ("marcas", "Nossas marcas"),
    ]

    # as três vitrines fixas deram lugar a uma seção só, que percorre as
    # linhas cadastradas; ordens salvas antes disso continuam valendo
    SECOES_ANTIGAS = {"ouro": "linhas", "prata": "linhas", "bronze": "linhas"}

    def secoes_home(self) -> list[str]:
        """Chaves na ordem escolhida, completadas com as que faltarem."""
        validas = [c for c, _ in self.SECOES_HOME]
        pedidas = [
            self.SECOES_ANTIGAS.get(c.strip(), c.strip())
            for c in (self.home_ordem or "").split(",")
        ]
        escolhidas = [c for c in pedidas if c in validas]
        vistas = set()
        ordem = []
        for c in escolhidas + validas:
            if c not in vistas:
                vistas.add(c)
                ordem.append(c)
        return ordem

    def vitrines_por_linha(self):
        """Uma vitrine por linha cadastrada, na ordem definida pelo lojista."""
        from apps.catalog.models import LinhaProduto

        return [
            {
                "linha": linha.slug,
                "titulo": linha.titulo_da_vitrine,
                "ativa": linha.vitrine_ativa,
                "classe": linha.cor,
                "objeto": linha,
            }
            for linha in LinhaProduto.objects.filter(ativo=True)
        ]


# O nginx corta e devolve uma página HTML de erro, que o painel não consegue
# interpretar — vira "erro de conexão". Barrar antes, aqui e no navegador, é o
# que dá uma mensagem útil ao lojista. O teto do nginx mora em
# deploy/nginx.conf (client_max_body_size) e precisa ficar acima deste.
#
# O lojista filma no celular: 226 MB é um vídeo de meio minuto em 4K. Em vez
# de mandá-lo comprimir, a loja aceita o arquivo e comprime sozinha
# (apps/core/midia.py). Só a versão leve vai ao ar.
LIMITE_VIDEO_MB = 300
ALERTA_VIDEO_MB = 8
LIMITE_IMAGEM_MB = 25


def _validar_tamanho(arquivo, limite_mb, tipo):
    if arquivo and arquivo.size > limite_mb * 1024 * 1024:
        raise ValidationError(
            f"{tipo} tem {arquivo.size / 1024 / 1024:.1f} MB e o limite é "
            f"{limite_mb} MB. Comprima o arquivo e envie de novo."
        )


def validar_tamanho_video(arquivo):
    _validar_tamanho(arquivo, LIMITE_VIDEO_MB, "O vídeo")


def validar_tamanho_imagem(arquivo):
    _validar_tamanho(arquivo, LIMITE_IMAGEM_MB, "A imagem")


class Banner(TimeStampedModel):
    class TipoDestino(models.TextChoices):
        AUTOMATICO = "automatico", "Automático (link ou primeiro produto)"
        LINK = "link", "Link informado"
        PRODUTOS = "produtos", "Produtos selecionados do catálogo"
        CATEGORIA = "categoria", "Categoria do catálogo"
        CATALOGO = "catalogo", "Catálogo completo"

    class Posicao(models.TextChoices):
        HERO = "hero", "Carrossel principal"
        FAIXA = "faixa", "Faixa promocional (cartaz entre as seções)"
        SECUNDARIO = "secundario", "Oferta em destaque (cartaz na home)"
        PRODUTOS = "produtos", "Faixa de produtos (fotos com link)"
        APRESENTACAO = "apresentacao", "Vídeo ou foto de apresentação (entra no carrossel)"
        RODAPE = "rodape", "Fim da página (faixa antes do rodapé)"
        MODAL = "modal", "Pop-up de promoção (ao abrir o site)"

    titulo = models.CharField(max_length=140)
    subtitulo = models.CharField(max_length=220, blank=True)
    selo = models.CharField(max_length=60, blank=True, help_text="Etiqueta acima do título.")
    imagem = models.ImageField(
        upload_to="banners/", blank=True,
        validators=[validar_tamanho_imagem],
    )
    imagem_movel = models.ImageField(
        "imagem para o celular", upload_to="banners/", blank=True,
        validators=[validar_tamanho_imagem],
        help_text="Opcional. Um cartaz largo vira uma tira ilegível no celular; "
                  "aqui entra a versão vertical ou quadrada. Vazio usa a de cima.",
    )
    # versões leves em WebP, geradas pela loja. O original fica onde está:
    # é dele que se parte se um dia for preciso reexportar.
    imagem_web = models.ImageField(upload_to="banners/web/", blank=True, editable=False)
    imagem_movel_web = models.ImageField(upload_to="banners/web/", blank=True, editable=False)
    video = models.FileField(
        "vídeo",
        upload_to="banners/video/",
        blank=True,
        validators=[
            FileExtensionValidator(["mp4", "webm", "ogv"]),
            validar_tamanho_video,
        ],
        help_text=(
            f"MP4 ou WebM, curto e sem som — ele toca sozinho e em silêncio. "
            f"Até {LIMITE_VIDEO_MB} MB: pode mandar o arquivo direto do celular, "
            f"que a loja comprime sozinha antes de publicar."
        ),
    )

    # ---------------------------------------------- versão leve, feita aqui
    class Processamento(models.TextChoices):
        SEM_VIDEO = "sem_video", "Sem vídeo"
        NA_FILA = "na_fila", "Na fila"
        PROCESSANDO = "processando", "Processando"
        PRONTO = "pronto", "Pronto"
        FALHOU = "falhou", "Falhou"

    video_otimizado = models.FileField(
        "vídeo comprimido", upload_to="banners/video/leve/", blank=True,
        editable=False,
        help_text="Gerado pela loja a partir do arquivo enviado. É este que vai ao ar.",
    )
    video_poster = models.ImageField(
        "capa do vídeo", upload_to="banners/video/capa/", blank=True, editable=False,
        help_text="Primeiro quadro do vídeo, mostrado enquanto ele carrega.",
    )
    video_status = models.CharField(
        "estado do vídeo", max_length=12, choices=Processamento.choices,
        default=Processamento.SEM_VIDEO, editable=False, db_index=True,
    )
    video_erro = models.CharField(max_length=300, blank=True, editable=False)
    cor_fundo = models.CharField(max_length=20, default="#D62B20")
    texto_botao = models.CharField(max_length=40, blank=True, default="Ver catálogo")
    link = models.CharField(max_length=300, blank=True)
    tipo_destino = models.CharField(
        "ao clicar, abrir", max_length=12, choices=TipoDestino.choices,
        default=TipoDestino.AUTOMATICO,
    )
    categoria_destino = models.ForeignKey(
        "catalog.Categoria", verbose_name="categoria de destino", null=True,
        blank=True, on_delete=models.SET_NULL, related_name="banners_destino",
    )
    tempo_exibicao = models.DecimalField(
        "tempo de exibição (segundos)", max_digits=5, decimal_places=1,
        default=Decimal("5"), validators=[MinValueValidator(1), MaxValueValidator(300)],
        help_text="De 1 a 300 segundos por imagem. O vídeo manda no próprio tempo: "
                  "o slide troca quando ele acaba, e este número vira só o limite.",
    )
    posicao = models.CharField(max_length=20, choices=Posicao.choices, default=Posicao.HERO)
    produtos = models.ManyToManyField(
        "catalog.Produto",
        blank=True,
        related_name="banners",
        verbose_name="produtos da faixa",
        help_text=(
            "Só para a faixa de produtos: cada foto vira um link direto para "
            "o produto."
        ),
    )
    ordem = models.PositiveIntegerField(default=0)
    publicado = models.BooleanField(default=True)

    objects = PublicadoQuerySet.as_manager()

    class Meta:
        ordering = ["ordem", "-criado_em"]
        verbose_name = "banner"
        verbose_name_plural = "banners"

    def __str__(self):
        return self.titulo

    def save(self, *args, **kwargs):
        """Guarda o banner e põe a mídia nova na fila de compressão.

        A comparação é com o que está no banco: salvar o banner de novo sem
        trocar o arquivo não refaz um trabalho de minutos à toa.
        """
        anterior = None
        if self.pk:
            anterior = Banner.objects.filter(pk=self.pk).values(
                "video", "imagem", "imagem_movel",
            ).first()

        video_novo = bool(self.video) and (
            anterior is None or anterior["video"] != self.video.name
        )
        imagem_nova = (
            anterior is None
            or anterior["imagem"] != (self.imagem.name if self.imagem else "")
            or anterior["imagem_movel"] != (self.imagem_movel.name if self.imagem_movel else "")
        )

        if video_novo:
            self.video_status = self.Processamento.NA_FILA
            self.video_otimizado = ""
            self.video_poster = ""
            self.video_erro = ""
        elif not self.video:
            self.video_status = self.Processamento.SEM_VIDEO

        super().save(*args, **kwargs)

        if video_novo or (imagem_nova and (self.imagem or self.imagem_movel)):
            from apps.core.midia import agendar_processamento

            agendar_processamento(self.pk, com_video=video_novo)

    @property
    def tem_midia(self) -> bool:
        return bool(self.video or self.imagem)

    @property
    def video_no_ar(self):
        """O arquivo que o site serve: sempre a versão comprimida.

        Enquanto ela não fica pronta o banner não entra — publicar o original
        de 226 MB derrubaria a página de quem abre no 4G.
        """
        return self.video_otimizado or None

    @property
    def video_pendente(self) -> bool:
        return bool(self.video) and self.video_status in (
            self.Processamento.NA_FILA, self.Processamento.PROCESSANDO,
        )

    @property
    def pronto_para_o_ar(self) -> bool:
        """Banner de vídeo só aparece com a versão leve pronta."""
        if not self.video:
            return True
        return bool(self.video_otimizado)

    @property
    def destino(self) -> str:
        """Para onde o slide leva. Vazio não vira link — clique morto irrita.

        Sem link escrito, cai no produto vinculado. Com vários vinculados a
        escolha é por ordem alfabética, e não "o que eu marquei primeiro":
        a ordem de marcação não fica guardada em lugar nenhum, e deixar o
        banco decidir daria um destino diferente a cada consulta.
        """
        if self.tipo_destino == self.TipoDestino.CATALOGO:
            return reverse("catalog:catalogo")
        if self.tipo_destino == self.TipoDestino.CATEGORIA:
            return self.categoria_destino.get_absolute_url() if self.categoria_destino_id and self.categoria_destino.publicado else reverse("catalog:catalogo")
        if self.tipo_destino == self.TipoDestino.PRODUTOS:
            produtos = self.produtos_visiveis
            if produtos.count() == 1:
                return produtos.first().get_absolute_url()
            return f'{reverse("catalog:catalogo")}?banner={self.pk}'
        if self.tipo_destino == self.TipoDestino.LINK:
            return self.link
        if self.link:
            return self.link
        primeiro = self.produtos.publicados().order_by("nome").first()
        return primeiro.get_absolute_url() if primeiro else ""

    @property
    def destino_vago(self) -> bool:
        """Clicar neste banner abre o catálogo inteiro?

        Foi a reclamação do lojista: ele montou o cartaz de um produto e o
        clique levava para a loja toda. A causa quase sempre é esta — ficou
        em "automático" sem link, sem categoria e sem produto marcado.
        """
        if self.tipo_destino == self.TipoDestino.CATALOGO:
            return False          # aí é escolha dele, e está certo
        return self.destino in ("", reverse("catalog:catalogo"))

    @property
    def foto(self):
        """A arte que vai à tela: a leve, se já foi gerada."""
        return self.imagem_web or self.imagem

    @property
    def foto_movel(self):
        """A arte do celular, caindo na do computador quando não há."""
        return self.imagem_movel_web or self.imagem_movel or self.foto

    @property
    def produtos_visiveis(self):
        """Só produtos publicados: um link para produto fora do ar é um beco."""
        return self.produtos.publicados().prefetch_related("imagens")


class VideoInstagram(TimeStampedModel):
    """Um vídeo vertical da loja, no estilo stories.

    A loja posta no Instagram todo dia e o blog ficou parado. Esta seção
    troca um pelo outro na home. São duas formas de alimentar:

    * **manual** — o lojista sobe o vídeo aqui, com capa e legenda. Funciona
      hoje, sem depender de token nenhum;
    * **automática** — a Graph API traz os reels da conta (exige conta
      comercial ligada a uma Página do Facebook e um token de longa duração).

    O vídeo passa pela mesma compressão dos banners: o que vai ao ar é a
    versão leve. Stories somem do Instagram em 24 h; o que for subido aqui
    fica, que é a razão de existir o cadastro manual.
    """

    class Processamento(models.TextChoices):
        SEM_VIDEO = "sem_video", "Sem vídeo"
        NA_FILA = "na_fila", "Na fila"
        PROCESSANDO = "processando", "Processando"
        PRONTO = "pronto", "Pronto"
        FALHOU = "falhou", "Falhou"

    titulo = models.CharField("título", max_length=120, blank=True)
    legenda = models.CharField(max_length=220, blank=True)
    video = models.FileField(
        "vídeo", upload_to="instagram/", blank=True,
        validators=[FileExtensionValidator(["mp4", "webm", "mov"]), validar_tamanho_video],
        help_text=f"Vertical (9:16), como sai do Instagram. Até {LIMITE_VIDEO_MB} MB — "
                  f"a loja comprime sozinha.",
    )
    capa = models.ImageField(
        upload_to="instagram/capa/", blank=True,
        validators=[validar_tamanho_imagem],
        help_text="Opcional. Vazio, a loja tira um quadro do próprio vídeo.",
    )
    link = models.URLField(
        "link do post", blank=True,
        help_text="Endereço do post no Instagram, para quem quiser ver lá.",
    )
    ordem = models.PositiveIntegerField(default=0, help_text="Menor aparece primeiro.")
    publicado = models.BooleanField(default=True)

    # mesmos campos de compressão dos banners
    video_otimizado = models.FileField(upload_to="instagram/leve/", blank=True, editable=False)
    video_poster = models.ImageField(upload_to="instagram/capa/", blank=True, editable=False)
    video_status = models.CharField(
        max_length=12, choices=Processamento.choices,
        default=Processamento.SEM_VIDEO, editable=False, db_index=True,
    )
    video_erro = models.CharField(max_length=300, blank=True, editable=False)

    objects = PublicadoQuerySet.as_manager()

    class Meta:
        ordering = ["ordem", "-criado_em"]
        verbose_name = "vídeo do Instagram"
        verbose_name_plural = "vídeos do Instagram"

    def __str__(self):
        return self.titulo or self.legenda[:40] or f"vídeo {self.pk}"

    def save(self, *args, **kwargs):
        anterior = None
        if self.pk:
            anterior = VideoInstagram.objects.filter(pk=self.pk).values("video").first()
        novo_video = bool(self.video) and (
            anterior is None or anterior["video"] != self.video.name
        )
        if novo_video:
            self.video_status = self.Processamento.NA_FILA
            self.video_otimizado = ""
            self.video_poster = ""
            self.video_erro = ""
        elif not self.video:
            self.video_status = self.Processamento.SEM_VIDEO

        super().save(*args, **kwargs)

        if novo_video:
            from apps.core.midia import agendar_video

            agendar_video(self)

    @property
    def video_no_ar(self):
        return self.video_otimizado or None

    @property
    def pronto_para_o_ar(self) -> bool:
        return bool(self.video_otimizado)

    @property
    def video_pendente(self) -> bool:
        return bool(self.video) and self.video_status in (
            self.Processamento.NA_FILA, self.Processamento.PROCESSANDO,
        )

    @property
    def foto(self):
        """A capa que o lojista subiu ou o quadro tirado do vídeo."""
        return self.capa or self.video_poster or None


class Diferencial(TimeStampedModel):
    """Blocos de confiança exibidos na home (30 anos, entrega, etc.)."""

    titulo = models.CharField(max_length=80)
    descricao = models.CharField(max_length=160, blank=True)
    icone = models.CharField(
        max_length=40,
        default="truck",
        help_text="Nome do ícone SVG: truck, shield, refresh, zap, award, leaf.",
    )
    ordem = models.PositiveIntegerField(default=0)
    publicado = models.BooleanField(default=True)

    objects = PublicadoQuerySet.as_manager()

    class Meta:
        ordering = ["ordem"]
        verbose_name = "diferencial"
        verbose_name_plural = "diferenciais"

    def __str__(self):
        return self.titulo


class Pagina(TimeStampedModel, SluggedModel):
    """Página institucional: quem somos, trocas, privacidade, entregas, FAQ."""

    slug_source = "nome"
    resumo = models.CharField(max_length=220, blank=True)
    conteudo = models.TextField(help_text="Aceita HTML simples.")
    publicado = models.BooleanField(default=True)
    ordem_rodape = models.PositiveIntegerField(
        default=0, help_text="0 esconde do rodapé."
    )

    objects = PublicadoQuerySet.as_manager()

    class Meta:
        ordering = ["ordem_rodape", "nome"]
        verbose_name = "página institucional"
        verbose_name_plural = "páginas institucionais"

    def get_absolute_url(self):
        return reverse("core:pagina", args=[self.slug])


class AssinanteNewsletter(TimeStampedModel):
    email = models.EmailField(unique=True)
    nome = models.CharField(max_length=120, blank=True)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["-criado_em"]
        verbose_name = "assinante da newsletter"
        verbose_name_plural = "assinantes da newsletter"

    def __str__(self):
        return self.email


class PromocaoDestaque(TimeStampedModel):
    """Bloco de promoção que o lojista liga por um período, numa posição da home.

    Diferente do banner, ele tem começo e fim e sabe onde entrar: "depois de
    Maiores sucessos", "depois da Linha Ouro"… Passou o prazo, some sozinho.
    """

    titulo = models.CharField(max_length=120)
    texto = models.TextField(blank=True, help_text="Condições, validade, o que quiser dizer.")
    imagem = models.ImageField(upload_to="promocoes/", blank=True, help_text="Opcional.")
    produto = models.ForeignKey(
        "catalog.Produto", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="promocoes_destaque",
        help_text="Opcional: puxa a foto e o link do produto quando não houver imagem/link próprios.",
    )
    link = models.CharField(max_length=300, blank=True)
    texto_botao = models.CharField(max_length=40, blank=True, default="Aproveitar")
    cor_fundo = models.CharField(max_length=20, default="#D62B20")
    inicio = models.DateTimeField("visível a partir de")
    fim = models.DateTimeField("visível até")
    posicao = models.CharField(
        "posição na home", max_length=20, default="sucessos",
        help_text="Aparece logo depois desta seção.",
    )
    ordem = models.PositiveIntegerField(default=0)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["ordem", "-inicio"]
        verbose_name = "promoção em destaque"
        verbose_name_plural = "promoções em destaque"

    def __str__(self):
        return self.titulo

    @property
    def vigente(self) -> bool:
        from django.utils import timezone

        agora = timezone.now()
        return self.ativo and self.inicio <= agora <= self.fim

    @property
    def destino(self) -> str:
        if self.link:
            return self.link
        if self.produto_id:
            return self.produto.get_absolute_url()
        return "/catalogo/?promocao=1"

    @property
    def foto(self):
        if self.imagem:
            return self.imagem
        if self.produto_id:
            return self.produto.foto_principal
        return None


class ErroServidor(models.Model):
    """Erro 500 do Django ou 502/503/504 visto pelo nginx, agrupado.

    A mesma falha repetida soma `ocorrencias` em vez de criar linha nova; a
    assinatura junta tipo, exceção e o lugar do código onde estourou.
    Preenchido por `apps.core.erros` — não é tela do lojista: aparece só no
    admin do desenvolvedor.
    """

    class Tipo(models.TextChoices):
        ERRO_INTERNO = "500", "500 · erro no código"
        GATEWAY = "502", "502 · site não respondeu"
        INDISPONIVEL = "503", "503 · site indisponível"
        DEMORA = "504", "504 · site demorou demais"

    assinatura = models.CharField(max_length=40, unique=True)
    tipo = models.CharField(max_length=3, choices=Tipo.choices, db_index=True)
    excecao = models.CharField("exceção", max_length=200, blank=True)
    mensagem = models.TextField(blank=True)
    onde = models.CharField("onde estourou", max_length=300, blank=True)
    caminho = models.CharField("última página", max_length=500, blank=True)
    metodo = models.CharField(max_length=10, blank=True)
    usuario = models.CharField("último cliente", max_length=200, blank=True)
    rastro = models.TextField(blank=True)
    ocorrencias = models.PositiveIntegerField(default=1)
    primeira_em = models.DateTimeField(auto_now_add=True)
    ultima_em = models.DateTimeField(auto_now_add=True, db_index=True)
    avisado_em = models.DateTimeField("alerta enviado em", null=True, blank=True)
    resolvido = models.BooleanField(default=False)

    class Meta:
        ordering = ["-ultima_em"]
        verbose_name = "erro do servidor"
        verbose_name_plural = "erros do servidor"

    def __str__(self):
        return f"{self.tipo} {self.excecao} · {self.ocorrencias}×"
