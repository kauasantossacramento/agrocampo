/* ============================================================================
   AgroCampo — painel do lojista.
   Carregado só nas telas do painel: a loja não precisa do wizard.
   Depende de `agroToast` exposto pelo app.js.
   ========================================================================== */
(function () {
  'use strict';

  const $ = (sel, ctx = document) => ctx.querySelector(sel);
  const $$ = (sel, ctx = document) => Array.from(ctx.querySelectorAll(sel));
  const toast = (m, t) => (window.agroToast ? window.agroToast(m, t) : null);

  function csrf() {
    const campo = $('[name=csrfmiddlewaretoken]');
    if (campo) return campo.value;
    const match = document.cookie.match(/csrftoken=([^;]+)/);
    return match ? match[1] : '';
  }

  /* ═══════════════════════════════════════════════ modal genérico */
  function abrirModal(titulo, html) {
    let modal = $('#modal-painel');
    if (!modal) {
      modal = document.createElement('div');
      modal.id = 'modal-painel';
      modal.className = 'modal';
      modal.setAttribute('role', 'dialog');
      modal.setAttribute('aria-modal', 'true');
      modal.innerHTML =
        '<div class="modal__caixa">' +
        '  <header class="modal__topo">' +
        '    <h2 data-modal-titulo></h2>' +
        '    <button type="button" class="icon-btn" data-modal-fechar aria-label="Fechar">' +
        '      <svg width="20" height="20"><use href="#i-x"></use></svg>' +
        '    </button>' +
        '  </header>' +
        '  <div class="modal__corpo" data-modal-corpo></div>' +
        '</div>';
      document.body.appendChild(modal);

      modal.addEventListener('click', function (e) {
        if (e.target.closest('[data-modal-fechar]')) { fecharModal(); return; }

        // Clicar no fundo não fecha mais: num cadastro de produto meio
        // preenchido, um toque fora da caixa jogava fora o trabalho. Para
        // sair existe o X — e o aviso evita o clique que parece não funcionar.
        if (e.target === modal) {
          toast('Para sair, use o X ali em cima — o que você digitou fica guardado.');
        }
      });
      // Esc também não fecha: a tecla é fácil de encostar no notebook e o
      // cadastro ia embora junto. Quem quer sair clica no X ou em Cancelar.
      document.addEventListener('keydown', function (e) {
        if (e.key !== 'Escape' || !modal.classList.contains('is-open')) return;
        e.preventDefault();
        toast('Para sair, use o X ali em cima — o que você digitou fica guardado.');
      });
    }
    $('[data-modal-titulo]', modal).textContent = titulo;
    $('[data-modal-corpo]', modal).innerHTML = html;
    modal.classList.add('is-open');
    document.body.style.overflow = 'hidden';
    return modal;
  }

  function fecharModal() {
    const modal = $('#modal-painel');
    if (!modal) return;
    modal.classList.remove('is-open');
    document.body.style.overflow = '';
  }

  /* ══════════════════ campos de imagem das configurações */
  function iniciarCamposImagem() {
    document.addEventListener('change', function (e) {
      const campo = e.target;
      if (campo.type !== 'file' || !campo.closest('.campo-imagem')) return;

      // confirma para o lojista que o arquivo entrou: antes o botão dizia
      // "Enviar" mesmo depois de escolher, e parecia que nada aconteceu
      const rotulo = campo.closest('label').querySelector('[data-nome-arquivo]');
      if (rotulo && campo.files.length) rotulo.textContent = campo.files[0].name;

      const previa = campo.closest('.campo-imagem').querySelector('.campo-imagem__previa');
      if (previa && campo.files.length) {
        const url = URL.createObjectURL(campo.files[0]);
        previa.innerHTML = '';
        const img = document.createElement('img');
        img.src = url;
        img.alt = '';
        img.onload = function () { URL.revokeObjectURL(url); };
        previa.appendChild(img);
      }
    });
  }

  /* ═══════════════════════════════════════ wizard de produto */
  function iniciarWizardProduto() {
    document.addEventListener('click', async function (e) {
      const gatilho = e.target.closest('[data-produto-modal]');
      if (!gatilho) return;
      e.preventDefault();

      abrirModal(
        gatilho.dataset.produtoTitulo || 'Novo produto',
        '<p class="small muted">Carregando…</p>'
      );

      try {
        const resposta = await fetch(gatilho.dataset.produtoModal, {
          headers: { 'X-Requested-With': 'XMLHttpRequest' },
        });
        if (!resposta.ok) throw new Error('HTTP ' + resposta.status);
        $('[data-modal-corpo]').innerHTML = await resposta.text();
      } catch (erro) {
        $('[data-modal-corpo]').innerHTML =
          '<div class="alert alert--error">Não consegui carregar o formulário. Tente de novo.</div>';
        return;
      }

      // fora do try de propósito: com `prepararWizard` lá dentro, qualquer
      // erro de JS trocava o formulário já carregado pela mensagem de falha —
      // o lojista via "não consegui carregar" com o servidor respondendo 200
      prepararWizard();
    });
  }

  /* Marca digitada: Enter cria a que não existe, ali mesmo.
     O Enter num input de texto enviaria o formulário — aqui ele é
     interceptado e vira "incluir marca". */
  /* Caixas de texto que crescem com o conteúdo: descrição de ração é longa e
     rolar dentro de um retângulo de 4 linhas atrapalha quem escreve. */
  function prepararAutogrow(raiz) {
    $$('[data-autogrow]', raiz || document).forEach(function (campo) {
      const ajustar = function () {
        campo.style.height = 'auto';
        campo.style.height = Math.min(campo.scrollHeight + 2, 900) + 'px';
      };
      campo.addEventListener('input', ajustar);
      ajustar();
    });
  }

  /* Campos que não são listas fechadas: marca, categoria, linha, animal.
     O lojista digita e aperta Enter; o que não existe é criado na hora pela
     rota de cadastro rápido daquele tipo, sem sair do formulário. Campos com
     data-multiplo aceitam vários nomes separados por vírgula e criam só o
     último digitado. */
  function prepararCamposLivres(raiz) {
    $$('[data-livre]', raiz || document).forEach(function (campo) {
      const tipo = campo.dataset.livre;
      const lista = $('#lista-' + tipo, raiz || document);
      if (!lista || !lista.dataset.criarUrl) return;
      const varios = campo.dataset.multiplo === '1';
      const ajuda = $('[data-ajuda-de="' + tipo + '"]', raiz || document);
      const padrao = ajuda ? ajuda.textContent : '';

      function aviso(texto, cor) {
        if (!ajuda) return;
        ajuda.textContent = texto || padrao;
        ajuda.style.color = cor || '';
      }

      function ultimoNome() {
        const bruto = varios ? campo.value.split(',').pop() : campo.value;
        return bruto.trim();
      }

      function trocarUltimo(nome) {
        if (!varios) { campo.value = nome; return; }
        const partes = campo.value.split(',');
        partes[partes.length - 1] = ' ' + nome;
        campo.value = partes.join(',').replace(/^\s+/, '');
      }

      async function incluir() {
        const nome = ultimoNome();
        if (nome.length < 2) { aviso('Escreva o nome.', 'var(--red)'); return; }
        const jaTem = $$('option', lista).some(function (o) {
          return o.value.toLowerCase() === nome.toLowerCase();
        });
        if (jaTem) { aviso('“' + nome + '” selecionado.', 'var(--green-deep)'); return; }

        aviso('Incluindo…');
        try {
          const corpo = new FormData();
          corpo.append('nome', nome);
          const r = await fetch(lista.dataset.criarUrl, {
            method: 'POST', body: corpo,
            headers: { 'X-Requested-With': 'XMLHttpRequest', 'X-CSRFToken': csrf() },
          });
          const d = await r.json();
          if (!d.ok) { aviso(d.erro || 'Não consegui incluir.', 'var(--red)'); return; }
          const opcao = document.createElement('option');
          opcao.value = d.nome;
          lista.appendChild(opcao);
          trocarUltimo(d.nome);
          aviso('“' + d.nome + '” ' + (d.criada ? 'criado.' : 'selecionado.'),
                'var(--green-deep)');
          if (varios) { campo.value += ', '; }
        } catch (e) {
          aviso('Sem conexão agora.', 'var(--red)');
        }
      }

      campo.addEventListener('keydown', function (e) {
        if (e.key !== 'Enter') return;
        e.preventDefault();      // não envia o formulário
        incluir();
      });
      campo.addEventListener('input', function () { aviso(''); });
    });
  }

  /* Cupom em % só para o produto aberto no wizard. Os campos não têm name:
     não entram no envio do produto nem no rascunho; o cupom é criado na hora,
     por fetch, e já aparece na lista. */
  function prepararCupomProduto(raiz) {
    const caixa = $('[data-cupom-produto]', raiz);
    if (!caixa || !caixa.dataset.url) return;
    const novo = $('[data-cupom-novo]', caixa);
    const abrir = $('[data-cupom-abrir]', caixa);
    const aviso = $('[data-cupom-aviso]', caixa);
    const padrao = aviso.textContent;
    const campoPct = $('[data-cupom-percentual]', caixa);
    const campoCodigo = $('[data-cupom-codigo]', caixa);
    const campoData = $('[data-cupom-validade]', caixa);
    const criar = $('[data-cupom-criar]', caixa);

    function avisar(texto, cor) { aviso.textContent = texto || padrao; aviso.style.color = cor || ''; }

    abrir.addEventListener('click', function () {
      novo.hidden = false; abrir.hidden = true; campoPct.focus();
    });
    $('[data-cupom-cancelar]', caixa).addEventListener('click', function () {
      novo.hidden = true; abrir.hidden = false; avisar('');
    });
    [campoPct, campoCodigo, campoData].forEach(function (c) {
      c.addEventListener('keydown', function (e) {
        if (e.key === 'Enter') { e.preventDefault(); criar.click(); }   // não salva o produto
      });
    });

    criar.addEventListener('click', async function () {
      const pct = campoPct.value.trim();
      if (!pct) { avisar('Informe o desconto em %.', 'var(--red)'); campoPct.focus(); return; }
      criar.disabled = true;
      avisar('Criando…');
      try {
        const corpo = new FormData();
        corpo.append('percentual', pct);
        corpo.append('codigo', campoCodigo.value.trim());
        corpo.append('valido_ate', campoData.value);
        const r = await fetch(caixa.dataset.url, {
          method: 'POST', body: corpo,
          headers: { 'X-Requested-With': 'XMLHttpRequest', 'X-CSRFToken': csrf() },
        });
        const d = await r.json();
        if (!d.ok) { avisar(d.erro || 'Não consegui criar o cupom.', 'var(--red)'); return; }
        const item = document.createElement('li');
        const codigo = document.createElement('code');
        codigo.textContent = d.codigo;
        item.appendChild(codigo);
        item.appendChild(document.createTextNode(' · ' + d.percentual + '% · ' + d.validade));
        $('[data-cupom-lista]', caixa).prepend(item);
        campoPct.value = ''; campoCodigo.value = ''; campoData.value = '';
        novo.hidden = true; abrir.hidden = false;
        avisar('');
        toast('Cupom ' + d.codigo + ' criado: ' + d.percentual + '% neste produto.', 'success');
      } catch (e) {
        avisar('Sem conexão agora.', 'var(--red)');
      } finally {
        criar.disabled = false;
      }
    });
  }

  /* Barra de progresso do envio. Vive no rodapé do modal e some no fim —
     com ou sem erro. */
  function mostrarProgresso(wizard) {
    const caixa = document.createElement('div');
    caixa.className = 'progresso';
    caixa.innerHTML =
      '<div class="progresso__trilho"><div class="progresso__barra"></div></div>' +
      '<span class="progresso__texto">Preparando o envio…</span>';
    const rodape = $('.wizard__rodape', wizard) || wizard;
    rodape.parentNode.insertBefore(caixa, rodape);

    const barra = $('.progresso__barra', caixa);
    const texto = $('.progresso__texto', caixa);
    return {
      andar(enviado, total) {
        if (!total) return;
        const pct = Math.round((enviado / total) * 100);
        barra.style.width = pct + '%';
        const mb = (total / 1024 / 1024).toFixed(1);
        texto.textContent = pct < 100
          ? 'Enviando… ' + pct + '% de ' + mb + ' MB'
          : 'Recebido. O servidor está preparando o arquivo…';
      },
      remover() { caixa.remove(); },
    };
  }

  /* XHR em vez de fetch só por causa do progresso; a resposta volta no mesmo
     formato que o resto do código já espera. */
  function enviarComProgresso(url, dados, barra) {
    return new Promise(function (ok, falhou) {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', url);
      xhr.setRequestHeader('X-CSRFToken', csrf());
      xhr.setRequestHeader('X-Requested-With', 'XMLHttpRequest');

      xhr.upload.addEventListener('progress', function (e) {
        if (e.lengthComputable) barra.andar(e.loaded, e.total);
      });
      xhr.addEventListener('load', function () {
        ok({
          status: xhr.status,
          ok: xhr.status >= 200 && xhr.status < 300,
          headers: { get: function (n) { return xhr.getResponseHeader(n); } },
          json: function () { return Promise.resolve(JSON.parse(xhr.responseText)); },
        });
      });
      xhr.addEventListener('error', function () { falhou(new Error('rede')); });
      xhr.addEventListener('timeout', function () { falhou(new Error('tempo')); });
      xhr.timeout = 30 * 60 * 1000;     // vídeo grande pelo 4G da loja
      xhr.send(dados);
    });
  }

  function prepararWizard() {
    const wizard = $('[data-wizard]');
    if (!wizard) return;

    const telas = $$('[data-tela]', wizard);
    const passos = $$('.wizard__passo', wizard);
    const btVoltar = $('[data-wizard-voltar]', wizard);
    const btAvancar = $('[data-wizard-avancar]', wizard);
    const btSalvar = $('[data-wizard-salvar]', wizard);

    prepararCamposLivres(wizard);
    prepararAutogrow(wizard);
    prepararCupomProduto(wizard);

    const novasFotos = [];   // File[] ainda não enviados
    const removidas = [];    // ids de ProdutoImagem marcados para apagar
    let atual = 0;

    function mostrar(indice) {
      atual = Math.max(0, Math.min(indice, telas.length - 1));
      telas.forEach(function (t, i) { t.hidden = i !== atual; });
      passos.forEach(function (p, i) {
        p.classList.toggle('is-atual', i === atual);
        p.classList.toggle('is-feito', i < atual);
      });
      if (btVoltar) btVoltar.hidden = atual === 0;
      if (btAvancar) btAvancar.hidden = atual === telas.length - 1;
      if (btSalvar) btSalvar.hidden = atual !== telas.length - 1;
      const corpo = $('.modal__corpo');
      if (corpo) corpo.scrollTo({ top: 0, behavior: 'smooth' });
    }

    // valida apenas os obrigatórios da etapa visível
    function telaValida() {
      const nomes = ['nome', 'categoria', 'preco', 'estoque'];
      const campos = $$('input, select, textarea', telas[atual]).filter(function (c) {
        return nomes.indexOf(c.name) > -1 || c.required;
      });
      for (let i = 0; i < campos.length; i++) {
        if (!campos[i].value) {
          campos[i].focus();
          campos[i].classList.add('anim-bump');
          setTimeout(function () { campos[i].classList.remove('anim-bump'); }, 400);
          toast('Preencha os campos obrigatórios desta etapa.', 'error');
          return false;
        }
      }
      return true;
    }

    if (btAvancar) {
      btAvancar.addEventListener('click', function () {
        if (telaValida()) mostrar(atual + 1);
      });
    }
    if (btVoltar) {
      btVoltar.addEventListener('click', function () { mostrar(atual - 1); });
    }
    const btCancelar = $('[data-wizard-cancelar]', wizard);
    if (btCancelar) {
      btCancelar.addEventListener('click', function () {
        rascunho.salvar();
        toast('Guardei o que você digitou — volta quando abrir de novo.', 'success');
        fecharModal();
      });
    }

    /* -------------------------------------------------------- fotos */
    const grade = $('[data-foto-previa]', wizard);
    const vazio = $('[data-foto-vazio]', wizard);

    function atualizarVazio() {
      if (vazio && grade) vazio.hidden = grade.children.length > 0;
    }

    $$('[data-foto-input]', wizard).forEach(function (input) {
      input.addEventListener('change', function () {
        Array.prototype.forEach.call(input.files, function (arquivo) {
          novasFotos.push(arquivo);

          // prévia local: o lojista confere a foto antes de qualquer upload
          const url = URL.createObjectURL(arquivo);
          const figura = document.createElement('figure');
          figura.className = 'foto-item';

          const img = document.createElement('img');
          img.src = url;
          img.alt = '';

          const botao = document.createElement('button');
          botao.type = 'button';
          botao.className = 'foto-item__remover';
          botao.setAttribute('aria-label', 'Remover foto');
          botao.innerHTML = '<svg width="14" height="14"><use href="#i-x"></use></svg>';
          botao.addEventListener('click', function () {
            const posicao = novasFotos.indexOf(arquivo);
            if (posicao > -1) novasFotos.splice(posicao, 1);
            URL.revokeObjectURL(url);
            figura.remove();
            atualizarVazio();
          });

          figura.appendChild(img);
          figura.appendChild(botao);
          if (grade) grade.appendChild(figura);
        });
        input.value = '';   // permite reescolher o mesmo arquivo
        atualizarVazio();
      });
    });

    $$('[data-remover-foto]', wizard).forEach(function (botao) {
      botao.addEventListener('click', function () {
        const id = botao.dataset.removerFoto;
        const item = botao.closest('.foto-item');
        const posicao = removidas.indexOf(id);
        if (posicao > -1) {
          removidas.splice(posicao, 1);
          item.classList.remove('is-removida');
        } else {
          removidas.push(id);
          item.classList.add('is-removida');
        }
      });
    });

    /* --------------------------------------------- tamanhos (variações) */
    const caixaVariacoes = $('[data-variacoes]', wizard);
    const modeloVariacao = $('[data-variacao-modelo]', wizard);
    const vazioVariacao = $('[data-variacao-vazio]', wizard);
    // o índice nunca é reaproveitado: reindexar linhas existentes trocaria
    // o arquivo de foto de uma pela da outra. `caixaVariacoes` é nulo em todo
    // modal que não seja o de produto — banners, cidades, cupons.
    let proximoIndice = caixaVariacoes
      ? $$('[data-variacao]', caixaVariacoes).length
      : 0;

    function atualizarVazioVariacao() {
      if (vazioVariacao) {
        vazioVariacao.hidden = caixaVariacoes.children.length > 0;
      }
    }

    function ligarRemocao(linha) {
      const botao = $('[data-variacao-remover]', linha);
      if (botao) {
        botao.addEventListener('click', function () {
          linha.remove();
          atualizarVazioVariacao();
        });
      }
      const foto = $('[data-variacao-foto]', linha);
      if (foto) {
        foto.addEventListener('change', function () {
          const rotulo = foto.closest('label').querySelector('span');
          if (foto.files.length && rotulo) rotulo.textContent = foto.files[0].name;
        });
      }
    }

    function adicionarVariacao(focar) {
      if (!caixaVariacoes || !modeloVariacao) return null;
      const i = proximoIndice++;
      const html = modeloVariacao.innerHTML.split('__i__').join(String(i));
      const temporario = document.createElement('div');
      temporario.innerHTML = html.trim();
      const linha = temporario.firstElementChild;
      caixaVariacoes.appendChild(linha);
      ligarRemocao(linha);
      atualizarVazioVariacao();
      if (focar) {
        const primeiro = $('input', linha);
        if (primeiro) primeiro.focus();
      }
      return linha;
    }

    if (caixaVariacoes) {
      $$('[data-variacao]', caixaVariacoes).forEach(ligarRemocao);

      const btAdicionar = $('[data-variacao-add]', wizard);
      if (btAdicionar && modeloVariacao) {
        btAdicionar.addEventListener('click', function () { adicionarVariacao(true); });
      }
    }

    /* ══════════════════════════════════════════════════════ rascunho
       Cadastrar ração no balcão é demorado: nome, descrição, preços,
       tamanhos. Fechar o modal sem querer, o 4G cair ou o celular morrer
       apagava tudo. O que é digitado fica guardado neste aparelho e volta
       quando o formulário é aberto de novo — as fotos não, porque arquivo
       não cabe nessa memória. O rascunho morre quando o produto é salvo. */
    const rascunho = (function () {
      const CHAVE = 'agrocampo:rascunho:' + (wizard.dataset.acao || 'wizard');
      const VALIDADE = 7 * 24 * 60 * 60 * 1000;   // uma semana
      let relogio = null;

      function guardaveis() {
        return $$('input, select, textarea', wizard).filter(function (c) {
          return c.name && c.type !== 'file' && c.name !== 'csrfmiddlewaretoken';
        });
      }

      function apagar() {
        try { localStorage.removeItem(CHAVE); } catch (e) { /* sem storage, sem rascunho */ }
      }

      function ler() {
        try {
          const cru = localStorage.getItem(CHAVE);
          if (!cru) return null;
          const dados = JSON.parse(cru);
          if (!dados || Date.now() - dados.quando > VALIDADE) { apagar(); return null; }
          return dados;
        } catch (e) { return null; }
      }

      function salvar() {
        const valores = {};
        const marcados = {};
        guardaveis().forEach(function (c) {
          if (c.type === 'checkbox' || c.type === 'radio') {
            marcados[c.name + '|' + c.value] = c.checked;
            return;
          }
          if (c.multiple && c.tagName === 'SELECT') {
            valores[c.name] = Array.prototype.map.call(c.selectedOptions, function (o) {
              return o.value;
            });
            return;
          }
          valores[c.name] = c.value;
        });

        // formulário em branco não vira rascunho: senão abrir e fechar já
        // deixaria um aviso para recuperar nada
        const temConteudo = Object.keys(valores).some(function (k) {
          return String(valores[k] || '').trim() !== '';
        });
        if (!temConteudo) { apagar(); return; }

        try {
          localStorage.setItem(CHAVE, JSON.stringify({
            valores: valores,
            marcados: marcados,
            variacoes: caixaVariacoes ? $$('[data-variacao]', caixaVariacoes).length : 0,
            tela: atual,
            quando: Date.now(),
          }));
        } catch (e) { /* cota cheia ou navegação privada: segue sem rascunho */ }
      }

      function aplicar(dados) {
        // as linhas de tamanho precisam existir antes de receber os valores
        const existentes = caixaVariacoes ? $$('[data-variacao]', caixaVariacoes).length : 0;
        for (let i = existentes; i < (dados.variacoes || 0); i++) adicionarVariacao(false);

        guardaveis().forEach(function (c) {
          if (c.type === 'checkbox' || c.type === 'radio') {
            const chave = c.name + '|' + c.value;
            if (chave in dados.marcados) c.checked = dados.marcados[chave];
            return;
          }
          if (!(c.name in dados.valores)) return;
          const valor = dados.valores[c.name];
          if (c.multiple && c.tagName === 'SELECT') {
            Array.prototype.forEach.call(c.options, function (o) {
              o.selected = valor.indexOf(o.value) > -1;
            });
            return;
          }
          c.value = valor;
        });
        prepararAutogrow(wizard);
        mostrar(dados.tela || 0);
      }

      function quando(instante) {
        const minutos = Math.round((Date.now() - instante) / 60000);
        if (minutos < 1) return 'agora há pouco';
        if (minutos < 60) return 'há ' + minutos + ' min';
        const horas = Math.round(minutos / 60);
        if (horas < 24) return 'há ' + horas + 'h';
        return 'há ' + Math.round(horas / 24) + ' dia(s)';
      }

      function oferecer() {
        const dados = ler();
        if (!dados) return;

        // recuperar é escolha do lojista: aplicar sozinho sobrescreveria o
        // produto aberto para edição com valores velhos
        const barra = document.createElement('div');
        barra.className = 'alert alert--warning rascunho-aviso';
        barra.innerHTML =
          '<svg width="16" height="16"><use href="#i-alerta"></use></svg>' +
          '<span>Você tinha um cadastro em andamento aqui (' + quando(dados.quando) +
          '). As fotos precisam ser escolhidas de novo.</span>';

        const restaurar = document.createElement('button');
        restaurar.type = 'button';
        restaurar.className = 'btn btn--primary btn--sm nowrap';
        restaurar.textContent = 'Recuperar';
        restaurar.addEventListener('click', function () {
          aplicar(dados);
          barra.remove();
          toast('Rascunho recuperado.', 'success');
        });

        const descartar = document.createElement('button');
        descartar.type = 'button';
        descartar.className = 'btn btn--ghost btn--sm nowrap';
        descartar.textContent = 'Descartar';
        descartar.addEventListener('click', function () { apagar(); barra.remove(); });

        barra.appendChild(restaurar);
        barra.appendChild(descartar);
        wizard.insertBefore(barra, wizard.firstElementChild.nextSibling);
      }

      // digitar não pode gravar uma vez por tecla
      wizard.addEventListener('input', function () {
        clearTimeout(relogio);
        relogio = setTimeout(salvar, 600);
      });
      wizard.addEventListener('change', salvar);

      return { oferecer: oferecer, apagar: apagar, salvar: salvar };
    })();

    /* ------------------------------------------------------- salvar */
    if (!btSalvar) return;

    btSalvar.addEventListener('click', async function () {
      if (!telaValida()) return;

      // quando o servidor devolve o formulário com erros, ele precisa ser
      // religado — mas fora do try, senão um erro de JS apagaria a tela
      let recarregado = false;

      // barra antes de gastar o 4G do lojista com um envio que vai falhar
      // os mesmos números de apps/core/models.py — e o nginx fica acima dos dois
      const limites = { video: 300, imagem: 25, imagem_movel: 25, logo: 10, favicon: 10 };
      const grande = $$('input[type=file]', wizard).find(function (campo) {
        const limite = limites[campo.name] || 10;
        return campo.files.length && campo.files[0].size > limite * 1024 * 1024;
      });
      if (grande) {
        const limite = limites[grande.name] || 10;
        const mb = (grande.files[0].size / 1024 / 1024).toFixed(1);
        toast(
          'O arquivo tem ' + mb + ' MB e o limite é ' + limite + ' MB. ' +
          (grande.name === 'video'
            ? 'Corte um trecho mais curto e envie de novo.'
            : 'Reduza o arquivo e envie de novo.'),
          'error'
        );
        return;
      }

      const dados = new FormData();
      // o conteúdo do <template> dos tamanhos vive num fragmento à parte,
      // então nem aparece aqui — só as linhas realmente adicionadas entram
      $$('input, select, textarea', wizard).forEach(function (campo) {
        if (!campo.name) return;

        if (campo.type === 'file') {
          // as fotos do produto já foram para `novasFotos`; mandar de novo
          // criaria a mesma imagem duas vezes
          if (campo.hasAttribute('data-foto-input')) return;
          // qualquer outro arquivo — logo, vídeo do banner, foto do tamanho —
          // segue pelo próprio nome. Antes todo input de arquivo era
          // descartado aqui, e o lojista não conseguia subir imagem de banner.
          Array.prototype.forEach.call(campo.files, function (arquivo) {
            dados.append(campo.name, arquivo);
          });
          return;
        }

        // <select multiple>: `campo.value` devolve só a primeira opção, e a
        // faixa de produtos ficava sempre com um item só
        if (campo.multiple && campo.tagName === 'SELECT') {
          Array.prototype.forEach.call(campo.selectedOptions, function (opcao) {
            dados.append(campo.name, opcao.value);
          });
          return;
        }

        if ((campo.type === 'checkbox' || campo.type === 'radio') && !campo.checked) return;
        dados.append(campo.name, campo.value);
      });
      novasFotos.forEach(function (f) { dados.append('fotos', f); });
      removidas.forEach(function (id) { dados.append('remover_imagem', id); });

      const textoOriginal = btSalvar.innerHTML;
      btSalvar.classList.add('is-loading');
      btSalvar.innerHTML = '<span class="spinner"></span> Salvando…';

      /* Um vídeo de 300 MB pelo 4G da loja leva minutos. Sem barra, o lojista
         acha que travou e clica de novo — por isso o envio é por XHR, que é
         quem informa o andamento (o fetch não expõe o upload). */
      const barra = mostrarProgresso(wizard);

      try {
        const resposta = await enviarComProgresso(
          wizard.dataset.acao, dados, barra
        );

        // 413 vem do nginx como página HTML: tentar lê-la como JSON estourava
        // e o lojista via "verifique a conexão" para um arquivo grande demais
        if (resposta.status === 413) {
          toast('Arquivo grande demais para o servidor aceitar.', 'error');
          return;
        }
        const tipo = resposta.headers.get('content-type') || '';
        if (!tipo.includes('application/json')) {
          toast(
            resposta.ok
              ? 'Resposta inesperada do servidor. Recarregue a página.'
              : 'O servidor recusou o envio (erro ' + resposta.status + ').',
            'error'
          );
          return;
        }

        const json = await resposta.json();

        if (json.ok) {
          rascunho.apagar();   // o que foi digitado agora vive no banco
          toast(json.criado ? 'Produto cadastrado!' : 'Produto atualizado!', 'success');
          fecharModal();
          setTimeout(function () { window.location.reload(); }, 700);
          return;
        }

        // devolve o formulário com os erros, sem perder o que já foi digitado
        $('[data-modal-corpo]').innerHTML = json.html;
        recarregado = true;
        toast('Confira os campos destacados.', 'error');
      } catch (erro) {
        toast('Não consegui salvar. Verifique a conexão.', 'error');
      } finally {
        btSalvar.classList.remove('is-loading');
        btSalvar.innerHTML = textoOriginal;
        barra.remover();
      }

      if (recarregado) prepararWizard();
    });

    mostrar(0);
    atualizarVazio();
    rascunho.oferecer();
  }

  /* ═══════════════════════════════════ abas das configurações */
  function iniciarAbas() {
    const abas = $$('[data-aba]');
    if (!abas.length) return;

    function trocar(chave, comHistorico) {
      abas.forEach(function (a) {
        a.classList.toggle('is-atual', a.dataset.aba === chave);
      });
      $$('[data-painel-aba]').forEach(function (p) {
        p.hidden = p.dataset.painelAba !== chave;
      });
      if (comHistorico !== false) {
        const url = new URL(window.location);
        url.searchParams.set('aba', chave);
        history.replaceState({}, '', url);
      }
    }

    abas.forEach(function (a) {
      a.addEventListener('click', function (e) {
        e.preventDefault();
        trocar(a.dataset.aba);
      });
    });

    const inicial = new URL(window.location).searchParams.get('aba');
    const existe = inicial && $('[data-aba="' + inicial + '"]');
    trocar(existe ? inicial : abas[0].dataset.aba, false);
  }

  /* ═════════════════════ pré-visualização ao vivo da aparência */
  function iniciarPreviaAparencia() {
    const previa = $('[data-previa]');
    if (!previa) return;

    [
      ['[name=nome_loja]', '[data-previa-nome]'],
      ['[name=chamada]', '[data-previa-chamada]'],
      ['[name=descricao]', '[data-previa-descricao]'],
      ['[name=topbar_mensagem]', '[data-previa-topbar]'],
      ['[name=topbar_icone]', '[data-previa-topbar-icone]'],
    ].forEach(function (par) {
      const campo = $(par[0]);
      const alvo = $(par[1], previa);
      if (!campo || !alvo) return;
      const aplicar = function () { alvo.textContent = campo.value || ''; };
      campo.addEventListener('input', aplicar);
      aplicar();
    });

    // troca a imagem na hora, sem precisar salvar antes
    [
      ['[name=logo]', '[data-previa-logo]'],
      ['[name=imagem_capa]', '[data-previa-figura]'],
    ].forEach(function (par) {
      const campo = $(par[0]);
      const alvo = $(par[1], previa);
      if (!campo || !alvo) return;
      campo.addEventListener('change', function () {
        const arquivo = campo.files && campo.files[0];
        if (arquivo) alvo.src = URL.createObjectURL(arquivo);
      });
    });
  }

  function iniciar() {
    iniciarWizardProduto();
    iniciarCamposImagem();
    iniciarAbas();
    iniciarPreviaAparencia();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', iniciar);
  } else {
    iniciar();
  }
})();
