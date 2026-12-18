"""Logo leve: o PNG grande não pode ir ao ar no topo da página."""
import shutil
import tempfile
from io import BytesIO

from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from PIL import Image

from apps.core.midia import versao_leve
from apps.core.models import SiteConfig

PASTA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=PASTA)
class VersaoLeveTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(PASTA, ignore_errors=True)

    def _config_com_logo(self):
        buffer = BytesIO()
        Image.new("RGBA", (1200, 700), (220, 30, 30, 255)).save(buffer, "PNG")
        config = SiteConfig.objects.create()
        config.logo.save("logo-grande.png", ContentFile(buffer.getvalue()), save=True)
        return config

    def test_gera_webp_reduzido_e_reaproveita(self):
        config = self._config_com_logo()
        url = versao_leve(config.logo, 480)
        self.assertTrue(url.endswith("-480.webp"), url)
        caminho = config.logo.storage.path(url.split("/media/", 1)[-1]) if "/media/" in url else None
        if caminho:
            with Image.open(caminho) as feita:
                self.assertEqual(feita.width, 480)
        # segunda chamada devolve o mesmo arquivo, sem gerar outro
        self.assertEqual(versao_leve(config.logo, 480), url)

    def test_topo_usa_a_versao_leve(self):
        self._config_com_logo()
        html = self.client.get("/conta/entrar/").content.decode()
        self.assertIn("-480.webp", html)
        self.assertNotIn('src="/media/site/logo-grande.png"', html)

    def test_sem_logo_nao_quebra(self):
        self.assertEqual(versao_leve(SiteConfig().logo), "")
