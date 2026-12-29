"""Catálogo: categorias hierárquicas, marcas, espécies, produtos e estoque."""
import unicodedata
from decimal import Decimal

from django.core.validators import (MaxValueValidator, MinValueValidator,
                                    RegexValidator)
from django.db import models
from django.db.models import Avg, Count, Q
from django.urls import reverse
from django.utils import timezone

from apps.core.models import PublicadoQuerySet, SluggedModel, TimeStampedModel

CEM = Decimal("100")


def texto_sem_acento(texto: str) -> str:
    """Minúsculas e sem acento — a forma em que a busca compara."""
    normalizado = unicodedata.normalize("NFD", texto or "")
    return "".join(c for c in normalizado if unicodedata.category(c) != "Mn").lower()


# Plural do português, do jeito que aparece numa loja de ração: "rações",
# "cães", "animais". Não é um lematizador — é a lista curta que resolve o
# que o cliente digita de verdade, sem trazer dependência nova.
FINAIS_PLURAL = (
    ("oes", "ao"),      # rações  -> racao
    ("aes", "ao"),      # cães    -> cao
    ("ais", "al"),      # animais -> animal
    ("eis", "el"),      # papéis  -> papel
    ("ois", "ol"),      # lençóis -> lencol
    ("ns", "m"),        # homens  -> homem
    ("res", "r"),       # colares -> colar
    ("zes", "z"),       # raízes  -> raiz
    ("ses", "s"),       # meses   -> mes
)


def singular(palavra: str) -> str:
    """Devolve a forma singular aproximada de uma palavra já sem acento."""
    if len(palavra) < 4:
        return palavra
    for final, troca in FINAIS_PLURAL:
        if palavra.endswith(final):
            return palavra[: -len(final)] + troca
    if palavra.endswith("s"):
        return palavra[:-1]
    return palavra


def normalizar_busca(texto: str) -> str:
    """Texto sem acento mais a versão no singular de cada palavra.

    Guardar as duas formas é o que faz "rações" achar "Ração" e vice-versa,
    sem precisar de extensão do banco nem de biblioteca de stemming: na hora
    da busca basta comparar a palavra digitada e o singular dela.
    """
    limpo = texto_sem_acento(texto)
    palavras = {p for p in limpo.replace("/", " ").split() if p}
    singulares = {singular(p) for p in palavras}
    return " ".join([limpo, *sorted(singulares - palavras)])


class CategoriaQuerySet(PublicadoQuerySet):
    def raizes(self):
        return self.filter(pai__isnull=True)

    def menu(self):
        """Categorias do menu que têm produto — na mãe ou em alguma filha.

        Categoria vazia no menu leva o cliente a uma página em branco e passa a
        impressão de loja quebrada; ela volta sozinha quando ganhar produto.
        """
        return (
            self.publicados()
            .raizes()
            .filter(exibir_no_menu=True)
            .filter(
                Q(produtos__publicado=True) | Q(filhas__produtos__publicado=True)
            )
            .distinct()
            .prefetch_related("filhas")
            .order_by("ordem", "nome")
        )


class Categoria(TimeStampedModel, SluggedModel):
    """Categoria hierárquica: Alimentos > Sementes, Pet > Cães, etc."""

    pai = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="filhas",
        verbose_name="categoria pai",
    )
    class Icone(models.TextChoices):
        RACAO = "racao", "Ração e alimentação"
        AVE = "ave", "Aves e pássaros"
        RURAL = "rural", "Rural e fazenda"
        SAUDE = "saude", "Saúde animal"
        ACESSORIO = "acessorio", "Acessórios"
        JARDIM = "jardim", "Casa e jardim"
        CAO = "cao", "Cães"
        GATO = "gato", "Gatos"
        PEIXE = "peixe", "Peixes"
        SEMENTE = "semente", "Sementes"
        PATA = "pata", "Genérico (pata)"

    descricao = models.TextField(blank=True)
    # Emoji renderiza diferente em cada sistema — e some em alguns Android.
    # O ícone virou uma chave para um <symbol> SVG do tema.
    icone = models.CharField(
        "ícone",
        max_length=20,
        blank=True,
        choices=Icone.choices,
        help_text="Ícone vetorial exibido no menu e nos atalhos da home.",
    )
    imagem = models.ImageField(upload_to="categorias/", blank=True)
    ordem = models.PositiveIntegerField(default=0)
    exibir_no_menu = models.BooleanField(default=True)
    destaque_home = models.BooleanField("atalho na home", default=False)
    publicado = models.BooleanField(default=True)

    objects = CategoriaQuerySet.as_manager()

    class Meta:
        ordering = ["ordem", "nome"]
        verbose_name = "categoria"
        verbose_name_plural = "categorias"

    def __str__(self):
        return f"{self.pai.nome} > {self.nome}" if self.pai else self.nome

    def get_absolute_url(self):
        return reverse("catalog:categoria", args=[self.slug])

    @property
    def icone_svg(self):
        """Chave do <symbol> a usar, sempre válida.

        Os templates montam `href="#c-{{ ... }}"`. Um valor fora das opções
        (emoji de uma base antiga, campo vazio) geraria uma referência para um
        símbolo inexistente — e o ícone some sem nenhum erro visível.
        """
        return self.icone if self.icone in self.Icone.values else "pata"

    @property
    def ramo_ids(self):
        """IDs desta categoria e de todas as descendentes."""
        ids = [self.pk]
        for filha in self.filhas.all():
            ids.extend(filha.ramo_ids)
        return ids


