'use strict';

/**
 * Widget de temperatura media do computador. Alimentado pelo collector
 * `hardware` (LibreHardwareMonitor via HTTP local -- ver
 * `src/main/collectors/hardware.js`), que faz a media de varios sensores
 * (CPU, GPU, placa-mae, VRM, SSDs).
 *
 * Duas caixas lado a lado (atual + pico) -- mesmo formato do `.sentry-stat`,
 * sem a grade de sensores individuais que tinha antes (nao cabia sem cortar
 * na telinha pequena).
 */
(function () {
  const { utils } = window.Dashboard;

  let currentStat;
  let peakStat;

  window.Dashboard.registerWidget({
    id: 'temperatures',
    title: 'TEMPERATURA',
    source: 'hardware',
    accent: '#c45a8a',
    staleAfterMs: 20000,
    icon:
      '<svg viewBox="0 0 24 24" fill="none"><path d="M10.8 4.2a1.7 1.7 0 0 1 3.4 0v8.9a4.1 4.1 0 1 1-3.4 0V4.2Z" fill="#fff" stroke="#1c1a17" stroke-width="1.3"/>' +
      '<circle cx="12.5" cy="17.6" r="2.4" fill="#c45a8a" stroke="#1c1a17" stroke-width="1.1"/>' +
      '<line x1="12.5" y1="7" x2="12.5" y2="14" stroke="#c45a8a" stroke-width="1.6" stroke-linecap="round"/></svg>',

    mount(body, ui) {
      body.classList.add('temp-body');

      const statsRow = ui.el('div', 'temp-stats');
      currentStat = createStat(ui, 'ATUAL');
      peakStat = createStat(ui, 'PICO');
      statsRow.appendChild(currentStat.el);
      statsRow.appendChild(peakStat.el);

      body.appendChild(statsRow);
    },

    update(data, ctx) {
      const temperature = (data && data.temperature) || {};

      if (!temperature.available) {
        currentStat.set(utils.NA);
        peakStat.set(utils.NA);
        ctx.setNote(temperature.reason || '');
        ctx.setLevel('ok');
        return;
      }

      ctx.setNote('');
      currentStat.set(formatDegrees(temperature.average));
      peakStat.set(formatDegrees(temperature.max));

      // GPU hot spot e afins rodam naturalmente mais quentes que CPU/RAM sob
      // carga sem ser alarmante -- limiares mais altos que o padrao (75/90)
      // pra nao piscar critico a toa.
      ctx.setLevel(utils.levelFor(temperature.max, 80, 95));
    }
  });

  function formatDegrees(value) {
    return Number.isFinite(value) ? `${Math.round(value)}°` : utils.NA;
  }

  function createStat(ui, label) {
    const el = ui.el('div', 'temp-stat');
    const value = ui.el('div', 'temp-stat__value', utils.NA);
    el.appendChild(value);
    el.appendChild(ui.el('div', 'temp-stat__label', label));

    return {
      el,
      set(text) {
        value.textContent = text;
      }
    };
  }
})();
