"""Smoke tests: garantem que toda página pública e privada renderiza."""
import io
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import Categoria, Produto
from apps.core.models import Banner, SiteConfig
from apps.orders.models import ItemPedido, Pedido

User = get_user_model()


class ConfiguracaoBannersHomeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.categoria = Categoria.objects.create(nome="Categoria dos banners")
        cls.produtos = [Produto.objects.create(
            nome=f"Produto banner {i}", sku=f"CONFIG-B-{i}",
            categoria=cls.categoria, preco="30.00", publicado=True,
        ) for i in range(3)]
        cls.banner = Banner.objects.create(
            titulo="Seleção da semana", imagem="banners/teste.png",
            tipo_destino=Banner.TipoDestino.PRODUTOS, tempo_exibicao="12.5",
        )
        cls.banner.produtos.set(cls.produtos[:2])
        cls.lojista = User.objects.create_user(
            email="banners-config@exemplo.com", password="senha-teste",
            papel=User.Papel.LOJISTA, is_staff=True,
        )

    def test_selecao_abre_so_os_produtos_vinculados_e_preserva_filtro(self):
        resposta = self.client.get(self.banner.destino)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(set(resposta.context["produtos"]), set(self.produtos[:2]))
        self.assertContains(resposta, f'name="banner" value="{self.banner.pk}"')
        self.produtos[0].excluido_em = timezone.now()
        self.produtos[0].save()
        resposta = self.client.get(reverse("catalog:catalogo"), {"banner": self.banner.pk})
        self.assertEqual(list(resposta.context["produtos"]), [self.produtos[1]])
        self.assertEqual(self.banner.destino, self.produtos[1].get_absolute_url())

    def test_destinos_categoria_catalogo_e_link(self):
        self.banner.tipo_destino = Banner.TipoDestino.CATEGORIA
        self.banner.categoria_destino = self.categoria
        self.assertEqual(self.banner.destino, self.categoria.get_absolute_url())
        self.banner.tipo_destino = Banner.TipoDestino.CATALOGO
        self.assertEqual(self.banner.destino, reverse("catalog:catalogo"))
        self.banner.tipo_destino = Banner.TipoDestino.LINK
        self.banner.link = "https://example.com/oferta"
        self.assertEqual(self.banner.destino, self.banner.link)

    def test_selecao_inativa_ou_identificador_invalido_nao_abre(self):
        for identificador in ("abc", "9" * 30, "99999"):
            self.assertEqual(self.client.get(reverse("catalog:catalogo"), {"banner": identificador}).status_code, 404)
        self.banner.publicado = False
        self.banner.save()
        self.assertEqual(self.client.get(self.banner.destino).status_code, 404)

    def test_painel_salva_sim_nao_e_formato_sem_mudar_banner(self):
        self.client.force_login(self.lojista)
        rota = reverse("dashboard:gestao", args=["banners"])
        for escolha, esperado in (("sim", True), ("nao", False)):
            resposta = self.client.post(rota, {"banners_padronizar": escolha, "banners_formato": "16/9"})
            self.assertEqual(resposta.status_code, 302)
            config = SiteConfig.load()
            self.assertEqual(config.banners_padronizar, esperado)
            self.assertEqual(config.banners_formato, "16/9")
        self.banner.refresh_from_db()
        self.assertEqual(str(self.banner.tempo_exibicao), "12.5")
        resposta = self.client.post(rota, {"banners_padronizar": "sim", "banners_formato": "invalido"})
        self.assertEqual(resposta.status_code, 200)
        self.assertFalse(SiteConfig.load().banners_padronizar)

    def test_home_expoe_tempo_sem_virgula_e_modo_escolhido(self):
        config = SiteConfig.load()
        config.layout_home = SiteConfig.LayoutHome.VITRINE
        config.save()
        resposta = self.client.get(reverse("core:home"))
        self.assertContains(resposta, 'data-tempo="12.5"')
        # a faixa única é o padrão: o carrossel não muda de altura a cada slide
        self.assertContains(resposta, 'banners--faixa')

        config.banners_padronizar = False
        config.save()
        self.assertContains(self.client.get(reverse("core:home")), 'banners--livres')

    def test_formulario_valida_tempo_destino_e_link(self):
        from apps.dashboard.gestao import BannerForm

        base = {"titulo": "Oferta", "posicao": "hero", "cor_fundo": "#D62B20", "ordem": 0}
        for dados, campo in (({"tempo_exibicao": "0"}, "tempo_exibicao"),
                             ({"tempo_exibicao": "301"}, "tempo_exibicao"),
                             ({"tipo_destino": "produtos"}, "produtos"),
                             ({"tipo_destino": "categoria"}, "categoria_destino"),
                             ({"tipo_destino": "link"}, "link"),
                             ({"link": "javascript:alert(1)"}, "link")):
            form = BannerForm(data={**base, **dados})
            self.assertFalse(form.is_valid())
            self.assertIn(campo, form.errors)
        form = BannerForm(data={**base, "tempo_exibicao": "25", "tipo_destino": "produtos", "produtos": [p.pk for p in self.produtos[:2]]})
        self.assertTrue(form.is_valid(), form.errors)
        banner = form.save()
        self.assertIn(f"banner={banner.pk}", banner.destino)

    def test_modal_mostra_produtos_em_caixas_marcaveis(self):
        self.client.force_login(self.lojista)
        resposta = self.client.get(reverse("dashboard:gestao_form", args=["banners", self.banner.pk]))
        self.assertContains(resposta, "<fieldset>")
        self.assertContains(resposta, 'type="checkbox" name="produtos"', count=3)
        self.assertContains(resposta, 'value="%s"' % self.produtos[0].pk)
        self.assertContains(resposta, "Produto banner 0")


class PaginasPublicasTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed", verbosity=0)
        cls.produto = Produto.objects.filter(imagens__isnull=False).first()
        cls.categoria = Categoria.objects.filter(pai__isnull=True).first()

    def test_home(self):
        resposta = self.client.get(reverse("core:home"))
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "AgroCampo")

    def test_catalogo_e_filtros(self):
        for consulta in ["", "?assinatura=1", "?promocao=1", "?ordem=menor-preco",
                         "?preco_min=50&preco_max=300", "?q=ração"]:
            with self.subTest(consulta=consulta):
                resposta = self.client.get(reverse("catalog:catalogo") + consulta)
                self.assertEqual(resposta.status_code, 200)

    def test_busca_sem_resultado_mostra_estado_vazio(self):
        resposta = self.client.get(reverse("catalog:busca"), {"q": "xyzabc-inexistente"})
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Nada por aqui ainda")
        self.assertContains(resposta, "xyzabc-inexistente")       # repete o termo buscado
        self.assertContains(resposta, "Ver todos os produtos")    # e oferece a saída

    def test_paginas_de_navegacao(self):
        # o blog vem desligado de fábrica; aqui o que se verifica é que a
        # página responde quando a loja o liga
        config = SiteConfig.load()
        config.blog_ativo = True
        config.save()

        rotas = [
            reverse("catalog:marcas"),
            reverse("catalog:especies"),
            reverse("blog:lista"),
            reverse("cart:detalhe"),
            reverse("accounts:entrar"),
            reverse("accounts:cadastrar"),
            reverse("core:offline"),
            self.categoria.get_absolute_url(),
            self.produto.get_absolute_url(),
        ]
        for rota in rotas:
            with self.subTest(rota=rota):
                self.assertEqual(self.client.get(rota).status_code, 200)

    def test_paginas_institucionais_e_blog(self):
        from apps.blog.models import Post
        from apps.core.models import Pagina

        self.assertEqual(self.client.get(Pagina.objects.first().get_absolute_url()).status_code, 200)

        post = Post.objects.first()
        # desligado (o padrão de hoje), o post some do ar sem ser apagado
        self.assertEqual(self.client.get(post.get_absolute_url()).status_code, 404)

        config = SiteConfig.load()
        config.blog_ativo = True
        config.save()
        self.assertEqual(self.client.get(post.get_absolute_url()).status_code, 200)

    def test_newsletter_aceita_cadastro(self):
        from apps.core.models import AssinanteNewsletter

        self.client.post(reverse("core:newsletter"), {"email": "novo@exemplo.com"})
        self.assertTrue(AssinanteNewsletter.objects.filter(email="novo@exemplo.com").exists())

    def test_carrinho_adiciona_e_remove(self):
        self.client.post(
            reverse("cart:adicionar", args=[self.produto.slug]), {"quantidade": 2}
        )
        resposta = self.client.get(reverse("cart:detalhe"))
        self.assertContains(resposta, self.produto.nome)

    def test_nenhuma_sintaxe_de_template_vaza_para_o_html(self):
        """Regressão: `{# ... #}` multilinha não é comentário no Django e
        aparecia como texto na página do catálogo."""
        rotas = [
            reverse("core:home"),
            reverse("catalog:catalogo"),
            reverse("catalog:marcas"),
            reverse("catalog:especies"),
            reverse("blog:lista"),
            reverse("cart:detalhe"),
            self.produto.get_absolute_url(),
        ]
        for rota in rotas:
            with self.subTest(rota=rota):
                html = self.client.get(rota).content.decode()
                for marcador in ("{#", "#}", "{%", "%}", "{{", "}}"):
                    self.assertNotIn(
                        marcador, html, f"{rota} vazou `{marcador}` no HTML final"
                    )

    def test_api_publica_responde(self):
        for rota in ["/api/v1/catalogo/produtos/", "/api/v1/catalogo/categorias/",
                     "/api/v1/catalogo/marcas/", "/api/v1/carrinho/"]:
            with self.subTest(rota=rota):
                self.assertEqual(self.client.get(rota).status_code, 200)


class PaginasAutenticadasTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed", verbosity=0)
        cls.cliente = User.objects.create_user(
            email="cliente@exemplo.com", password="senha-forte-123", first_name="Ana"
        )
        cls.cliente.enderecos.create(
            apelido="Casa", destinatario="Ana Costa", cep="17300-000",
            logradouro="Rua A", numero="10", bairro="Centro",
            cidade="Dois Córregos", uf="SP", padrao=True,
        )
        cls.lojista = User.objects.create_user(
            email="lojista@exemplo.com", password="senha-forte-123",
            papel=User.Papel.LOJISTA, is_staff=True,
        )
        produto = Produto.objects.first()
        cls.pedido = Pedido.objects.create(
            usuario=cls.cliente, status=Pedido.Status.AGUARDANDO_PAGAMENTO,
            nome_cliente="Ana Costa", email_cliente=cls.cliente.email,
        )
        ItemPedido.objects.create(
            pedido=cls.pedido, produto=produto, nome_produto=produto.nome,
            quantidade=1, preco_unitario=Decimal("50.00"), preco_cheio=Decimal("50.00"),
        )
        cls.pedido.recalcular()

    def test_area_do_cliente(self):
        self.client.force_login(self.cliente)
        # o checkout so renderiza com carrinho preenchido; vazio ele redireciona
        self.client.post(
            reverse("cart:adicionar", args=[Produto.objects.first().slug]), {"quantidade": 1}
        )
        rotas = [
            reverse("accounts:perfil"),
            reverse("accounts:enderecos"),
            reverse("accounts:desejos"),
            reverse("orders:lista"),
            reverse("subscriptions:lista"),
            reverse("notifications:lista"),
            reverse("cart:checkout"),
            self.pedido.get_absolute_url(),
            reverse("payments:checkout", args=[self.pedido.numero]),
        ]
        for rota in rotas:
            with self.subTest(rota=rota):
                self.assertEqual(self.client.get(rota).status_code, 200)

    def test_painel_do_lojista(self):
        self.client.force_login(self.lojista)
        rotas = [
            reverse("dashboard:painel"),
            reverse("dashboard:pedidos"),
            reverse("dashboard:estoque"),
            reverse("dashboard:metricas"),
            reverse("dashboard:assinaturas"),
            reverse("dashboard:configuracoes"),
            reverse("dashboard:pedido", args=[self.pedido.numero]),
        ]
        for rota in rotas:
            with self.subTest(rota=rota):
                self.assertEqual(self.client.get(rota).status_code, 200)

    def test_rotas_protegidas_redirecionam_anonimo_para_o_login(self):
        """Anônimo em rota protegida deve cair no login, não em NoReverseMatch.

        Regressão: LOGIN_URL apontava para um nome de rota inexistente, e o
        erro só aparecia para visitante não autenticado.
        """
        self.client.logout()
        for rota in [
            reverse("cart:checkout"),
            reverse("orders:lista"),
            reverse("accounts:perfil"),
            reverse("subscriptions:lista"),
            reverse("notifications:lista"),
        ]:
            with self.subTest(rota=rota):
                resposta = self.client.get(rota)
                self.assertEqual(resposta.status_code, 302)
                self.assertTrue(
                    resposta.url.startswith(reverse("accounts:entrar")),
                    f"{rota} redirecionou para {resposta.url}",
                )

    def test_listagens_do_painel_mostram_registros(self):
        """Regressão: um <form> entre <td>s é HTML inválido — o parser o expulsa
        da tabela e a listagem renderiza vazia, mas a view segue devolvendo 200.
        Aqui checamos o conteúdo, não só o status."""
        from apps.catalog.models import Produto

        self.client.force_login(self.lojista)
        produto = Produto.objects.filter(publicado=True).first()

        for rota in [reverse("dashboard:produtos"), reverse("dashboard:estoque")]:
            with self.subTest(rota=rota):
                html = self.client.get(rota).content.decode()
                corpo = html.split("<tbody>", 1)[-1].split("</tbody>", 1)[0]

                # o sintoma do HTML inválido é a linha sumir do <tbody>
                self.assertIn(produto.sku, corpo, f"{rota} não listou nenhum produto")
                self.assertGreater(
                    corpo.count("<tr"), 0, f"{rota} renderizou a tabela sem linhas"
                )

    def test_painel_bloqueado_para_cliente(self):
        """Cliente logado recebe 403 com explicação, não um rebote para o login.

        Antes o decorator devolvia todo mundo para `accounts:entrar` — quem já
        estava autenticado via a tela de login de novo e parecia que a página
        simplesmente não carregava.
        """
        self.client.force_login(self.cliente)
        resposta = self.client.get(reverse("dashboard:painel"))
        self.assertEqual(resposta.status_code, 403)
        self.assertContains(resposta, "conta de operador", status_code=403)

    def test_painel_manda_anonimo_para_o_login_com_retorno(self):
        self.client.logout()
        resposta = self.client.get(reverse("dashboard:painel"))
        self.assertEqual(resposta.status_code, 302)
        self.assertIn(reverse("accounts:entrar"), resposta.url)
        self.assertIn("next=", resposta.url)

    def test_fluxo_completo_pix_ate_separacao(self):
        from apps.payments.services import cobrar_pix

        self.client.force_login(self.cliente)
        pagamento = cobrar_pix(self.pedido)

        resposta = self.client.get(reverse("payments:pix", args=[pagamento.id]))
        self.assertEqual(resposta.status_code, 200)

        # confirma o Pix pela rota de simulação
        self.client.post(reverse("payments:simular_pix", args=[pagamento.id]))
        self.pedido.refresh_from_db()
        # sem etapa de aprovação: o pagamento já manda para separação
        self.assertEqual(self.pedido.status, Pedido.Status.EM_SEPARACAO)


