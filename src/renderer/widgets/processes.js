'use strict';

/**
 * Widget de contagem de processos.
 * Sem barra: nao existe "100% de processos", entao o numero e o dado.
 */
(function () {
  const { utils } = window.Dashboard;

  let value;
  let footer;

  window.Dashboard.registerWidget({
    id: 'processes',
    title: 'PROCESSOS',
    source: 'processes',
    accent: '#7a8c4a',
    icon:
      '<svg viewBox="0 0 24 24" fill="none"><rect x="3.5" y="9.5" width="12.5" height="9.5" rx="1.2" fill="#5c6b39" stroke="#1c1a17" stroke-width="1.3"/>' +
      '<rect x="8" y="5" width="12.5" height="9.5" rx="1.2" fill="#7a8c4a" stroke="#1c1a17" stroke-width="1.3"/><line x1="8" y1="7.6" x2="20.5" y2="7.6" stroke="#1c1a17" stroke-width="1"/></svg>',
    // O collector roda a cada 5s; so consideramos parado bem depois disso.
    staleAfterMs: 20000,

    mount(body, ui) {
      value = ui.createBigValue('');
      footer = ui.el('div', 'widget__footer', utils.NA);

      // Numero grande na esquerda, detalhe na direita -- ver comentario
      // identico em cpu.js (aqui nao tem barra, so o footer do lado).
      body.classList.add('widget__body--split');
      const left = ui.el('div', 'widget__split-left');
      const right = ui.el('div', 'widget__split-right');
      left.appendChild(value.el);
      right.appendChild(footer);
      body.appendChild(left);
      body.appendChild(right);
    },

    update(data) {
      const total = data && data.total;
      value.set(utils.formatCount(total));

      // No Windows o systeminformation nao classifica running/sleeping (vem 0),
      // entao so mostramos esse detalhe quando ele existe de verdade.
      const parts = [];
      if (data && data.running > 0) {
        parts.push(`${utils.formatCount(data.running)} ativos`);
      }
      if (data && data.sleeping > 0) {
        parts.push(`${utils.formatCount(data.sleeping)} dormindo`);
      }

      footer.textContent = parts.length ? parts.join('  ·  ') : 'em execucao';
    }
  });
})();
