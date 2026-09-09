'use strict';

/** Widget de uso total da CPU. Alimentado pelo collector `hardware`. */
(function () {
  const { utils } = window.Dashboard;

  let value;
  let bar;
  let footer;

  window.Dashboard.registerWidget({
    id: 'cpu',
    title: 'CPU',
    source: 'hardware',
    accent: '#e8a33d',
    icon:
      '<svg viewBox="0 0 24 24" fill="none"><rect x="6" y="6" width="12" height="12" rx="1.5" fill="#e8a33d" stroke="#1c1a17" stroke-width="1.4"/><rect x="9.2" y="9.2" width="5.6" height="5.6" rx="1" fill="#fff" stroke="#1c1a17" stroke-width="1.1"/>' +
      '<line x1="9" y1="1.8" x2="9" y2="6" stroke="#1c1a17" stroke-width="1.6"/><line x1="15" y1="1.8" x2="15" y2="6" stroke="#1c1a17" stroke-width="1.6"/>' +
      '<line x1="9" y1="18" x2="9" y2="22.2" stroke="#1c1a17" stroke-width="1.6"/><line x1="15" y1="18" x2="15" y2="22.2" stroke="#1c1a17" stroke-width="1.6"/>' +
      '<line x1="1.8" y1="9" x2="6" y2="9" stroke="#1c1a17" stroke-width="1.6"/><line x1="1.8" y1="15" x2="6" y2="15" stroke="#1c1a17" stroke-width="1.6"/>' +
      '<line x1="18" y1="9" x2="22.2" y2="9" stroke="#1c1a17" stroke-width="1.6"/><line x1="18" y1="15" x2="22.2" y2="15" stroke="#1c1a17" stroke-width="1.6"/></svg>',

    mount(body, ui) {
      value = ui.createBigValue('%');
      bar = ui.createBar();
      footer = ui.el('div', 'widget__footer', utils.NA);

      // Numero grande na esquerda, barra+detalhe empilhados na direita: a
      // tela e mais larga que alta, entao usar as duas colunas la de espaco
      // horizontal deixa tudo maior do que empilhar tudo numa coluna so.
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
      const cpu = (data && data.cpu) || {};

      value.set(utils.formatPercent(cpu.percent));
      bar.set(cpu.percent);
      ctx.setLevel(utils.levelFor(cpu.percent));

      const parts = [];
      parts.push(Number.isFinite(cpu.cores) ? `${cpu.cores} threads` : utils.NA);
      // Muitas placas-mae de desktop nao expoem sensor de temperatura via WMI
      // sem software do fabricante instalado -- nesse caso `temperature` vem
      // null e so omitimos o dado, sem mostrar "--°C" que pareceria erro.
      if (Number.isFinite(cpu.temperature)) {
        parts.push(`${Math.round(cpu.temperature)}°C`);
      }
      footer.textContent = parts.join('  ·  ');
    }
  });
})();
