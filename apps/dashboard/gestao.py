"""Telas nativas de conteúdo do painel.

Cada seção descreve um model, o formulário e as colunas da listagem. As
views são genéricas — assim banners, categorias, marcas, espécies, cupons e
páginas ganham a mesma tela, sem sete arquivos quase iguais.

O admin do Django deixa de aparecer para o lojista: fica só para o analista,
via o caminho técnico do admin, restrito a quem tem a marca `desenvolvedor`.
"""
from dataclasses import dataclass, field
from typing import Callable

from django import forms

from apps.catalog.models import (Categoria, DestaqueBusca, Especie, SinonimoBusca,
                                 LinhaProduto, Marca)
from apps.core.models import (Banner, Diferencial, Pagina, PromocaoDestaque,
                              SiteConfig, VideoInstagram)
from apps.assistant.models import Atendente
from apps.orders.models import Cupom
from apps.shipping.models import DIAS_SEMANA, Cidade, Localidade, RegraEntrega

from .forms import CLASSE, _EstilizadoMixin


# ══════════════════════════════════════════════════════════ formulários
class ConfiguracaoBannersForm(_EstilizadoMixin, forms.ModelForm):
    banners_padronizar = forms.TypedChoiceField(
        label="Padronizar tamanho (modo faixa)", choices=(("sim", "Sim"), ("nao", "Não")),
        coerce=lambda valor: valor == "sim",
        help_text="Sim: moldura igual, com a arte inteira. Não: tamanhos variados, na proporção original.",
    )

    class Meta:
        model = SiteConfig
        fields = ("banners_padronizar", "banners_formato", "banners_ajuste")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial["banners_padronizar"] = "sim" if self.instance.banners_padronizar else "nao"
        # o ajuste tem padrão no modelo: faltando no envio, fica o que está
        self.fields["banners_ajuste"].required = False

    def clean_banners_ajuste(self):
        return self.cleaned_data.get("banners_ajuste") or self.instance.banners_ajuste


class BannerForm(_EstilizadoMixin, forms.ModelForm):
    class Meta:
        model = Banner
        fields = ("posicao", "selo", "titulo", "subtitulo", "imagem", "imagem_movel", "video",
                  "tempo_exibicao", "cor_fundo", "texto_botao", "tipo_destino", "link",
                  "categoria_destino", "produtos", "ordem", "publicado")
        widgets = {
            "subtitulo": forms.Textarea(attrs={"rows": 2}),
            "cor_fundo": forms.TextInput(attrs={"type": "color"}),
            "link": forms.TextInput(attrs={"placeholder": "/catalogo/"}),
            "produtos": forms.CheckboxSelectMultiple(attrs={"class": "lista-produtos-banner"}),
        }

    def __init__(self, *args, **kwargs):
        from apps.catalog.models import Produto

        super().__init__(*args, **kwargs)
        self.fields["produtos"].queryset = (
            Produto.objects.publicados().order_by("nome")
        )
        self.fields["produtos"].help_text = (
            "Escolha os produtos do catálogo. Com destino ‘Produtos selecionados’, "
            "um produto abre sua página; vários abrem uma seleção no catálogo. "
            "Na faixa de produtos, cada foto tem seu próprio link."
        )
        self.fields["produtos"].label = "Produtos selecionados"
        self.fields["categoria_destino"].queryset = Categoria.objects.publicados().order_by("nome")
        for campo in ("tempo_exibicao", "tipo_destino"):
            self.fields[campo].required = False
        self.fields["posicao"].help_text = (
            "“Apresentação” é o bloco de vídeo/foto no topo da home — é o que "
            "o cliente vê primeiro no celular."
        )
        self.fields["imagem"].help_text = (
            "Sugestão para modo faixa: 1600 × 500 px. Para paisagem: 1600 × 900 px. "
            "Em tamanhos variados, a proporção original é preservada. "
            "Na apresentação com vídeo, esta imagem é o quadro que aparece "
            "enquanto o vídeo carrega."
        )

    def clean(self):
        dados = super().clean()
        posicao = dados.get("posicao")
        for campo in ("tempo_exibicao", "tipo_destino"):
            if dados.get(campo) in (None, ""):
                dados[campo] = getattr(self.instance, campo)
        destino = dados.get("tipo_destino")
        if destino == Banner.TipoDestino.LINK and not dados.get("link"):
            self.add_error("link", "Informe o link que o banner deve abrir.")
        if destino == Banner.TipoDestino.PRODUTOS and not dados.get("produtos"):
            self.add_error("produtos", "Escolha ao menos um produto do catálogo.")
        if destino == Banner.TipoDestino.CATEGORIA and not dados.get("categoria_destino"):
            self.add_error("categoria_destino", "Escolha a categoria que o banner deve abrir.")

        if posicao == Banner.Posicao.APRESENTACAO:
            # sem mídia o slide sairia como um retângulo preto
            tem_midia = dados.get("video") or dados.get("imagem") or self.instance.tem_midia
            if not tem_midia:
                self.add_error(
                    "imagem",
                    "A apresentação precisa de um vídeo ou de uma foto para exibir.",
                )

        if posicao == Banner.Posicao.PRODUTOS and not (
            dados.get("produtos") or self.instance.pk
        ):
            self.add_error("produtos", "Escolha ao menos um produto para a faixa.")

        return dados

    def clean_link(self):
        from django.core.validators import URLValidator
        from django.core.exceptions import ValidationError

        link = self.cleaned_data.get("link", "").strip()
        if any(ord(caractere) < 32 for caractere in link):
            raise forms.ValidationError("O link não pode conter quebras de linha ou tabulações.")
        if link and not (link.startswith("/") and not link.startswith("//") and "\\" not in link):
            try:
                URLValidator(schemes=["http", "https"])(link)
            except ValidationError:
                raise forms.ValidationError("Use um endereço https:// ou um caminho da loja, como /catalogo/.")
        return link