class RetornoAoCheckoutTests(TestCase):
    """Quem cria conta ou cadastra endereço no meio da compra volta para lá."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed", verbosity=0)
        cls.produto = Produto.objects.filter(publicado=True).first()

    def test_checkout_manda_anonimo_para_o_login_com_retorno(self):
        self.client.post(reverse("cart:adicionar", args=[self.produto.slug]))
        resposta = self.client.get(reverse("cart:checkout"))
        self.assertEqual(resposta.status_code, 302)
        self.assertIn("next=", resposta.url)
        self.assertIn("checkout", resposta.url)

    def test_cadastro_devolve_para_o_checkout(self):
        checkout = reverse("cart:checkout")
        resposta = self.client.post(
            f"{reverse('accounts:cadastrar')}?next={checkout}",
            {
                "first_name": "Novo", "last_name": "Cliente",
                "email": "novo.cliente@exemplo.com",
                "telefone": "(75) 99999-9999", "cpf": "",
                "password1": "senha-forte-987", "password2": "senha-forte-987",
                "next": checkout,
            },
        )
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(resposta.url, checkout)

    def test_endereco_novo_devolve_para_o_checkout(self):
        usuario = User.objects.create_user(
            email="comprador@exemplo.com", password="senha-forte-123"
        )
        self.client.force_login(usuario)
        checkout = reverse("cart:checkout")

        resposta = self.client.post(
            reverse("accounts:enderecos"),
            {
                "apelido": "Casa", "destinatario": "Comprador", "cep": "17300-000",
                "logradouro": "Rua A", "numero": "10", "complemento": "",
                "bairro": "Centro", "cidade": "Dois Córregos", "uf": "SP",
                "referencia": "", "next": checkout, "fora_da_lista": "on",
            },
        )
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(resposta.url, checkout)
        self.assertTrue(usuario.enderecos.exists())

    def test_next_para_outro_dominio_e_ignorado(self):
        """Sem validação, `?next=https://site-falso/` faria da nossa tela de
        login um trampolim de phishing."""
        usuario = User.objects.create_user(
            email="alvo@exemplo.com", password="senha-forte-123"
        )
        resposta = self.client.post(
            f"{reverse('accounts:entrar')}?next=https://site-falso.example/",
            {"username": usuario.email, "password": "senha-forte-123",
             "next": "https://site-falso.example/"},
        )
        self.assertEqual(resposta.status_code, 302)
        self.assertNotIn("site-falso", resposta.url)
        self.assertEqual(resposta.url, reverse("core:home"))


class PainelSemAdminDjangoTests(TestCase):
    """O lojista cadastra produto pelo painel, nunca pelo admin do Django."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed", verbosity=0)
        cls.lojista = User.objects.create_user(
            email="lojista2@exemplo.com", password="senha-forte-123",
            papel=User.Papel.LOJISTA, is_staff=True,
        )

    def setUp(self):
        self.client.force_login(self.lojista)

    def test_formulario_do_wizard_carrega(self):
        html = self.client.get(reverse("dashboard:produto_form_novo")).content.decode()
        self.assertIn("data-wizard", html)
        self.assertIn('data-tela="1"', html)
        self.assertIn('data-tela="4"', html)
        # o input de foto precisa abrir a câmera no celular
        self.assertIn('capture="environment"', html)

    def test_cadastra_produto_pelo_painel(self):
        from apps.catalog.models import Categoria, Produto

        categoria = Categoria.objects.first()
        resposta = self.client.post(reverse("dashboard:produto_salvar_novo"), {
            "nome": "Ração Teste do Painel",
            "categoria_nome": categoria.nome,
            "preco": "99.90",
            "estoque": "12",
            "estoque_minimo": "5",
            "unidade": "un",
            "peso_kg": "1",
            "publicado": "on",
        })
        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(resposta.json()["ok"])

        produto = Produto.objects.get(nome="Ração Teste do Painel")
        self.assertTrue(produto.sku.startswith("AGC-"))   # gerado sozinho
        self.assertEqual(produto.estoque, 12)

    def test_wizard_devolve_erros_sem_perder_o_preenchido(self):
        resposta = self.client.post(reverse("dashboard:produto_salvar_novo"), {
            "nome": "Sem categoria nem preço",
        })
        self.assertEqual(resposta.status_code, 400)
        dados = resposta.json()
        self.assertFalse(dados["ok"])
        self.assertIn("categoria_nome", dados["erros"])
        # devolve o HTML com o que já foi digitado
        self.assertIn("Sem categoria nem preço", dados["html"])

    def test_promocional_maior_que_o_preco_e_recusado(self):
        from apps.catalog.models import Categoria

        resposta = self.client.post(reverse("dashboard:produto_salvar_novo"), {
            "nome": "Promoção invertida", "categoria_nome": Categoria.objects.first().nome,
            "preco": "50.00", "preco_promocional": "80.00",
            "estoque": "1", "estoque_minimo": "1", "unidade": "un", "peso_kg": "1",
        })
        self.assertEqual(resposta.status_code, 400)
        self.assertIn("preco_promocional", resposta.json()["erros"])

    def test_configuracoes_tem_todas_as_abas(self):
        html = self.client.get(reverse("dashboard:configuracoes")).content.decode()
        for aba in ["aparencia", "pagamentos", "regras", "contato", "firebase", "avancado"]:
            self.assertIn(f'data-aba="{aba}"', html)
        self.assertIn("data-previa", html)          # pré-visualização
        self.assertIn("stone_api_key", html)        # credenciais na tela

    def test_salva_credenciais_e_parcelas_pelo_painel(self):
        from apps.payments.models import ProvedorPagamento

        provedor = ProvedorPagamento.ativo_padrao()
        self.client.post(
            reverse("dashboard:salvar_provedor", args=[provedor.id]),
            {
                "nome": "Stone", "driver": "simulado", "ambiente": "sandbox", "ativo": "on",
                "stone_api_key": "chave-de-teste", "stone_merchant_id": "merchant-1",
                "stone_client_id": "", "stone_client_secret": "",
                "stone_affiliation_code": "", "stone_webhook_secret": "",
                "stone_pix_chave": "pix@agrocampo.online",
                "stone_base_url_sandbox": "https://sandbox-api.stone.com.br",
                "stone_base_url_producao": "https://api.stone.com.br",
                "aceita_cartao": "on", "aceita_pix": "on",
                "parcelas_maximas": "10", "parcelas_sem_juros": "6",
                "valor_minimo_parcela": "25.00",
                "soft_descriptor": "AGROCAMPO",
                "pix_expira_em_minutos": "20", "timeout_segundos": "30",
            },
        )
        provedor.refresh_from_db()
        self.assertEqual(provedor.parcelas_maximas, 10)
        self.assertEqual(provedor.parcelas_sem_juros, 6)
        self.assertEqual(provedor.stone_api_key, "chave-de-teste")
        self.assertFalse(provedor.aceita_boleto)

    def test_nao_deixa_desligar_todos_os_metodos(self):
        """Sem método de pagamento ativo, ninguém consegue fechar pedido."""
        from apps.payments.models import ProvedorPagamento

        provedor = ProvedorPagamento.ativo_padrao()
        self.client.post(
            reverse("dashboard:salvar_provedor", args=[provedor.id]),
            {
                "nome": "Stone", "driver": "simulado", "ambiente": "sandbox", "ativo": "on",
                "parcelas_maximas": "12", "parcelas_sem_juros": "3",
                "valor_minimo_parcela": "30.00", "soft_descriptor": "AGROCAMPO",
                "pix_expira_em_minutos": "30", "timeout_segundos": "30",
                "stone_base_url_sandbox": "https://sandbox-api.stone.com.br",
                "stone_base_url_producao": "https://api.stone.com.br",
            },
        )
        provedor.refresh_from_db()
        self.assertTrue(
            provedor.aceita_cartao or provedor.aceita_pix or provedor.aceita_boleto
        )

    def test_sem_juros_maior_que_o_total_de_parcelas_e_recusado(self):
        from apps.payments.models import ProvedorPagamento

        from apps.dashboard.forms import ProvedorPagamentoForm

        form = ProvedorPagamentoForm(
            instance=ProvedorPagamento.ativo_padrao(),
            data={
                "nome": "Stone", "driver": "simulado", "ambiente": "sandbox", "ativo": "on",
                "aceita_pix": "on",
                "parcelas_maximas": "3", "parcelas_sem_juros": "10",
                "valor_minimo_parcela": "30.00", "soft_descriptor": "AGROCAMPO",
                "pix_expira_em_minutos": "30", "timeout_segundos": "30",
                "stone_base_url_sandbox": "https://sandbox-api.stone.com.br",
                "stone_base_url_producao": "https://api.stone.com.br",
            },
        )
        self.assertFalse(form.is_valid())
        self.assertIn("parcelas_sem_juros", form.errors)

    def test_salva_aparencia_pela_tela(self):
        from apps.core.models import SiteConfig

        self.client.post(reverse("dashboard:salvar_config", args=["aparencia"]), {
            "nome_loja": "AgroCampo Editado",
            "chamada": "Nova chamada da capa",
            "descricao": "Nova descrição",
            "topbar_icone": "🚜",
            "topbar_mensagem": "Nova faixa",
            "topbar_link_texto": "Rastrear",
            "topbar_link_url": "/pedidos/",
            "logo_altura": 60,
        })
        config = SiteConfig.load()
        self.assertEqual(config.nome_loja, "AgroCampo Editado")
        self.assertEqual(config.chamada, "Nova chamada da capa")
        self.assertEqual(config.logo_altura, 60)


