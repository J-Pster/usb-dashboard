'use strict';

/**
 * Widget de saude do projeto no Sentry (issues/alertas/monitors/feedback).
 * Alimentado pelo collector `sentry`, que spawna o CLI `sentry` ja
 * autenticado nesta maquina (ver `src/main/collectors/sentry.js` -- nenhuma
 * API key gerenciada pelo app).
 *
 * Fica na propria pagina (`page: 'errors'`): 4 estatisticas fixas no topo
 * (issues / alertas / crons / feedback) + uma grade de 2 colunas com as
 * issues nao resolvidas mais recentes abaixo -- mesmo padrao do
 * `.wakatime-projects` (2 colunas cabe o dobro de itens na mesma altura
 * que 1 coluna so precisava).
 */
(function () {
  const { utils } = window.Dashboard;

  let uiRef;
  let stats;
  let listEl;
  let emptyEl;

  window.Dashboard.registerWidget({
    id: 'sentry',
    title: 'SENTRY',
    source: 'sentry',
    page: 'errors',
    span: 2,
    accent: '#8a4a9e',
    // O collector spawna um CLI a cada 2 minutos; 5 minutos parado ja e sinal de travamento.
    staleAfterMs: 300000,
    icon:
      '<svg viewBox="0 0 24 24" fill="none"><path d="M12 2.5 L21.5 19.5 H2.5 Z" fill="#8a4a9e" stroke="#1c1a17" stroke-width="1.4" stroke-linejoin="round"/>' +
      '<line x1="12" y1="9" x2="12" y2="14" stroke="#fff" stroke-width="1.8" stroke-linecap="round"/>' +
      '<circle cx="12" cy="16.8" r="1.1" fill="#fff"/></svg>',

    mount(body, ui) {
      uiRef = ui;
      body.classList.add('sentry-body');

      const statsRow = ui.el('div', 'sentry-stats');
      stats = {
        issues: createStat(ui, 'ISSUES'),
        alerts: createStat(ui, 'ALERTAS'),
        crons: createStat(ui, 'CRONS'),
        feedback: createStat(ui, 'FEEDBACK')
      };
      statsRow.appendChild(stats.issues.el);
      statsRow.appendChild(stats.alerts.el);
      statsRow.appendChild(stats.crons.el);
      statsRow.appendChild(stats.feedback.el);

      listEl = ui.el('div', 'sentry-list');
      emptyEl = ui.el('div', 'sentry-empty', 'nenhuma issue aberta');

      body.appendChild(statsRow);
      body.appendChild(listEl);
      body.appendChild(emptyEl);
    },

    update(data, ctx) {
      if (!data || !data.available) {
        stats.issues.set(utils.NA);
        stats.alerts.set(utils.NA);
        stats.crons.set(utils.NA);
        stats.feedback.set(utils.NA);
        renderList([]);
        emptyEl.hidden = true;
        ctx.setNote((data && data.reason) || 'indisponivel');
        ctx.setLevel('ok');
        return;
      }

      ctx.setNote(data.project ? `${data.org}/${data.project}` : '');

      stats.issues.set(formatMaybeMore(data.issuesTotal, data.issuesMore));
      stats.alerts.set(utils.formatCount(data.alertsTotal));
      stats.crons.set(
        data.cronsFailing > 0 ? `${data.cronsFailing}/${data.cronsTotal}` : utils.formatCount(data.cronsTotal)
      );
      stats.feedback.set(utils.formatCount(data.feedbackTotal));

      const issues = Array.isArray(data.issues) ? data.issues : [];
      renderList(issues);
      emptyEl.hidden = issues.length > 0;

      // Um cron falhando e mais urgente que qualquer contagem de issues --
      // sobrepoe o nivel calculado pelo total de erros.
      const level = data.cronsFailing > 0 ? 'critical' : utils.levelFor(data.issuesTotal, 10, 25);
      ctx.setLevel(level);
    }
  });

  function formatMaybeMore(total, more) {
    const count = utils.formatCount(total);
    return more ? `${count}+` : count;
  }

  function createStat(ui, label) {
    const el = ui.el('div', 'sentry-stat');
    const value = ui.el('div', 'sentry-stat__value', utils.NA);
    el.appendChild(value);
    el.appendChild(ui.el('div', 'sentry-stat__label', label));

    return {
      el,
      set(text) {
        value.textContent = text;
      }
    };
  }

  function renderList(issues) {
    listEl.innerHTML = '';
    issues.forEach((issue) => listEl.appendChild(buildIssueRow(issue)));
  }

  function buildIssueRow(issue) {
    const ui = uiRef;
    const row = ui.el('div', 'sentry-item');

    const main = ui.el('div', 'sentry-item__main');
    main.appendChild(ui.el('div', 'sentry-item__title', issue.title));

    const meta = ui.el('div', 'sentry-item__meta');
    meta.appendChild(ui.el('span', 'sentry-item__id', issue.shortId));
    const level = ui.el('span', `sentry-item__level sentry-item__level--${issue.level}`, issue.level.toUpperCase());
    meta.appendChild(level);
    main.appendChild(meta);

    row.appendChild(main);
    return row;
  }
})();
