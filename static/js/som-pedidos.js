/* Som de pedido novo no painel (pedido de 29/12/2026).
 *
 * A cada 15 s pergunta ao servidor se entrou pedido pago desde a última
 * vez. Entrou: toca o som, mostra o aviso, põe "(1) Novo pedido" no título
 * da aba e atualiza o número do sino. Funciona em qualquer tela do painel,
 * com a aba aberta (mesmo em segundo plano).
 *
 * O navegador só deixa tocar som depois do primeiro clique na página; por
 * isso o botão "Som" no topo: ele liga/desliga e já toca um exemplo.
 */
(function () {
  'use strict';
  const raiz = document.querySelector('[data-som-pedidos]');
  if (!raiz) return;

  const url = raiz.dataset.url;
  const botao = raiz.querySelector('[data-som-botao]');
  const rotulo = raiz.querySelector('[data-som-rotulo]');
  const CHAVE = 'agrocampo.somPedidos';
  let ultimo = 0;
  let inicio = true;
  let novos = 0;
  let ctx = null;
  const tituloOriginal = document.title;

  const ligado = () => localStorage.getItem(CHAVE) !== 'off';

  function audio() {
    if (!ctx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      ctx = new AC();
    }
    if (ctx.state === 'suspended') ctx.resume();
    return ctx;
  }

  // "caixa registradora": três notas subindo, duas vezes — diferente do
  // "plim" do atendimento, para a loja saber que é venda
  function tocar() {
    const c = audio();
    if (!c) return;
    const notas = [784, 988, 1319, 0, 784, 988, 1319];
    notas.forEach((f, i) => {
      if (!f) return;
      const t = c.currentTime + i * 0.13;
      const o = c.createOscillator(), g = c.createGain();
      o.type = 'triangle'; o.frequency.value = f;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.35, t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.3);
      o.connect(g).connect(c.destination); o.start(t); o.stop(t + 0.32);
    });
  }

  function desenhar() {
    botao.setAttribute('aria-pressed', ligado() ? 'true' : 'false');
    botao.classList.toggle('is-off', !ligado());
    rotulo.textContent = ligado() ? 'Som ligado' : 'Som desligado';
  }

  botao.addEventListener('click', () => {
    localStorage.setItem(CHAVE, ligado() ? 'off' : 'on');
    desenhar();
    if (ligado()) tocar();
  });
  // qualquer clique destrava o áudio para os próximos avisos
  document.addEventListener('pointerdown', () => { if (ligado()) audio(); }, { once: true });

  function avisar(itens) {
    novos += itens.length;
    document.title = '(' + novos + ') Novo pedido — ' + tituloOriginal;
    if (ligado()) tocar();
    itens.forEach((n) => window.agroToast && window.agroToast('🛒 ' + n.titulo + ': ' + n.mensagem, 'success'));
    const selo = document.querySelector('[data-notif-selo]');
    if (selo) { selo.hidden = false; selo.textContent = (parseInt(selo.textContent, 10) || 0) + itens.length; }
  }

  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) { novos = 0; document.title = tituloOriginal; }
  });

  async function consultar() {
    try {
      const r = await fetch(url + (inicio ? '?inicio=1' : '?depois=' + ultimo), { headers: { 'X-Requested-With': 'XMLHttpRequest' } });
      if (!r.ok) return;
      const d = await r.json();
      if (d.novos && d.novos.length) avisar(d.novos);
      if (d.ultimo) ultimo = Math.max(ultimo, d.ultimo);
      inicio = false;
    } catch (e) { /* sem rede agora; tenta de novo no próximo ciclo */ }
  }

  desenhar();
  consultar();   // a 1ª consulta só marca o ponto de partida
  setInterval(consultar, 15000);
})();