class LinhaProduto(TimeStampedModel, SluggedModel):
    """Faixa de posicionamento do produto (Super Premium, Premium, Especial…).

    Era uma lista fechada no código; virou cadastro para o lojista criar
    quantas quiser, dar nome, escolher a cor do selo e a ordem das vitrines.
    """

    # Cores sugeridas no painel; a escolha é livre — a loja pode usar a cor da
    # marca, não só as cinco que um dia estiveram no código.
    CORES_SUGERIDAS = (
        ("#C9971B", "Dourado"),
        ("#8C97A3", "Prateado"),
        ("#A8703C", "Bronze"),
        ("#2F7D4F", "Verde"),
        ("#1B3C8C", "Azul"),
    )

    cor = models.CharField(
        "cor do selo", max_length=7, default="#C9971B",
        validators=[RegexValidator(r"^#[0-9A-Fa-f]{6}$", "Use uma cor no formato #RRGGBB.")],
        help_text="Cor da medalha desenhada pelo site e do fio no topo do card.",
    )
    # o selo desenhado aqui serve de padrão; quem tiver a arte da marca sobe o
    # PNG e escolhe o tamanho, porque o mesmo símbolo pesa diferente em cada
    # desenho — o que cabia no card virava um adesivo tapando o produto
    selo_imagem = models.ImageField(
        "imagem do selo (PNG)", upload_to="selos/", blank=True,
        help_text="PNG com fundo transparente. Vazio usa a medalha desenhada pelo site.",
    )
    selo_tamanho = models.PositiveSmallIntegerField(
        "tamanho do selo (px)", default=64,
        validators=[MinValueValidator(24), MaxValueValidator(220)],
        help_text="Medida no card da vitrine; na página do produto ele cresce na "
                  "mesma proporção. Entre 24 e 220 — o padrão é 64.",
    )
    vitrine_titulo = models.CharField(
        "título da vitrine na home", max_length=60, blank=True,
        help_text="Vazio usa “Mais vendidos — <nome da linha>”.",
    )
    vitrine_ativa = models.BooleanField("mostrar vitrine na home", default=True)
    # Sem escolha, a vitrine mostra os 8 mais vendidos da linha (pelo
    # contador de vendas). Com escolha, mostra estes, na ordem de vendas —
    # o lojista decide o que empurra, em vez de esperar a venda decidir.
    vitrine_produtos = models.ManyToManyField(
        "catalog.Produto", blank=True, related_name="vitrines_de_linha",
        verbose_name="produtos da vitrine (escolha manual)",
    )
    ordem = models.PositiveIntegerField(default=0, help_text="Menor aparece primeiro.")
    ativo = models.BooleanField("em uso", default=True)

    class Meta:
        ordering = ["ordem", "nome"]
        verbose_name = "linha de produto"
        verbose_name_plural = "linhas de produto"

    def __str__(self):
        return self.nome

    def save(self, *args, **kwargs):
        # arte nova do selo: vira WebP leve (o PNG de vários MB aparecia
        # cortado ao meio no celular enquanto baixava)
        if self.selo_imagem and not getattr(self.selo_imagem, "_committed", True):
            from apps.core.midia import reduzir_selo

            reduzir_selo(self.selo_imagem)
        super().save(*args, **kwargs)

    @staticmethod
    def _misturar(cor: str, alvo: tuple, peso: float) -> str:
        """Aproxima a cor do branco (clarear) ou do preto (escurecer)."""
        cor = (cor or "#C9971B").lstrip("#")
        try:
            canais = [int(cor[i:i + 2], 16) for i in (0, 2, 4)]
        except (ValueError, IndexError):
            canais = [201, 151, 27]
        return "#" + "".join(
            f"{round(c + (a - c) * peso):02X}" for c, a in zip(canais, alvo)
        )

    @property
    def cor_clara(self) -> str:
        """Brilho do selo e ponta do degradê."""
        return self._misturar(self.cor, (255, 255, 255), 0.62)

    @property
    def cor_escura(self) -> str:
        """Sombra do selo e cor do texto sobre o fundo claro."""
        return self._misturar(self.cor, (0, 0, 0), 0.38)

    @property
    def estilo_css(self) -> str:
        """Variáveis que o selo e o card usam, prontas para o atributo style."""
        return (
            f"--selo-base:{self.selo_tamanho}px;"
            f"--linha-cor:{self.cor};"
            f"--linha-clara:{self.cor_clara};"
            f"--linha-escura:{self.cor_escura}"
        )

    @property
    def titulo_da_vitrine(self) -> str:
        return self.vitrine_titulo or f"Mais vendidos — {self.nome}"

    def get_absolute_url(self):
        return f"/catalogo/?linha={self.slug}"


