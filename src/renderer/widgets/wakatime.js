'use strict';

/**
 * Widget de tempo codando (WakaTime). Alimentado pelo collector `wakatime`,
 * que le a API key do `~/.wakatime.cfg` -- nao pede nada novo pra configurar
 * nesta maquina.
 *
 * Fica na propria pagina (`page: 'coding'`): hoje e ultimos 7 dias lado a
 * lado no topo (a tela e mais larga que alta, entao horizontal > empilhado)
 * e uma grade de 2 colunas com os projetos mais codados na semana, ocupando
 * todo o resto da altura -- mesmo padrao do widget do Linear/Sentry.
 */
(function () {
  const { utils } = window.Dashboard;

  let uiRef;
  let hero;
  let week;
  let projectsGrid;
  let emptyEl;

  window.Dashboard.registerWidget({
    id: 'wakatime',
    title: 'WAKATIME',
    source: 'wakatime',
    page: 'coding',
    span: 2,
    accent: '#3f7f5f',
    // O collector roda a cada 2 minutos; 4 minutos parado ja e sinal de algo travado.
    staleAfterMs: 240000,
    icon:
      '<svg viewBox="0 0 24 24" fill="none"><circle cx="12" cy="12" r="9.5" fill="#3f7f5f" stroke="#1c1a17" stroke-width="1.4"/>' +
      '<line x1="12" y1="12" x2="12" y2="6.5" stroke="#fff" stroke-width="1.8" stroke-linecap="round"/>' +
      '<line x1="12" y1="12" x2="16" y2="14.5" stroke="#fff" stroke-width="1.8" stroke-linecap="round"/></svg>',

    mount(body, ui) {
      uiRef = ui;
      body.classList.add('wakatime-body');

      // Mesma classe pros dois: hoje e ultimos 7 dias tem o mesmo peso
      // visual agora, lado a lado (nao mais um destaque grande + um menor).
      hero = createStatBox(ui, 'HOJE', 'wakatime-stat');
      week = createStatBox(ui, 'ULTIMOS 7 DIAS', 'wakatime-stat');

      const statsRow = ui.el('div', 'wakatime-stats');
      statsRow.appendChild(hero.el);
      statsRow.appendChild(week.el);

      const projectsTitle = ui.el('div', 'wakatime-projects-title', 'PROJETOS MAIS CODADOS (7 DIAS)');
      projectsGrid = ui.el('div', 'wakatime-projects');
      emptyEl = ui.el('div', 'wakatime-empty', 'sem dados na semana');

      body.appendChild(statsRow);
      body.appendChild(projectsTitle);
      body.appendChild(projectsGrid);
      body.appendChild(emptyEl);
    },

    update(data, ctx) {
      if (!data || !data.available) {
        hero.set(utils.NA);
        week.set(utils.NA);
        renderProjects([]);
        ctx.setNote((data && data.reason) || 'indisponivel');
        ctx.setLevel('ok');
        return;
      }

      ctx.setNote('');
      hero.set(formatHours(data.todayHours));
      week.set(data.weekPending ? 'processando' : formatHours(data.weekHours));
      renderProjects(data.projects);
      ctx.setLevel('ok');
    }
  });

  function createStatBox(ui, label, className) {
    const el = ui.el('div', className);
    const value = ui.el('div', `${className}__value`, utils.NA);
    el.appendChild(value);
    el.appendChild(ui.el('div', `${className}__label`, label));

    return {
      el,
      set(text) {
        value.textContent = text;
      }
    };
  }

  /**
   * "Xh Ym" -- NUNCA o texto longo que a API devolve ("54 hrs 25 mins"). Num
   * card pequeno, esse texto longo quebra linha (ja aconteceu no total da
   * semana, que costuma ter 2 digitos de hora) -- o formato compacto sempre
   * cabe numa linha so, seja "12m" ou "168h 0m".
   */
  function formatHours(hours) {
    if (!Number.isFinite(hours)) {
      return utils.NA;
    }
    const totalMinutes = Math.round(hours * 60);
    const h = Math.floor(totalMinutes / 60);
    const m = totalMinutes % 60;
    return h > 0 ? `${h}h ${m}m` : `${m}m`;
  }

  function renderProjects(list) {
    const ui = uiRef;
    projectsGrid.innerHTML = '';

    if (!Array.isArray(list) || list.length === 0) {
      projectsGrid.hidden = true;
      emptyEl.hidden = false;
      return;
    }

    projectsGrid.hidden = false;
    emptyEl.hidden = true;

    list.forEach((entry) => {
      const row = ui.el('div', 'wakatime-project');
      row.appendChild(ui.el('span', 'wakatime-project__name', entry.name));
      row.appendChild(
        ui.el('span', 'wakatime-project__percent', Number.isFinite(entry.percent) ? `${entry.percent}%` : utils.NA)
      );
      projectsGrid.appendChild(row);
    });
  }
})();
