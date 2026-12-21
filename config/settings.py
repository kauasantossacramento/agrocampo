"""Configuracao do projeto AgroCampo."""
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(
    DJANGO_DEBUG=(bool, True),
    DJANGO_ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1"]),
)
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("DJANGO_SECRET_KEY", default="dev-inseguro-troque-em-producao")
DEBUG = env("DJANGO_DEBUG")
ALLOWED_HOSTS = env("DJANGO_ALLOWED_HOSTS")

# Atrás do Nginx, o Django precisa saber quais origens confiar no POST.
CSRF_TRUSTED_ORIGINS = [
    origem if "://" in origem else f"https://{origem}"
    for origem in env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])
]
# formulário com código vencido volta para a página com um aviso, não para um 403
CSRF_FAILURE_VIEW = "apps.core.csrf.falha_csrf"

# ---------------------------------------------------------------- aplicacoes
DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "django.contrib.sitemaps",
]

THIRD_PARTY_APPS = [
    "rest_framework",
]

LOCAL_APPS = [
    "apps.core",
    "apps.accounts",
    "apps.catalog",
    "apps.cart",
    "apps.orders",
    "apps.shipping",
    "apps.payments",
    "apps.subscriptions",
    "apps.notifications",
    "apps.dashboard",
    "apps.blog",
    "apps.assistant",
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.site_context",
                "apps.core.seo.seo_context",
                "apps.cart.context_processors.cart_context",
                "apps.notifications.context_processors.notifications_context",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# -------------------------------------------------------------------- banco
DATABASES = {
    "default": env.db_url("DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}")
}

# Conexoes persistentes com verificacao de saude. Sem isso, um restart do
# Postgres derruba a aplicacao com 500 ate o proximo deploy: o Django
# reaproveita a conexao morta em vez de abrir outra.
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DJANGO_CONN_MAX_AGE", default=60)
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

AUTHENTICATION_BACKENDS = ["apps.accounts.backends.EmailOrUsernameBackend"]

LOGIN_URL = "accounts:entrar"
LOGIN_REDIRECT_URL = "core:home"
LOGOUT_REDIRECT_URL = "core:home"

# ------------------------------------------------------------ internacional
LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True

# ----------------------------------------------------------------- estaticos
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"
        if not DEBUG
        else "django.contrib.staticfiles.storage.StaticFilesStorage"
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

MESSAGE_STORAGE = "django.contrib.messages.storage.session.SessionStorage"

# ------------------------------------------------------------------ uploads
# Arquivo acima de 5 MB vai para o disco em vez da memória: três workers
# segurando um vídeo de 300 MB na RAM derrubariam o container.
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
# Vale para os campos de texto do formulário, não para o arquivo; fica
# folgado para o multipart do wizard não esbarrar.
DATA_UPLOAD_MAX_MEMORY_SIZE = 32 * 1024 * 1024
FILE_UPLOAD_PERMISSIONS = 0o644

# ------------------------------------------------------------------- e-mail
# Com EMAIL_HOST preenchido no .env a loja passa a enviar de verdade; sem ele,
# as mensagens vão para o log do container (é o que acontece hoje) e ninguém
# recebe nada. É só preencher as quatro variáveis do provedor e reiniciar.
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
EMAIL_USE_SSL = env.bool("EMAIL_USE_SSL", default=False)
EMAIL_TIMEOUT = env.int("EMAIL_TIMEOUT", default=10)
# Vazio decide pelo EMAIL_HOST. O compose repassava "console" fixo e as
# variáveis do SMTP nem chegavam ao container: preencher o .env não ligava
# o e-mail. Agora só um backend escrito de propósito passa por cima.
EMAIL_BACKEND = env("DJANGO_EMAIL_BACKEND", default="") or (
    "django.core.mail.backends.smtp.EmailBackend" if EMAIL_HOST
    else "django.core.mail.backends.console.EmailBackend"
)
EMAIL_CONFIGURADO = bool(EMAIL_HOST)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="AgroCampo <nao-responda@agrocampo.com.br>")
SERVER_EMAIL = DEFAULT_FROM_EMAIL

# Quem recebe o e-mail de erro 500/502 (separe vários por vírgula). Fica no
# .env do servidor, não aqui: o repositório é público.
ALERTA_ERROS_EMAIL = env("ALERTA_ERROS_EMAIL", default="")

# Saída brasileira só para as chamadas da Cielo: o firewall dela recusa o IP
# do servidor (403 desde 17/12/2026). Vazio = conexão direta. Traz senha, então
# fica no .env do servidor. Nunca trocar por HTTPS_PROXY, que valeria para tudo.
CIELO_PROXY_URL = env("CIELO_PROXY_URL", default="")
# o nginx anota nele só as linhas 502/503/504; o cron lê e esvazia
LOG_ERROS_BORDA = env("LOG_ERROS_BORDA", default="/var/log/agrocampo/borda-5xx.log")
# nos testes o alerta sai na hora, sem thread
ALERTA_ERROS_SINCRONO = env.bool("ALERTA_ERROS_SINCRONO", default=False)

# ---------------------------------------------------------------------- DRF
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 24,
}

# -------------------------------------------------------------- loja/dominio
CART_SESSION_KEY = "agrocampo_cart_id"

# Fallback de credenciais Stone usado apenas no bootstrap inicial.
# A fonte de verdade em runtime e o model payments.PaymentProvider.
# Serviço interno que controla a sessão do WhatsApp Web (deploy/whatsapp/).
# Vazio = envio automático indisponível; o painel mostra o motivo.
WHATSAPP_WEB_URL = env("WHATSAPP_WEB_URL", default="").rstrip("/")
WHATSAPP_WEB_TOKEN = env("WHATSAPP_WEB_TOKEN", default="")
# Endereço público da loja, usado nos links enviados por WhatsApp/e-mail.
SITE_URL = env("SITE_URL", default="").rstrip("/")
# Caminho do admin técnico do Django (só desenvolvedor). Sem a barra inicial.
ADMIN_PATH = env("DJANGO_ADMIN_PATH", default="dev-admin/").strip("/") + "/"

STONE_BOOTSTRAP = {
    "environment": env("STONE_ENVIRONMENT", default="sandbox"),
    "client_id": env("STONE_CLIENT_ID", default=""),
    "client_secret": env("STONE_CLIENT_SECRET", default=""),
    "api_key": env("STONE_API_KEY", default=""),
    "merchant_id": env("STONE_MERCHANT_ID", default=""),
    "affiliation_code": env("STONE_AFFILIATION_CODE", default=""),
    "webhook_secret": env("STONE_WEBHOOK_SECRET", default=""),
    "pix_key": env("STONE_PIX_KEY", default=""),
}

# ------------------------------------------------------------------ logs
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "simples": {"format": "[{asctime}] {levelname} {name}: {message}", "style": "{"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "simples"},
    },
    "root": {"handlers": ["console"], "level": env("DJANGO_LOG_LEVEL", default="INFO")},
    "loggers": {
        # o rastro de pagamentos vale mais que o resto: nunca silenciar
        "apps.payments": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}

if not DEBUG:
    SECURE_SSL_REDIRECT = env.bool("DJANGO_SECURE_SSL_REDIRECT", default=True)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