class SinonimoBusca(TimeStampedModel):
    """Palavras que o cliente usa como se fossem a mesma.

    O catálogo diz "Cão"; o cliente digita "cachorro", "canino", "dog". O
    catálogo diz "ração"; ele digita "comida". Cada linha é um grupo: buscar
    qualquer palavra do grupo procura todas. Vale para a loja inteira, sem
    precisar repetir a palavra em cada produto.
    """

    termos = models.CharField(
        "palavras que significam a mesma coisa", max_length=400,
        help_text="Separe por vírgula: cão, cachorro, canino, dog. Acento, "
                  "maiúscula e plural não importam.",
    )
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["termos"]
        verbose_name = "sinônimo da busca"
        verbose_name_plural = "sinônimos da busca"

    def __str__(self):
        return self.termos[:60]

    @property
    def lista_de_termos(self) -> list[str]:
        """Os termos já como a busca compara: sem acento, minúsculos."""
        termos = []
        for termo in self.termos.split(","):
            limpo = " ".join(texto_sem_acento(termo).split())
            if len(limpo) >= 2:
                termos.append(limpo)
        return termos

    @classmethod
    def grupos(cls) -> list[set[str]]:
        """Todos os grupos ativos, guardados um minuto em memória.

        A busca consulta isto a cada letra digitada; ir ao banco toda vez
        por uma tabela que muda uma vez por semana seria desperdício.
        """
        from django.core.cache import cache

        grupos = cache.get(cls.CHAVE_CACHE)
        if grupos is None:
            grupos = [
                set(g.lista_de_termos) for g in cls.objects.filter(ativo=True)
            ]
            cache.set(cls.CHAVE_CACHE, grupos, 60)
        return grupos

    CHAVE_CACHE = "busca:sinonimos"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        from django.core.cache import cache

        # o lojista salvou: a próxima busca já usa o grupo novo
        cache.delete(self.CHAVE_CACHE)

    def delete(self, *args, **kwargs):
        resultado = super().delete(*args, **kwargs)
        from django.core.cache import cache

        cache.delete(self.CHAVE_CACHE)
        return resultado


class DestaqueBusca(TimeStampedModel):
    """Produtos que sobem para o topo quando alguém busca certos termos.

    É a vitrine dentro da busca: o lojista decide que, para "ração para
    cachorro", a linha Special Care aparece primeiro. Sem isso a ordem é a
    relevância do catálogo, que não sabe o que a loja quer empurrar hoje.

    Vale por produto escolhido a dedo, por marca inteira ou por linha — na
    prática é assim que a conversa acontece: "quando pedirem ração de
    cachorro, mostra a Special Care primeiro".
    """

    termos = models.CharField(
        "quando o cliente buscar", max_length=300,
        help_text="Separe por vírgula: ração para cachorro, racao cachorro, cão. "
                  "Acento e maiúscula não importam, e basta o termo aparecer na "
                  "busca para o destaque valer.",
    )
    produtos = models.ManyToManyField(
        "catalog.Produto", blank=True, related_name="destaques_busca",
        verbose_name="produtos em destaque",
    )
    marca = models.ForeignKey(
        "catalog.Marca", null=True, blank=True, on_delete=models.CASCADE,
        related_name="destaques_busca", verbose_name="ou a marca inteira",
    )
    linha = models.ForeignKey(
        "catalog.LinhaProduto", null=True, blank=True, on_delete=models.CASCADE,
        related_name="destaques_busca", verbose_name="ou a linha inteira",
    )
    ordem = models.PositiveIntegerField(default=0, help_text="Menor aparece primeiro.")
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["ordem", "-criado_em"]
        verbose_name = "destaque da busca"
        verbose_name_plural = "destaques da busca"

    def __str__(self):
        return self.termos[:60]

    @property
    def lista_de_termos(self) -> list[str]:
        return [t.strip() for t in self.termos.split(",") if t.strip()]

    def atende(self, busca: str) -> bool:
        """O que foi digitado casa com algum termo cadastrado?

        Compara nos dois sentidos: o cadastro pode ser mais específico que a
        busca ("ração para cachorro" × "cachorro") ou mais genérico.
        """
        alvo = texto_sem_acento(busca)
        if not alvo:
            return False
        return any(
            texto_sem_acento(termo) in alvo or alvo in texto_sem_acento(termo)
            for termo in self.lista_de_termos
        )

    def produtos_alvo(self):
        """Os produtos que este destaque empurra para o topo."""
        from django.db.models import Q as _Q

        condicoes = _Q(pk__in=self.produtos.values_list("pk", flat=True))
        if self.marca_id:
            condicoes |= _Q(marca_id=self.marca_id)
        if self.linha_id:
            condicoes |= _Q(linha_id=self.linha_id)
        return Produto.objects.publicados().filter(condicoes)


class Marca(TimeStampedModel, SluggedModel):
    logo = models.ImageField(upload_to="marcas/", blank=True)
    descricao = models.TextField(blank=True)
    site = models.URLField(blank=True)
    destaque = models.BooleanField("exibir na vitrine de marcas", default=True)
    sucesso = models.BooleanField(
        "todos os produtos desta marca em Maiores sucessos", default=False,
        help_text="Atalho para não marcar produto por produto.",
    )
    ordem = models.PositiveIntegerField(default=0)
    publicado = models.BooleanField(default=True)

    objects = PublicadoQuerySet.as_manager()

    class Meta:
        ordering = ["ordem", "nome"]
        verbose_name = "marca"
        verbose_name_plural = "marcas"

    def get_absolute_url(self):
        return reverse("catalog:marca", args=[self.slug])


class EspecieQuerySet(PublicadoQuerySet):
    def navegaveis(self):
        """As que ganham card: publicadas e não penduradas em outra."""
        return self.publicados().filter(agrupada_em__isnull=True)


