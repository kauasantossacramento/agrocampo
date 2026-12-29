"""Atendimento humano pelo chat do site e o WhatsApp desligado (27/11/2026)."""
import json
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.core.models import SiteConfig
from apps.dashboard.gestao import AtendenteForm
from apps.shipping.models import link_whatsapp

from . import services
from .models import Atendente, Atendimento, MensagemAtendimento


def postar(client, nome, dados):
    return client.post(reverse(nome), data=json.dumps(dados), content_type="application/json")


class WhatsAppDesligadoTests(TestCase):
    def setUp(self):
        self.config = SiteConfig.load()
        self.config.whatsapp = "5575999796559"
        self.config.save()

    def test_padrao_e_desligado(self):
        self.assertFalse(self.config.whatsapp_contato_ativo)
        self.assertEqual(self.config.whatsapp_url, "")
        self.assertEqual(link_whatsapp("oi"), "")

    def test_religar_devolve_os_links(self):
        self.config.whatsapp_contato_ativo = True
        self.config.save()
        self.assertTrue(SiteConfig.load().whatsapp_url.startswith("https://wa.me/"))
        self.assertTrue(link_whatsapp("oi").startswith("https://wa.me/"))

    def test_pagina_inicial_sem_whatsapp(self):
        # 29/12/2026: o botão flutuante de dúvidas é à parte; desligado, nada
        self.config.whatsapp_flutuante = False
        self.config.save()
        r = self.client.get("/")
        self.assertNotContains(r, "wa.me/")

    def test_so_o_botao_de_duvidas_com_whatsapp_desligado(self):
        self.config.whatsapp = "557599796559"
        self.config.save()
        html = self.client.get("/").content.decode()
        self.assertIn('class="zap" href="https://wa.me/557599796559', html)
        self.assertNotIn('aria-label="WhatsApp"', html)   # rodapé segue sem

    def test_silvinha_nao_oferece_whatsapp(self):
        instrucoes = services.montar_instrucoes("tem ração?")
        self.assertNotIn("WhatsApp da loja:", instrucoes)
        self.assertIn("ATENDENTE DA LOJA", instrucoes)
        self.assertIn("[[ATENDENTE resumo=", instrucoes)


class SilvinhaEncaminhaTests(TestCase):
    def test_marca_atendente_vira_acao(self):
        texto, acao = services.extrair_acao(
            "Claro, vou chamar um atendente da loja.\n[[ATENDENTE resumo=quer trocar a ração do pedido]]")
        self.assertEqual(texto, "Claro, vou chamar um atendente da loja.")
        self.assertEqual(acao, {"tipo": "atendente", "resumo": "quer trocar a ração do pedido"})

    def test_sem_ia_pedido_de_gente_vai_para_a_fila(self):
        r = services._sem_ia("indisponível", "Quero falar com um atendente, por favor")
        self.assertEqual(r["acao"]["tipo"], "atendente")

    def test_sem_ia_outra_pergunta_ganha_botao(self):
        r = services._sem_ia("indisponível", "tem ração de gato?")
        self.assertTrue(r["oferecer_atendente"])
        self.assertNotIn("acao", r)

    def test_conversar_devolve_acao_atendente(self):
        config = SiteConfig.load()
        config.assistente_ativo = True
        config.gemini_api_key = "x"
        config.save()
        with mock.patch("apps.assistant.gemini.gerar_resposta",
                        return_value="Já chamo um atendente.\n[[ATENDENTE resumo=dúvida sobre entrega em Boipeba]]"):
            r = postar(self.client, "assistant:conversar", {"pergunta": "quero falar com uma pessoa"})
        dados = r.json()
        self.assertEqual(dados["acao"], {"tipo": "atendente", "resumo": "dúvida sobre entrega em Boipeba"})
        self.assertNotIn("[[", dados["texto"])


