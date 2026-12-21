"""Código de segurança vencido não pode virar um 403 sem saída (21/12/2026)."""
from django.contrib.auth import get_user_model
from django.test import Client, TestCase


class FalhaCsrfTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.usuario = get_user_model().objects.create_user(
            username="maria", email="maria@exemplo.com", password="senha-forte-123"
        )

    def _token(self, caminho="/conta/entrar/"):
        self.client.get(caminho)
        return self.client.cookies["csrftoken"].value

    def test_dois_toques_em_entrar_nao_dao_403(self):
        token = self._token()
        dados = {"username": "maria@exemplo.com", "password": "senha-forte-123",
                 "csrfmiddlewaretoken": token}
        primeiro = self.client.post("/conta/entrar/", dados)
        self.assertEqual(primeiro.status_code, 302)
        # o login trocou o código; o segundo toque chega com o velho
        segundo = self.client.post("/conta/entrar/?next=/carrinho/", dados)
        self.assertEqual(segundo.status_code, 302)
        self.assertEqual(segundo["Location"], "/carrinho/")

    def test_formulario_vencido_volta_com_aviso(self):
        self._token()
        resposta = self.client.post(
            "/conta/entrar/", {"username": "x", "password": "y", "csrfmiddlewaretoken": "velho" * 8},
            HTTP_REFERER="http://testserver/conta/entrar/?next=/carrinho/",
        )
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(resposta["Location"], "/conta/entrar/?next=/carrinho/")
        pagina = self.client.get(resposta["Location"]).content.decode()
        self.assertIn("precisou ser atualizada", pagina)

    def test_referer_de_outro_site_nao_e_seguido(self):
        resposta = self.client.post("/conta/entrar/", {}, HTTP_REFERER="https://golpe.example/x")
        self.assertEqual(resposta["Location"], "/conta/entrar/")

    def test_chamada_ajax_recebe_json(self):
        resposta = self.client.post("/carrinho/cupom/", {}, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(resposta.status_code, 403)
        self.assertFalse(resposta.json()["ok"])

    def test_tela_de_entrar_sem_cache(self):
        resposta = self.client.get("/conta/entrar/")
        self.assertIn("no-store", resposta["Cache-Control"])