class Especie(TimeStampedModel, SluggedModel):
    """Navegação por espécie/animal — canário, calopsita, bovino, cão..."""

    class Grupo(models.TextChoices):
        AVES = "aves", "Aves"
        PASSERIFORME = "passeriforme", "Passeriformes"
        PSITACIDEO = "psitacideo", "Psitacídeos"
        PET = "pet", "Pets"
        RURAL = "rural", "Rural e produção"
        OUTRO = "outro", "Outros"

    grupo = models.CharField(max_length=20, choices=Grupo.choices, default=Grupo.OUTRO)
    # Treze espécies de pássaro viravam treze cards na home e ninguém achava
    # a ração. Agora elas se penduram numa espécie-mãe ("Aves") e aparecem
    # como um card só — sem apagar espécie nem a ligação com os produtos,
    # porque o filtro fino ainda serve a quem procura ração de curió.
    agrupada_em = models.ForeignKey(
        "self", verbose_name="agrupada em", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="agrupadas",
        help_text="Deixe vazio para a espécie ter card próprio. Preenchido, "
                  "ela some da navegação e entra na espécie escolhida.",
    )
    imagem = models.ImageField(upload_to="especies/", blank=True)
    credito_imagem = models.CharField(
        "crédito da imagem",
        max_length=250,
        blank=True,
        help_text="Autor e licença — obrigatório para fotos sob Creative Commons.",
    )
    nome_cientifico = models.CharField(max_length=120, blank=True)
    # Quem procura ração de cachorro digita "cachorro", não "cão"; quem cria
    # jumento procura "jumento", não "asinino". Os apelidos entram na busca
    # junto com o nome, e é o que faz o cliente achar o produto.
    sinonimos = models.CharField(
        "como o cliente também chama", max_length=250, blank=True,
        help_text="Separe por vírgula: cachorro, dog, cãozinho. Entram na busca "
                  "do site junto com o nome da espécie.",
    )
    icone = models.CharField(max_length=10, blank=True)
    descricao = models.TextField(blank=True)
    ordem = models.PositiveIntegerField(default=0)
    destaque_home = models.BooleanField(default=False)
    publicado = models.BooleanField(default=True)

    objects = EspecieQuerySet.as_manager()

    class Meta:
        ordering = ["ordem", "nome"]
        verbose_name = "espécie"
        verbose_name_plural = "espécies"

    def get_absolute_url(self):
        return reverse("catalog:especie", args=[self.slug])

    # cada grupo cai num símbolo do tema; emoji some em vários Android
    ICONES_POR_GRUPO = {
        Grupo.PASSERIFORME: "ave",
        Grupo.PSITACIDEO: "ave",
        Grupo.PET: "pata",
        Grupo.RURAL: "rural",
        Grupo.OUTRO: "pata",
    }

    @property
    def apelidos(self) -> list[str]:
        """Nome e apelidos, em lista, para a busca comparar."""
        termos = [self.nome] + [p.strip() for p in self.sinonimos.split(",")]
        return [t for t in termos if t]

    @property
    def familia_ids(self):
        """Esta espécie e as que foram agrupadas nela.

        É o que faz o card "Aves" trazer ração de canário, de calopsita e de
        periquito na mesma listagem.
        """
        ids = [self.pk]
        ids += list(self.agrupadas.values_list("pk", flat=True))
        return ids

    @property
    def icone_svg(self) -> str:
        """Símbolo usado quando a espécie ainda não tem foto."""
        nome = (self.nome or "").lower()
        if "cão" in nome or "cachorro" in nome or "cao" in nome:
            return "cao"
        if "gato" in nome:
            return "gato"
        if "peixe" in nome or "aquár" in nome:
            return "peixe"
        return self.ICONES_POR_GRUPO.get(self.grupo, "pata")


class ProdutoQuerySet(PublicadoQuerySet):
    def publicados(self):
        """Nada do que está na lixeira aparece na loja.

        A regra vive aqui, e não em cada consulta: vitrine, catálogo, busca,
        assistente e sitemap passam todos por `publicados()`.
        """
        return super().publicados().filter(excluido_em__isnull=True)

    def na_loja(self):
        """Tudo que não foi para a lixeira, publicado ou não."""
        return self.filter(excluido_em__isnull=True)

    def na_lixeira(self):
        return self.filter(excluido_em__isnull=False)

    def disponiveis(self):
        # sem controle de estoque = sempre disponível, qualquer que seja o número
        return self.publicados().filter(Q(estoque__gt=0) | Q(sem_controle_estoque=True))

    def com_avaliacoes(self):
        return self.annotate(
            nota_media=Avg("avaliacoes__nota", filter=Q(avaliacoes__aprovada=True)),
            total_avaliacoes=Count("avaliacoes", filter=Q(avaliacoes__aprovada=True)),
        )

    def em_promocao(self):
        return self.publicados().filter(preco_promocional__isnull=False)

    def assinaveis(self):
        return self.publicados().filter(permite_assinatura=True)

    def da_linha(self, linha):
        """Aceita o objeto da linha ou o slug dela."""
        if hasattr(linha, "pk"):
            return self.publicados().filter(linha=linha)
        return self.publicados().filter(linha__slug=linha)

    def vitrine(self):
        """Seleção padrão de listagem, já com os joins e agregados necessários."""
        return (
            self.publicados()
            .select_related("categoria", "marca")
            .prefetch_related("imagens")
            .com_avaliacoes()
        )


