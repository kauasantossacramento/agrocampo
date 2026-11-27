from django.urls import path

from . import views

app_name = "assistant"

urlpatterns = [
    path("conversar/", views.conversar, name="conversar"),
    path("acao/", views.acao, name="acao"),
    path("atendimento/", views.atendimento_estado, name="atendimento"),
    path("atendimento/abrir/", views.atendimento_abrir, name="atendimento_abrir"),
    path("atendimento/enviar/", views.atendimento_enviar, name="atendimento_enviar"),
    path("atendimento/encerrar/", views.atendimento_encerrar, name="atendimento_encerrar"),
]