class VideoInstagramForm(_EstilizadoMixin, forms.ModelForm):
    """Cadastro manual dos vídeos — funciona sem token nenhum."""

    class Meta:
        model = VideoInstagram
        fields = ("titulo", "legenda", "video", "capa", "link", "ordem", "publicado")
        widgets = {
            "link": forms.TextInput(attrs={"placeholder": "https://instagram.com/p/..."}),
            "legenda": forms.TextInput(attrs={"placeholder": "Uma linha sobre o vídeo"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["titulo"].help_text = "Aparece embaixo do círculo, como o @ de um story."


class DiferencialForm(_EstilizadoMixin, forms.ModelForm):
    ICONES = [
        ("caminhao", "Caminhão (entrega)"), ("raio", "Raio (rapidez)"),
        ("refresh", "Ciclo (assinatura)"), ("escudo", "Escudo (segurança)"),
        ("medalha", "Medalha (qualidade)"), ("folha", "Folha (natural)"),
        ("relogio", "Relógio (prazo)"), ("cartao", "Cartão (pagamento)"),
    ]
    icone = forms.ChoiceField(choices=ICONES, label="Ícone")

    class Meta:
        model = Diferencial
        fields = ("titulo", "descricao", "icone", "ordem", "publicado")


class PaginaForm(_EstilizadoMixin, forms.ModelForm):
    class Meta:
        model = Pagina
        fields = ("nome", "resumo", "conteudo", "ordem_rodape", "publicado")
        widgets = {
            "conteudo": forms.Textarea(attrs={"rows": 12}),
            "resumo": forms.TextInput(attrs={"placeholder": "Uma linha de resumo"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["ordem_rodape"].help_text = "0 esconde do rodapé."
        self.fields["conteudo"].help_text = "Aceita HTML simples (<p>, <b>, <ul>)."


class CategoriaForm(_EstilizadoMixin, forms.ModelForm):
    class Meta:
        model = Categoria
        fields = ("nome", "pai", "icone", "descricao", "imagem",
                  "ordem", "exibir_no_menu", "destaque_home", "publicado")
        widgets = {"descricao": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["pai"].empty_label = "Categoria principal"
        # uma categoria não pode ser filha de si mesma nem das próprias filhas
        if self.instance.pk:
            descendentes = self.instance.ramo_ids
            self.fields["pai"].queryset = Categoria.objects.exclude(pk__in=descendentes)


class MarcaForm(_EstilizadoMixin, forms.ModelForm):
    class Meta:
        model = Marca
        fields = ("nome", "logo", "descricao", "site", "destaque", "sucesso", "ordem", "publicado")
        widgets = {"descricao": forms.Textarea(attrs={"rows": 2})}


class EspecieForm(_EstilizadoMixin, forms.ModelForm):
    class Meta:
        model = Especie
        fields = ("nome", "grupo", "nome_cientifico", "imagem", "credito_imagem",
                  "descricao", "ordem", "destaque_home", "publicado")
        widgets = {"descricao": forms.Textarea(attrs={"rows": 2})}


class CupomForm(_EstilizadoMixin, forms.ModelForm):
    class Meta:
        model = Cupom
        fields = ("codigo", "descricao", "tipo", "valor", "valor_minimo",
                  "usos_maximos", "valido_de", "valido_ate", "produtos", "ativo")
        widgets = {
            "codigo": forms.TextInput(attrs={"placeholder": "BEMVINDO10", "autocapitalize": "characters"}),
            "produtos": forms.CheckboxSelectMultiple(attrs={"class": "lista-produtos-banner"}),
            "valor": forms.NumberInput(attrs={"step": "0.01", "inputmode": "decimal"}),
            "valor_minimo": forms.NumberInput(attrs={"step": "0.01", "inputmode": "decimal"}),
            "valido_de": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
            "valido_ate": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for campo in ("valido_de", "valido_ate"):
            self.fields[campo].input_formats = ["%Y-%m-%dT%H:%M"]
        self.fields["usos_maximos"].help_text = "0 = ilimitado."

        from apps.catalog.models import Produto

        # os já escolhidos continuam na lista mesmo se saírem da loja,
        # para salvar o cupom não apagar a escolha sem ninguém ver
        atuais = self.instance.produtos.all() if self.instance.pk else Produto.objects.none()
        self.fields["produtos"].queryset = (
            Produto.objects.publicados() | Produto.objects.filter(pk__in=atuais)
        ).distinct().order_by("nome")
        self.fields["produtos"].required = False
        self.fields["produtos"].label = "Vale só para estes produtos"
        self.fields["produtos"].help_text = (
            "Deixe tudo desmarcado para o cupom valer no carrinho inteiro. "
            "Marcando produtos, o desconto é calculado só sobre eles (todas as "
            "apresentações), e o valor mínimo também conta só esses itens."
        )


class CidadeForm(_EstilizadoMixin, forms.ModelForm):
    """Dias da semana como caixinhas — ninguém deveria digitar "0,2,4"."""

    dias = forms.MultipleChoiceField(
        choices=DIAS_SEMANA,
        widget=forms.CheckboxSelectMultiple,
        required=False,
        label="Entrega nestes dias",
        help_text="Nenhum marcado = de segunda a sexta.",
    )

    class Meta:
        model = Cidade
        fields = ("nome", "uf", "sede", "frete", "frete_gratis_acima_de",
                  "somente_centro", "frete_a_combinar", "horario_a_partir_de", "prazo_dias", "observacao", "ordem", "ativo")
        widgets = {
            "uf": forms.TextInput(attrs={"maxlength": 2, "autocapitalize": "characters"}),
            "frete": forms.NumberInput(attrs={"step": "0.01", "inputmode": "decimal"}),
            "frete_gratis_acima_de": forms.NumberInput(
                attrs={"step": "0.01", "inputmode": "decimal", "placeholder": "usa o padrão da loja"}
            ),
            "horario_a_partir_de": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
            "observacao": forms.TextInput(
                attrs={"placeholder": "Ex.: entregamos só no centro"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["horario_a_partir_de"].input_formats = ["%H:%M"]
        if self.instance.pk and self.instance.dias_entrega:
            self.fields["dias"].initial = [str(d) for d in self.instance.dias]

    def save(self, commit=True):
        cidade = super().save(commit=False)
        cidade.dias_entrega = ",".join(self.cleaned_data.get("dias") or [])
        if commit:
            cidade.save()
        return cidade


class AtendenteForm(_EstilizadoMixin, forms.ModelForm):
    """Atendente do chat: cria (ou liga) o acesso dele junto.

    Quem é cadastrado aqui entra no painel e só vê a tela de Atendimento —
    serve para pôr gente de outras lojas Agrocampo respondendo sem dar acesso
    a pedidos, produtos e configurações.
    """

    email = forms.EmailField(label="E-mail de acesso")
    senha = forms.CharField(
        label="Senha", required=False, widget=forms.PasswordInput(render_value=False),
        help_text="Mínimo de 8 caracteres. Na edição, deixe vazio para manter a atual.",
    )

    class Meta:
        model = Atendente
        fields = ("nome", "loja", "ativo")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["email"].initial = self.instance.usuario.email
        # e-mail e senha logo depois do nome, antes da loja
        ordem = ["nome", "email", "senha", "loja", "ativo"]
        self.order_fields(ordem)

    def clean_email(self):
        from apps.accounts.models import User

        email = self.cleaned_data["email"].strip().lower()
        outro = User.objects.filter(email__iexact=email)
        if self.instance.pk:
            outro = outro.exclude(pk=self.instance.usuario_id)
        dono = outro.first()
        if dono and hasattr(dono, "atendente"):
            raise forms.ValidationError("Este e-mail já é de outro atendente.")
        return email

    def clean(self):
        dados = super().clean()
        senha = dados.get("senha") or ""
        from apps.accounts.models import User

        existe = User.objects.filter(email__iexact=dados.get("email", "")).exists()
        if not self.instance.pk and not existe and len(senha) < 8:
            self.add_error("senha", "Crie uma senha com pelo menos 8 caracteres.")
        elif senha and len(senha) < 8:
            self.add_error("senha", "A senha precisa ter pelo menos 8 caracteres.")
        return dados

    def save(self, commit=True):
        from apps.accounts.models import User

        at = super().save(commit=False)
        email, senha = self.cleaned_data["email"], self.cleaned_data.get("senha")
        if at.pk:
            usuario = at.usuario
            if usuario.email != email:
                usuario.email = email
                usuario.username = email
        else:
            usuario = User.objects.filter(email__iexact=email).first()
            if not usuario:
                usuario = User(email=email, username=email, first_name=at.nome.split(" ")[0])
                usuario.set_unusable_password()
        # cliente comum vira atendente; lojista/admin continua como está
        if usuario.papel == User.Papel.CLIENTE:
            usuario.papel = User.Papel.ATENDENTE
        if senha:
            usuario.set_password(senha)
        usuario.save()
        at.usuario = usuario
        at.save()
        return at


class LocalidadeForm(_EstilizadoMixin, forms.ModelForm):
    class Meta:
        model = Localidade
        fields = ("cidade", "nome", "frete_adicional", "acesso_por_barco",
                  "prazo_extra_dias", "observacao", "ativo")
        widgets = {
            "nome": forms.TextInput(
                attrs={"placeholder": "Ilha de Guaibim, Povoado do Retiro…"}
            ),
            "frete_adicional": forms.NumberInput(
                attrs={"step": "0.01", "inputmode": "decimal"}
            ),
            "observacao": forms.TextInput(attrs={"placeholder": "Ex.: só de manhã"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cidade"].queryset = Cidade.objects.atendidas()
        self.fields["nome"].help_text = (
            "Vale o nome que o cliente usa, mesmo que não exista no mapa."
        )


class RegraEntregaForm(_EstilizadoMixin, forms.ModelForm):
    ICONES = [
        ("caminhao", "Caminhão (entrega)"), ("relogio", "Relógio (horário)"),
        ("info", "Informação"), ("alerta", "Alerta"), ("escudo", "Escudo"),
    ]
    icone = forms.ChoiceField(choices=ICONES, label="Ícone")

    class Meta:
        model = RegraEntrega
        fields = ("titulo", "mensagem", "momento", "icone", "destaque",
                  "cidade", "ordem", "ativo")
        widgets = {"mensagem": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cidade"].queryset = Cidade.objects.atendidas()
        self.fields["cidade"].empty_label = "Todas as cidades"


class SinonimoBuscaForm(_EstilizadoMixin, forms.ModelForm):
    """Um grupo de palavras que a busca trata como iguais."""

    class Meta:
        model = SinonimoBusca
        fields = ("termos", "ativo")
        widgets = {
            "termos": forms.TextInput(attrs={
                "placeholder": "cão, cachorro, canino, dog",
            }),
        }


class DestaqueBuscaForm(_EstilizadoMixin, forms.ModelForm):
    """Quais produtos sobem para o topo quando o cliente busca certos termos."""

    class Meta:
        model = DestaqueBusca
        fields = ("termos", "produtos", "marca", "linha", "ordem", "ativo")
        widgets = {
            "termos": forms.TextInput(attrs={
                "placeholder": "ração para cachorro, racao cachorro, cão",
            }),
            "produtos": forms.CheckboxSelectMultiple(attrs={"class": "lista-produtos-banner"}),
        }

    def __init__(self, *args, **kwargs):
        from apps.catalog.models import Produto

        super().__init__(*args, **kwargs)
        self.fields["produtos"].queryset = Produto.objects.publicados().order_by("nome")
        self.fields["produtos"].required = False
        self.fields["produtos"].help_text = (
            "Escolha os produtos que devem aparecer primeiro. Se preferir, "
            "deixe vazio e use a marca ou a linha inteira abaixo."
        )
        self.fields["marca"].queryset = Marca.objects.publicados().order_by("nome")
        self.fields["linha"].queryset = LinhaProduto.objects.filter(ativo=True)
        self.fields["linha"].help_text = (
            "Ex.: a linha Special Care inteira na frente de quem busca ração de cachorro."
        )

    def clean(self):
        dados = super().clean()
        if not (dados.get("produtos") or dados.get("marca") or dados.get("linha")):
            raise forms.ValidationError(
                "Escolha ao menos um produto, uma marca ou uma linha — senão o "
                "destaque não tem o que mostrar."
            )
        return dados


class LinhaProdutoForm(_EstilizadoMixin, forms.ModelForm):
    """As linhas da loja — nome, cor do selo e vitrine — editáveis aqui.

    Eram três opções fixas no código (ouro, prata, bronze). Virou cadastro:
    o lojista renomeia, muda a cor do selo, liga ou desliga a vitrine e cria
    quantas linhas quiser.
    """

    class Meta:
        model = LinhaProduto
        fields = ("nome", "cor", "selo_imagem", "selo_tamanho",
                  "vitrine_titulo", "vitrine_ativa", "vitrine_produtos",
                  "ordem", "ativo")

        widgets = {
            "vitrine_titulo": forms.TextInput(attrs={
                "placeholder": "Vazio usa “Mais vendidos — nome da linha”",
            }),
            # cor livre: seletor do sistema, com as cinco clássicas à mão
            "cor": forms.TextInput(attrs={"type": "color", "list": "cores-de-linha"}),
            "vitrine_produtos": forms.CheckboxSelectMultiple(
                attrs={"class": "lista-produtos-banner"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["nome"].help_text = (
            "É o que aparece no selo do produto e no filtro do catálogo."
        )
        self.fields["cor"].help_text = (
            "Vale para a medalha desenhada pelo site, o fio no topo do card e a "
            "etiqueta da linha. Com PNG próprio, só o fio e a etiqueta usam a cor."
        )
        self.fields["selo_tamanho"].widget.attrs.update({"inputmode": "numeric"})
        self.fields["vitrine_ativa"].help_text = (
            "A vitrine só aparece se houver produto publicado nesta linha."
        )
        from apps.catalog.models import Produto

        # só os produtos desta linha: escolher fora dela misturaria vitrines
        linha_atual = self.instance if self.instance.pk else None
        self.fields["vitrine_produtos"].queryset = (
            Produto.objects.publicados().filter(linha=linha_atual).order_by("nome")
            if linha_atual else Produto.objects.none()
        )
        self.fields["vitrine_produtos"].required = False
        self.fields["vitrine_produtos"].help_text = (
            "Marque até 8. Sem nenhum marcado, a vitrine mostra sozinha os 8 "
            "mais vendidos da linha. Linha nova: salve primeiro para escolher."
        )


# ══════════════════════════════════════════════════════════ registro
class PromocaoDestaqueForm(_EstilizadoMixin, forms.ModelForm):
    """Bloco de promoção com prazo e posição na home."""

    class Meta:
        model = PromocaoDestaque
        fields = ("titulo", "texto", "imagem", "produto", "link", "texto_botao",
                  "cor_fundo", "inicio", "fim", "posicao", "ordem", "ativo")
        widgets = {
            "texto": forms.Textarea(attrs={"rows": 3}),
            "inicio": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
            "fim": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
            "cor_fundo": forms.TextInput(attrs={"type": "color"}),
            "link": forms.TextInput(attrs={"placeholder": "Vazio usa o link do produto"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from apps.catalog.models import Produto

        self.fields["produto"].queryset = Produto.objects.filter(publicado=True).order_by("nome")
        self.fields["produto"].required = False
        self.fields["posicao"] = forms.ChoiceField(
            label="Aparece logo depois de",
            choices=[(c, r) for c, r in SiteConfig.SECOES_HOME],
            initial=self.instance.posicao if self.instance.pk else "sucessos",
        )
        self.fields["posicao"].widget.attrs["class"] = CLASSE
        for campo in ("inicio", "fim"):
            self.fields[campo].input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"]

    def clean(self):
        dados = super().clean()
        if dados.get("inicio") and dados.get("fim") and dados["fim"] <= dados["inicio"]:
            self.add_error("fim", "O fim precisa ser depois do início.")
        return dados


@dataclass
class Secao:
    slug: str
    titulo: str
    singular: str
    model: type
    form: type
    colunas: list           # [(rótulo, callable(obj) -> str|bool)]
    # campo com default tem que vir depois dos obrigatórios
    artigo: str = "Novo"    # "Novo banner" x "Nova marca"
    grupo: str = "Loja"     # agrupa as abas: dez numa linha só vira sopa
    icone: str = "i-config"
    descricao: str = ""
    ordenacao: tuple = ("id",)
    busca: tuple = ()
    relacionados: tuple = field(default_factory=tuple)

    def queryset(self):
        qs = self.model.objects.all()
        if self.relacionados:
            qs = qs.select_related(*self.relacionados)
        return qs.order_by(*self.ordenacao)


def _sim_nao(valor):
    return bool(valor)


SECOES: dict[str, Secao] = {
    "banners": Secao(
        slug="banners", titulo="Banners da home", singular="banner",
        model=Banner, form=BannerForm, icone="i-imagem",
        descricao=(
            "Configure imagens, vídeos, tempo de exibição e destinos dos banners. "
            "No estilo Vitrine, carrossel principal e apresentação entram na sequência de slides."
        ),
        ordenacao=("ordem", "-criado_em"),
        busca=("titulo", "subtitulo"),
        colunas=[
            ("Título", lambda o: o.titulo),
            ("Selo", lambda o: o.selo or "—"),
            ("Posição", lambda o: o.get_posicao_display()),
            ("Produtos", lambda o: o.produtos.count() or "—"),
            ("Mídia", lambda o: (
                "⏳ processando vídeo…" if o.video_pendente
                else "⚠ vídeo falhou" if o.video_status == o.Processamento.FALHOU
                else "vídeo" if o.video else "foto" if o.imagem else "—"
            )),
            ("Destino", lambda o: "⚠ catálogo inteiro" if o.destino_vago else "ok"),
            ("Ordem", lambda o: o.ordem),
            ("No ar", lambda o: o.publicado),
        ],
    ),
    "instagram": Secao(
        slug="instagram", titulo="Vídeos do Instagram", singular="vídeo",
        model=VideoInstagram, form=VideoInstagramForm, icone="i-instagram",
        descricao=(
            "Os vídeos que aparecem na home no lugar do blog. Suba como saiu do "
            "celular: a loja comprime e tira a capa sozinha."
        ),
        ordenacao=("ordem", "-criado_em"),
        busca=("titulo", "legenda"),
        colunas=[
            ("Título", lambda o: o.titulo or "—"),
            ("Legenda", lambda o: o.legenda[:40] or "—"),
            ("Vídeo", lambda o: (
                "⏳ processando…" if o.video_pendente
                else "⚠ falhou" if o.video_status == o.Processamento.FALHOU
                else "pronto" if o.video_otimizado else "—"
            )),
            ("Ordem", lambda o: o.ordem),
            ("No ar", lambda o: o.publicado),
        ],
    ),
    "diferenciais": Secao(
        slug="diferenciais", artigo="Nova", titulo="Faixa de garantias", singular="garantia",
        model=Diferencial, form=DiferencialForm, icone="i-escudo",
        descricao="A faixa logo abaixo do banner. Apagar todas esconde a faixa.",
        ordenacao=("ordem",),
        busca=("titulo", "descricao"),
        colunas=[
            ("Título", lambda o: o.titulo),
            ("Descrição", lambda o: o.descricao or "—"),
            ("Ordem", lambda o: o.ordem),
            ("No ar", lambda o: o.publicado),
        ],
    ),
    "promocoes": Secao(
        slug="promocoes", artigo="Nova", titulo="Promoções em destaque", singular="promoção",
        model=PromocaoDestaque, form=PromocaoDestaqueForm, icone="i-raio",
        descricao=(
            "Um bloco chamativo com começo e fim, encaixado depois da seção que "
            "você escolher. Passou o prazo, ele some sozinho."
        ),
        ordenacao=("ordem", "-inicio"),
        busca=("titulo", "texto"),
        relacionados=("produto",),
        colunas=[
            ("Título", lambda o: o.titulo),
            ("Produto", lambda o: o.produto.nome if o.produto else "—"),
            ("Início", lambda o: o.inicio.strftime("%d/%m %H:%M")),
            ("Fim", lambda o: o.fim.strftime("%d/%m %H:%M")),
            ("Depois de", lambda o: dict(SiteConfig.SECOES_HOME).get(o.posicao, o.posicao)),
            ("No ar", lambda o: o.vigente),
        ],
    ),
    "paginas": Secao(
        slug="paginas", artigo="Nova", titulo="Páginas institucionais", singular="página",
        model=Pagina, form=PaginaForm, icone="i-info",
        descricao="Quem somos, trocas, entregas, privacidade — o que sai no rodapé.",
        ordenacao=("ordem_rodape", "nome"),
        busca=("nome", "conteudo"),
        colunas=[
            ("Página", lambda o: o.nome),
            ("Ordem no rodapé", lambda o: o.ordem_rodape or "escondida"),
            ("No ar", lambda o: o.publicado),
        ],
    ),
    "categorias": Secao(
        slug="categorias", artigo="Nova", titulo="Categorias", singular="categoria",
        model=Categoria, form=CategoriaForm, icone="i-estoque",
        descricao="A árvore do menu e dos atalhos da home.",
        ordenacao=("ordem", "nome"),
        busca=("nome",),
        relacionados=("pai",),
        colunas=[
            ("Categoria", lambda o: o.nome),
            ("Dentro de", lambda o: o.pai.nome if o.pai else "— principal —"),
            ("Produtos", lambda o: o.produtos.count()),
            ("No menu", lambda o: o.exibir_no_menu),
            ("Na home", lambda o: o.destaque_home),
            ("No ar", lambda o: o.publicado),
        ],
    ),
    "marcas": Secao(
        slug="marcas", artigo="Nova", titulo="Marcas", singular="marca",
        model=Marca, form=MarcaForm, icone="i-medalha",
        descricao="As marcas que a loja trabalha, exibidas na vitrine de marcas.",
        ordenacao=("ordem", "nome"),
        busca=("nome",),
        colunas=[
            ("Marca", lambda o: o.nome),
            ("Logo", lambda o: _sim_nao(o.logo)),
            ("Produtos", lambda o: o.produtos.count()),
            ("Na vitrine", lambda o: o.destaque),
            ("No ar", lambda o: o.publicado),
        ],
    ),
    "sinonimos-busca": Secao(
        slug="sinonimos-busca", titulo="Sinônimos da busca", singular="grupo de sinônimos",
        model=SinonimoBusca, form=SinonimoBuscaForm, icone="i-busca",
        descricao=(
            "Palavras que o cliente usa como se fossem a mesma. Com “cão, "
            "cachorro, canino” num grupo, quem busca qualquer uma acha as três."
        ),
        ordenacao=("termos",),
        busca=("termos",),
        colunas=[
            ("Palavras", lambda o: o.termos[:80]),
            ("No ar", lambda o: o.ativo),
        ],
    ),
    "destaques-busca": Secao(
        slug="destaques-busca", titulo="Destaques da busca", singular="destaque",
        model=DestaqueBusca, form=DestaqueBuscaForm, icone="i-busca",
        descricao=(
            "O que aparece primeiro quando o cliente procura. Ex.: buscou "
            "“ração para cachorro”, a linha Special Care vem na frente."
        ),
        ordenacao=("ordem", "-criado_em"),
        busca=("termos",),
        colunas=[
            ("Quando buscar", lambda o: o.termos[:50]),
            ("Produtos", lambda o: o.produtos.count() or "—"),
            ("Marca", lambda o: o.marca.nome if o.marca_id else "—"),
            ("Linha", lambda o: o.linha.nome if o.linha_id else "—"),
            ("Ordem", lambda o: o.ordem),
            ("No ar", lambda o: o.ativo),
        ],
    ),
    "linhas": Secao(
        slug="linhas", artigo="Nova", titulo="Linhas de produto", singular="linha",
        model=LinhaProduto, form=LinhaProdutoForm, icone="i-medalha",
        descricao="Premium, Super Premium, Especial… o nome, o selo e a vitrine de cada uma.",
        ordenacao=("ordem", "nome"),
        busca=("nome",),
        colunas=[
            ("Linha", lambda o: o.nome),
            ("Cor", lambda o: o.cor),
            ("Selo próprio", lambda o: _sim_nao(o.selo_imagem)),
            ("Produtos", lambda o: o.produtos.count()),
            ("Vitrine na home", lambda o: o.vitrine_ativa),
            ("Em uso", lambda o: o.ativo),
        ],
    ),
    "especies": Secao(
        slug="especies", artigo="Nova", titulo="Espécies", singular="espécie",
        model=Especie, form=EspecieForm, icone="i-folha",
        descricao="Navegação por animal: canário, calopsita, bovino, cão…",
        ordenacao=("grupo", "ordem", "nome"),
        busca=("nome", "nome_cientifico"),
        colunas=[
            ("Espécie", lambda o: o.nome),
            ("Grupo", lambda o: o.get_grupo_display()),
            ("Foto", lambda o: _sim_nao(o.imagem)),
            ("Na home", lambda o: o.destaque_home),
            ("No ar", lambda o: o.publicado),
        ],
    ),
    "cidades": Secao(
        slug="cidades", artigo="Nova", grupo="Entrega", titulo="Cidades atendidas", singular="cidade",
        model=Cidade, form=CidadeForm, icone="i-caminhao",
        descricao="Onde a loja entrega, com o frete e os dias de cada cidade.",
        ordenacao=("-sede", "ordem", "nome"),
        busca=("nome",),
        colunas=[
            ("Cidade", lambda o: o.rotulo),
            ("Sede", lambda o: o.sede),
            ("Frete", lambda o: "A combinar" if o.frete_a_combinar else f"R$ {o.frete:.2f}"),
            ("Dias", lambda o: o.dias_legivel),
            ("Prazo", lambda o: f"{o.prazo_dias} dia(s)"),
            ("Localidades", lambda o: o.localidades.count()),
            ("Atende", lambda o: o.ativo),
        ],
    ),
    "localidades": Secao(
        slug="localidades", artigo="Nova", grupo="Entrega", titulo="Ilhas e localidades",
        singular="localidade",
        model=Localidade, form=LocalidadeForm, icone="i-mapa",
        descricao=(
            "Povoados, ilhas e bairros com frete próprio — inclusive os que o "
            "mapa não conhece."
        ),
        ordenacao=("cidade__nome", "nome"),
        busca=("nome",),
        relacionados=("cidade",),
        colunas=[
            ("Localidade", lambda o: o.nome),
            ("Cidade", lambda o: o.cidade.nome),
            ("Acréscimo", lambda o: f"+ R$ {o.frete_adicional:.2f}"),
            ("De barco", lambda o: o.acesso_por_barco),
            ("Dias a mais", lambda o: o.prazo_extra_dias or "—"),
            ("Ativa", lambda o: o.ativo),
        ],
    ),
    "avisos-entrega": Secao(
        slug="avisos-entrega", grupo="Entrega", titulo="Avisos de entrega", singular="aviso",
        model=RegraEntrega, form=RegraEntregaForm, icone="i-info",
        descricao="Recados que o cliente lê durante a compra.",
        ordenacao=("ordem", "id"),
        busca=("titulo", "mensagem"),
        relacionados=("cidade",),
        colunas=[
            ("Aviso", lambda o: o.titulo),
            ("Onde aparece", lambda o: o.get_momento_display()),
            ("Cidade", lambda o: o.cidade.nome if o.cidade else "todas"),
            ("Destaque", lambda o: o.destaque),
            ("No ar", lambda o: o.ativo),
        ],
    ),
    "atendentes": Secao(
        slug="atendentes", grupo="Atendimento", titulo="Atendentes do chat", singular="atendente",
        model=Atendente, form=AtendenteForm, icone="i-chat",
        descricao=(
            "Pessoas das lojas Agrocampo que respondem aos clientes pelo chat do site. "
            "Cada uma entra no painel com o próprio e-mail e só vê a tela de Atendimento."
        ),
        ordenacao=("loja", "nome"),
        busca=("nome", "loja"),
        relacionados=("usuario",),
        colunas=[
            ("Nome", lambda o: o.nome),
            ("Loja", lambda o: o.loja),
            ("E-mail", lambda o: o.usuario.email),
            ("No chat agora", lambda o: o.online),
            ("Pode atender", lambda o: o.ativo),
        ],
    ),
    "cupons": Secao(
        slug="cupons", titulo="Cupons de desconto", singular="cupom",
        model=Cupom, form=CupomForm, icone="i-cartao",
        descricao="Códigos que o cliente digita no carrinho.",
        ordenacao=("-criado_em",),
        busca=("codigo", "descricao"),
        colunas=[
            ("Código", lambda o: o.codigo),
            ("Desconto", lambda o: (f"{o.valor:.0f}%" if o.tipo == "percentual"
                                    else f"R$ {o.valor:.2f}")),
            ("Mínimo", lambda o: f"R$ {o.valor_minimo:.2f}"),
            ("Vale para", lambda o: (lambda n: f"{n} produto{'s' if n > 1 else ''}" if n
                                     else "Carrinho inteiro")(o.produtos.count())),
            ("Usos", lambda o: f"{o.usos}/{o.usos_maximos or '∞'}"),
            ("Vigente", lambda o: o.vigente()),
        ],
    ),
}


def secoes_agrupadas():
    """As abas de conteúdo em grupos, na ordem de cadastro."""
    grupos: dict[str, list[Secao]] = {}
    for secao in SECOES.values():
        grupos.setdefault(secao.grupo, []).append(secao)
    return grupos