class Produto(TimeStampedModel, SluggedModel):
    # Sugestoes do campo de unidade. Nao sao uma lista fechada: o lojista pode
    # escrever a dele (fardo, saco, duzia) e o valor digitado e o que vale.
    UNIDADES_SUGERIDAS = ("un", "kg", "g", "l", "ml", "pct", "fardo", "saco")

    sku = models.CharField("SKU", max_length=40, unique=True)
    # Cópia do texto do produto sem acento e em minúsculas. Existe porque
    # `icontains` compara acento: sem ela, quem digita "racao" não acha
    # "ração" — e é assim que meio mundo digita no celular. Guardar a cópia
    # resolve igual no SQLite e no Postgres, sem depender de extensão.
    busca_normalizada = models.TextField(blank=True, editable=False)
    # Só o nome e as palavras-chave, na forma sem acento. Separado da coluna
    # de cima porque é por ele que a ordem se decide: quem busca "ração"
    # quer ração no topo, não o que caiu na lista pela categoria.
    nome_normalizado = models.TextField(blank=True, editable=False)
    # O cliente procura por palavra que não está no nome: "filhote", "sem
    # corante", "castrado", "cachorro". Aqui o lojista escreve esses termos
    # e eles passam a achar o produto, sem poluir o que aparece na vitrine.
    palavras_chave = models.CharField(
        "palavras-chave da busca", max_length=300, blank=True,
        help_text="Separe por vírgula: cachorro, filhote, castrado. Só servem "
                  "para a busca — não aparecem para o cliente.",
    )
    # A loja quer empurrar certos produtos: "quando pesquisarem ração, quero a
    # Special Care na frente". O número decide a ordem entre os que bateram na
    # busca; não inventa resultado, só muda quem aparece primeiro.
    prioridade_busca = models.PositiveSmallIntegerField(
        "prioridade na busca", default=0,
        validators=[MaxValueValidator(100)],
        help_text="0 é o normal. Quanto maior, mais na frente o produto aparece "
                  "entre os resultados — use 10 para a linha que a loja quer "
                  "empurrar hoje, e um número maior (20, 30) para passar na "
                  "frente de quem já está com 10.",
    )
    categoria = models.ForeignKey(
        Categoria, on_delete=models.PROTECT, related_name="produtos"
    )
    marca = models.ForeignKey(
        Marca, on_delete=models.SET_NULL, null=True, blank=True, related_name="produtos"
    )
    especies = models.ManyToManyField(
        Especie, blank=True, related_name="produtos", verbose_name="espécies indicadas"
    )

    resumo = models.CharField(max_length=220, blank=True)
    descricao = models.TextField(blank=True)
    beneficios = models.TextField(
        blank=True, help_text="Um benefício por linha — vira lista na página do produto."
    )
    composicao = models.TextField("composição / tabela nutricional", blank=True)

    preco = models.DecimalField(max_digits=10, decimal_places=2)
    preco_promocional = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    preco_custo = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )

    permite_assinatura = models.BooleanField("disponível para assinatura", default=False)
    desconto_assinatura_proprio = models.PositiveIntegerField(
        "desconto da assinatura (%)",
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(80)],
        help_text=(
            "Deixe vazio para seguir o percentual global da loja "
            "(Configuração da loja › desconto padrão da assinatura). "
            "Preencha só quando este produto precisar de um desconto diferente."
        ),
    )

    unidade = models.CharField(
        max_length=5, default="un",
        help_text="un, kg, g, L… ou a que a loja usar.",
    )
    peso_kg = models.DecimalField(max_digits=7, decimal_places=3, default=0)
    proteina = models.PositiveSmallIntegerField(
        "% de proteína", null=True, blank=True,
        validators=[MaxValueValidator(100)],
        help_text="Aparece numa faixa azul sobre a foto, como no rótulo da ração. "
                  "Vazio não mostra nada.",
    )
    # Produto vendido não pode ser apagado: o pedido antigo aponta para ele.
    # Excluir, aqui, é tirar da loja e guardar na lixeira — o registro fica
    # inteiro e dá para voltar atrás.
    excluido_em = models.DateTimeField(
        "mandado para a lixeira em", null=True, blank=True,
        editable=False, db_index=True,
    )
    sem_controle_estoque = models.BooleanField(
        "sem controle de estoque", default=True,
        help_text=(
            "Padrão da loja: o produto fica sempre disponível para compra e, se "
            "faltar na separação, a equipe fala com o cliente pelo WhatsApp para "
            "trocar ou devolver. Desmarque só para contar quantidade de verdade."
        ),
    )
    estoque = models.IntegerField(default=0)
    estoque_minimo = models.PositiveIntegerField(
        default=5, help_text="Abaixo disso o painel emite alerta."
    )

    # mantido só para a migração de dados levar os valores antigos para a FK
    linha_antiga = models.CharField(max_length=10, blank=True, db_index=True, editable=False)
    linha = models.ForeignKey(
        "catalog.LinhaProduto",
        null=True, blank=True, on_delete=models.SET_NULL, related_name="produtos",
        help_text="Define o selo do produto e em qual vitrine ele aparece. "
                  "Pode criar uma linha nova digitando o nome.",
    )

    destaque = models.BooleanField(
        "maior sucesso", default=False,
        help_text="Entra na vitrine Maiores sucessos da home. Marcas inteiras: no cadastro da marca.",
    )
    lancamento = models.BooleanField(default=False)
    publicado = models.BooleanField(default=True)
    vendas = models.PositiveIntegerField(default=0, editable=False)

    promocao_ate = models.DateTimeField(
        null=True, blank=True, help_text="Data-limite da oferta (ativa o contador)."
    )

    objects = ProdutoQuerySet.as_manager()

    class Meta:
        ordering = ["-destaque", "-criado_em"]
        verbose_name = "produto"
        verbose_name_plural = "produtos"
        indexes = [
            models.Index(fields=["publicado", "destaque"]),
            models.Index(fields=["categoria", "publicado"]),
        ]

    def get_absolute_url(self):
        return reverse("catalog:produto", args=[self.slug])

    # ---------------------------------------------------------- variacoes
    @property
    def tem_variacoes(self):
        return self.variacoes.exists()

    @property
    def variacao_padrao(self):
        """A variação escolhida de saída — a marcada, ou a mais barata."""
        return (
            self.variacoes.filter(padrao=True).first()
            or self.variacoes.order_by("preco").first()
        )

    @property
    def variacoes_disponiveis(self):
        return self.variacoes.filter(ativo=True).order_by("preco")

    # ------------------------------------------------------------- precos
    @property
    def promocao_vigente(self):
        """Há desconto real sobre o preço que o cliente vai pagar?

        Com variações, quem manda no preço é a variação. Olhar só o
        `preco_promocional` do produto fazia o card estampar "−10%" ao lado de
        um preço cheio — uma promessa de desconto que a loja não daria.
        """
        variacao = self.variacao_padrao
        if variacao:
            return variacao.promocao_vigente
        if self.preco_promocional is None:
            return False
        if self.promocao_ate and self.promocao_ate < timezone.now():
            return False
        return self.preco_promocional < self.preco

    @property
    def preco_cheio(self) -> Decimal:
        """Preço riscado. Igual ao atual quando não há promoção."""
        variacao = self.variacao_padrao
        if variacao:
            return variacao.preco
        return self.preco

    @property
    def preco_atual(self) -> Decimal:
        """Preço de compra avulsa, já considerando promoção vigente.

        Com variações, o preço da vitrine é o da variação padrão — é o que
        o cliente vê marcado ao abrir o produto.
        """
        variacao = self.variacao_padrao
        if variacao:
            return variacao.preco_atual
        return self.preco_promocional if self.promocao_vigente else self.preco

    @property
    def preco_a_partir_de(self) -> Decimal:
        """Menor preço entre as variações — para o card dizer "a partir de"."""
        variacoes = self.variacoes_disponiveis
        if variacoes:
            return min(v.preco_atual for v in variacoes)
        return self.preco_atual

    @property
    def desconto_assinatura(self) -> int:
        """Percentual efetivo: o do produto, ou o global da loja.

        Deixar o campo do produto vazio é o caso comum — assim o lojista
        muda o desconto do site inteiro num lugar só.
        """
        if self.desconto_assinatura_proprio is not None:
            return self.desconto_assinatura_proprio

        from apps.core.models import SiteConfig

        return SiteConfig.load().desconto_assinatura_padrao

    @property
    def desconto_assinatura_e_global(self) -> bool:
        return self.desconto_assinatura_proprio is None

    @property
    def preco_assinatura(self) -> Decimal:
        """Preço por ciclo de assinatura."""
        if not self.permite_assinatura:
            return self.preco_atual
        fator = (CEM - Decimal(self.desconto_assinatura)) / CEM
        return (self.preco_atual * fator).quantize(Decimal("0.01"))

    @property
    def economia_assinatura(self) -> Decimal:
        return self.preco_atual - self.preco_assinatura

    @property
    def linha_nome(self) -> str:
        """Nome da linha, como o lojista cadastrou. Sem linha, sem selo."""
        return self.linha.nome if self.linha_id and self.linha.ativo else ""

    @property
    def linha_estilo(self) -> str:
        """Cores e tamanho do selo desta linha, para o atributo style."""
        return self.linha.estilo_css if self.linha_id and self.linha.ativo else ""

    @property
    def percentual_desconto(self) -> int:
        if not self.promocao_vigente:
            return 0
        cheio, atual = self.preco_cheio, self.preco_atual
        if not cheio or cheio <= atual:
            return 0
        return int(round((cheio - atual) / cheio * 100))

    # ------------------------------------------------------------ estoque
    @property
    def estoque_total(self):
        """Soma das variações ativas, ou o estoque próprio."""
        if self.tem_variacoes:
            return sum(v.estoque for v in self.variacoes_disponiveis)
        return self.estoque

    @property
    def em_estoque(self):
        # sem controle: sempre comprável, mesmo com quantidade zerada
        if self.sem_controle_estoque:
            return True
        return self.estoque_total > 0

    @property
    def estoque_baixo(self):
        if self.sem_controle_estoque:
            return False
        return 0 < self.estoque_total <= self.estoque_minimo

    @property
    def rotulo_estoque(self):
        if self.sem_controle_estoque:
            return "Disponível"
        total = self.estoque_total
        if total <= 0:
            return "Esgotado"
        if self.estoque_baixo:
            return f"Últimas {total} unidades"
        return f"Em estoque - {total} unidades"

    # -------------------------------------------------------------- midia
    @property
    def imagem_principal(self):
        return self.imagens.first()

    @property
    def foto_principal(self):
        """O arquivo da capa — o mesmo tipo que `VariacaoProduto.foto`."""
        principal = self.imagem_principal
        return principal.imagem if principal else None

    def save(self, *args, **kwargs):
        """Atualiza a cópia sem acento antes de gravar."""
        self.nome_normalizado = normalizar_busca(
            " ".join(filter(None, [self.nome, self.palavras_chave]))
        )
        self.busca_normalizada = normalizar_busca(
            " ".join(filter(None, [
                self.nome, self.resumo, self.sku, self.palavras_chave, self.descricao,
            ]))
        )
        super().save(*args, **kwargs)

    @property
    def na_lixeira(self) -> bool:
        return self.excluido_em is not None

    def mandar_para_lixeira(self):
        """Tira da loja sem apagar nada. Idempotente."""
        if self.excluido_em:
            return self
        self.excluido_em = timezone.now()
        self.save(update_fields=["excluido_em", "atualizado_em"])
        return self

    def restaurar(self):
        """Devolve à loja com a publicação que tinha antes."""
        if not self.excluido_em:
            return self
        self.excluido_em = None
        self.save(update_fields=["excluido_em", "atualizado_em"])
        return self

    @property
    def fotos_do_hover(self):
        """Até quatro fotos para o card trocar enquanto o mouse está em cima.

        Quem está escolhendo ração quer ver a embalagem de outro ângulo sem
        abrir o produto. Com uma foto só, não há o que passar.
        """
        return [img.imagem for img in self.imagens.all()[:4]]

    @property
    def lista_beneficios(self):
        return [linha.strip() for linha in self.beneficios.splitlines() if linha.strip()]

    def foi_comprado_por(self, usuario) -> bool:
        """True se o usuário tem um pedido entregue/enviado com este produto.

        Só quem recebeu pode avaliar: sem isso a vitrine vira mural aberto.
        """
        if not usuario or not usuario.is_authenticated:
            return False
        from apps.orders.models import Pedido

        return self.itens_pedido.filter(
            pedido__usuario=usuario,
            pedido__status__in=[
                Pedido.Status.APROVADO,
                Pedido.Status.EM_SEPARACAO,
                Pedido.Status.SEPARADO,
                Pedido.Status.ENVIADO,
                Pedido.Status.ENTREGUE,
            ],
        ).exists()

    def similares(self, limite=4):
        """Produtos da mesma categoria — usados na recusa por falta de estoque."""
        return (
            Produto.objects.vitrine()
            .filter(categoria=self.categoria)
            .filter(Q(estoque__gt=0) | Q(sem_controle_estoque=True))
            .exclude(pk=self.pk)[:limite]
        )

    def baixar_estoque(self, quantidade, motivo="", pedido=None):
        """Registra saída de estoque de forma atômica e auditável."""
        Produto.objects.filter(pk=self.pk).update(
            estoque=models.F("estoque") - quantidade,
            vendas=models.F("vendas") + quantidade,
        )
        MovimentoEstoque.objects.create(
            produto=self,
            tipo=MovimentoEstoque.Tipo.SAIDA,
            quantidade=quantidade,
            motivo=motivo,
            pedido_referencia=pedido or "",
        )
        self.refresh_from_db(fields=["estoque", "vendas"])

    def repor_estoque(self, quantidade, motivo="", pedido=None):
        Produto.objects.filter(pk=self.pk).update(estoque=models.F("estoque") + quantidade)
        MovimentoEstoque.objects.create(
            produto=self,
            tipo=MovimentoEstoque.Tipo.ENTRADA,
            quantidade=quantidade,
            motivo=motivo,
            pedido_referencia=pedido or "",
        )
        self.refresh_from_db(fields=["estoque"])


