'use strict';

/**
 * Widget de tarefas atribuidas no Linear. Alimentado pelo collector `linear`,
 * que e o unico que faz chamada de rede de verdade (ver `src/main/collectors/linear.js`
 * pra configurar a API key).
 *
 * Fica na propria pagina (`page: 'tasks'`): a pagina principal (CPU/RAM/GPU/
 * temperatura/Claude) ja estava no limite confortavel de widgets, entao isso
 * roda numa segunda tela que alterna automaticamente com a primeira.
 *
 * Layout proprio (nao reaproveita `createBigValue`/`.widget__footer`): a
 * pagina inteira e so esse card, entao um numero grande sozinho no meio
 * ficava com muito espaco vazio. Em vez disso: uma linha de 3 estatisticas
 * (total / em progresso / pendentes) + uma lista dos tickets mais urgentes,
 * com um icone de prioridade tipo "barras crescentes" (mesma linguagem visual
 * de blocos do resto do tema).
 */
(function () {
  const { utils } = window.Dashboard;

  let uiRef;
  let stats;
  let listEl;
  let emptyEl;

  window.Dashboard.registerWidget({
    id: 'linear',
    title: 'LINEAR',
    source: 'linear',
    page: 'tasks',
    span: 2,
    accent: '#2f9e8f',
    // O collector roda a cada 2 minutos; 4 minutos sem update ja e sinal de
    // que algo travou (rede, processo main etc).
    staleAfterMs: 240000,
    icon:
      '<svg viewBox="0 0 24 24" fill="none"><rect x="4" y="3" width="16" height="18" rx="1.5" fill="#2f9e8f" stroke="#1c1a17" stroke-width="1.4"/>' +
      '<path d="M7.5 9 L10 11.5 L16.5 5" stroke="#fff" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="none"/>' +
      '<line x1="7.5" y1="15" x2="16.5" y2="15" stroke="#fff" stroke-width="1.6" stroke-linecap="round"/>' +
      '<line x1="7.5" y1="18" x2="13.5" y2="18" stroke="#fff" stroke-width="1.6" stroke-linecap="round"/></svg>',

    mount(body, ui) {
      uiRef = ui;
      // As 3 estatisticas ficam fixas no topo (nao centralizadas) e a lista
      // ocupa todo o resto da altura -- ver `.linear-body` em styles.css.
      body.classList.add('linear-body');

      const statsRow = ui.el('div', 'linear-stats');
      stats = {
        total: createStat(ui, 'ABERTAS'),
        inProgress: createStat(ui, 'EM PROGRESSO'),
        pending: createStat(ui, 'EM TESTE')
      };
      statsRow.appendChild(stats.total.el);
      statsRow.appendChild(stats.inProgress.el);
      statsRow.appendChild(stats.pending.el);

      listEl = ui.el('div', 'linear-list');
      emptyEl = ui.el('div', 'linear-empty', 'nada atribuido no momento');

      body.appendChild(statsRow);
      body.appendChild(listEl);
      body.appendChild(emptyEl);
    },

    update(data, ctx) {
      if (!data || !data.available) {
        stats.total.set(utils.NA);
        stats.inProgress.set(utils.NA);
        stats.pending.set(utils.NA);
        renderList([]);
        emptyEl.hidden = true;
        ctx.setNote((data && data.reason) || 'indisponivel');
        ctx.setLevel('ok');
        return;
      }

      ctx.setNote(data.mock ? 'dado de exemplo' : '');
      stats.total.set(utils.formatCount(data.total));
      stats.inProgress.set(utils.formatCount(data.inProgress));
      stats.pending.set(utils.formatCount(data.pending));

      const issues = Array.isArray(data.issues) ? data.issues : [];
      renderList(issues);
      emptyEl.hidden = issues.length > 0;

      // Cor do card fica sempre fixa (accent teal), nunca muda com o nivel --
      // e o jeito de identificar de relance em que pagina a gente esta, um
      // pisca-pisca vermelho por causa de volume de tarefas atrapalha isso.
      ctx.setLevel('ok');
    }
  });

  function createStat(ui, label) {
    const el = ui.el('div', 'linear-stat');
    const value = ui.el('div', 'linear-stat__value', utils.NA);
    el.appendChild(value);
    el.appendChild(ui.el('div', 'linear-stat__label', label));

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

  /**
   * Cada ticket vira 2 linhas: titulo grande em cima, id + coluna do board
   * embaixo. Uma linha so (com tudo espremido) nao cabia texto grande o
   * bastante pra ler numa tela de ~5x4cm.
   */
  function buildIssueRow(issue) {
    const ui = uiRef;
    const row = ui.el('div', 'linear-item');

    const priority = buildPriorityIcon(ui, issue.priority);

    const main = ui.el('div', 'linear-item__main');
    main.appendChild(ui.el('div', 'linear-item__title', issue.title));

    const meta = ui.el('div', 'linear-item__meta');
    meta.appendChild(ui.el('span', 'linear-item__id', issue.identifier));
    meta.appendChild(ui.el('span', 'linear-item__state', issue.stateName || '?'));
    main.appendChild(meta);

    row.appendChild(priority);
    row.appendChild(main);

    return row;
  }

  /**
   * Icone padrao do Linear: Urgente vira um quadrado laranja com "!" (nao
   * barra), as outras 3 (Alta/Media/Baixa/Sem prioridade) continuam como
   * barras crescentes -- mais barra preenchida = mais prioridade.
   */
  function buildPriorityIcon(ui, priority) {
    if (priority === 1) {
      return ui.el('div', 'linear-item__priority linear-item__priority--urgent', '!');
    }

    const filledBars = priority > 0 ? 5 - priority : 0;
    const el = ui.el('div', 'linear-item__priority');
    for (let i = 0; i < 4; i += 1) {
      const bar = ui.el('span', 'linear-item__priority-bar');
      if (i < filledBars) {
        bar.classList.add('is-filled');
      }
      el.appendChild(bar);
    }
    return el;
  }
})();