class AtendimentoClienteTests(TestCase):
    def setUp(self):
        self.cliente = User.objects.create_user(email="ana@teste.com", password="senha-forte-123", first_name="Ana")

    def test_visitante_precisa_do_nome(self):
        r = postar(self.client, "assistant:atendimento_abrir", {"assunto": "frete"})
        self.assertTrue(r.json()["precisa_nome"])
        self.assertFalse(Atendimento.objects.exists())

    def test_visitante_abre_com_o_historico_da_silvinha(self):
        historico = [{"papel": "usuario", "texto": "Entregam em Boipeba?"},
                     {"papel": "assistente", "texto": "Lá o frete é a combinar."}]
        r = postar(self.client, "assistant:atendimento_abrir",
                   {"assunto": "Frete para Boipeba", "nome": "João", "historico": historico})
        dados = r.json()
        self.assertTrue(dados["ok"])
        at = Atendimento.objects.get()
        self.assertEqual(at.status, Atendimento.Status.AGUARDANDO)
        self.assertEqual(at.nome_cliente, "João")
        autores = list(at.mensagens.values_list("autor", flat=True))
        self.assertEqual(autores, ["cliente", "silvinha", "sistema"])
        # a equipe é avisada no sino do painel
        from apps.notifications.models import Notificacao
        self.assertTrue(Notificacao.objects.filter(titulo="Cliente aguardando atendimento").exists())

        # a conversa continua em outra página (mesma sessão)
        estado = self.client.get(reverse("assistant:atendimento")).json()
        self.assertEqual(estado["id"], at.pk)
        r = postar(self.client, "assistant:atendimento_enviar", {"texto": "Moro na Velha Boipeba"})
        self.assertTrue(r.json()["ok"])
        self.assertEqual(at.mensagens.last().texto, "Moro na Velha Boipeba")

    def test_outro_visitante_nao_ve_a_conversa(self):
        postar(self.client, "assistant:atendimento_abrir", {"assunto": "x", "nome": "João"})
        outro = self.client_class()
        self.assertEqual(outro.get(reverse("assistant:atendimento")).json(), {"aberto": False})
        r = postar(outro, "assistant:atendimento_enviar", {"texto": "oi"})
        self.assertEqual(r.status_code, 404)

    def test_cliente_logado_reencontra_a_conversa_em_outro_aparelho(self):
        self.client.force_login(self.cliente)
        postar(self.client, "assistant:atendimento_abrir", {"assunto": "troca"})
        outro = self.client_class()
        outro.force_login(self.cliente)
        self.assertEqual(outro.get(reverse("assistant:atendimento")).json()["assunto"], "troca")

    def test_segundo_pedido_reaproveita_a_conversa_aberta(self):
        self.client.force_login(self.cliente)
        postar(self.client, "assistant:atendimento_abrir", {"assunto": "troca"})
        postar(self.client, "assistant:atendimento_abrir", {"assunto": "frete"})
        self.assertEqual(Atendimento.objects.count(), 1)

    def test_encerrar_pelo_cliente(self):
        self.client.force_login(self.cliente)
        postar(self.client, "assistant:atendimento_abrir", {"assunto": "troca"})
        postar(self.client, "assistant:atendimento_encerrar", {})
        self.assertEqual(Atendimento.objects.get().status, Atendimento.Status.ENCERRADO)
        self.assertEqual(self.client.get(reverse("assistant:atendimento")).json(), {"aberto": False})


