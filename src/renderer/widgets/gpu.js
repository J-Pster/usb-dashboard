'use strict';

/**
 * Widget de uso da GPU (NVIDIA), alimentado pelo collector `hardware`
 * (LibreHardwareMonitor, com `nvidia-smi` como fallback -- ver
 * `src/main/collectors/hardware.js`). Se nenhuma das duas fontes tiver dado,
 * o widget mostra "--" e o motivo no cabecalho, em vez de sumir.
 */
(function () {
  const { utils } = window.Dashboard;

  let value;
  let bar;
  let footer;

  window.Dashboard.registerWidget({
    id: 'gpu',
    title: 'GPU',
    source: 'hardware',
    accent: '#e8593f',
    icon:
      '<svg viewBox="0 0 24 24" fill="none"><rect x="2" y="6" width="20" height="12" rx="1.5" fill="#e8593f" stroke="#1c1a17" stroke-width="1.4"/>' +
      '<circle cx="15.5" cy="12" r="3.6" fill="#fff" stroke="#1c1a17" stroke-width="1.1"/><line x1="15.5" y1="9.2" x2="15.5" y2="14.8" stroke="#1c1a17" stroke-width="1"/>' +
      '<line x1="12.7" y1="12" x2="18.3" y2="12" stroke="#1c1a17" stroke-width="1"/>' +
      '<rect x="4.5" y="8.6" width="1.6" height="6.8" fill="rgba(0,0,0,.22)"/><rect x="7" y="8.6" width="1.6" height="6.8" fill="rgba(0,0,0,.22)"/></svg>',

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
      const gpu = (data && data.gpu) || {};

      if (!gpu.available) {
        value.set(utils.NA);
        bar.set(0);
        footer.textContent = 'indisponivel';
        ctx.setNote(gpu.reason || '');
        ctx.setLevel('ok');
        return;
      }

      ctx.setNote('');
      value.set(utils.formatPercent(gpu.percent));
      bar.set(gpu.percent);
      ctx.setLevel(utils.levelFor(gpu.percent));

      const parts = [`VRAM ${utils.formatGB(gpu.memUsedBytes)} / ${utils.formatGB(gpu.memTotalBytes)} GB`];
      if (Number.isFinite(gpu.temperature)) {
        parts.push(`${Math.round(gpu.temperature)} C`);
      }
      footer.textContent = parts.join('  ·  ');
    }
  });
})();
