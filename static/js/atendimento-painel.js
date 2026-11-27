/* Fila de atendimento do painel.
 *
 * Consulta a fila a cada 5 s e a conversa aberta a cada 3 s (polling curto:
 * sem WebSocket, sem serviço extra). Cada consulta também mantém o
 * atendente "online" para os clientes. Cliente novo esperando: um "plim" e
 * o número no título da aba, para quem estiver em outra janela.
 */
(function () {
  const raiz = document.querySelector('[data-atendimento]');
  if (!raiz) return;

  const urlFila = raiz.dataset.fila;
  const base = raiz.dataset.base;            // /painel/atendimento/
  const lista = raiz.querySelector('[data-atd-lista]');
  const painel = raiz.querySelector('[data-atd-conversa]');
  const vazio = painel.innerHTML;
  const tituloOriginal = document.title;
  const selo = document.querySelector('[data-atendimento-selo]');

  let filtro = 'abertas';
  let itens = [];
  let aberto = parseInt(raiz.dataset.aberto, 10) || 0;
  let ultimoId = 0;
  let aguardandoAntes = null;
  let enviando = false;

  const esc = (t) => String(t == null ? '' : t).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const csrf = () => { const m = document.cookie.match(/csrftoken=([^;]+)/); return m ? m[1] : ''; };
  const linkar = (t) => esc(t).replace(/(https?:\/\/[^\s)]+)/g, '<a href="$1" target="_blank" rel="noopener">$1</a>').replace(/\n/g, '<br>');

  async function post(url, dados) {
    const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() }, body: JSON.stringify(dados || {}) });
    return r.json().catch(() => ({}));
  }

  function plim() {
    try {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      [880, 1320].forEach((f, i) => {
        const o = ctx.createOscillator(), g = ctx.createGain();
        o.frequency.value = f; o.type = 'sine';
        g.gain.setValueAtTime(0.0001, ctx.currentTime + i * 0.14);
        g.gain.exponentialRampToValueAtTime(0.18, ctx.currentTime + i * 0.14 + 0.02);
        g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + i * 0.14 + 0.35);
        o.connect(g).connect(ctx.destination); o.start(ctx.currentTime + i * 0.14); o.stop(ctx.currentTime + i * 0.14 + 0.4);
      });
    } catch (e) { /* sem áudio, sem problema */ }
  }

  /* ------------------------------------------------------------ fila */
  raiz.querySelectorAll('[data-filtro]').forEach(b => b.addEventListener('click', () => {
    filtro = b.dataset.filtro;
    raiz.querySelectorAll('[data-filtro]').forEach(x => x.classList.toggle('is-ativo', x === b));
    desenharFila();
  }));

  function desenharFila() {
    const vis = itens.filter(i => filtro === 'encerradas' ? i.status === 'encerrado'
      : filtro === 'minhas' ? (i.meu && i.status !== 'encerrado') : i.status !== 'encerrado');
    if (!vis.length) {
      lista.innerHTML = '<p class="small muted center" style="padding:var(--s-8)">'
        + (filtro === 'encerradas' ? 'Nenhuma conversa encerrada ainda.' : 'Nenhum cliente esperando agora. 🎉') + '</p>';
      return;
    }
    lista.innerHTML = vis.map(i =>
      '<button type="button" class="atd__item' + (i.id === aberto ? ' is-aberto' : '') + ' is-' + i.status + '" data-id="' + i.id + '">'
      + '<span class="atd__item-topo"><strong>' + esc(i.cliente) + '</strong><span class="xs muted">' + esc(i.quando) + '</span></span>'
      + '<span class="atd__item-assunto">' + esc(i.assunto) + '</span>'
      + '<span class="atd__item-pe">'
      + '<span class="badge ' + (i.status === 'aguardando' ? 'badge--red' : i.status === 'em_atendimento' ? 'badge--green' : '') + '">' + esc(i.status_rotulo) + '</span>'
      + (i.pedido ? '<span class="xs muted">Pedido ' + esc(i.pedido) + '</span>' : '')
      + (i.atendente ? '<span class="xs muted">' + esc(i.atendente) + '</span>' : '')
      + '</span></button>'
    ).join('');
  }
  lista.addEventListener('click', (e) => {
    const b = e.target.closest('[data-id]');
    if (b) abrir(parseInt(b.dataset.id, 10));
  });

  async function atualizarFila() {
    try {
      const r = await fetch(urlFila, { headers: { Accept: 'application/json' } });
      if (!r.ok) return;
      const d = await r.json();
      itens = d.itens || [];
      desenharFila();
      if (aguardandoAntes !== null && d.aguardando > aguardandoAntes) plim();
      aguardandoAntes = d.aguardando;
      document.title = (d.aguardando ? '(' + d.aguardando + ') ' : '') + tituloOriginal;
      if (selo) { selo.textContent = d.aguardando; selo.hidden = !d.aguardando; }
    } catch (e) { /* tenta de novo no próximo ciclo */ }
  }

  /* -------------------------------------------------------- conversa */
  async function abrir(id) {
    aberto = id; ultimoId = 0;
    history.replaceState(null, '', base + '?c=' + id);
    painel.innerHTML = '<p class="small muted center" style="padding:var(--s-8)">Abrindo…</p>';
    desenharFila();
    await carregarConversa(true);
  }

  function msgHtml(m) {
    if (m.autor === 'sistema') return '<div class="atd__msg atd__msg--sistema">' + linkar(m.texto) + '</div>';
    const quem = m.autor === 'cliente' ? 'Cliente' : m.autor === 'silvinha' ? 'Silvinha' : (m.nome || 'Atendente') + (m.loja ? ' · ' + m.loja : '');
    return '<div class="atd__msg atd__msg--' + m.autor + '"><span class="atd__msg-quem">' + esc(quem) + ' · ' + esc(m.hora) + '</span>' + linkar(m.texto) + '</div>';
  }

  function montar(d) {
    const c = d.cliente;
    painel.innerHTML =
      '<header class="atd__cab">'
      + '<div><strong>' + esc(c.nome) + '</strong>'
      + '<span class="xs muted">' + [c.email, c.telefone].filter(Boolean).map(esc).join(' · ') + (c.logado ? '' : ' · visitante sem conta') + '</span>'
      + '<span class="xs">' + esc(d.origem) + ' — <em>' + esc(d.assunto) + '</em></span>'
      + (d.pedido ? '<a class="xs" href="' + esc(d.pedido.url) + '">Pedido ' + esc(d.pedido.numero) + ' · ' + esc(d.pedido.status) + ' · R$ ' + esc(d.pedido.total) + ' →</a>' : '')
      + (d.produto ? '<span class="xs muted">Produto: ' + esc(d.produto) + '</span>' : '')
      + '</div>'
      + '<div class="atd__acoes" data-atd-acoes></div>'
      + '</header>'
      + '<div class="atd__msgs" data-atd-msgs></div>'
      + '<form class="atd__form" data-atd-form>'
      + '<textarea rows="2" maxlength="1000" placeholder="Escreva para o cliente… (Enter envia, Shift+Enter quebra a linha)"></textarea>'
      + '<button type="submit" class="btn btn--primary">Enviar</button></form>';
    const form = painel.querySelector('[data-atd-form]');
    const campo = form.querySelector('textarea');
    campo.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); } });
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const texto = campo.value.trim();
      if (!texto || enviando) return;
      enviando = true; campo.value = '';
      const r = await post(base + aberto + '/enviar/', { texto });
      enviando = false;
      if (!r.ok) { campo.value = texto; alert(r.erro || 'Não foi possível enviar.'); return; }
      await carregarConversa(false);
      atualizarFila();
    });
  }

  function acoes(d) {
    const box = painel.querySelector('[data-atd-acoes]');
    if (!box) return;
    const meu = itens.find(i => i.id === d.id);
    let html = '<span class="badge ' + (d.status === 'aguardando' ? 'badge--red' : d.status === 'em_atendimento' ? 'badge--green' : '') + '">' + esc(d.status_rotulo) + '</span>';
    if (d.aberto && !(meu && meu.meu)) html += '<button type="button" class="btn btn--primary btn--sm" data-assumir>' + (d.atendente ? 'Assumir de ' + esc(d.atendente.split(' · ')[0]) : 'Assumir') + '</button>';
    if (d.aberto) html += '<button type="button" class="btn btn--ghost btn--sm" data-encerrar>Encerrar</button>';
    box.innerHTML = html;
    const a = box.querySelector('[data-assumir]');
    if (a) a.addEventListener('click', async () => { await post(base + aberto + '/assumir/'); await carregarConversa(false); atualizarFila(); });
    const f = box.querySelector('[data-encerrar]');
    if (f) f.addEventListener('click', async () => {
      if (!confirm('Encerrar este atendimento? O cliente vê o aviso no chat.')) return;
      await post(base + aberto + '/encerrar/'); await carregarConversa(false); atualizarFila();
    });
    const form = painel.querySelector('[data-atd-form]');
    if (form) form.hidden = !d.aberto;
  }

  async function carregarConversa(inteira) {
    if (!aberto) return;
    const id = aberto;
    try {
      const r = await fetch(base + id + '/?depois=' + (inteira ? 0 : ultimoId), { headers: { Accept: 'application/json' } });
      if (!r.ok || id !== aberto) return;
      const d = await r.json();
      if (inteira || !painel.querySelector('[data-atd-msgs]')) montar(d);
      acoes(d);
      const caixa = painel.querySelector('[data-atd-msgs]');
      const noFim = caixa.scrollHeight - caixa.scrollTop - caixa.clientHeight < 60;
      d.mensagens.forEach(m => { if (m.id > ultimoId) { caixa.insertAdjacentHTML('beforeend', msgHtml(m)); ultimoId = m.id; } });
      if (inteira || noFim) caixa.scrollTop = caixa.scrollHeight;
    } catch (e) { /* próxima rodada */ }
  }

  atualizarFila().then(() => { if (aberto) abrir(aberto); });
  setInterval(atualizarFila, 5000);
  setInterval(() => { if (aberto && !document.hidden) carregarConversa(false); }, 3000);
  if (!aberto) painel.innerHTML = vazio;
})();