class TelasNativasDeConteudoTests(TestCase):
    """Nada do lojista pode depender do admin do Django."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed", verbosity=0)
        cls.lojista = User.objects.create_user(
            email="lojista3@exemplo.com", password="senha-forte-123",
            papel=User.Papel.LOJISTA, is_staff=True,
        )

    def setUp(self):
        self.client.force_login(self.lojista)

    def test_todas_as_secoes_de_conteudo_abrem(self):
        from apps.dashboard.gestao import SECOES

        for slug in SECOES:
            with self.subTest(slug=slug):
                resposta = self.client.get(reverse("dashboard:gestao", args=[slug]))
                self.assertEqual(resposta.status_code, 200)
                # tabela em modo cartão para o celular
                self.assertIn("tabela-cartao", resposta.content.decode())

    def test_todas_as_secoes_tem_formulario_no_modal(self):
        from apps.dashboard.gestao import SECOES

        for slug in SECOES:
            with self.subTest(slug=slug):
                html = self.client.get(
                    reverse("dashboard:gestao_form_novo", args=[slug])
                ).content.decode()
                self.assertIn("data-wizard", html)
                self.assertIn("data-wizard-salvar", html)

    def test_cria_e_edita_um_banner_pelo_painel(self):
        from apps.core.models import Banner

        resposta = self.client.post(
            reverse("dashboard:gestao_salvar_novo", args=["banners"]),
            {"titulo": "Banner de teste", "subtitulo": "Sub", "selo": "Novo",
             "cor_fundo": "#D62B20", "texto_botao": "Ver", "link": "/catalogo/",
             "posicao": "hero", "ordem": "0", "publicado": "on"},
        )
        self.assertEqual(resposta.status_code, 200)
        banner = Banner.objects.get(titulo="Banner de teste")

        self.client.post(
            reverse("dashboard:gestao_salvar", args=["banners", banner.pk]),
            {"titulo": "Banner editado", "subtitulo": "Sub", "selo": "",
             "cor_fundo": "#D62B20", "texto_botao": "Ver", "link": "/catalogo/",
             "posicao": "hero", "ordem": "0", "publicado": "on"},
        )
        banner.refresh_from_db()
        self.assertEqual(banner.titulo, "Banner editado")

    def test_cria_cupom_pelo_painel(self):
        from apps.orders.models import Cupom

        self.client.post(
            reverse("dashboard:gestao_salvar_novo", args=["cupons"]),
            {"codigo": "teste10", "descricao": "Dez por cento", "tipo": "percentual",
             "valor": "10", "valor_minimo": "50", "usos_maximos": "0", "ativo": "on"},
        )
        cupom = Cupom.objects.get(codigo="TESTE10")   # normalizado em maiúsculas
        self.assertEqual(cupom.valor, 10)

    def test_categoria_nao_pode_ser_pai_de_si_mesma(self):
        from apps.catalog.models import Categoria
        from apps.dashboard.gestao import CategoriaForm

        categoria = Categoria.objects.filter(pai__isnull=True).first()
        form = CategoriaForm(instance=categoria)
        self.assertNotIn(categoria, form.fields["pai"].queryset)

    def test_secao_inexistente_da_404(self):
        self.assertEqual(
            self.client.get(reverse("dashboard:gestao", args=["inventada"])).status_code,
            404,
        )

    def test_auditoria_abre_em_todas_as_abas(self):
        for tipo in ["pagamentos", "webhooks", "estornos", "transacoes"]:
            with self.subTest(tipo=tipo):
                resposta = self.client.get(reverse("dashboard:auditoria", args=[tipo]))
                self.assertEqual(resposta.status_code, 200)

    def test_painel_nao_manda_o_lojista_para_o_admin_do_django(self):
        """Regressão: os atalhos eram links crus para /admin/."""
        import re

        rotas = [
            reverse("dashboard:painel"),
            reverse("dashboard:produtos"),
            reverse("dashboard:estoque"),
            reverse("dashboard:assinaturas"),
            reverse("dashboard:configuracoes"),
        ]
        for rota in rotas:
            with self.subTest(rota=rota):
                html = self.client.get(rota).content.decode()
                # o lojista não é superusuário, então nem o atalho técnico aparece
                links = re.findall(r'href="(/admin/[^"]*)"', html)
                self.assertFalse(links, f"{rota} ainda leva ao admin: {links}")


class SemNumeroDeTerceiroTests(TestCase):
    """O telefone da Terra dos Pássaros já vazou para o site uma vez.

    Ele voltou depois disso como "exemplo" em placeholder e help_text — o que
    é igualmente errado, porque alguém copia e cola. Este teste tranca a porta.
    """

    NUMERO_DE_TERCEIRO = ["5514997202800", "99720-2800", "1499720"]

    def test_numero_nao_aparece_em_nenhum_arquivo_do_projeto(self):
        import pathlib

        raiz = pathlib.Path(__file__).resolve().parents[2]
        ignorar = {".venv", ".git", "node_modules", "media", "staticfiles", "__pycache__"}
        achados = []

        for caminho in raiz.rglob("*"):
            if not caminho.is_file() or caminho.suffix not in {
                ".py", ".html", ".js", ".css", ".md", ".sh", ".yml", ".json"
            }:
                continue
            if any(parte in ignorar for parte in caminho.parts):
                continue
            # o próprio teste cita o número para poder proibi-lo
            if caminho.name == "tests.py" and caminho.parent.name == "core":
                continue
            try:
                texto = caminho.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            for numero in self.NUMERO_DE_TERCEIRO:
                if numero in texto:
                    achados.append(f"{caminho.relative_to(raiz)}: {numero}")

        self.assertEqual(achados, [], "Número de terceiro no projeto: " + "; ".join(achados))


class OfertaSoComDescontoRealTests(TestCase):
    """A home não pode anunciar "de R$ X por R$ X"."""

    @classmethod
    def setUpTestData(cls):
        from decimal import Decimal

        from django.utils import timezone

        from apps.catalog.models import Categoria, Produto, VariacaoProduto

        categoria = Categoria.objects.create(nome="Ração")
        cls.produto = Produto.objects.create(
            sku="OF-1", nome="Ração com tamanhos", categoria=categoria,
            preco=Decimal("300.00"), preco_promocional=Decimal("270.00"),
            promocao_ate=timezone.now() + timezone.timedelta(days=2),
            estoque=10, publicado=True,
        )
        # a variação padrão custa o preço cheio: a promoção do produto morreu
        VariacaoProduto.objects.create(
            produto=cls.produto, quantidade=Decimal("15"), unidade="kg",
            preco=Decimal("300.00"), estoque=10, padrao=True,
        )

    def test_produto_com_variacao_sem_promocao_fica_fora_da_oferta(self):
        resposta = self.client.get(reverse("core:home"))
        self.assertIsNone(resposta.context["oferta_relampago"])
        self.assertNotIn(self.produto, resposta.context["ofertas"])

    def test_com_promocao_na_variacao_a_oferta_volta(self):
        from decimal import Decimal

        variacao = self.produto.variacoes.first()
        variacao.preco_promocional = Decimal("249.00")
        variacao.save()

        resposta = self.client.get(reverse("core:home"))
        self.assertEqual(resposta.context["oferta_relampago"], self.produto)
        self.assertEqual(self.produto.preco_cheio, Decimal("300.00"))
        self.assertEqual(self.produto.preco_atual, Decimal("249.00"))


class WizardDeTamanhosTests(TestCase):
    """O lojista cadastra 2kg/5kg pelo modal, nunca pelo admin do Django."""

    @classmethod
    def setUpTestData(cls):
        from apps.accounts.models import User
        from apps.catalog.models import Categoria

        cls.lojista = User.objects.create_user(
            email="lojista-wizard@agrocampo.com", password="senha-forte-123",
            papel=User.Papel.LOJISTA, is_staff=True,
        )
        cls.categoria = Categoria.objects.create(nome="Ração")

    def setUp(self):
        self.client.force_login(self.lojista)

    def _payload(self, **extra):
        base = {
            "nome": "Ração do wizard", "categoria_nome": self.categoria.nome,
            "preco": "100.00", "estoque": "0", "estoque_minimo": "2",
            "unidade": "un", "peso_kg": "1", "publicado": "on",
        }
        base.update(extra)
        return base

    def test_formulario_traz_a_etapa_de_tamanhos(self):
        html = self.client.get(
            reverse("dashboard:produto_form_novo")
        ).content.decode()

        self.assertIn('data-tela="3"', html)
        self.assertIn("data-variacao-modelo", html)
        self.assertIn("id_linha_nome", html)

    def test_salvar_cria_os_tamanhos_e_ignora_linha_sem_preco(self):
        from decimal import Decimal

        from apps.catalog.models import Produto

        resposta = self.client.post(
            reverse("dashboard:produto_salvar_novo"),
            self._payload(**{
                "var-0-quantidade": "2", "var-0-unidade": "kg",
                "var-0-preco": "68,90", "var-0-estoque": "12",
                "var-1-quantidade": "5", "var-1-unidade": "kg",
                "var-1-preco": "149.90", "var-1-preco_promocional": "139.90",
                "var-1-estoque": "6",
                "var_padrao": "1",
                # tocou em "adicionar" sem preencher: some sem reclamar
                "var-2-quantidade": "10", "var-2-unidade": "kg", "var-2-preco": "",
            }),
        )
        self.assertEqual(resposta.status_code, 200)

        produto = Produto.objects.get(nome="Ração do wizard")
        self.assertEqual(
            [v.rotulo for v in produto.variacoes.order_by("ordem")], ["2kg", "5kg"]
        )
        # vírgula decimal é o que o teclado do celular oferece
        self.assertEqual(produto.variacoes.first().preco, Decimal("68.90"))
        self.assertEqual(produto.preco_atual, Decimal("139.90"))
        self.assertEqual(produto.preco_a_partir_de, Decimal("68.90"))
        self.assertEqual(produto.estoque_total, 18)

    def test_editar_remove_o_tamanho_que_saiu_da_tela(self):
        from decimal import Decimal

        from apps.catalog.models import Produto

        self.client.post(
            reverse("dashboard:produto_salvar_novo"),
            self._payload(**{
                "var-0-quantidade": "2", "var-0-unidade": "kg",
                "var-0-preco": "68.90", "var-0-estoque": "12",
                "var-1-quantidade": "5", "var-1-unidade": "kg",
                "var-1-preco": "149.90", "var-1-estoque": "6",
                "var_padrao": "1",
            }),
        )
        produto = Produto.objects.get(nome="Ração do wizard")
        dois_kg = produto.variacoes.order_by("ordem").first()

        self.client.post(
            reverse("dashboard:produto_salvar", args=[produto.id]),
            self._payload(**{
                "var-0-id": dois_kg.id, "var-0-quantidade": "2",
                "var-0-unidade": "kg", "var-0-preco": "70.00",
                "var-0-estoque": "9", "var_padrao": "0",
            }),
        )

        produto.refresh_from_db()
        self.assertEqual([v.rotulo for v in produto.variacoes.all()], ["2kg"])
        self.assertEqual(produto.variacoes.first().preco, Decimal("70.00"))
        self.assertTrue(produto.variacoes.first().padrao)

    def test_sem_nenhuma_marcada_a_primeira_vira_padrao(self):
        from apps.catalog.models import Produto

        self.client.post(
            reverse("dashboard:produto_salvar_novo"),
            self._payload(**{
                "var-0-quantidade": "2", "var-0-unidade": "kg",
                "var-0-preco": "68.90", "var-0-estoque": "12",
            }),
        )
        produto = Produto.objects.get(nome="Ração do wizard")
        # sem padrão a vitrine não teria preço para mostrar
        self.assertIsNotNone(produto.variacao_padrao)
        self.assertTrue(produto.variacoes.filter(padrao=True).exists())


class BannerDeApresentacaoTests(TestCase):
    """O topo da home: vídeo/foto com link, e o hero compacto sem ele."""

    @classmethod
    def setUpTestData(cls):
        # este conjunto valida o desenho clássico da home, com a apresentação ligada
        config = SiteConfig.load()
        config.layout_home = SiteConfig.LayoutHome.CLASSICO
        config.capa_apresentacao_ativa = True
        config.save()
        from apps.core.models import Banner

        cls.Banner = Banner

    def test_sem_apresentacao_o_hero_entra_compacto_no_celular(self):
        html = self.client.get(reverse("core:home")).content.decode()

        self.assertIn("hero--compacto-movel", html)
        self.assertNotIn("apresentacao__pilha", html)

    def test_com_apresentacao_ela_assume_o_topo(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.Banner.objects.create(
            titulo="Chegou a linha nova",
            posicao=self.Banner.Posicao.APRESENTACAO,
            link="/catalogo/",
            imagem=SimpleUploadedFile("capa.jpg", b"fake", content_type="image/jpeg"),
        )
        html = self.client.get(reverse("core:home")).content.decode()

        self.assertIn("apresentacao__pilha", html)
        self.assertIn("Chegou a linha nova", html)
        # o hero deixa de disputar o topo no celular
        self.assertIn("hero--secundario", html)

    def test_slide_sem_midia_nao_vira_retangulo_preto(self):
        self.Banner.objects.create(
            titulo="Sem foto nenhuma",
            posicao=self.Banner.Posicao.APRESENTACAO,
        )
        html = self.client.get(reverse("core:home")).content.decode()

        self.assertNotIn("Sem foto nenhuma", html)

    def test_destino_cai_no_produto_quando_nao_ha_link(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from apps.catalog.models import Categoria, Produto

        produto = Produto.objects.create(
            sku="AP-1", nome="Ração destaque",
            categoria=Categoria.objects.create(nome="Ração"),
            preco="100.00", estoque=5, publicado=True,
        )
        banner = self.Banner.objects.create(
            titulo="Destaque", posicao=self.Banner.Posicao.APRESENTACAO,
            imagem=SimpleUploadedFile("c.jpg", b"fake", content_type="image/jpeg"),
        )
        banner.produtos.add(produto)

        self.assertEqual(banner.destino, produto.get_absolute_url())

    def test_apresentacao_sem_midia_e_recusada_no_painel(self):
        from apps.dashboard.gestao import BannerForm

        form = BannerForm(data={
            "posicao": self.Banner.Posicao.APRESENTACAO,
            "titulo": "Sem mídia", "cor_fundo": "#D62B20",
            "texto_botao": "Ver", "ordem": 0, "publicado": "on",
        })
        self.assertFalse(form.is_valid())
        self.assertIn("imagem", form.errors)


class LogoNasConfiguracoesTests(TestCase):
    """Trocar e remover a logo tem que funcionar pela tela do lojista."""

    @classmethod
    def setUpTestData(cls):
        from apps.accounts.models import User

        cls.lojista = User.objects.create_user(
            email="lojista-logo@agrocampo.com", password="senha-forte-123",
            papel=User.Papel.LOJISTA, is_staff=True,
        )

    def setUp(self):
        self.client.force_login(self.lojista)

    def _png(self, nome="logo.png"):
        import io

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGBA", (320, 96), (214, 43, 32, 255)).save(buf, format="PNG")
        return SimpleUploadedFile(nome, buf.getvalue(), content_type="image/png")

    def _base(self, **extra):
        base = {
            "nome_loja": "AgroCampo", "chamada": "c", "descricao": "d",
            "topbar_icone": "", "topbar_mensagem": "", "topbar_link_texto": "",
            "topbar_link_url": "", "logo_altura": 46,
        }
        base.update(extra)
        return base

    def test_enviar_logo_pela_tela(self):
        from apps.core.models import SiteConfig

        self.client.post(
            reverse("dashboard:salvar_config", args=["aparencia"]),
            self._base(logo=self._png("nova.png"), logo_altura=58),
        )
        config = SiteConfig.load()
        self.assertTrue(config.logo.name)
        self.assertEqual(config.logo_altura, 58)

    def test_caixa_remover_apaga_a_logo(self):
        from apps.core.models import SiteConfig

        self.client.post(
            reverse("dashboard:salvar_config", args=["aparencia"]),
            self._base(logo=self._png()),
        )
        self.assertTrue(SiteConfig.load().logo.name)

        self.client.post(
            reverse("dashboard:salvar_config", args=["aparencia"]),
            self._base(**{"logo-clear": "1"}),
        )
        self.assertEqual(SiteConfig.load().logo.name, "")

    def test_enviar_junto_com_remover_mantem_o_arquivo_novo(self):
        """Marcar remover e escolher outra no mesmo envio não pode apagar."""
        from apps.core.models import SiteConfig

        self.client.post(
            reverse("dashboard:salvar_config", args=["aparencia"]),
            self._base(logo=self._png("primeira.png")),
        )
        self.client.post(
            reverse("dashboard:salvar_config", args=["aparencia"]),
            self._base(logo=self._png("segunda.png"), **{"logo-clear": "1"}),
        )
        self.assertIn("segunda", SiteConfig.load().logo.name)

    def test_tela_mostra_a_logo_que_esta_no_ar(self):
        self.client.post(
            reverse("dashboard:salvar_config", args=["aparencia"]),
            self._base(logo=self._png("visivel.png")),
        )
        html = self.client.get(reverse("dashboard:configuracoes")).content.decode()

        self.assertIn("campo-imagem__previa", html)
        self.assertIn("visivel", html)
        self.assertIn("logo-clear", html)


class SemPromessaDeDescontoInexistenteTests(TestCase):
    """A faixa da home não pode anunciar desconto que o checkout não dá."""

    def test_pix_sem_desconto_nao_anuncia_porcentagem(self):
        from django.core.management import call_command

        from apps.core.models import Diferencial, SiteConfig

        config = SiteConfig.load()
        config.desconto_pix = 0
        config.save(update_fields=["desconto_pix"])

        call_command("seed", verbosity=0)

        textos = " ".join(
            f"{d.titulo} {d.descricao}" for d in Diferencial.objects.all()
        )
        self.assertNotIn("% de desconto à vista", textos)

    def test_com_desconto_ligado_a_porcentagem_bate_com_a_configurada(self):
        from django.core.management import call_command

        from apps.core.models import Diferencial, SiteConfig

        config = SiteConfig.load()
        config.desconto_pix = 7
        config.save(update_fields=["desconto_pix"])

        Diferencial.objects.all().delete()
        call_command("seed", verbosity=0)

        textos = " ".join(
            f"{d.titulo} {d.descricao}" for d in Diferencial.objects.all()
        )
        self.assertIn("7% de desconto à vista", textos)
        self.assertNotIn("5% de desconto", textos)


class OrdemDasVitrinesTests(TestCase):
    """As vitrines saem na ordem do cadastro das linhas."""

    @classmethod
    def setUpTestData(cls):
        from decimal import Decimal

        from apps.catalog.models import Categoria, LinhaProduto, Produto

        categoria = Categoria.objects.create(nome="Ração")
        for slug, preco in (("ouro", "300"), ("prata", "200"), ("bronze", "100")):
            Produto.objects.create(
                sku=f"L-{slug}", nome=f"Produto {slug}", categoria=categoria,
                preco=Decimal(preco), estoque=5, publicado=True,
                linha=LinhaProduto.objects.get(slug=slug), destaque=True,
            )

    def test_ouro_prata_bronze_nesta_ordem(self):
        html = self.client.get(reverse("core:home")).content.decode()

        # os títulos das vitrines (os cards também dizem "Linha X", por isso o "— ")
        ouro = html.index("— Super Premium")
        prata = html.index("— Premium")
        bronze = html.index("— Especial")

        self.assertLess(ouro, prata)
        self.assertLess(prata, bronze)

    def test_ordem_das_secoes_vem_do_painel(self):
        """Padrão: Maiores sucessos abre; o lojista pode pôr as linhas antes."""
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertLess(html.index("Maiores sucessos"), html.index("— Super Premium"))

        config = SiteConfig.load()
        config.home_ordem = "linhas,sucessos"
        config.save()
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertLess(html.index("— Super Premium"), html.index("Maiores sucessos"))
        # as seções não listadas continuam entrando, no fim
        self.assertIn("— Premium", html)

    def test_ordem_antiga_salva_continua_valendo(self):
        """Quem tinha "ouro,prata,bronze" salvo aponta para a seção única."""
        config = SiteConfig.load()
        config.home_ordem = "ouro,prata,bronze,sucessos"
        config.save()
        self.assertEqual(SiteConfig.load().secoes_home()[0], "linhas")
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertLess(html.index("— Super Premium"), html.index("Maiores sucessos"))


class ModalDeConteudoTests(TestCase):
    """O modal genérico de conteúdo — banners, cidades, cupons.

    Ele quebrou quando o wizard de produto ganhou a etapa de tamanhos: o JS
    procurava a caixa de tamanhos em todo modal e estourava nos que não a
    têm. Pior, o `prepararWizard()` estava dentro do `try` do fetch, então o
    erro de JS trocava o formulário já carregado pela mensagem "não consegui
    carregar" — com o servidor respondendo 200.
    """

    @classmethod
    def setUpTestData(cls):
        from apps.accounts.models import User

        cls.lojista = User.objects.create_user(
            email="lojista-modal@agrocampo.com", password="senha-forte-123",
            papel=User.Papel.LOJISTA, is_staff=True,
        )

    def setUp(self):
        self.client.force_login(self.lojista)

    def test_todas_as_secoes_abrem_o_formulario(self):
        from apps.dashboard.gestao import SECOES

        for slug in SECOES:
            with self.subTest(secao=slug):
                resposta = self.client.get(
                    reverse("dashboard:gestao_form_novo", args=[slug])
                )
                self.assertEqual(resposta.status_code, 200)
                html = resposta.content.decode()
                self.assertIn("data-wizard", html)
                self.assertIn("<input", html + "<select")

    def test_o_js_do_painel_nao_supoe_a_caixa_de_tamanhos(self):
        """Guarda contra a regressão exata: `$$(sel, null)` estoura."""
        import pathlib

        js = (
            pathlib.Path(__file__).resolve().parents[2]
            / "static" / "js" / "painel.js"
        ).read_text(encoding="utf-8")

        # a leitura do índice só pode acontecer com a caixa existindo
        self.assertIn("caixaVariacoes\n      ? $$('[data-variacao]', caixaVariacoes).length", js)
        # e `prepararWizard` precisa ficar fora do try do fetch
        posicao_catch = js.index("Não consegui carregar o formulário")
        posicao_preparar = js.index("prepararWizard();")
        self.assertGreater(posicao_preparar, posicao_catch)

    def test_banner_de_apresentacao_salva_com_imagem_e_produtos(self):
        import io

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        from apps.catalog.models import Categoria, Produto
        from apps.core.models import Banner

        categoria = Categoria.objects.create(nome="Ração")
        produtos = [
            Produto.objects.create(
                sku=f"B-{i}", nome=f"Produto {i}", categoria=categoria,
                preco="50.00", estoque=3, publicado=True,
            )
            for i in range(2)
        ]

        buf = io.BytesIO()
        Image.new("RGB", (1200, 460), (32, 90, 160)).save(buf, format="PNG")

        resposta = self.client.post(
            reverse("dashboard:gestao_salvar_novo", args=["banners"]),
            {
                "posicao": Banner.Posicao.APRESENTACAO,
                "selo": "", "titulo": "Chegou a linha nova", "subtitulo": "confira",
                "cor_fundo": "#D62B20", "texto_botao": "Ver", "link": "",
                "produtos": [p.id for p in produtos],
                "ordem": 0, "publicado": "on",
                "imagem": SimpleUploadedFile(
                    "capa.png", buf.getvalue(), content_type="image/png"
                ),
            },
        )
        self.assertEqual(resposta.status_code, 200, resposta.content[:400])

        banner = Banner.objects.get(titulo="Chegou a linha nova")
        self.assertTrue(banner.imagem.name)
        self.assertEqual(banner.produtos.count(), 2)
        # sem link escrito, o destino é o primeiro em ordem alfabética —
        # determinístico, em vez de "o que o banco devolver"
        self.assertEqual(banner.destino, produtos[0].get_absolute_url())
        self.assertEqual(banner.destino, banner.destino)


class LimiteDeArquivoTests(TestCase):
    """Arquivo grande demais tem que dizer isso, não "erro de conexão"."""

    @classmethod
    def setUpTestData(cls):
        from apps.accounts.models import User

        cls.lojista = User.objects.create_user(
            email="lojista-limite@agrocampo.com", password="senha-forte-123",
            papel=User.Papel.LOJISTA, is_staff=True,
        )

    def setUp(self):
        self.client.force_login(self.lojista)

    def test_video_acima_do_limite_e_recusado_com_o_tamanho_no_texto(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from apps.core.models import LIMITE_VIDEO_MB, Banner
        from apps.dashboard.gestao import BannerForm

        grande = SimpleUploadedFile(
            "grande.mp4",
            b"\x00" * ((LIMITE_VIDEO_MB + 1) * 1024 * 1024),
            content_type="video/mp4",
        )
        form = BannerForm(
            data={
                "posicao": Banner.Posicao.APRESENTACAO, "titulo": "Grande",
                "cor_fundo": "#D62B20", "texto_botao": "Ver", "ordem": 0,
                "publicado": "on",
            },
            files={"video": grande},
        )
        self.assertFalse(form.is_valid())
        mensagem = " ".join(form.errors["video"])
        self.assertIn(str(LIMITE_VIDEO_MB), mensagem)
        self.assertIn("MB", mensagem)

    def test_video_dentro_do_limite_passa(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from apps.core.models import Banner
        from apps.dashboard.gestao import BannerForm

        form = BannerForm(
            data={
                "posicao": Banner.Posicao.APRESENTACAO, "titulo": "Pequeno",
                "cor_fundo": "#D62B20", "texto_botao": "Ver", "ordem": 0,
                "publicado": "on",
            },
            files={"video": SimpleUploadedFile(
                "ok.mp4", b"\x00" * (2 * 1024 * 1024), content_type="video/mp4"
            )},
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_o_painel_nao_le_413_como_json(self):
        """A regressão: `resposta.json()` numa página HTML do nginx."""
        import pathlib

        js = (
            pathlib.Path(__file__).resolve().parents[2]
            / "static" / "js" / "painel.js"
        ).read_text(encoding="utf-8")

        self.assertIn("resposta.status === 413", js)
        self.assertIn("Arquivo grande demais", js)
        # e o content-type é conferido antes de chamar .json()
        posicao_tipo = js.index("content-type")
        posicao_json = js.index("await resposta.json()")
        self.assertLess(posicao_tipo, posicao_json)

    def test_nginx_aceita_mais_que_o_limite_da_aplicacao(self):
        """O corte tem que ser o da aplicação, que explica o motivo."""
        import pathlib
        import re

        from apps.core.models import LIMITE_VIDEO_MB

        conf = (
            pathlib.Path(__file__).resolve().parents[2]
            / "deploy" / "nginx.conf"
        ).read_text(encoding="utf-8")

        achado = re.search(r"client_max_body_size\s+(\d+)M", conf)
        self.assertIsNotNone(achado, "client_max_body_size ausente")
        self.assertGreater(int(achado.group(1)), LIMITE_VIDEO_MB)



class EstiloDaHomeTests(TestCase):
    """Dois desenhos convivem; o lojista alterna pelo painel e nada se perde."""

    def setUp(self):
        from django.core.management import call_command

        call_command("seed", verbosity=0)
        from apps.accounts.models import User

        self.lojista = User.objects.create_user(
            email="loja@exemplo.com", password="senha-forte-123",
            papel=User.Papel.LOJISTA, is_staff=True,
        )

    def _config(self, **campos):
        config = SiteConfig.load()
        for k, v in campos.items():
            setattr(config, k, v)
        config.save()
        return config

    def test_vitrine_e_o_padrao_e_traz_a_estrutura_nova(self):
        self.assertEqual(SiteConfig.load().layout_home, SiteConfig.LayoutHome.VITRINE)
        self._config(whatsapp="(75) 98816-7389")
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertTemplateUsed(r, "core/home_vitrine.html")
        self.assertContains(r, 'class="tema-vitrine"')
        # topo só com o nome da loja (04/11/2026); o WhatsApp fica no balão
        self.assertContains(r, "topbar--nome")
        self.assertNotContains(r, "topbar__atalho")
        self.assertContains(r, "vitrine-capa wrap banners--faixa")             # carrossel
        self.assertContains(r, 'class="secao-titulo"')          # seções divididas
        self.assertContains(r, "Navegue pelo seu animal")
        self.assertContains(r, "Por que comprar na")
        self.assertContains(r, "Nossas marcas")
        self.assertContains(r, 'nav__link--promo')

    def test_classico_volta_ao_desenho_anterior(self):
        self._config(layout_home=SiteConfig.LayoutHome.CLASSICO)
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertTemplateUsed(r, "core/home.html")
        self.assertContains(r, 'class="tema-classico"')
        self.assertNotContains(r, "topbar__atalho")             # topbar só com mensagem
        self.assertNotContains(r, 'class="vitrine-capa wrap ')
        self.assertContains(r, "Compre por categoria")

    def test_lojista_alterna_pelo_painel(self):
        self.client.force_login(self.lojista)
        config = SiteConfig.load()
        dados = {
            "nome_loja": config.nome_loja, "chamada": config.chamada,
            "descricao": config.descricao, "logo_altura": config.logo_altura,
            "layout_home": "classico", "topbar_icone": "", "topbar_mensagem": "",
            "topbar_link_texto": "", "topbar_link_url": "",
        }
        r = self.client.post("/painel/configuracoes/aparencia/salvar/", dados)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(SiteConfig.load().layout_home, "classico")
        self.assertTemplateUsed(self.client.get("/"), "core/home.html")

    def test_logo_maior_por_padrao(self):
        self.assertEqual(SiteConfig.load().logo_altura, 64)
        self.assertContains(self.client.get("/"), "--logo-h:64px")

    def test_banner_com_imagem_vira_slide_de_imagem_com_link(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        png = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
               b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
               b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82")
        Banner.objects.filter(posicao=Banner.Posicao.HERO).delete()
        Banner.objects.create(
            titulo="Ninhos novos", posicao=Banner.Posicao.HERO, link="/catalogo/?q=ninho",
            imagem=SimpleUploadedFile("cartaz.png", png, content_type="image/png"),
        )
        Banner.objects.create(titulo="Só texto", posicao=Banner.Posicao.HERO)
        r = self.client.get("/")
        self.assertContains(r, 'class="vitrine-capa__slide" data-hero-slide')
        self.assertContains(r, 'href="/catalogo/?q=ninho"')
        self.assertContains(r, "vitrine-capa__slide--texto")   # o sem imagem cai no texto
        self.assertContains(r, "data-hero-next")                # setas com 2+ slides


class RodadaDoisTests(TestCase):
    """Comprar agora, calculadora de frete, promoções com prazo, sucessos por marca."""

    def setUp(self):
        from decimal import Decimal

        from apps.catalog.models import Categoria, Marca, Produto
        from apps.shipping.models import Cidade, Localidade

        categoria = Categoria.objects.create(nome="Ração")
        self.marca = Marca.objects.create(nome="Golden")
        self.produto = Produto.objects.create(
            sku="R-1", nome="Ração Golden 15kg", categoria=categoria, marca=self.marca,
            preco=Decimal("100.00"), estoque=10, publicado=True,
        )
        self.valenca = Cidade.objects.create(nome="Valença", uf="BA", sede=True, frete=Decimal("8"))
        self.ilha = Localidade.objects.create(cidade=self.valenca, nome="Tinharé", acesso_por_barco=True,
                                              frete_adicional=Decimal("10"))

    def test_comprar_agora_vai_direto_ao_checkout(self):
        r = self.client.post(f"/carrinho/adicionar/{self.produto.slug}/", {"quantidade": 1, "comprar_agora": "1"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r["Location"], "/carrinho/checkout/")
        r = self.client.post(f"/carrinho/adicionar/{self.produto.slug}/", {"quantidade": 1, "comprar_agora": "1"},
                             HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(r.json()["redirecionar"], "/carrinho/checkout/")

    def test_calculadora_de_frete_usa_a_regra_do_checkout(self):
        r = self.client.get("/entrega/calcular/", {"cidade": self.valenca.id, "subtotal": "100"})
        d = r.json()
        self.assertTrue(d["atendida"])
        self.assertEqual(d["valor"], "8,00")
        r = self.client.get("/entrega/calcular/", {"cidade": self.valenca.id, "localidade": self.ilha.id, "subtotal": "100"})
        self.assertEqual(r.json()["valor"], "18,00")
        self.assertTrue(any("travessia" in a for a in r.json()["avisos"]))
        # frete grátis acima do limite global (199), mas a travessia continua
        r = self.client.get("/entrega/calcular/", {"cidade": self.valenca.id, "localidade": self.ilha.id, "subtotal": "300"})
        self.assertEqual(r.json()["valor"], "10,00")
        r = self.client.get("/entrega/calcular/", {"cidade": 999})
        self.assertFalse(r.json()["atendida"])

    def test_calculadora_aparece_no_produto(self):
        r = self.client.get(self.produto.get_absolute_url())
        self.assertContains(r, "data-frete-calc")
        self.assertContains(r, "Valença/BA")
        self.assertContains(r, "Comprar agora")

    def test_promocao_em_destaque_so_no_prazo_e_na_posicao(self):
        from datetime import timedelta

        from django.utils import timezone

        from apps.core.models import PromocaoDestaque

        agora = timezone.now()
        PromocaoDestaque.objects.create(
            titulo="Semana da ração", texto="10% em toda a linha", produto=self.produto,
            inicio=agora - timedelta(days=1), fim=agora + timedelta(days=3), posicao="sucessos",
        )
        PromocaoDestaque.objects.create(
            titulo="Já passou", inicio=agora - timedelta(days=9), fim=agora - timedelta(days=2), posicao="sucessos",
        )
        html = self.client.get("/").content.decode()
        self.assertIn("Semana da ração", html)
        self.assertNotIn("Já passou", html)
        self.assertIn('class="promo-destaque"', html)

    def test_maiores_sucessos_por_marca_inteira(self):
        html = self.client.get("/").content.decode()
        self.assertNotIn("Maiores sucessos", html)   # nada marcado ainda
        self.marca.sucesso = True
        self.marca.save()
        html = self.client.get("/").content.decode()
        self.assertIn("Maiores sucessos", html)
        self.assertIn("Ração Golden 15kg", html)

    def test_assinatura_desligada_some_da_loja(self):
        self.produto.permite_assinatura = True
        self.produto.save()
        self.assertContains(self.client.get(self.produto.get_absolute_url()), "Deseja ativar a assinatura")
        config = SiteConfig.load()
        config.assinatura_visivel = False
        config.save()
        r = self.client.get(self.produto.get_absolute_url())
        self.assertNotContains(r, "Deseja ativar a assinatura")
        self.assertNotContains(r, "nav__link--accent")
        # e o servidor ignora recorrente=1 mesmo que alguém force o POST
        self.client.post(f"/carrinho/adicionar/{self.produto.slug}/", {"quantidade": 1, "recorrente": "1"})
        from apps.cart.models import ItemCarrinho
        self.assertFalse(ItemCarrinho.objects.filter(recorrente=True).exists())

    def test_capa_desligada_nao_renderiza_o_carrossel(self):
        config = SiteConfig.load()
        config.capa_slides_ativa = False
        config.save()
        self.assertNotContains(self.client.get("/"), 'class="vitrine-capa wrap ')


class RodadaTresTests(TestCase):
    """Sugestões da busca, vídeo no carrossel e grade de ofertas em destaque."""

    def setUp(self):
        from decimal import Decimal

        from django.core.files.uploadedfile import SimpleUploadedFile

        from apps.catalog.models import Categoria, Marca, Produto

        self.png = SimpleUploadedFile("c.png", (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
            b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"), content_type="image/png")
        categoria = Categoria.objects.create(nome="Ração", destaque_home=True)
        marca = Marca.objects.create(nome="Golden")
        Produto.objects.create(sku="R-1", nome="Ração Golden 15kg", categoria=categoria, marca=marca,
                               preco=Decimal("289.90"), estoque=3, publicado=True)
        Produto.objects.create(sku="S-1", nome="Sal mineral", categoria=categoria,
                               preco=Decimal("120"), estoque=3, publicado=True)

    def test_sugestoes_com_termo(self):
        d = self.client.get("/busca/sugestoes/", {"q": "raç"}).json()
        titulos = [g["titulo"] for g in d["grupos"]]
        self.assertIn("Produtos", titulos)
        produtos = next(g for g in d["grupos"] if g.get("produtos"))["itens"]
        self.assertEqual(produtos[0]["rotulo"], "Ração Golden 15kg")
        self.assertEqual(produtos[0]["preco"], "R$ 289,90")
        self.assertEqual(produtos[0]["extra"], "Golden")
        atalhos = next(g for g in d["grupos"] if not g.get("produtos"))["itens"]
        self.assertTrue(any(a["rotulo"] == "Ração" for a in atalhos))
        self.assertEqual(d["ver_todos"], "/busca/?q=raç")

    def test_sugestoes_sem_termo_traz_populares(self):
        d = self.client.get("/busca/sugestoes/").json()
        self.assertEqual(d["grupos"][0]["titulo"], "Buscas populares")
        self.assertIn("Ração", [i["rotulo"] for i in d["grupos"][0]["itens"]])

    def test_sugestoes_sem_resultado(self):
        d = self.client.get("/busca/sugestoes/", {"q": "zzzz"}).json()
        self.assertEqual(d["grupos"], [])

    def test_header_tem_o_painel_de_sugestoes(self):
        r = self.client.get("/")
        self.assertContains(r, 'data-sugestoes="/busca/sugestoes/"', count=2)  # desktop + celular

    def test_video_de_apresentacao_entra_no_carrossel(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        Banner.objects.filter(posicao__in=["hero", "apresentacao"]).delete()
        Banner.objects.create(titulo="Cartaz", posicao=Banner.Posicao.HERO, imagem=self.png, ordem=2)
        video = Banner.objects.create(
            titulo="", posicao=Banner.Posicao.APRESENTACAO, ordem=1,
            video=SimpleUploadedFile("loja.mp4", b"\x00\x00\x00\x18ftypmp42", content_type="video/mp4"),
        )
        # o que vai ao ar é a versão comprimida pela loja; aqui ela é
        # simulada, porque o ffmpeg não roda dentro do teste
        video.video_otimizado.save(
            "loja-leve.mp4",
            SimpleUploadedFile("loja-leve.mp4", b"\x00\x00\x00\x18ftypmp42"),
            save=False,
        )
        video.video_status = Banner.Processamento.PRONTO
        video.save(update_fields=["video_otimizado", "video_status"])

        html = self.client.get("/").content.decode()
        self.assertIn("vitrine-capa__slide--video", html)
        self.assertLess(html.index("vitrine-capa__slide--video"), html.index('class="vitrine-capa__slide" data-hero-slide'))
        self.assertIn("data-hero-next", html)
        self.assertNotIn("apresentacao__pilha", html)   # o bloco separado fica desligado

    def test_ofertas_em_destaque_um_dois_e_desligado(self):
        b1 = Banner.objects.create(titulo="Oferta A", posicao=Banner.Posicao.SECUNDARIO, imagem=self.png)
        html = self.client.get("/").content.decode()
        self.assertIn("ofertas-grade--1", html)
        b2 = Banner.objects.create(titulo="Oferta B", posicao=Banner.Posicao.SECUNDARIO, imagem=self.png)
        html = self.client.get("/").content.decode()
        self.assertIn("ofertas-grade--2", html)
        b2.publicado = False
        b2.save()
        self.assertIn("ofertas-grade--1", self.client.get("/").content.decode())
        b1.publicado = False
        b1.save()
        self.assertNotIn("Ofertas em destaque", self.client.get("/").content.decode())


class AdminSoParaDesenvolvedorTests(TestCase):
    """O admin do Django é do desenvolvedor: caminho próprio e marca `desenvolvedor`."""

    def setUp(self):
        from django.conf import settings

        from apps.accounts.models import User

        self.caminho = "/" + settings.ADMIN_PATH
        self.lojista = User.objects.create_user(
            email="loja@exemplo.com", password="senha-forte-123",
            papel=User.Papel.ADMIN, is_staff=True, is_superuser=True,
        )

    def test_admin_nao_esta_em_admin_barra(self):
        self.client.force_login(self.lojista)
        self.assertEqual(self.client.get("/admin/").status_code, 404)

    def test_superusuario_sem_marca_nao_entra(self):
        self.client.force_login(self.lojista)
        r = self.client.get(self.caminho)
        self.assertNotEqual(r.status_code, 200)   # manda para o login do admin

    def test_desenvolvedor_entra(self):
        self.lojista.desenvolvedor = True
        self.lojista.save()
        self.client.force_login(self.lojista)
        self.assertEqual(self.client.get(self.caminho).status_code, 200)

    def test_painel_nao_cita_o_admin_nem_para_superusuario(self):
        self.client.force_login(self.lojista)
        html = self.client.get("/painel/configuracoes/").content.decode()
        self.assertNotIn("/admin/", html)
        self.assertNotIn("Django", html)


class MarcaNoCadastroDeProdutoTests(TestCase):
    """A marca é digitada no cadastro: a que não existe é criada na hora."""

    def setUp(self):
        from apps.accounts.models import User
        from apps.catalog.models import Categoria, Marca

        self.lojista = User.objects.create_user(
            email="loja@exemplo.com", password="senha-forte-123",
            papel=User.Papel.LOJISTA, is_staff=True,
        )
        self.client.force_login(self.lojista)
        self.categoria = Categoria.objects.create(nome="Ração")
        self.golden = Marca.objects.create(nome="Golden")
        self.Marca = Marca

    def _dados(self, **extra):
        base = {
            "nome": "Ração Teste 10kg", "categoria_nome": "Ração", "linha_nome": "",
            "especies_nomes": "",
            "sku": "", "resumo": "", "descricao": "", "preco": "99.90",
            "preco_promocional": "", "promocao_ate": "", "estoque": "5",
            "estoque_minimo": "1", "unidade": "un", "peso_kg": "10",
            "desconto_assinatura_proprio": "", "beneficios": "",
        }
        base.update(extra)
        return base

    def test_enter_cria_a_marca_que_nao_existe(self):
        r = self.client.post("/painel/marcas/criar/", {"nome": "  nutrópica  "})
        d = r.json()
        self.assertTrue(d["ok"]); self.assertTrue(d["criada"]); self.assertEqual(d["nome"], "nutrópica")
        self.assertTrue(self.Marca.objects.filter(nome="nutrópica").exists())

    def test_marca_existente_nao_duplica(self):
        d = self.client.post("/painel/marcas/criar/", {"nome": "GOLDEN"}).json()
        self.assertTrue(d["ok"]); self.assertFalse(d["criada"]); self.assertEqual(d["id"], self.golden.id)
        self.assertEqual(self.Marca.objects.filter(nome__iexact="golden").count(), 1)

    def test_nome_curto_e_recusado(self):
        r = self.client.post("/painel/marcas/criar/", {"nome": "x"})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.json()["ok"])

    def test_endpoint_exige_operador(self):
        self.client.logout()
        r = self.client.post("/painel/marcas/criar/", {"nome": "Qualquer"})
        self.assertNotEqual(r.status_code, 200)
        self.assertFalse(self.Marca.objects.filter(nome="Qualquer").exists())

    def test_salvar_produto_com_marca_nova_digitada(self):
        r = self.client.post("/painel/produtos/novo/salvar/", self._dados(marca_nome="Premier Pet"))
        self.assertEqual(r.status_code, 200, r.content[:300])
        from apps.catalog.models import Produto
        produto = Produto.objects.get(nome="Ração Teste 10kg")
        self.assertEqual(produto.marca.nome, "Premier Pet")
        self.assertTrue(self.Marca.objects.filter(nome="Premier Pet").exists())

    def test_salvar_produto_reaproveita_marca_existente(self):
        self.client.post("/painel/produtos/novo/salvar/", self._dados(marca_nome="golden"))
        from apps.catalog.models import Produto
        self.assertEqual(Produto.objects.get(nome="Ração Teste 10kg").marca, self.golden)
        self.assertEqual(self.Marca.objects.filter(nome__iexact="golden").count(), 1)

    def test_sem_marca_continua_valendo(self):
        self.client.post("/painel/produtos/novo/salvar/", self._dados(marca_nome=""))
        from apps.catalog.models import Produto
        self.assertIsNone(Produto.objects.get(nome="Ração Teste 10kg").marca)

    def test_formulario_traz_o_campo_e_as_marcas_existentes(self):
        html = self.client.get("/painel/produtos/novo/form/").content.decode()
        self.assertIn('data-livre="marcas"', html)
        self.assertIn('id="lista-marcas"', html)
        self.assertIn('<option value="Golden">', html)


class CadastroSemListaFechadaTests(TestCase):
    """Nada no cadastro de produto é lista fechada.

    Categoria, linha, animal e unidade seguem a mesma regra da marca: o
    lojista digita, o que existe é reaproveitado e o que falta é criado — pelo
    Enter (rota de cadastro rápido) ou na hora de salvar o produto.
    """

    def setUp(self):
        from apps.catalog.models import Categoria, Especie, LinhaProduto, Produto

        self.Categoria, self.Especie = Categoria, Especie
        self.LinhaProduto, self.Produto = LinhaProduto, Produto
        self.lojista = User.objects.create_user(
            email="loja2@exemplo.com", password="senha-forte-123",
            papel=User.Papel.LOJISTA, is_staff=True,
        )
        self.client.force_login(self.lojista)
        Categoria.objects.create(nome="Ração")

    def _dados(self, **extra):
        base = {
            "nome": "Ração Nova 20kg", "categoria_nome": "Ração",
            "marca_nome": "", "linha_nome": "", "especies_nomes": "",
            "sku": "", "resumo": "", "descricao": "", "preco": "150.00",
            "preco_promocional": "", "promocao_ate": "", "estoque": "0",
            "estoque_minimo": "1", "unidade": "un", "peso_kg": "20",
            "desconto_assinatura_proprio": "",
        }
        base.update(extra)
        return base

    def _salvar(self, **extra):
        r = self.client.post("/painel/produtos/novo/salvar/", self._dados(**extra))
        self.assertEqual(r.status_code, 200, r.content[:400])
        return self.Produto.objects.get(nome="Ração Nova 20kg")

    def test_categoria_digitada_e_criada(self):
        produto = self._salvar(categoria_nome="Suplementos Minerais")
        self.assertEqual(produto.categoria.nome, "Suplementos Minerais")

    def test_categoria_existente_nao_duplica(self):
        produto = self._salvar(categoria_nome="  ração  ")
        self.assertEqual(self.Categoria.objects.filter(nome__iexact="ração").count(), 1)
        self.assertEqual(produto.categoria.nome, "Ração")

    def test_linha_digitada_e_criada_com_selo(self):
        produto = self._salvar(linha_nome="Super Premium")
        self.assertEqual(produto.linha_nome, "Super Premium")
        self.assertTrue(self.LinhaProduto.objects.filter(nome="Super Premium").exists())

    def test_animais_separados_por_virgula(self):
        produto = self._salvar(especies_nomes="Cão, Gato , Calopsita")
        self.assertEqual(
            sorted(produto.especies.values_list("nome", flat=True)),
            ["Calopsita", "Cão", "Gato"],
        )

    def test_unidade_fora_da_lista_e_aceita(self):
        self.assertEqual(self._salvar(unidade="fardo").unidade, "fardo")

    def test_unidade_vazia_vira_unidade(self):
        self.assertEqual(self._salvar(unidade="").unidade, "un")

    def test_produto_sem_categoria_e_recusado(self):
        r = self.client.post("/painel/produtos/novo/salvar/", self._dados(categoria_nome=""))
        self.assertNotEqual(r.status_code, 200)
        self.assertFalse(self.Produto.objects.filter(nome="Ração Nova 20kg").exists())

    def test_enter_cria_cada_tipo(self):
        for tipo, modelo, nome in (
            ("categorias", self.Categoria, "Medicamentos"),
            ("linhas", self.LinhaProduto, "Linha do Campo"),
            ("especies", self.Especie, "Equino"),
        ):
            d = self.client.post(f"/painel/cadastro-rapido/{tipo}/", {"nome": nome}).json()
            self.assertTrue(d["ok"], tipo)
            self.assertTrue(d["criada"], tipo)
            self.assertTrue(modelo.objects.filter(nome=nome).exists(), tipo)

    def test_tipo_desconhecido_nao_cria_nada(self):
        r = self.client.post("/painel/cadastro-rapido/bichos/", {"nome": "Qualquer"})
        self.assertEqual(r.status_code, 404)

    def test_cadastro_rapido_exige_operador(self):
        self.client.logout()
        r = self.client.post("/painel/cadastro-rapido/linhas/", {"nome": "Pirata"})
        self.assertNotEqual(r.status_code, 200)
        self.assertFalse(self.LinhaProduto.objects.filter(nome="Pirata").exists())

    def test_edicao_traz_o_que_ja_estava_escolhido(self):
        produto = self._salvar(linha_nome="Premium", marca_nome="Golden",
                               especies_nomes="Cão")
        html = self.client.get(f"/painel/produtos/{produto.id}/form/").content.decode()
        self.assertIn('value="Premium"', html)
        self.assertIn('value="Golden"', html)
        self.assertIn('value="Cão"', html)

    def test_selo_usa_o_tamanho_da_linha(self):
        linha = self.LinhaProduto.objects.create(nome="Linha Teste", selo_tamanho=48)
        produto = self._salvar()
        produto.linha, produto.publicado = linha, True
        produto.save(update_fields=["linha", "publicado"])
        html = self.client.get(produto.get_absolute_url()).content.decode()
        self.assertIn("--selo-base:48px", html)

    def test_formulario_lista_todos_os_campos_livres(self):
        html = self.client.get("/painel/produtos/novo/form/").content.decode()
        for tipo in ("marcas", "categorias", "linhas", "especies"):
            self.assertIn(f'data-livre="{tipo}"', html)
            self.assertIn(f'id="lista-{tipo}"', html)
        self.assertIn('id="lista-unidades"', html)


class TextoRicoTests(TestCase):
    """Negrito na descrição: `**assim**` e subtítulo reconhecido sozinho."""

    def setUp(self):
        from apps.core.templatetags.agro_extras import texto_rico

        self.f = texto_rico

    def test_negrito_com_asteriscos(self):
        self.assertIn("<strong>muito importante</strong>", self.f("É **muito importante** cuidar."))

    def test_subtitulo_curto_vira_negrito(self):
        texto = ("Benefícios do alimento seco\n"
                 "A maior vantagem é que ele pode ser armazenado por muito mais tempo.")
        html = self.f(texto)
        self.assertIn("<strong>Benefícios do alimento seco</strong>", html)
        self.assertNotIn("<strong>A maior vantagem", html)

    def test_frase_comum_nao_vira_titulo(self):
        texto = "Alimento completo.\nContém minerais como cálcio e fósforo."
        self.assertNotIn("<strong>", self.f(texto))

    def test_paragrafos_separados(self):
        html = self.f("Primeiro parágrafo.\n\nSegundo parágrafo.")
        self.assertEqual(html.count("<p>"), 2)

    def test_html_do_usuario_nao_passa(self):
        html = self.f("<script>alert(1)</script> e <b>isso</b>")
        self.assertNotIn("<script>", html)
        self.assertNotIn("<b>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_vazio_nao_quebra(self):
        self.assertEqual(self.f(""), "")
        self.assertEqual(self.f(None), "")

    def test_descricao_do_produto_sai_formatada_na_loja(self):
        from decimal import Decimal

        from apps.catalog.models import Categoria, Produto

        categoria = Categoria.objects.create(nome="Ração")
        produto = Produto.objects.create(
            sku="R-9", nome="Ração com descrição", categoria=categoria, preco=Decimal("10"),
            publicado=True,
            descricao="Texto de abertura.\n\nProteína para uma nutrição completa\n"
                      "Alimento rico em proteína animal de alto valor biológico.",
        )
        html = self.client.get(produto.get_absolute_url()).content.decode()
        self.assertIn("<strong>Proteína para uma nutrição completa</strong>", html)


class ManualDaStoneTests(TestCase):
    """O manual da Stone é privado e traz o endereço real do webhook."""

    def setUp(self):
        from apps.accounts.models import User

        self.lojista = User.objects.create_user(
            email="lojista-manual@agrocampo.com", password="senha-forte-123",
            papel=User.Papel.LOJISTA, is_staff=True,
        )

    def test_visitante_nao_ve_o_manual(self):
        resposta = self.client.get("/painel/manual/stone/")
        self.assertNotEqual(resposta.status_code, 200)

    def test_lojista_ve_o_manual_com_o_webhook_e_os_links(self):
        self.client.force_login(self.lojista)
        html = self.client.get("/painel/manual/stone/").content.decode()
        self.assertIn("/pagamentos/webhook/stone/", html)
        self.assertIn("dashboard.pagar.me", html)
        self.assertIn("docs.pagar.me", html)
        self.assertIn("conta.stone.com.br", html)

    def test_manual_traz_as_regras_de_impressao_em_a4(self):
        self.client.force_login(self.lojista)
        html = self.client.get("/painel/manual/stone/").content.decode()
        self.assertIn("size: A4", html)
        self.assertIn("nao-imprime", html)

    def test_aba_de_pagamentos_aponta_para_o_manual(self):
        self.client.force_login(self.lojista)
        html = self.client.get("/painel/configuracoes/").content.decode()
        self.assertIn("/painel/manual/stone/", html)


class BannerSemTituloNaArteTests(TestCase):
    """Peça de apresentação entra limpa: o texto já está dentro da arte."""

    @classmethod
    def setUpTestData(cls):
        from apps.core.models import Banner

        config = SiteConfig.load()
        config.layout_home = SiteConfig.LayoutHome.VITRINE
        config.capa_slides_ativa = True
        config.save()
        cls.Banner = Banner

    def _banner(self, posicao, titulo):
        from django.core.files.uploadedfile import SimpleUploadedFile

        return self.Banner.objects.create(
            titulo=titulo, subtitulo="texto que não deve tapar a arte",
            posicao=posicao, link="/catalogo/",
            imagem=SimpleUploadedFile("capa.jpg", b"fake", content_type="image/jpeg"),
        )

    def test_apresentacao_nao_recebe_faixa_de_texto(self):
        self._banner(self.Banner.Posicao.APRESENTACAO, "Título que fica só no cadastro")
        html = self.client.get(reverse("core:home")).content.decode()

        self.assertIn("vitrine-capa__slide", html)          # a peça entrou
        self.assertNotIn("vitrine-capa__sobre", html)       # sem faixa por cima
        # nada de texto visível: o título sobrevive só no alt e no aria-label,
        # que são para quem usa leitor de tela
        self.assertNotIn("<strong>Título que fica só no cadastro</strong>", html)
        self.assertNotIn("texto que não deve tapar a arte", html)

    def test_carrossel_principal_continua_podendo_ter_texto(self):
        self._banner(self.Banner.Posicao.HERO, "Promoção da semana")
        html = self.client.get(reverse("core:home")).content.decode()

        self.assertIn("vitrine-capa__sobre", html)
        self.assertIn("Promoção da semana", html)

    def test_o_titulo_continua_guardado_no_cadastro(self):
        """Some da tela, não do banco: o lojista ainda identifica a peça."""
        banner = self._banner(self.Banner.Posicao.APRESENTACAO, "Peça de setembro")
        banner.refresh_from_db()
        self.assertEqual(banner.titulo, "Peça de setembro")


class MidiaDoBannerTests(TestCase):
    """Vídeo grande entra, a loja comprime e só a versão leve vai ao ar."""

    def setUp(self):
        from apps.core.models import Banner

        self.Banner = Banner

    def _banner_com_video(self, **extra):
        from django.core.files.uploadedfile import SimpleUploadedFile

        return self.Banner.objects.create(
            titulo="Peça em vídeo",
            posicao=self.Banner.Posicao.APRESENTACAO,
            video=SimpleUploadedFile("peca.mp4", b"nao-e-video-de-verdade",
                                     content_type="video/mp4"),
            **extra,
        )

    def test_limite_subiu_para_300_mb(self):
        from apps.core.models import LIMITE_VIDEO_MB, validar_tamanho_video
        from django.core.exceptions import ValidationError

        self.assertGreaterEqual(LIMITE_VIDEO_MB, 300)

        class Fake:
            size = 290 * 1024 * 1024

        validar_tamanho_video(Fake())            # 290 MB passa

        class Enorme:
            size = 310 * 1024 * 1024

        with self.assertRaises(ValidationError):
            validar_tamanho_video(Enorme())

    def test_video_novo_entra_na_fila(self):
        banner = self._banner_com_video()
        banner.refresh_from_db()
        # a thread pode já ter rodado e falhado (o arquivo é falso); o que
        # importa é que o estado saiu de "sem vídeo"
        self.assertNotEqual(banner.video_status, self.Banner.Processamento.SEM_VIDEO)

    def test_sem_versao_leve_o_banner_nao_vai_ao_ar(self):
        banner = self._banner_com_video()
        self.assertFalse(banner.pronto_para_o_ar)
        self.assertIsNone(banner.video_no_ar)

    def test_banner_sem_video_esta_sempre_pronto(self):
        banner = self.Banner.objects.create(titulo="Só foto")
        self.assertTrue(banner.pronto_para_o_ar)
        self.assertEqual(banner.video_status, self.Banner.Processamento.SEM_VIDEO)

    def test_home_segura_o_banner_ate_a_compressao_terminar(self):
        self._banner_com_video()
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertNotIn("peca.mp4", html)

    def test_salvar_de_novo_nao_refaz_a_compressao(self):
        """Mexer no título não pode jogar fora minutos de trabalho."""
        banner = self._banner_com_video()
        self.Banner.objects.filter(pk=banner.pk).update(
            video_status=self.Banner.Processamento.PRONTO,
        )
        banner.refresh_from_db()
        banner.titulo = "Outro título"
        banner.save()
        banner.refresh_from_db()
        self.assertEqual(banner.video_status, self.Banner.Processamento.PRONTO)


class BannerDoRodapeTests(TestCase):
    """A faixa do fim da página só existe quando há banner publicado nela."""

    def setUp(self):
        from apps.core.models import Banner

        self.Banner = Banner
        config = SiteConfig.load()
        config.layout_home = SiteConfig.LayoutHome.VITRINE
        config.save()

    def _no_rodape(self, **extra):
        from django.core.files.uploadedfile import SimpleUploadedFile

        return self.Banner.objects.create(
            titulo="Chamada do fim", posicao=self.Banner.Posicao.RODAPE,
            imagem=SimpleUploadedFile("fim.jpg", b"fake", content_type="image/jpeg"),
            **extra,
        )

    def test_sem_banner_a_secao_nao_aparece(self):
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertNotIn("rodape-banner", html)

    def test_com_banner_a_secao_entra(self):
        self._no_rodape()
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertIn("rodape-banner", html)
        self.assertIn("Chamada do fim", html)

    def test_despublicado_nao_entra(self):
        self._no_rodape(publicado=False)
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertNotIn("rodape-banner", html)

    def test_destino_vago_avisa_no_painel(self):
        """Era a queixa: o clique no banner abria o catálogo inteiro."""
        banner = self._no_rodape()
        self.assertTrue(banner.destino_vago)

        from apps.catalog.models import Categoria

        banner.tipo_destino = self.Banner.TipoDestino.CATEGORIA
        banner.categoria_destino = Categoria.objects.create(nome="Ração")
        banner.save()
        self.assertFalse(banner.destino_vago)
        self.assertIn("/categoria/", banner.destino)


class FaixaPromocionalTests(TestCase):
    """O cartaz do fornecedor entra entre as seções, na largura delas."""

    def setUp(self):
        from apps.core.models import Banner

        self.Banner = Banner
        config = SiteConfig.load()
        config.layout_home = SiteConfig.LayoutHome.VITRINE
        config.save()

    def _cartaz(self, largura=1600, altura=900, **extra):
        """Banner na faixa, com uma arte de verdade para dar medida."""
        import io

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        buffer = io.BytesIO()
        Image.new("RGB", (largura, altura), "white").save(buffer, format="PNG")
        return self.Banner.objects.create(
            titulo="Cartaz do fornecedor", posicao=self.Banner.Posicao.FAIXA,
            imagem=SimpleUploadedFile(
                "cartaz.png", buffer.getvalue(), content_type="image/png",
            ),
            **extra,
        )

    def test_sem_cartaz_a_secao_nao_aparece(self):
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertNotIn("faixa-banner", html)

    def test_com_cartaz_a_secao_entra(self):
        self._cartaz()
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertIn("faixa-banner", html)
        self.assertIn("Cartaz do fornecedor", html)

    def test_despublicado_nao_entra(self):
        self._cartaz(publicado=False)
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertNotIn("faixa-banner", html)

    def test_fica_entre_o_porque_comprar_e_a_newsletter(self):
        """Era o lugar marcado pelo lojista: depois dos cartões, antes do e-mail."""
        from apps.core.models import Diferencial

        # a seção "Por que comprar" só sai com diferencial cadastrado
        Diferencial.objects.create(titulo="Entrega na região")
        self._cartaz()
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertLess(html.index("Por que comprar na"), html.index("faixa-banner"))
        self.assertLess(html.index("faixa-banner"), html.index('class="newsletter"'))

    def test_quadro_sai_na_proporcao_da_arte(self):
        """Proporção fixa cortaria o texto que vem dentro do cartaz."""
        self._cartaz(largura=1200, altura=600)
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertIn("--faixa-proporcao:1200 / 600", html)

    def test_no_celular_vale_a_medida_da_arte_do_celular(self):
        """A faixa de 16:5 vira uma tira ilegível em tela estreita."""
        import io

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        cartaz = self._cartaz(largura=3200, altura=1000)
        buffer = io.BytesIO()
        Image.new("RGB", (1200, 580), "white").save(buffer, format="PNG")
        cartaz.imagem_movel = SimpleUploadedFile(
            "cartaz-celular.png", buffer.getvalue(), content_type="image/png",
        )
        cartaz.save()

        html = self.client.get(reverse("core:home")).content.decode()
        self.assertIn("--faixa-proporcao:3200 / 1000", html)
        self.assertIn("--faixa-proporcao-movel:1200 / 580", html)

    def test_sem_arte_de_celular_nao_sai_medida_de_celular(self):
        self._cartaz()
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertNotIn("--faixa-proporcao-movel", html)

    def test_arquivo_faltando_nao_derruba_a_home(self):
        """Mídia apagada na mão não pode virar erro 500 na vitrine."""
        cartaz = self._cartaz()
        cartaz.imagem.storage.delete(cartaz.imagem.name)
        resposta = self.client.get(reverse("core:home"))
        self.assertEqual(resposta.status_code, 200)

    def test_o_fim_da_pagina_continua_no_seu_lugar(self):
        """As duas faixas usam a mesma partial: uma não pode comer a outra."""
        import io

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        buffer = io.BytesIO()
        Image.new("RGB", (1600, 500), "white").save(buffer, format="PNG")
        self.Banner.objects.create(
            titulo="Chamada do fim", posicao=self.Banner.Posicao.RODAPE,
            imagem=SimpleUploadedFile(
                "fim.png", buffer.getvalue(), content_type="image/png",
            ),
        )
        self._cartaz()
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertIn("faixa-banner", html)
        self.assertIn("rodape-banner", html)
        self.assertLess(html.index("faixa-banner"), html.index("rodape-banner"))

    def test_a_migracao_encaixa_a_faixa_depois_do_porque_comprar(self):
        """Ordem salva antes da seção existir não pode jogar o cartaz pro fim.

        Quem já tinha ordem gravada não teria a chave nova, e a regra geral
        ("quem falta entra no fim") colocaria o cartaz depois do rodapé das
        marcas. A migração é que o encaixa no lugar combinado.
        """
        from importlib import import_module

        from django.apps import apps as registro

        migracao = import_module("apps.core.migrations.0028_faixa_promocional_entre_secoes")

        config = SiteConfig.load()
        config.home_ordem = "sucessos,porque,newsletter,marcas"
        config.save()

        migracao.encaixar(registro, None)
        chaves = SiteConfig.load().secoes_home()
        self.assertEqual(chaves.index("faixa_banner"), chaves.index("porque") + 1)
        self.assertLess(chaves.index("faixa_banner"), chaves.index("newsletter"))

        migracao.desencaixar(registro, None)
        self.assertNotIn(
            "faixa_banner", SiteConfig.load().home_ordem.split(","),
        )


class InstagramNaHomeTests(TestCase):
    """Os vídeos da loja entram no lugar que era do blog."""

    def setUp(self):
        from apps.core.models import VideoInstagram

        self.Video = VideoInstagram
        config = SiteConfig.load()
        config.layout_home = SiteConfig.LayoutHome.VITRINE
        config.instagram_usuario = "veterinariaagrocampo"
        config.instagram_secao_ativa = True
        config.save()

    def _video(self, pronto=True, **extra):
        from django.core.files.uploadedfile import SimpleUploadedFile

        video = self.Video.objects.create(
            titulo="Chegou ração", legenda="Novidade da semana",
            video=SimpleUploadedFile("reels.mp4", b"\x00\x00\x00\x18ftypmp42",
                                     content_type="video/mp4"),
            **extra,
        )
        if pronto:
            video.video_otimizado.save(
                "reels-leve.mp4",
                SimpleUploadedFile("reels-leve.mp4", b"\x00\x00\x00\x18ftypmp42"),
                save=False,
            )
            video.video_status = self.Video.Processamento.PRONTO
            video.save(update_fields=["video_otimizado", "video_status"])
        return video

    def test_secao_entra_na_home(self):
        self._video()
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertIn("Siga a AgroCampo no Instagram", html)
        self.assertIn("stories__item", html)
        self.assertIn("reels__item", html)
        self.assertIn("instagram.com/veterinariaagrocampo", html)

    def test_sem_video_nao_aparece_secao_vazia(self):
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertNotIn("Siga a AgroCampo no Instagram", html)

    def test_video_ainda_comprimindo_nao_entra(self):
        self._video(pronto=False)
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertNotIn("reels__item", html)

    def test_interruptor_desliga_a_secao(self):
        self._video()
        config = SiteConfig.load()
        config.instagram_secao_ativa = False
        config.save()
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertNotIn("Siga a AgroCampo no Instagram", html)

    def test_video_despublicado_fica_de_fora(self):
        self._video(publicado=False)
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertNotIn("reels__item", html)

    def test_api_sem_token_devolve_vazio(self):
        """Sem credencial a loja não tenta nada — e não quebra."""
        from apps.core.instagram import buscar_midias

        self.assertEqual(buscar_midias(SiteConfig.load()), [])


class BlogDesligadoTests(TestCase):
    """O blog sai do ar por padrão, sem perder nenhum texto."""

    def test_vem_desligado_de_fabrica(self):
        self.assertFalse(SiteConfig.load().blog_ativo)

    def test_desligado_some_do_menu_e_do_rodape(self):
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertNotIn('href="/blog/"', html)

    def test_religar_traz_de_volta(self):
        config = SiteConfig.load()
        config.blog_ativo = True
        config.save()
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertIn('href="/blog/"', html)

    def test_os_posts_continuam_no_banco(self):
        """Desligar é esconder, não apagar."""
        from apps.blog.models import Post

        antes = Post.objects.count()
        config = SiteConfig.load()
        config.blog_ativo = False
        config.save()
        self.assertEqual(Post.objects.count(), antes)



@override_settings(
    ALERTA_ERROS_EMAIL="alerta@exemplo.com",
    ALERTA_ERROS_SINCRONO=True,
    EMAIL_CONFIGURADO=True,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class ErrosDoServidorTests(TestCase):
    """Todo 500 e todo 502 vira registro, e o registro vira e-mail.

    Pedido de 04/11/2026: o lojista viu um "502 Bad Gateway" cru na tela e
    ninguém soube. Erro repetido soma ocorrência; o e-mail sai uma vez por
    hora por erro, não uma vez por clique.
    """

    def _estourar(self, caminho="/carrinho/", mensagem="boom"):
        import sys

        from django.core.signals import got_request_exception
        from django.test import RequestFactory

        requisicao = RequestFactory().get(caminho)
        try:
            raise ValueError(mensagem)
        except ValueError:
            # o mesmo sinal que o Django dispara diante de um erro 500
            got_request_exception.send(sender=None, request=requisicao)
        return sys.exc_info

    def test_excecao_vira_registro_com_rastro(self):
        from apps.core.models import ErroServidor

        self._estourar()
        erro = ErroServidor.objects.get()
        self.assertEqual(erro.tipo, "500")
        self.assertEqual(erro.excecao, "ValueError")
        self.assertEqual(erro.caminho, "/carrinho/")
        self.assertIn("Traceback", erro.rastro)
        self.assertIn("apps/core/tests.py", erro.onde)

    def test_mesmo_erro_soma_e_avisa_uma_vez(self):
        from django.core import mail

        from apps.core.models import ErroServidor

        for _ in range(3):
            self._estourar()
        erro = ErroServidor.objects.get()
        self.assertEqual(erro.ocorrencias, 3)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["alerta@exemplo.com"])
        self.assertIn("Erro 500", mail.outbox[0].subject)
        self.assertIn("ValueError", mail.outbox[0].body)

    def test_volta_a_avisar_depois_do_intervalo(self):
        from datetime import timedelta

        from django.core import mail
        from django.utils import timezone

        from apps.core.models import ErroServidor

        self._estourar()
        ErroServidor.objects.update(avisado_em=timezone.now() - timedelta(hours=2))
        self._estourar()
        self.assertEqual(len(mail.outbox), 2)

    @override_settings(EMAIL_CONFIGURADO=False)
    def test_sem_smtp_registra_e_guarda_o_alerta_para_depois(self):
        from django.core import mail
        from django.core.management import call_command

        from apps.core.models import ErroServidor

        self._estourar()
        erro = ErroServidor.objects.get()
        self.assertIsNone(erro.avisado_em)
        self.assertEqual(len(mail.outbox), 0)

        with self.settings(EMAIL_CONFIGURADO=True):
            call_command("vigiar_erros", stdout=io.StringIO())
        erro.refresh_from_db()
        self.assertIsNotNone(erro.avisado_em)
        self.assertEqual(len(mail.outbox), 1)

    def test_linha_502_do_nginx_vira_registro_agrupado(self):
        from apps.core.erros import registrar_linha_da_borda
        from apps.core.models import ErroServidor

        linha = ('172.20.0.4 - - [04/Nov/2026:10:50:29 +0000] "GET /conta/perfil/ HTTP/1.1" '
                 '502 559 "https://agrocampo.online/" "Mozilla/5.0"')
        registrar_linha_da_borda(linha)
        registrar_linha_da_borda(linha.replace("/conta/perfil/", "/sw.js"))
        erro = ErroServidor.objects.get()
        self.assertEqual(erro.tipo, "502")
        self.assertEqual(erro.ocorrencias, 2)
        self.assertEqual(erro.caminho, "/sw.js")

    def test_200_e_404_do_nginx_nao_sao_erro(self):
        from apps.core.erros import registrar_linha_da_borda

        for status in ("200", "404", "500"):
            linha = f'1.1.1.1 - - [04/Nov/2026:10:50:29 +0000] "GET / HTTP/1.1" {status} 1 "-" "x"'
            self.assertIsNone(registrar_linha_da_borda(linha))

    def test_vigia_le_o_arquivo_do_nginx_e_esvazia(self):
        import tempfile
        from pathlib import Path

        from django.core.management import call_command

        from apps.core.models import ErroServidor

        with tempfile.TemporaryDirectory() as pasta:
            arquivo = Path(pasta) / "borda-5xx.log"
            arquivo.write_text(
                '1.1.1.1 - - [04/Nov/2026:10:50:29 +0000] "GET /a/ HTTP/1.1" 502 1 "-" "x"\n'
                '1.1.1.1 - - [04/Nov/2026:10:50:30 +0000] "GET /b/ HTTP/1.1" 504 1 "-" "x"\n',
                encoding="utf-8",
            )
            with self.settings(LOG_ERROS_BORDA=str(arquivo)):
                call_command("vigiar_erros", stdout=io.StringIO())
            self.assertEqual(arquivo.read_text(encoding="utf-8"), "")

        self.assertEqual(
            sorted(ErroServidor.objects.values_list("tipo", flat=True)), ["502", "504"]
        )

    def test_resolvido_volta_quando_o_erro_volta(self):
        from apps.core.models import ErroServidor

        self._estourar()
        ErroServidor.objects.update(resolvido=True)
        self._estourar()
        self.assertFalse(ErroServidor.objects.get().resolvido)


class PaginasDeErroTests(TestCase):
    """404, 500 e 502 com a cara da loja, levando de volta ao início."""

    def test_404_tem_a_cara_da_loja_e_leva_ao_inicio(self):
        resposta = self.client.get("/endereco-que-nao-existe/")
        self.assertEqual(resposta.status_code, 404)
        html = resposta.content.decode()
        self.assertIn("Não encontramos esta página", html)
        self.assertIn('href="/"', html)
        self.assertIn("window.location.replace('/')", html)
        self.assertIn('name="q"', html)

    def test_500_se_desenha_sem_contexto(self):
        """Erro no banco ou num processador de contexto não pode derrubar
        também a página de erro."""
        from django.template import loader

        html = loader.get_template("500.html").render()
        self.assertIn("Algo deu errado", html)
        self.assertIn("window.location.replace('/')", html)

    def test_pagina_do_502_existe_e_leva_ao_inicio(self):
        from pathlib import Path

        from django.conf import settings

        html = (Path(settings.BASE_DIR) / "deploy" / "erros" / "indisponivel.html").read_text(
            encoding="utf-8"
        )
        self.assertIn("window.location.replace('/')", html)
        self.assertIn('href="/"', html)
        # sem Django no ar: nada de tag de template
        self.assertNotIn("{%", html)



class EsteticaDeNovembroTests(TestCase):
    """Lista de 04/11/2026: topo, barra de app, vitrine da linha e pop-up."""

    def setUp(self):
        from apps.catalog.models import LinhaProduto

        config = SiteConfig.load()
        config.layout_home = SiteConfig.LayoutHome.VITRINE
        config.save()
        self.categoria = Categoria.objects.create(nome="Ração")
        self.linha = LinhaProduto.objects.create(nome="Super Premium", cor="#C9971B")

    def _produto(self, sku, vendas=0):
        return Produto.objects.create(
            sku=sku, nome=f"Ração {sku}", categoria=self.categoria,
            preco=Decimal("100"), publicado=True, linha=self.linha, vendas=vendas,
        )

    def _home(self):
        return self.client.get(reverse("core:home")).content.decode()

    def test_topo_mostra_so_o_nome_da_loja(self):
        html = self._home()
        self.assertIn("topbar--nome", html)
        self.assertNotIn("topbar__pills", html)

    def test_barra_de_app_na_loja_e_fora_do_painel(self):
        self.assertIn('class="barra-app"', self._home())

        from django.contrib.auth import get_user_model

        Usuario = get_user_model()
        lojista = Usuario.objects.create_user(
            email="lojista@exemplo.com", password="senha-forte-123",
            papel=Usuario.Papel.LOJISTA, is_staff=True,
        )
        self.client.force_login(lojista)
        painel = self.client.get(reverse("dashboard:painel"))
        self.assertEqual(painel.status_code, 200)
        self.assertNotIn('class="barra-app"', painel.content.decode())

    def test_titulo_da_vitrine_leva_o_selo_da_linha(self):
        self._produto("V-1", vendas=5)
        html = self._home()
        self.assertIn("vitrine-linha__selo", html)
        self.assertIn("selo-linha__medalha", html)
        self.assertNotIn("vitrine-linha__fita", html)

    def test_vitrine_sem_escolha_usa_os_mais_vendidos(self):
        pouco = self._produto("V-1", vendas=1)
        muito = self._produto("V-2", vendas=90)
        html = self._home()
        self.assertLess(html.index(muito.nome), html.index(pouco.nome))

    def test_vitrine_com_escolha_manual_mostra_so_os_escolhidos(self):
        escolhido = self._produto("V-1", vendas=1)
        campeao = self._produto("V-2", vendas=90)
        self.linha.vitrine_produtos.add(escolhido)
        html = self._home()
        trecho = html[html.index("vitrine-linha"):]
        self.assertIn(escolhido.nome, trecho)
        self.assertNotIn(campeao.nome, trecho.split("</section>")[0])

    def test_banner_em_popup_entra_na_home(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from apps.core.models import Banner

        self.assertNotIn("data-promo-modal", self._home())
        Banner.objects.create(
            titulo="Promoção de sexta", posicao=Banner.Posicao.MODAL,
            imagem=SimpleUploadedFile("promo.jpg", b"fake", content_type="image/jpeg"),
        )
        html = self._home()
        self.assertIn("data-promo-modal", html)
        self.assertIn("Promoção de sexta", html)


class LogoAparadaTests(TestCase):
    def test_logo_quadrada_perde_a_sobra_transparente(self):
        import io
        import tempfile

        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from PIL import Image

        from .models import SiteConfig

        img = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
        img.paste((200, 0, 0, 255), (20, 150, 380, 250))
        buf = io.BytesIO(); img.save(buf, "PNG")
        with tempfile.TemporaryDirectory() as pasta, override_settings(MEDIA_ROOT=pasta):
            config = SiteConfig.load()
            config.logo = SimpleUploadedFile("logo.png", buf.getvalue(), content_type="image/png")
            config.save()
            config.refresh_from_db()
            with config.logo.open("rb") as f:
                largura, altura = Image.open(f).size
        self.assertLess(altura, 120)
        self.assertGreater(largura, 350)


class SeloLeveTests(TestCase):
    def test_selo_grande_vira_webp_pequeno(self):
        import io
        import tempfile

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        from apps.catalog.models import LinhaProduto

        img = Image.new("RGBA", (2600, 1900), (0, 0, 0, 0))
        img.paste((220, 170, 30, 255), (100, 100, 2500, 1800))
        buf = io.BytesIO(); img.save(buf, "PNG")
        with tempfile.TemporaryDirectory() as pasta, override_settings(MEDIA_ROOT=pasta):
            linha = LinhaProduto.objects.create(
                nome="Premium",
                selo_imagem=SimpleUploadedFile("selo.png", buf.getvalue(), content_type="image/png"),
            )
            self.assertTrue(linha.selo_imagem.name.endswith(".webp"))
            with linha.selo_imagem.open("rb") as f:
                self.assertLessEqual(max(Image.open(f).size), 480)