class PainelAtendimentoTests(TestCase):
    def setUp(self):
        self.lojista = User.objects.create_user(
            email="loja@teste.com", password="senha-forte-123", first_name="Silvia",
            papel=User.Papel.LOJISTA)
        form = AtendenteForm(data={"nome": "Carla", "email": "carla@teste.com", "senha": "senha-forte-123",
                                   "loja": "Agrocampo Taperoá", "ativo": "on"})
        self.assertTrue(form.is_valid(), form.errors)
        self.carla = form.save()
        self.cliente = User.objects.create_user(email="ana@teste.com", password="senha-forte-123", first_name="Ana")

    def abrir_como_cliente(self):
        c = self.client_class()
        c.force_login(self.cliente)
        postar(c, "assistant:atendimento_abrir", {"assunto": "Combinar entrega"})
        return c, Atendimento.objects.get()

    def test_cadastro_cria_acesso_so_de_atendente(self):
        usuario = self.carla.usuario
        self.assertEqual(usuario.papel, User.Papel.ATENDENTE)
        self.assertTrue(usuario.check_password("senha-forte-123"))
        self.assertTrue(usuario.pode_atender)
        self.assertFalse(usuario.e_operador)
        self.client.force_login(usuario)
        # o painel dela é a fila do chat
        self.assertRedirects(self.client.get(reverse("dashboard:painel")), reverse("dashboard:atendimento"))
        self.assertEqual(self.client.get(reverse("dashboard:atendimento")).status_code, 200)

    def test_cliente_nao_entra_na_fila(self):
        self.client.force_login(self.cliente)
        self.assertEqual(self.client.get(reverse("dashboard:atendimento")).status_code, 403)

    def test_atendente_assume_e_responde(self):
        cliente_http, at = self.abrir_como_cliente()
        self.client.force_login(self.carla.usuario)
        fila = self.client.get(reverse("dashboard:atendimento_fila")).json()
        self.assertEqual(fila["aguardando"], 1)
        r = self.client.post(reverse("dashboard:atendimento_enviar", args=[at.pk]),
                             data=json.dumps({"texto": "Oi Ana! Qual o seu endereço?"}),
                             content_type="application/json")
        self.assertTrue(r.json()["ok"])
        at.refresh_from_db()
        self.assertEqual(at.status, Atendimento.Status.EM_ATENDIMENTO)
        self.assertEqual(at.atendente, self.carla)
        estado = cliente_http.get(reverse("assistant:atendimento")).json()
        self.assertEqual(estado["atendente"]["loja"], "Agrocampo Taperoá")
        self.assertTrue(estado["atendente"]["online"])
        ultima = estado["mensagens"][-1]
        self.assertEqual((ultima["autor"], ultima["nome"]), ("atendente", "Carla"))

    def test_outra_loja_assume_a_conversa(self):
        _, at = self.abrir_como_cliente()
        self.client.force_login(self.carla.usuario)
        self.client.post(reverse("dashboard:atendimento_assumir", args=[at.pk]))
        self.client.force_login(self.lojista)
        self.client.post(reverse("dashboard:atendimento_assumir", args=[at.pk]))
        at.refresh_from_db()
        self.assertEqual(at.atendente.usuario, self.lojista)   # lojista ganha cadastro na hora
        self.assertIn("continuou o seu atendimento", at.mensagens.last().texto)

    def test_encerrar_pelo_painel(self):
        cliente_http, at = self.abrir_como_cliente()
        self.client.force_login(self.carla.usuario)
        self.client.post(reverse("dashboard:atendimento_encerrar", args=[at.pk]))
        at.refresh_from_db()
        self.assertEqual(at.status, Atendimento.Status.ENCERRADO)
        r = postar(cliente_http, "assistant:atendimento_enviar", {"texto": "oi"})
        self.assertEqual(r.status_code, 404)


class FreteACombinarAbreAtendimentoTests(TestCase):
    def test_pedido_pago_de_ilha_ja_nasce_na_fila(self):
        from apps.assistant.atendimento import abrir_para_frete
        from apps.orders.models import Pedido

        cliente = User.objects.create_user(email="ana@teste.com", password="senha-forte-123", first_name="Ana")
        pedido = Pedido.objects.create(usuario=cliente, frete_a_combinar=True,
                                       localidade_entrega="Boipeba", subtotal=Decimal("80"), total=Decimal("80"))
        at = abrir_para_frete(pedido)
        self.assertEqual(at.origem, Atendimento.Origem.FRETE)
        self.assertIn("Boipeba", at.assunto)
        self.assertEqual(abrir_para_frete(pedido), at)   # não duplica
        self.assertEqual(at.mensagens.filter(autor=MensagemAtendimento.Autor.SISTEMA).count(), 1)
        # na página do pedido, o chat já está ligado a ele
        config = SiteConfig.load()
        config.assistente_ativo = True
        config.save()
        c = self.client_class()
        c.force_login(cliente)
        r = c.get(pedido.get_absolute_url())
        self.assertContains(r, 'data-pedido="%s"' % pedido.numero)
        self.assertEqual(c.get(reverse("assistant:atendimento")).json()["pedido"], pedido.numero)