class ProdutoImagem(models.Model):
    produto = models.ForeignKey(Produto, on_delete=models.CASCADE, related_name="imagens")
    imagem = models.ImageField(upload_to="produtos/")
    legenda = models.CharField(max_length=140, blank=True)
    ordem = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["ordem", "id"]
        verbose_name = "imagem do produto"
        verbose_name_plural = "imagens do produto"

    def __str__(self):
        return self.legenda or f"Imagem de {self.produto.nome}"


class MovimentoEstoque(TimeStampedModel):
    class Tipo(models.TextChoices):
        ENTRADA = "entrada", "Entrada"
        SAIDA = "saida", "Saída"
        AJUSTE = "ajuste", "Ajuste manual"

    produto = models.ForeignKey(Produto, on_delete=models.CASCADE, related_name="movimentos")
    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    quantidade = models.IntegerField()
    motivo = models.CharField(max_length=180, blank=True)
    pedido_referencia = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ["-criado_em"]
        verbose_name = "movimento de estoque"
        verbose_name_plural = "movimentos de estoque"

    def __str__(self):
        return f"{self.get_tipo_display()} · {self.quantidade} · {self.produto.nome}"


class Avaliacao(TimeStampedModel):
    produto = models.ForeignKey(Produto, on_delete=models.CASCADE, related_name="avaliacoes")
    autor = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="avaliacoes"
    )
    nota = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    titulo = models.CharField(max_length=120, blank=True)
    comentario = models.TextField(blank=True)
    aprovada = models.BooleanField(default=True)
    compra_verificada = models.BooleanField(
        "compra verificada",
        default=True,
        help_text="Marcado quando a avaliação veio de quem comprou o produto.",
    )

    class Meta:
        ordering = ["-criado_em"]
        unique_together = [("produto", "autor")]
        verbose_name = "avaliação"
        verbose_name_plural = "avaliações"

    def __str__(self):
        return f"{self.produto.nome} - {self.nota}"


