from django import forms
from django.contrib.auth.forms import UserCreationForm

from .models import Endereco, User

CLASSE_INPUT = "campo"


class CadastroForm(UserCreationForm):
    """Cadastro do cliente.

    O WhatsApp é obrigatório: quando falta um item do pedido, é por ele que a
    loja combina a troca. Sem número, o cliente fica esperando sem saber.
    """

    first_name = forms.CharField(label="Nome", max_length=60)
    last_name = forms.CharField(label="Sobrenome", max_length=60, required=False)
    telefone = forms.CharField(
        label="WhatsApp",
        max_length=20,
        help_text="Falamos com você por aqui se faltar algum item do pedido.",
        widget=forms.TextInput(attrs={
            "placeholder": "(75) 99999-9999",
            "inputmode": "tel",
            "data-mask": "telefone",
            "autocomplete": "tel",
        }),
    )
    aceita_contato_whatsapp = forms.BooleanField(
        label="Pode falar comigo no WhatsApp sobre os meus pedidos",
        required=False,
        initial=True,
    )

    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "telefone", "cpf")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nome, campo in self.fields.items():
            if nome != "aceita_contato_whatsapp":
                campo.widget.attrs.setdefault("class", CLASSE_INPUT)
        self.fields["password1"].widget.attrs["placeholder"] = "Mínimo de 8 caracteres"

    def clean_email(self):
        email = self.cleaned_data["email"].lower().strip()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Já existe uma conta com este e-mail.")
        return email

    def clean_telefone(self):
        telefone = (self.cleaned_data.get("telefone") or "").strip()
        digitos = "".join(c for c in telefone if c.isdigit())
        # "+55 75 99999-9999" (preenchido pelo celular): tira o código do país
        if len(digitos) in (12, 13) and digitos.startswith("55"):
            digitos = digitos[2:]
        # 10 = fixo com DDD, 11 = celular com DDD
        if not 10 <= len(digitos) <= 11:
            raise forms.ValidationError(
                "Informe o número com DDD, como (75) 99999-9999."
            )
        meio = 7 if len(digitos) == 11 else 6
        return f"({digitos[:2]}) {digitos[2:meio]}-{digitos[meio:]}"

    def save(self, commit=True):
        usuario = super().save(commit=False)
        usuario.email = self.cleaned_data["email"]
        usuario.username = self.cleaned_data["email"]
        usuario.telefone = self.cleaned_data.get("telefone", "")
        usuario.aceita_contato_whatsapp = self.cleaned_data.get(
            "aceita_contato_whatsapp", True
        )
        if commit:
            usuario.save()
        return usuario


class PerfilForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "telefone", "cpf", "data_nascimento",
                  "aceita_contato_whatsapp", "aceita_marketing")
        labels = {"first_name": "Nome", "last_name": "Sobrenome"}
        widgets = {"data_nascimento": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nome, campo in self.fields.items():
            if nome != "aceita_marketing":
                campo.widget.attrs.setdefault("class", CLASSE_INPUT)


class EnderecoForm(forms.ModelForm):
    """Endereço com escolha da cidade atendida — é o que define o frete."""

    fora_da_lista = forms.BooleanField(
        label="Minha cidade não está na lista — a loja confirma o frete comigo",
        required=False,
    )

    class Meta:
        model = Endereco
        exclude = ("usuario",)

    def __init__(self, *args, **kwargs):
        from apps.shipping.models import Cidade, Localidade

        super().__init__(*args, **kwargs)
        for nome, campo in self.fields.items():
            if nome not in {"padrao", "zona_rural"}:
                campo.widget.attrs.setdefault("class", CLASSE_INPUT)
        self.fields["cep"].widget.attrs["placeholder"] = "00000-000"
        self.fields["uf"].widget.attrs["placeholder"] = "SP"

        atendidas = Cidade.objects.atendidas()
        self.fields["cidade_atendida"].queryset = atendidas
        self.fields["cidade_atendida"].label = "Cidade de entrega"
        self.fields["cidade_atendida"].empty_label = "Escolha a cidade de entrega"
        self.fields["cidade_atendida"].help_text = (
            "É ela que define o frete. Se a sua cidade não aparece, marque a "
            "opção logo abaixo e a loja confirma a entrega com você."
        )

        self.fields["localidade"].queryset = Localidade.objects.filter(
            ativo=True, cidade__in=atendidas
        ).select_related("cidade")
        self.fields["localidade"].label = "Povoado, ilha ou bairro"
        self.fields["localidade"].empty_label = "Não é nenhum destes"
        self.fields["localidade"].help_text = (
            "Alguns lugares têm frete próprio — inclusive os que o mapa não conhece."
        )

        # nenhuma cidade cadastrada ainda: os campos só confundiriam
        if not atendidas.exists():
            self.fields.pop("cidade_atendida", None)
            self.fields.pop("localidade", None)
            self.fields.pop("fora_da_lista", None)

    def clean(self):
        dados = super().clean()
        cidade = dados.get("cidade_atendida")
        localidade = dados.get("localidade")
        if localidade and cidade and localidade.cidade_id != cidade.pk:
            self.add_error(
                "localidade",
                f"{localidade.nome} fica em {localidade.cidade.nome}, não em {cidade.nome}.",
            )
        # sem cidade escolhida, o frete caía no valor genérico (R$ 24,90 em
        # Guaibim, que é R$ 10, em 29/12): agora a loja reconhece pelo que foi
        # escrito, e se não reconhecer, pede para escolher em vez de cobrar errado
        if "cidade_atendida" in self.fields and not cidade:
            from apps.shipping.models import reconhecer_cidade

            cidade = reconhecer_cidade(
                cidade=dados.get("cidade", ""), bairro=dados.get("bairro", ""),
                logradouro=dados.get("logradouro", ""),
                complemento=dados.get("complemento", ""), cep=dados.get("cep", ""),
            )
            if cidade:
                dados["cidade_atendida"] = cidade
            elif not dados.get("fora_da_lista"):
                self.add_error(
                    "cidade_atendida",
                    "Escolha na lista a cidade de entrega — é ela que define o frete. "
                    "Se a sua não aparece, marque “Minha cidade não está na lista”.",
                )
        # a cidade escolhida manda no texto do endereço: é ela que a loja entrega
        if cidade:
            dados["cidade"] = cidade.nome
            dados["uf"] = cidade.uf
        return dados


class CompraRapidaForm(EnderecoForm):
    """Compra sem cadastro: quem recebe, um WhatsApp e o endereço — só isso.

    O nome vira o destinatário; o CPF, quando o meio de pagamento exigir, é
    pedido na tela de pagamento, como para qualquer cliente.
    """

    nome = forms.CharField(label="Seu nome", max_length=120, widget=forms.TextInput(
        attrs={"autocomplete": "name", "placeholder": "Nome de quem vai receber"}))
    telefone = forms.CharField(
        label="WhatsApp", max_length=20,
        help_text="É com ele e com o código do pedido que você acompanha a compra.",
        widget=forms.TextInput(attrs={
            "placeholder": "(75) 99999-9999", "inputmode": "tel",
            "data-mask": "telefone", "autocomplete": "tel",
        }),
    )
    lembrar = forms.BooleanField(
        label="Lembrar meu endereço neste aparelho", required=False, initial=True,
    )

    class Meta(EnderecoForm.Meta):
        exclude = ("usuario", "apelido", "destinatario", "padrao")

    field_order = ["nome", "telefone"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nome in ("nome", "telefone"):
            self.fields[nome].widget.attrs.setdefault("class", CLASSE_INPUT)

    clean_telefone = CadastroForm.clean_telefone
