from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db.models import Q

from apps.core.documentos import cpf_valido, formatar_cpf, so_digitos


class EmailOrUsernameBackend(ModelBackend):
    """Login por e-mail, username ou CPF, sem diferenciar maiúsculas.

    O CPF vale com ou sem pontuação: "529.982.247-25" e "52998224725" são o
    mesmo cliente. Só entra quem tem senha — a conta da compra rápida não
    tem, e não abre por aqui.
    """

    def authenticate(self, request, username=None, password=None, **kwargs):
        User = get_user_model()
        identificador = (username or kwargs.get("email") or "").strip()
        if not identificador or not password:
            return None

        if "@" not in identificador and cpf_valido(identificador):
            digitos = so_digitos(identificador)
            candidatos = User.objects.filter(cpf__in=[digitos, formatar_cpf(digitos)])
        else:
            candidatos = User.objects.filter(
                Q(email__iexact=identificador) | Q(username__iexact=identificador)
            )

        # o mesmo CPF pode estar em mais de um cadastro (uma compra rápida e,
        # depois, a conta de verdade): vale o que a senha abrir
        for usuario in candidatos.order_by("-last_login", "pk"):
            if usuario.check_password(password) and self.user_can_authenticate(usuario):
                return usuario
        return None