class ListaDesejos(TimeStampedModel):
    usuario = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="desejos"
    )
    produto = models.ForeignKey(Produto, on_delete=models.CASCADE, related_name="desejado_por")

    class Meta:
        unique_together = [("usuario", "produto")]
        ordering = ["-criado_em"]
        verbose_name = "item da lista de desejos"
        verbose_name_plural = "lista de desejos"

    def __str__(self):
        return f"{self.usuario} - {self.produto}"


class VariacaoProduto(TimeStampedModel):
    """Uma apresentação do mesmo produto: 2kg, 3kg, 500g…

    Preço, estoque e foto vivem aqui porque mudam de tamanho para tamanho.
    Sem variações cadastradas, o produto se comporta como antes.
    """

    class Unidade(models.TextChoices):
        KG = "kg", "kg"
        G = "g", "g"
        L = "l", "L"
        ML = "ml", "mL"
        UN = "un", "un"

    produto = models.ForeignKey(
        Produto, on_delete=models.CASCADE, related_name="variacoes"
    )
    quantidade = models.DecimalField(
        "quantidade", max_digits=8, decimal_places=3,
        help_text="Ex.: 2 para 2kg, 500 para 500g.",
    )
    unidade = models.CharField(max_length=4, choices=Unidade.choices, default=Unidade.KG)

    sku = models.CharField("SKU", max_length=40, blank=True)
    preco = models.DecimalField(max_digits=10, decimal_places=2)
    preco_promocional = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    estoque = models.IntegerField(default=0)

    imagem = models.ImageField(
        upload_to="produtos/",
        blank=True,
        help_text="Foto desta apresentação. Vazio usa a foto principal do produto.",
    )

    padrao = models.BooleanField(
        "opção padrão", default=False,
        help_text="A que vem marcada ao abrir o produto.",
    )
    ativo = models.BooleanField(default=True)
    ordem = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["ordem", "preco"]
        unique_together = [("produto", "quantidade", "unidade")]
        verbose_name = "variação do produto"
        verbose_name_plural = "variações do produto"

    def __str__(self):
        return f"{self.produto.nome} — {self.rotulo}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.padrao:
            VariacaoProduto.objects.filter(produto=self.produto).exclude(
                pk=self.pk
            ).update(padrao=False)

    @property
    def rotulo(self):
        """`2kg`, `500g` — sem casas decimais quando o número é inteiro."""
        valor = self.quantidade.normalize()
        texto = format(valor, "f").rstrip("0").rstrip(".")
        return f"{texto}{self.get_unidade_display()}"

    @property
    def promocao_vigente(self):
        if self.preco_promocional is None:
            return False
        if self.produto.promocao_ate and self.produto.promocao_ate < timezone.now():
            return False
        return self.preco_promocional < self.preco

    @property
    def preco_atual(self) -> Decimal:
        return self.preco_promocional if self.promocao_vigente else self.preco

    @property
    def percentual_desconto(self) -> int:
        if not self.promocao_vigente:
            return 0
        return int(round((self.preco - self.preco_promocional) / self.preco * 100))

    @property
    def preco_assinatura(self) -> Decimal:
        if not self.produto.permite_assinatura:
            return self.preco_atual
        fator = (CEM - Decimal(self.produto.desconto_assinatura)) / CEM
        return (self.preco_atual * fator).quantize(Decimal("0.01"))

    @property
    def economia_assinatura(self) -> Decimal:
        return self.preco_atual - self.preco_assinatura

    @property
    def em_estoque(self):
        if self.produto.sem_controle_estoque:
            return True
        return self.estoque > 0

    @property
    def foto(self):
        """A foto desta variação, ou a principal do produto."""
        if self.imagem:
            return self.imagem
        principal = self.produto.imagem_principal
        return principal.imagem if principal else None

    def baixar_estoque(self, quantidade, motivo="", pedido=None):
        VariacaoProduto.objects.filter(pk=self.pk).update(
            estoque=models.F("estoque") - quantidade
        )
        Produto.objects.filter(pk=self.produto_id).update(
            vendas=models.F("vendas") + quantidade
        )
        MovimentoEstoque.objects.create(
            produto=self.produto,
            tipo=MovimentoEstoque.Tipo.SAIDA,
            quantidade=quantidade,
            motivo=f"{motivo} ({self.rotulo})".strip(),
            pedido_referencia=pedido or "",
        )
        self.refresh_from_db(fields=["estoque"])

    def repor_estoque(self, quantidade, motivo="", pedido=None):
        VariacaoProduto.objects.filter(pk=self.pk).update(
            estoque=models.F("estoque") + quantidade
        )
        MovimentoEstoque.objects.create(
            produto=self.produto,
            tipo=MovimentoEstoque.Tipo.ENTRADA,
            quantidade=quantidade,
            motivo=f"{motivo} ({self.rotulo})".strip(),
            pedido_referencia=pedido or "",
        )
        self.refresh_from_db(fields=["estoque"])
