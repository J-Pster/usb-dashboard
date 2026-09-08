'use strict';

/**
 * Widget de limite de uso do Claude/Anthropic.
 *
 * Mostra as duas janelas do plano: a de 5 horas e a semanal. O dado vem do
 * collector `claudeUsage`, que so LE o cache local mantido pelo oh-my-claudecode
 * (nenhuma chamada de rede acontece aqui).
 *
 * Ocupa a largura inteira (span 2) porque sao duas linhas de informacao.
 */
(function () {
  const { utils } = window.Dashboard;

  /** Ultimo payload recebido, guardado para atualizar o countdown a cada segundo. */
  let lastData = null;
  let rows;

  window.Dashboard.registerWidget({
    id: 'claudeUsage',
    title: 'CLAUDE',
    source: 'claudeUsage',
    span: 2,
    accent: '#6f5b9e',
    icon:
      '<svg viewBox="0 0 24 24" fill="none"><path d="M12 2.5 L14.3 9.7 L21.5 12 L14.3 14.3 L12 21.5 L9.7 14.3 L2.5 12 L9.7 9.7 Z" fill="#6f5b9e" stroke="#1c1a17" stroke-width="1.3" stroke-linejoin="round"/></svg>',
    // O cache e atualizado a cada varios minutos; 3 minutos sem update ja e sinal
    // de que a ferramenta que mantem o arquivo parou.
    staleAfterMs: 180000,

    mount(body, ui) {
      rows = {
        fiveHour: createRow(ui, '5 HORAS'),
        weekly: createRow(ui, 'SEMANAL')
      };

      body.classList.add('usage');
      body.appendChild(rows.fiveHour.el);
      body.appendChild(rows.weekly.el);

      // O `resets_at` e um horario fixo: quem muda e o "faltam Xh". Como o
      // collector so envia dados a cada 30s, o countdown se atualiza sozinho aqui.
      setInterval(refreshCountdowns, 1000);
    },

    update(data, ctx) {
      lastData = data;

      if (!data || !data.available) {
        rows.fiveHour.clear();
        rows.weekly.clear();
        ctx.setNote((data && data.reason) || 'indisponivel');
        ctx.setLevel('ok');
        return;
      }

      ctx.setNote(fetchedNote(data.fetchedAt));
      rows.fiveHour.set(data.fiveHour);
      rows.weekly.set(data.weekly);

      // O card inteiro alerta pelo pior dos dois percentuais.
      const worst = Math.max(percentOf(data.fiveHour), percentOf(data.weekly));
      ctx.setLevel(utils.levelFor(worst, 70, 90));
    }
  });

  function createRow(ui, label) {
    const el = ui.el('div', 'usage__row');

    const labelEl = ui.el('span', 'usage__label', label);
    const valueEl = ui.el('span', 'usage__value', utils.NA);
    const bar = ui.createBar();
    const resetEl = ui.el('span', 'usage__reset', utils.NA);

    el.appendChild(labelEl);
    el.appendChild(valueEl);
    el.appendChild(bar.el);
    el.appendChild(resetEl);

    let resetsAt = null;

    return {
      el,
      set(win) {
        if (!win) {
          this.clear();
          return;
        }

        resetsAt = win.resetsAt;
        valueEl.textContent = `${utils.formatPercent(win.percent)}%`;
        bar.set(win.percent);
        resetEl.textContent = formatReset(resetsAt);
      },
      clear() {
        resetsAt = null;
        valueEl.textContent = `${utils.NA}%`;
        bar.set(0);
        resetEl.textContent = utils.NA;
      },
      refreshReset() {
        if (resetsAt) {
          resetEl.textContent = formatReset(resetsAt);
        }
      }
    };
  }

  function refreshCountdowns() {
    if (!lastData || !lastData.available) {
      return;
    }
    rows.fiveHour.refreshReset();
    rows.weekly.refreshReset();
  }

  /** "reset 23:59  ·  em 4h 12m" */
  function formatReset(iso) {
    const clock = utils.formatClockTime(iso);
    if (clock === utils.NA) {
      return utils.NA;
    }
    return `reset ${clock}  ·  em ${utils.formatCountdown(iso)}`;
  }

  /** Idade do cache, mostrada no cabecalho do card. */
  function fetchedNote(iso) {
    const date = utils.parseDate(iso);
    if (!date) {
      return '';
    }

    const minutes = Math.floor((Date.now() - date.getTime()) / 60000);
    if (minutes < 1) {
      return 'agora';
    }
    if (minutes < 60) {
      return `ha ${minutes} min`;
    }
    return `ha ${Math.floor(minutes / 60)} h`;
  }

  function percentOf(win) {
    return win && Number.isFinite(win.percent) ? win.percent : 0;
  }
})();
