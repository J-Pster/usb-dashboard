'use strict';

/** Widget de uso de RAM. Alimentado pelo mesmo collector `hardware` do CPU. */
(function () {
  const { utils } = window.Dashboard;

  let value;
  let bar;
  let footer;

  window.Dashboard.registerWidget({
    id: 'memory',
    title: 'RAM',
    source: 'hardware',
    accent: '#4a90c4',
    icon:
      '<svg viewBox="0 0 24 24" fill="none"><rect x="3" y="8" width="18" height="9" rx="1.2" fill="#4a90c4" stroke="#1c1a17" stroke-width="1.4"/>' +
      '<rect x="6" y="5.2" width="1.8" height="3" fill="#1c1a17"/><rect x="10" y="5.2" width="1.8" height="3" fill="#1c1a17"/>' +
      '<rect x="14" y="5.2" width="1.8" height="3" fill="#1c1a17"/><rect x="3" y="14.5" width="18" height="2.5" fill="#e8c34a" stroke="#1c1a17" stroke-width="0.8"/></svg>',

    mount(body, ui) {
      value = ui.createBigValue('%');
      bar = ui.createBar();
      footer = ui.el('div', 'widget__footer', utils.NA);

      // Numero grande na esquerda, barra+detalhe na direita -- ver comentario
      // identico em cpu.js.
      body.classList.add('widget__body--split');
      const left = ui.el('div', 'widget__split-left');
      const right = ui.el('div', 'widget__split-right');
      left.appendChild(value.el);
      right.appendChild(bar.el);
      right.appendChild(footer);
      body.appendChild(left);
      body.appendChild(right);
    },

    update(data, ctx) {
      const memory = (data && data.memory) || {};

      value.set(utils.formatPercent(memory.percent));
      bar.set(memory.percent);
      ctx.setLevel(utils.levelFor(memory.percent, 80, 92));

      footer.textContent = `${utils.formatGB(memory.usedBytes)} / ${utils.formatGB(
        memory.totalBytes
      )} GB`;
    }
  });
})();
