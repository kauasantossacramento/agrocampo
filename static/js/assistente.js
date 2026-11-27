/* Silvinha — chat da assistente virtual.
 *
 * Sem framework: um botão, uma janela, um fetch. O histórico vive em
 * sessionStorage para a conversa sobreviver à navegação entre produtos
 * (a pessoa pergunta na home, abre o produto e continua de onde parou).
 */
(function () {
  const raiz = document.getElementById('silvinha');
  if (!raiz) return;

  const url = raiz.dataset.url;
  const urlAcao = raiz.dataset.acao;
  let logado = raiz.dataset.logado === '1';
  const produto = raiz.dataset.produto || '';
  const botao = raiz.querySelector('[data-silvinha-abrir]');
  const janela = raiz.querySelector('#silvinha-janela');
  const fechar = raiz.querySelector('[data-silvinha-fechar]');
  const lista = raiz.querySelector('[data-silvinha-mensagens]');
  const form = raiz.querySelector('[data-silvinha-form]');
  const campo = form.querySelector('input');
  const CHAVE = 'silvinha:historico';

  let historico = [];
  try { historico = JSON.parse(sessionStorage.getItem(CHAVE) || '[]'); } catch (e) { historico = []; }

  function csrf() {
    // o token guardado é atualizado após login/cadastro (o Django gira o token)
    if (raiz.dataset.csrfNovo) return raiz.dataset.csrfNovo;
    const m = document.cookie.match(/csrftoken=([^;]+)/);
    return m ? m[1] : (raiz.dataset.csrf || '');
  }
  const esc = (t) => String(t == null ? '' : t).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  async function postar(dados) {
    const r = await fetch(urlAcao, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() },
      body: JSON.stringify(dados),
    });
    const d = await r.json();
    if (d && d.csrf) raiz.dataset.csrfNovo = d.csrf;
    return d;
  }

  /* ---- produtos citados na resposta: cartões com foto, preço e link ---- */
  function cartoesProdutos(produtos) {
    const el = document.createElement('div');
    el.className = 'silvinha__produtos';
    el.innerHTML = produtos.map(p =>
      '<a class="silvinha__produto" href="' + esc(p.url) + '">'
      + (p.foto ? '<img src="' + esc(p.foto) + '" alt="" loading="lazy">' : '<span class="silvinha__produto-semfoto"></span>')
      + '<span class="silvinha__produto-texto"><strong>' + esc(p.nome) + '</strong>'
      + '<span class="silvinha__produto-preco">' + (p.a_partir ? 'a partir de ' : '') + esc(p.preco) + '</span>'
      + (p.em_estoque ? '' : '<span class="xs" style="color:var(--red)">esgotado</span>')
      + '</span><span class="silvinha__produto-ver">Ver →</span></a>'
    ).join('');
    lista.appendChild(el);
    lista.scrollTop = lista.scrollHeight;
  }

  /* ---- cartão de compra: a IA propõe, a pessoa confirma num botão ---- */
  function cartaoCompra(acao) {
    const p = acao.produto;
    const el = document.createElement('div');
    el.className = 'silvinha__msg silvinha__msg--ela silvinha__compra';
    let variacoes = '';
    if (p.tem_variacoes && p.variacoes.length) {
      variacoes = '<label class="silvinha__campo"><span>Tamanho</span><select data-compra-variacao>'
        + p.variacoes.map(v => '<option value="' + v.id + '">' + esc(v.rotulo) + ' — ' + esc(v.preco) + '</option>').join('')
        + '</select></label>';
    }
    el.innerHTML =
      '<div class="silvinha__compra-topo">'
      + (p.foto ? '<img src="' + esc(p.foto) + '" alt="">' : '')
      + '<div><strong>' + esc(p.nome) + '</strong><span class="silvinha__compra-preco">' + esc(p.preco) + '</span></div></div>'
      + variacoes
      + (acao.assinar ? '<label class="silvinha__campo"><span>Assinatura</span><select data-compra-assinar><option value="' + acao.assinar + '">a cada ' + acao.assinar + ' dias</option><option value="0">compra única</option></select></label>' : '')
      + '<label class="silvinha__campo"><span>Quantidade</span>'
      + '<span class="silvinha__qtd"><button type="button" data-qtd="-1">−</button><input type="number" min="1" max="50" value="' + acao.quantidade + '" data-compra-qtd><button type="button" data-qtd="1">+</button></span></label>'
      + '<button type="button" class="btn btn--primary silvinha__compra-btn" data-compra-confirmar>Comprar agora</button>'
      + '<div class="silvinha__compra-status xs muted" data-compra-status></div>';
    const qtd = el.querySelector('[data-compra-qtd]');
    el.querySelectorAll('[data-qtd]').forEach(b => b.addEventListener('click', () => {
      qtd.value = Math.max(1, Math.min(50, (parseInt(qtd.value, 10) || 1) + parseInt(b.dataset.qtd, 10)));
    }));
    el.querySelector('[data-compra-confirmar]').addEventListener('click', () => comprar(el, p.slug));
    lista.appendChild(el);
    lista.scrollTop = lista.scrollHeight;
  }

  async function comprar(el, slug) {
    const status = el.querySelector('[data-compra-status]');
    const botao = el.querySelector('[data-compra-confirmar]');
    const variacao = el.querySelector('[data-compra-variacao]');
    const assinar = el.querySelector('[data-compra-assinar]');
    const quantidade = parseInt(el.querySelector('[data-compra-qtd]').value, 10) || 1;
    if (!logado) { formularioAcesso(el, () => comprar(el, slug)); return; }
    botao.disabled = true; status.textContent = 'Adicionando…';
    try {
      const d = await postar({ tipo: 'comprar', produto: slug, quantidade, variacao: variacao ? variacao.value : '', assinar: assinar ? assinar.value : 0 });
      if (d.precisa_login) { logado = false; botao.disabled = false; formularioAcesso(el, () => comprar(el, slug)); return; }
      if (!d.ok) { status.textContent = d.erro || 'Não consegui adicionar.'; botao.disabled = false; return; }
      const contador = document.querySelector('[data-cart-count]');
      if (contador) { contador.textContent = d.quantidade_carrinho; contador.hidden = false; }
      status.innerHTML = '<span style="color:var(--green)">' + esc(d.mensagem) + '</span> Indo para a entrega e o pagamento…';
      historico.push({ papel: 'assistente', texto: d.mensagem }); guardar();
      setTimeout(() => { location.href = d.checkout; }, 900);
    } catch (e) {
      status.textContent = 'Sem conexão agora. Tente de novo.'; botao.disabled = false;
    }
  }

  /* ---- acesso dentro do chat: entrar ou criar conta, sem sair da conversa ---- */
  function formularioAcesso(ancora, depois) {
    if (raiz.querySelector('[data-acesso]')) { raiz.querySelector('[data-acesso]').scrollIntoView({ block: 'nearest' }); return; }
    const el = document.createElement('div');
    el.className = 'silvinha__msg silvinha__msg--ela silvinha__acesso';
    el.setAttribute('data-acesso', '');
    el.innerHTML =
      '<p style="margin:0 0 6px"><strong>Para fechar a compra, me diga quem é você.</strong></p>'
      + '<div class="silvinha__abas"><button type="button" class="is-ativa" data-aba="entrar">Já tenho conta</button><button type="button" data-aba="cadastrar">Criar conta</button></div>'
      + '<form data-form="entrar" class="silvinha__form-acesso">'
      + '<input type="email" name="email" placeholder="Seu e-mail" autocomplete="email" required>'
      + '<input type="password" name="senha" placeholder="Sua senha" autocomplete="current-password" required>'
      + '<button type="submit" class="btn btn--primary">Entrar e continuar</button></form>'
      + '<form data-form="cadastrar" class="silvinha__form-acesso" hidden>'
      + '<input type="text" name="nome" placeholder="Seu nome" autocomplete="name" required>'
      + '<input type="email" name="email" placeholder="Seu e-mail" autocomplete="email" required>'
      + '<input type="tel" name="telefone" placeholder="WhatsApp com DDD" autocomplete="tel" required>'
      + '<input type="password" name="senha" placeholder="Crie uma senha (mín. 8)" autocomplete="new-password" minlength="8" required>'
      + '<button type="submit" class="btn btn--primary">Criar conta e continuar</button></form>'
      + '<div class="silvinha__compra-status xs" data-acesso-status></div>';
    const status = el.querySelector('[data-acesso-status]');
    el.querySelectorAll('[data-aba]').forEach(b => b.addEventListener('click', () => {
      el.querySelectorAll('[data-aba]').forEach(x => x.classList.toggle('is-ativa', x === b));
      el.querySelectorAll('[data-form]').forEach(f => { f.hidden = f.dataset.form !== b.dataset.aba; });
      status.textContent = '';
    }));
    el.querySelectorAll('[data-form]').forEach(form => form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const dados = Object.fromEntries(new FormData(form).entries());
      dados.tipo = form.dataset.form;
      const botao = form.querySelector('button[type=submit]');
      botao.disabled = true; status.textContent = 'Um instante…';
      try {
        const d = await postar(dados);
        if (!d.ok) {
          status.style.color = 'var(--red)';
          status.textContent = d.erro || Object.values(d.erros || {}).join(' ') || 'Confira os dados.';
          botao.disabled = false; return;
        }
        logado = true;
        status.style.color = 'var(--green)';
        status.textContent = (d.criado ? 'Conta criada! ' : 'Bem-vindo de volta, ') + esc(d.nome) + (d.criado ? '' : '!');
        el.querySelectorAll('form').forEach(f => { f.hidden = true; });
        el.querySelector('.silvinha__abas').hidden = true;
        if (depois) setTimeout(depois, 400);
      } catch (err) {
        status.textContent = 'Sem conexão agora.'; botao.disabled = false;
      }
    }));
    lista.appendChild(el);
    lista.scrollTop = lista.scrollHeight;
    setTimeout(() => { const i = el.querySelector('form:not([hidden]) input'); if (i) i.focus(); }, 60);
  }

  function guardar() {
    try { sessionStorage.setItem(CHAVE, JSON.stringify(historico.slice(-12))); } catch (e) {}
  }

  // links no texto viram <a>; o resto é texto puro (nada de HTML do modelo)
  function render(texto) {
    const esc = texto.replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    return esc
      .replace(/(https?:\/\/[^\s)]+)/g, '<a href="$1">$1</a>')
      .replace(/\*([^*\n]+)\*/g, '<strong>$1</strong>')
      .replace(/\n/g, '<br>');
  }

  function adicionar(papel, texto, pendente) {
    const el = document.createElement('div');
    el.className = 'silvinha__msg ' + (papel === 'usuario' ? 'silvinha__msg--eu' : 'silvinha__msg--ela');
    if (pendente) {
      el.classList.add('is-pensando');
      // a Silvinha pensando ao lado dos pontinhos enquanto a resposta vem
      const img = raiz.dataset.imgPensando
        ? '<img class="silvinha__pensando" src="' + raiz.dataset.imgPensando + '" alt="">' : '';
      el.innerHTML = img + '<span></span><span></span><span></span>';
    }
    else el.innerHTML = render(texto);
    lista.appendChild(el);
    lista.scrollTop = lista.scrollHeight;
    return el;
  }

  // reidrata a conversa anterior
  historico.forEach(m => adicionar(m.papel, m.texto));

  const celular = window.matchMedia('(max-width: 620px)');
  function abrir() {
    esconderConvite();
    janela.hidden = false;
    botao.setAttribute('aria-expanded', 'true');
    raiz.classList.add('is-aberta');
    // no celular a janela ocupa a tela: barra de app e WhatsApp saem de cena
    document.body.classList.add('silvinha-aberta');
    // no celular o foco abriria o teclado por cima da conversa antes de o
    // cliente ler qualquer coisa: ele toca na caixa quando quiser escrever
    if (!celular.matches) setTimeout(() => campo.focus(), 50);
  }
  function fecharJanela() {
    janela.hidden = true;
    botao.setAttribute('aria-expanded', 'false');
    raiz.classList.remove('is-aberta');
    document.body.classList.remove('silvinha-aberta');
  }
  botao.addEventListener('click', () => janela.hidden ? abrir() : fecharJanela());
  // No toque, fecha no touchend e cancela o click que viria depois.
  // Histórico: só com click, o primeiro toque fechava o teclado, a folha
  // mudava de altura e o click caía fora do X. Com pointerdown a janela sumia
  // antes de o dedo subir e o click "atravessava" para o que estava embaixo
  // (um produto, um link) — parecia que o X falhava ou abria outra página.
  // O touchend sempre vai para o elemento onde o toque começou.
  fechar.addEventListener('touchend', (e) => { e.preventDefault(); fecharJanela(); }, { passive: false });
  fechar.addEventListener('click', fecharJanela);
  // no celular a loja fica escurecida atrás da folha: tocar nela fecha
  document.addEventListener('click', (e) => {
    if (celular.matches && !janela.hidden && e.target === document.body) fecharJanela();
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !janela.hidden) fecharJanela(); });

  /* --------------------------------- balão de dúvida ao lado dela
     Aparece alguns segundos depois de a pessoa começar a rolar a página (quem
     rola está olhando a loja, não só de passagem) e fica até ela fechar no X
     ou abrir a conversa. Fechou no X: não volta mais naquele dia. */
  const hoje = new Date().toISOString().slice(0, 10);
  const lerDia = (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } };
  const marcarDia = (k) => { try { localStorage.setItem(k, hoje); } catch (e) { /* aba privada */ } };
  const convite = raiz.querySelector('[data-silvinha-convite]');
  function esconderConvite() {
    if (!convite || convite.hidden) return;
    raiz.classList.remove('mostra-convite');
    setTimeout(() => { convite.hidden = true; }, 300);
  }
  // na página do pedido quem fala é o balão do atendimento, não o convite de dúvidas
  if (convite && lerDia('silvinha_convite_fechado') !== hoje && !raiz.dataset.pedidoFeito) {
    const segundos = Math.max(1, Number(convite.dataset.segundos) || 4);
    const aoRolar = () => {
      window.removeEventListener('scroll', aoRolar);
      setTimeout(() => {
        if (!janela.hidden) return;
        const balao = raiz.querySelector('[data-atd-convite]');
        if (balao && !balao.hidden) return;
        convite.hidden = false;
        requestAnimationFrame(() => raiz.classList.add('mostra-convite'));
      }, segundos * 1000);
    };
    window.addEventListener('scroll', aoRolar, { passive: true });
    convite.querySelector('[data-silvinha-convite-abrir]').addEventListener('click', abrir);
    convite.querySelector('[data-silvinha-convite-fechar]').addEventListener('click', () => {
      esconderConvite();
      marcarDia('silvinha_convite_fechado');
    });
  }

  /* ---------------------- ela aponta para a primeira vitrine (página inicial)
     A primeira seção com cards de produto é a que ela indica — se o lojista
     reordenar a home, ela acompanha sem configurar nada. */
  if (raiz.dataset.apontar && lerDia('silvinha_apontou') !== hoje) {
    const card = document.querySelector('main .section .product');
    const secao = card && card.closest('.section');
    const grade = card && card.parentElement;
    if (secao && grade) {
      const caixa = document.createElement('div');
      caixa.className = 'silvinha-aponta';
      const balao = document.createElement('button');
      balao.type = 'button';
      balao.className = 'silvinha-aponta__balao';
      balao.textContent = raiz.dataset.apontar;
      balao.addEventListener('click', () => { caixa.remove(); marcarDia('silvinha_apontou'); });
      const img = document.createElement('img');
      img.src = raiz.dataset.imgApontar;
      img.alt = '';
      img.className = 'silvinha-aponta__img';
      caixa.append(balao, img);
      secao.classList.add('tem-silvinha');
      grade.classList.add('tem-silvinha__grade');
      secao.prepend(caixa);
      // no computador ela se apoia na linha sob o título da vitrine (a borda
      // de baixo de .secao-titulo); no celular, sem espaço ao lado do título,
      // continua apoiada no topo da fileira de cards
      const titulo = secao.querySelector('.secao-titulo');
      const largo = window.matchMedia('(min-width: 621px)');
      const posicionar = () => {
        if (titulo && largo.matches) {
          // medida pelo layout: o título entra com animação (translateY) e
          // getBoundingClientRect pegaria a posição no meio do movimento
          caixa.style.top = (titulo.offsetTop + titulo.offsetHeight - 1) + 'px';
        } else {
          caixa.style.top = grade.offsetTop + 'px';
        }
      };
      posicionar();
      window.addEventListener('resize', posicionar);
    }
  }

  /* ------------------ perguntar de fora da janela (busca, sugestões)
     Qualquer link com data-silvinha-perguntar abre a conversa e já envia a
     pergunta. Sem JS (ou sem a Silvinha na página) o link leva à busca com
     ?silvinha=1, e a conversa abre aqui ao carregar. */
  function perguntar(texto) {
    abrir();
    campo.value = texto;
    if (form.requestSubmit) form.requestSubmit(); else form.dispatchEvent(new Event('submit', { cancelable: true }));
  }
  document.addEventListener('click', (e) => {
    const link = e.target.closest && e.target.closest('[data-silvinha-perguntar]');
    if (!link) return;
    e.preventDefault();
    const painel = link.closest('[data-sugestoes-painel]');
    if (painel) painel.hidden = true;
    perguntar(link.dataset.silvinhaPerguntar);
  });
  const pedido = new URLSearchParams(location.search);
  if (pedido.get('silvinha') && pedido.get('q')) {
    const termo = pedido.get('q').trim();
    pedido.delete('silvinha');
    history.replaceState(null, '', location.pathname + (pedido.toString() ? '?' + pedido : '') + location.hash);
    // depois do listener de envio existir
    setTimeout(() => perguntar('Estou procurando ' + termo + '. Qual você me indica?'), 0);
  }

  /* ═══════════════════════════════ atendimento humano (pedido de 27/11/2026)
     O mesmo chat, com uma pessoa da loja do outro lado. A Silvinha entende a
     situação e encaminha ([[ATENDENTE]] → acao.tipo 'atendente'); na página
     do pedido o cliente chama direto. A conversa vive no servidor (sessão +
     usuário): troca de página e ela continua. Mensagens novas chegam por
     consulta periódica — rápida com a janela aberta, lenta com ela fechada. */
  const atd = {
    url: raiz.dataset.atdUrl, abrir: raiz.dataset.atdAbrir,
    enviar: raiz.dataset.atdEnviar, encerrar: raiz.dataset.atdEncerrar,
    pedido: raiz.dataset.pedido || '',
    modo: 'silvinha', estado: null, ultimoId: 0, vistoId: 0, timer: null, rascunho: false,
  };
  const listaAtd = raiz.querySelector('[data-atd-mensagens]');
  const topoSil = raiz.querySelector('[data-topo-silvinha]');
  const topoAtd = raiz.querySelector('[data-topo-atendente]');
  const selo = raiz.querySelector('[data-atd-selo]');
  const CHAVE_VISTO = 'silvinha:atd-visto';
  try { atd.vistoId = parseInt(sessionStorage.getItem(CHAVE_VISTO) || '0', 10) || 0; } catch (e) {}

  async function atdPost(url, dados) {
    const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() }, body: JSON.stringify(dados || {}) });
    return r.json().catch(() => ({}));
  }

  function modo(novo) {
    atd.modo = novo;
    const humano = novo === 'atendente';
    raiz.classList.toggle('modo-atendente', humano);
    topoSil.hidden = humano; topoAtd.hidden = !humano;
    lista.hidden = humano; listaAtd.hidden = !humano;
    raiz.querySelector('[data-rodape-silvinha]').hidden = humano;
    raiz.querySelector('[data-rodape-atendente]').hidden = !humano;
    campo.placeholder = humano ? 'Escreva para o atendente…' : 'Escreva sua dúvida…';
    if (humano) { marcarVisto(); listaAtd.scrollTop = listaAtd.scrollHeight; }
    agendar();
  }

  function cabecalho() {
    const e = atd.estado;
    const nome = raiz.querySelector('[data-atd-nome]');
    const status = raiz.querySelector('[data-atd-status]');
    const ini = raiz.querySelector('[data-atd-inicial]');
    raiz.querySelector('[data-atd-encerrar]').hidden = !(e && e.aberto);
    if (e && e.atendente) {
      nome.textContent = e.atendente.nome + ' · ' + e.atendente.loja;
      ini.textContent = (e.atendente.nome || 'A').trim().charAt(0).toUpperCase();
      ini.classList.toggle('is-online', !!e.atendente.online);
      status.textContent = e.atendente.online ? 'Atendente online agora' : 'Atendente da loja · responde aqui';
    } else {
      nome.textContent = 'Atendimento da loja';
      ini.textContent = 'A';
      ini.classList.toggle('is-online', !!(e && e.equipe_online));
      status.textContent = !e ? 'Conte o que você precisa' : (e.aberto
        ? (e.equipe_online ? 'Chamando um atendente…' : 'Equipe fora do chat agora: deixe sua mensagem')
        : 'Atendimento encerrado');
    }
  }

  function msgAtd(m) {
    const el = document.createElement('div');
    if (m.autor === 'sistema') { el.className = 'silvinha__msg silvinha__msg--sistema'; el.textContent = m.texto; }
    else if (m.autor === 'cliente') { el.className = 'silvinha__msg silvinha__msg--eu'; el.innerHTML = render(m.texto); }
    else if (m.autor === 'silvinha') { el.className = 'silvinha__msg silvinha__msg--ela'; el.innerHTML = render(m.texto); }
    else {
      el.className = 'silvinha__msg silvinha__msg--atendente';
      el.innerHTML = '<span class="silvinha__msg-quem">' + esc(m.nome || 'Atendente') + (m.loja ? ' · ' + esc(m.loja) : '') + '</span>' + render(m.texto);
    }
    return el;
  }

  function esperaAtd() {
    let el = listaAtd.querySelector('.silvinha__espera');
    const aguardando = atd.estado && atd.estado.aberto && !atd.estado.atendente;
    if (!aguardando) { if (el) el.remove(); return; }
    if (!el) { el = document.createElement('div'); el.className = 'silvinha__espera'; }
    el.innerHTML = '<i><b></b><b></b><b></b></i>' + (atd.estado.equipe_online
      ? 'Um atendente vai entrar na conversa'
      : 'Assim que um atendente estiver disponível, ele responde aqui' + (atd.estado.horario ? ' (' + esc(atd.estado.horario) + ')' : ''));
    listaAtd.appendChild(el);
  }

  function aplicar(e, inteiro) {
    if (!e || e.aberto === false && !e.id) { atd.estado = null; return; }
    atd.estado = e;
    if (inteiro) { listaAtd.innerHTML = ''; atd.ultimoId = 0; }
    let novasDoAtendente = 0, ultimaFala = '';
    (e.mensagens || []).forEach(m => {
      if (m.id <= atd.ultimoId) return;
      listaAtd.appendChild(msgAtd(m));
      atd.ultimoId = m.id;
      if (m.autor === 'atendente' && m.id > atd.vistoId) { novasDoAtendente++; ultimaFala = (m.nome || 'Atendente') + ': ' + m.texto; }
    });
    esperaAtd();
    cabecalho();
    listaAtd.scrollTop = listaAtd.scrollHeight;
    const vendo = !janela.hidden && atd.modo === 'atendente';
    if (vendo) marcarVisto();
    else if (novasDoAtendente) avisarNova(ultimaFala);
    if (!e.aberto) { pararTimer(); }
  }

  function marcarVisto() {
    atd.vistoId = Math.max(atd.vistoId, atd.ultimoId);
    try { sessionStorage.setItem(CHAVE_VISTO, String(atd.vistoId)); } catch (e) {}
    selo.hidden = true; selo.textContent = '';
  }

  function avisarNova(texto) {
    const n = (parseInt(selo.textContent, 10) || 0) + 1;
    selo.textContent = n; selo.hidden = false;
    mostrarBalaoAtd('Nova mensagem 💬', texto.length > 90 ? texto.slice(0, 88) + '…' : texto, true);
  }

  async function consultar(inteiro) {
    try {
      const r = await fetch(atd.url + '?depois=' + (inteiro ? 0 : atd.ultimoId), { headers: { Accept: 'application/json' } });
      const e = await r.json();
      if (!e.aberto && !e.id) { atd.estado = null; pararTimer(); return; }
      aplicar(e, inteiro);
    } catch (err) { /* tenta de novo no próximo ciclo */ }
  }

  function pararTimer() { if (atd.timer) clearTimeout(atd.timer); atd.timer = null; }
  function agendar() {
    pararTimer();
    if (!atd.estado || !atd.estado.aberto) return;
    const rapido = !janela.hidden && atd.modo === 'atendente' && !document.hidden;
    atd.timer = setTimeout(async () => { await consultar(false); agendar(); }, rapido ? 3000 : 12000);
  }
  document.addEventListener('visibilitychange', agendar);

  /* abre o modo atendente; sem conversa aberta, prepara um rascunho (página do pedido) */
  function irParaAtendente(textoInicial) {
    abrir();
    if (!atd.estado) {
      atd.rascunho = true;
      listaAtd.innerHTML = '';
      listaAtd.appendChild(msgAtd({ autor: 'sistema', texto: atd.pedido
        ? 'Conte o que você precisa sobre o pedido ' + atd.pedido + '. Um atendente da loja responde aqui mesmo.'
        : 'Conte o que você precisa. Um atendente da loja responde aqui mesmo.' }));
      cabecalho();
    }
    modo('atendente');
    if (textoInicial) { campo.value = textoInicial; }
    setTimeout(() => campo.focus(), 60);
  }

  async function chamarAtendente(resumo, extras) {
    const dados = Object.assign({ assunto: resumo, historico: historico.slice(-10), pedido: atd.pedido }, extras || {});
    const e = await atdPost(atd.abrir, dados);
    if (e.precisa_nome) { cartaoNome(resumo); return false; }
    if (!e.ok) { adicionar('assistente', e.erro || 'Não consegui chamar um atendente agora. Tente de novo em instantes.'); return false; }
    atd.rascunho = false;
    aplicar(e, true);
    modo('atendente');
    return true;
  }

  /* visitante sem conta: só o nome (e um contato, se quiser) para a loja saber com quem fala */
  function cartaoNome(resumo) {
    const el = document.createElement('form');
    el.className = 'silvinha__chamar';
    el.innerHTML = '<strong>Para o atendente saber com quem fala:</strong>'
      + '<input type="text" name="nome" placeholder="Seu nome" autocomplete="name" required maxlength="80">'
      + '<input type="text" name="contato" placeholder="Telefone ou e-mail (opcional)" autocomplete="tel" maxlength="120">'
      + '<button type="submit" class="btn btn--primary btn--sm">Chamar atendente</button>';
    el.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const b = el.querySelector('button'); b.disabled = true; b.textContent = 'Chamando…';
      const ok = await chamarAtendente(resumo, { nome: el.nome.value, contato: el.contato.value });
      if (ok) el.remove(); else { b.disabled = false; b.textContent = 'Chamar atendente'; }
    });
    lista.appendChild(el);
    lista.scrollTop = lista.scrollHeight;
    setTimeout(() => el.nome.focus(), 60);
  }

  function botaoAtendente(resumo) {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'silvinha__btn-atendente';
    b.innerHTML = '<svg width="13" height="13" aria-hidden="true"><use href="#i-usuario"></use></svg> Falar com um atendente';
    b.addEventListener('click', () => { b.remove(); chamarAtendente(resumo); });
    lista.appendChild(b);
    lista.scrollTop = lista.scrollHeight;
  }

  async function enviarAtendente(texto) {
    if (atd.rascunho || !atd.estado || !atd.estado.aberto) {
      // primeira mensagem (página do pedido) já abre a conversa com ela como assunto
      const e = await atdPost(atd.abrir, { assunto: texto.slice(0, 200), mensagem: texto, pedido: atd.pedido });
      if (e.precisa_nome) { modo('silvinha'); cartaoNome(texto); return; }
      if (!e.ok) { listaAtd.appendChild(msgAtd({ autor: 'sistema', texto: e.erro || 'Não foi possível enviar agora.' })); return; }
      atd.rascunho = false;
      aplicar(e, true); agendar();
      return;
    }
    listaAtd.appendChild(msgAtd({ autor: 'cliente', texto }));
    listaAtd.scrollTop = listaAtd.scrollHeight;
    const r = await atdPost(atd.enviar, { texto });
    if (!r.ok) listaAtd.appendChild(msgAtd({ autor: 'sistema', texto: r.erro || 'Não foi possível enviar agora.' }));
    else atd.ultimoId = Math.max(atd.ultimoId, r.id);   // não duplica quando a consulta trouxer de volta
    agendar();
  }

  raiz.querySelector('[data-atd-voltar]').addEventListener('click', () => modo('silvinha'));
  raiz.querySelector('[data-atd-encerrar]').addEventListener('click', async () => {
    if (!confirm('Encerrar o atendimento?')) return;
    await atdPost(atd.encerrar, {});
    atd.estado = null; pararTimer();
    listaAtd.appendChild(msgAtd({ autor: 'sistema', texto: 'Atendimento encerrado. Obrigado pelo contato!' }));
    setTimeout(() => modo('silvinha'), 1400);
  });
  const fechar2 = raiz.querySelector('[data-silvinha-fechar-2]');
  fechar2.addEventListener('click', () => { fecharJanela(); agendar(); });
  fechar.addEventListener('click', () => agendar());
  raiz.querySelector('[data-atd-pedir]').addEventListener('click', () => {
    if (atd.estado && atd.estado.aberto) { modo('atendente'); return; }
    // na página do pedido a pessoa já sabe o assunto: vai direto
    if (atd.pedido) { irParaAtendente(); return; }
    // nas outras, a Silvinha pergunta a situação antes de encaminhar
    perguntar('Quero falar com um atendente.');
  });
  botao.addEventListener('click', () => {
    if (!janela.hidden && atd.estado && atd.estado.aberto && atd.modo === 'atendente') marcarVisto();
    if (!janela.hidden && atd.estado && atd.estado.aberto && !selo.hidden) modo('atendente');
    agendar();
  });

  /* balão animado: depois da compra ela apresenta o atendimento; também avisa resposta nova */
  const balaoAtd = raiz.querySelector('[data-atd-convite]');
  function mostrarBalaoAtd(titulo, texto, resposta) {
    if (!balaoAtd || !janela.hidden) return;
    if (convite) { convite.hidden = true; raiz.classList.remove('mostra-convite'); }
    balaoAtd.querySelector('[data-atd-convite-titulo]').textContent = titulo;
    balaoAtd.querySelector('[data-atd-convite-texto]').textContent = texto;
    balaoAtd.dataset.resposta = resposta ? '1' : '';
    balaoAtd.hidden = false;
    requestAnimationFrame(() => raiz.classList.add('mostra-convite'));
  }
  function esconderBalaoAtd() {
    if (!balaoAtd || balaoAtd.hidden) return;
    raiz.classList.remove('mostra-convite');
    setTimeout(() => { balaoAtd.hidden = true; }, 300);
  }
  if (balaoAtd) {
    balaoAtd.querySelectorAll('[data-atd-convite-abrir]').forEach(b => b.addEventListener('click', () => {
      esconderBalaoAtd();
      if (atd.estado && atd.estado.aberto) { abrir(); modo('atendente'); } else irParaAtendente();
    }));
    balaoAtd.querySelector('[data-atd-convite-fechar]').addEventListener('click', () => {
      esconderBalaoAtd();
      if (atd.pedido) marcarDia('atd_balao_' + atd.pedido);
    });
  }

  /* links e botões da página (pedido, frete a combinar) que chamam o atendente */
  document.addEventListener('click', (e) => {
    const link = e.target.closest && e.target.closest('[data-chamar-atendente]');
    if (!link) return;
    e.preventDefault();
    esconderBalaoAtd();
    if (atd.estado && atd.estado.aberto) { abrir(); modo('atendente'); if (link.dataset.chamarAtendente) campo.value = link.dataset.chamarAtendente; return; }
    if (atd.pedido) irParaAtendente(link.dataset.chamarAtendente || '');
    else perguntar(link.dataset.chamarAtendente || 'Quero falar com um atendente.');
  });

  // conversa já aberta (de outra página, ou criada pela loja para combinar o frete)?
  if (raiz.dataset.atdAtivo || logado) {
    consultar(true).then(() => {
      if (atd.estado && atd.estado.aberto) {
        agendar();
        if (atd.ultimoId > atd.vistoId && atd.estado.mensagens.some(m => m.autor === 'atendente' && m.id > atd.vistoId)) {
          selo.textContent = '•'; selo.hidden = false;
        }
      }
      // página do pedido feito, sem conversa: o balão apresenta o atendimento
      if (raiz.dataset.pedidoFeito && !(atd.estado && atd.estado.aberto) && lerDia('atd_balao_' + atd.pedido) !== hoje) {
        const frete = raiz.dataset.freteCombinar;
        setTimeout(() => mostrarBalaoAtd(
          'Pedido feito! 🎉',
          frete ? 'O frete para ' + frete + ' é combinado com um atendente da loja aqui no chat.'
                : 'Precisa de algo? Um atendente da loja fala com você aqui mesmo, pelo chat.'), 1600);
      } else if (raiz.dataset.pedidoFeito && atd.estado && atd.estado.aberto && atd.estado.pedido === atd.pedido) {
        setTimeout(() => mostrarBalaoAtd('Atendimento do pedido', 'A loja abriu uma conversa sobre o seu pedido. Toque para ver.'), 1600);
      }
    });
  }

  let ocupado = false;
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (atd.modo === 'atendente') {
      const texto = campo.value.trim();
      if (!texto) return;
      campo.value = '';
      enviarAtendente(texto);
      return;
    }
    const pergunta = campo.value.trim();
    if (!pergunta || ocupado) return;
    ocupado = true;
    campo.value = '';
    adicionar('usuario', pergunta);
    const espera = adicionar('assistente', '', true);

    try {
      const r = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() },
        body: JSON.stringify({ pergunta, historico: historico.slice(-8), produto }),
      });
      const dados = await r.json().catch(() => ({}));
      const texto = dados.texto || dados.erro || 'Não consegui responder agora. Tente de novo em instantes.';
      espera.classList.remove('is-pensando');
      espera.innerHTML = render(texto);
      historico.push({ papel: 'usuario', texto: pergunta }, { papel: 'assistente', texto });
      guardar();
      if (dados.produtos && dados.produtos.length) cartoesProdutos(dados.produtos);
      if (dados.acao && dados.acao.tipo === 'comprar') cartaoCompra(dados.acao);
      if (dados.acao && dados.acao.tipo === 'atendente') setTimeout(() => chamarAtendente(dados.acao.resumo), 700);
      else if (dados.oferecer_atendente) botaoAtendente(pergunta);
    } catch (err) {
      espera.classList.remove('is-pensando');
      espera.textContent = 'Sem conexão agora. Tente de novo em instantes.';
    } finally {
      ocupado = false;
      lista.scrollTop = lista.scrollHeight;
      campo.focus();
    }
  });
})();
