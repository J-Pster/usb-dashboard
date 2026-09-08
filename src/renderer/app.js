'use strict';

/**
 * Nucleo do renderer: registro de widgets, montagem do grid e distribuicao dos
 * dados que chegam do processo main.
 *
 * O renderer nao tem acesso a Node. Tudo que ele recebe vem por
 * `window.dashboardApi`, exposta pelo preload via contextBridge.
 *
 * ---------------------------------------------------------------------------
 * COMO ADICIONAR UM WIDGET
 * ---------------------------------------------------------------------------
 * 1. Crie `widgets/meu-widget.js` chamando:
 *
 *      Dashboard.registerWidget({
 *        id: 'meuWidget',        // unico
 *        title: 'MEU WIDGET',    // cabecalho do card
 *        source: 'meuCollector', // id do collector no processo main
 *        span: 1,                // 1 = meia largura, 2 = largura inteira
 *        staleAfterMs: 15000,    // opcional: quando marcar o card como parado
 *        mount(body, ui) { ... },        // monta o DOM uma unica vez
 *        update(data, ctx) { ... }       // recebe cada novo payload
 *      });
 *
 * 2. Inclua o <script> em index.html.
 * 3. Se o dado vier de uma fonte nova, crie tambem o collector em
 *    src/main/collectors/ e registre-o em src/main/collectors/index.js.
 */
(function () {
  /** Definicoes registradas pelos arquivos em widgets/. */
  const definitions = [];
  /** Widgets ja montados no DOM, por id. */
  const instances = new Map();

  const DEFAULT_STALE_AFTER_MS = 15000;
  /** Widget sem `page` definido cai aqui -- e a pagina "principal" original. */
  const DEFAULT_PAGE = 'main';
  /**
   * Quanto tempo cada pagina fica visivel antes de trocar sozinha. A pagina
   * principal (CPU/RAM/GPU/temperatura/Claude) tem mais coisa pra ler, entao
   * fica mais tempo em tela que as outras. Pagina sem entrada aqui usa
   * DEFAULT_PAGE_DURATION_MS.
   */
  const PAGE_DURATIONS_MS = {
    main: 12000,
    tasks: 4000,
    coding: 6000,
    errors: 6000
  };
  const DEFAULT_PAGE_DURATION_MS = 8000;

  /**
   * Tema noturno: a tela fica ligada o dia todo, entao de noite o fundo claro
   * incomoda. Fora dessa janela (>=21h ou <7h), o body ganha a classe
   * `theme-night`, que troca as variaveis de cor em styles.css -- nao muda
   * nenhum layout, so os tons de fundo/borda/texto.
   *
   * DESATIVADO por pedido explicito (a paleta escura atual ficou ruim) --
   * o codigo continua todo aqui pra quando a paleta for refeita, so nao
   * dispara. Reative virando `true` depois de melhorar as cores em
   * `body.theme-night` em styles.css.
   */
  const NIGHT_THEME_ENABLED = false;
  const NIGHT_START_HOUR = 21;
  const NIGHT_END_HOUR = 7;

  // ---------------------------------------------------------------------------
  // Utilidades de formatacao compartilhadas pelos widgets
  // ---------------------------------------------------------------------------
  const utils = {
    /** Placeholder usado sempre que um dado nao esta disponivel. */
    NA: '--',

    /** Bytes -> "12.3 GB" (sempre em GB, que e a unidade util aqui). */
    formatGB(bytes, decimals = 1) {
      if (!Number.isFinite(bytes)) {
        return utils.NA;
      }
      return (bytes / 1024 ** 3).toFixed(decimals);
    },

    /** Numero -> "43" (inteiro) ou "--". */
    formatPercent(value) {
      return Number.isFinite(value) ? String(Math.round(value)) : utils.NA;
    },

    /** Numero -> "1.234" com separador de milhar pt-BR. */
    formatCount(value) {
      return Number.isFinite(value) ? value.toLocaleString('pt-BR') : utils.NA;
    },

    /** ISO -> "23:59" no fuso local. */
    formatClockTime(iso) {
      const date = utils.parseDate(iso);
      if (!date) {
        return utils.NA;
      }
      return date.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
    },

    /** ISO -> "2h 13m" restantes, ou "agora" se ja passou. */
    formatCountdown(iso) {
      const date = utils.parseDate(iso);
      if (!date) {
        return utils.NA;
      }

      let seconds = Math.floor((date.getTime() - Date.now()) / 1000);
      if (seconds <= 0) {
        return 'agora';
      }

      const days = Math.floor(seconds / 86400);
      seconds -= days * 86400;
      const hours = Math.floor(seconds / 3600);
      seconds -= hours * 3600;
      const minutes = Math.floor(seconds / 60);

      if (days > 0) {
        return `${days}d ${hours}h`;
      }
      if (hours > 0) {
        return `${hours}h ${minutes}m`;
      }
      return `${minutes}m`;
    },

    parseDate(iso) {
      if (typeof iso !== 'string' || !iso) {
        return null;
      }
      const date = new Date(iso);
      return Number.isNaN(date.getTime()) ? null : date;
    },

    /** Classifica um percentual em ok / warn / critical (usado para colorir). */
    levelFor(percent, warnAt = 75, criticalAt = 90) {
      if (!Number.isFinite(percent)) {
        return 'ok';
      }
      if (percent >= criticalAt) {
        return 'critical';
      }
      if (percent >= warnAt) {
        return 'warn';
      }
      return 'ok';
    }
  };

  // ---------------------------------------------------------------------------
  // Blocos de UI reutilizaveis
  // ---------------------------------------------------------------------------
  const ui = {
    /** Cria um elemento com classe e texto opcionais. */
    el(tag, className, text) {
      const node = document.createElement(tag);
      if (className) {
        node.className = className;
      }
      if (text !== undefined) {
        node.textContent = text;
      }
      return node;
    },

    /**
     * Barra de progresso horizontal.
     * Devolve `{ el, set(percent) }` para o widget guardar a referencia e so
     * atualizar a largura -- assim a transicao CSS funciona de verdade, em vez
     * de recriar o DOM a cada tick.
     */
    createBar() {
      const el = ui.el('div', 'bar');
      const fill = ui.el('div', 'bar__fill');
      el.appendChild(fill);

      return {
        el,
        set(percent) {
          const clamped = Number.isFinite(percent) ? Math.max(0, Math.min(100, percent)) : 0;
          fill.style.width = `${clamped}%`;
        }
      };
    },

    /**
     * Linha "numero grande + unidade".
     * Devolve `{ el, set(value) }`.
     */
    createBigValue(unit) {
      const el = ui.el('div', 'bigvalue');
      const value = ui.el('span', 'bigvalue__number', utils.NA);
      el.appendChild(value);
      if (unit) {
        el.appendChild(ui.el('span', 'bigvalue__unit', unit));
      }

      return {
        el,
        set(text) {
          value.textContent = text;
        }
      };
    },

    /**
     * Mini-grafico de historico (sparkline em blocos), pra dar senso de
     * tendencia num espaco pequeno. Devolve `{ el, push(percent) }`: cada
     * chamada de `push` entra pela direita e empurra o historico pra esquerda.
     * Pontos ainda nao preenchidos (inicio da vida do widget) ficam como
     * barras baixas e semitransparentes em vez de sumirem, pra nao pular o
     * layout quando o historico ainda esta enchendo.
     */
    createSparkline(pointCount = 24) {
      const el = ui.el('div', 'sparkline');
      const bars = [];
      const values = new Array(pointCount).fill(null);

      for (let i = 0; i < pointCount; i += 1) {
        const bar = ui.el('div', 'sparkline__bar');
        el.appendChild(bar);
        bars.push(bar);
      }

      function render() {
        values.forEach((v, i) => {
          const bar = bars[i];
          if (v == null) {
            bar.style.height = '6%';
            bar.style.opacity = '0.25';
          } else {
            bar.style.height = `${Math.max(6, Math.min(100, v))}%`;
            bar.style.opacity = '1';
          }
        });
      }

      render();

      return {
        el,
        push(value) {
          values.shift();
          values.push(Number.isFinite(value) ? Math.max(0, Math.min(100, value)) : null);
          render();
        }
      };
    }
  };

  // ---------------------------------------------------------------------------
  // API publica para os widgets
  // ---------------------------------------------------------------------------
  const Dashboard = {
    utils,
    ui,
    registerWidget(definition) {
      if (!definition || !definition.id) {
        console.error('[dashboard] widget sem id ignorado', definition);
        return;
      }
      definitions.push(definition);
    }
  };

  window.Dashboard = Dashboard;

  // ---------------------------------------------------------------------------
  // Ciclo de vida
  // ---------------------------------------------------------------------------
  document.addEventListener('DOMContentLoaded', boot);

  /** `{ id -> { pageEl, grid } }`, na ordem em que cada pagina apareceu pela primeira vez. */
  const pages = new Map();

  /** Devolve o grid da pagina, criando a pagina (e seu container) na primeira vez que e pedida. */
  function getPageGrid(pagesRoot, pageId) {
    const existing = pages.get(pageId);
    if (existing) {
      return existing.grid;
    }

    const pageEl = ui.el('section', 'page');
    pageEl.dataset.page = pageId;
    const grid = ui.el('div', 'grid');
    pageEl.appendChild(grid);
    pagesRoot.appendChild(pageEl);

    pages.set(pageId, { pageEl, grid });
    return grid;
  }

  async function boot() {
    const pagesRoot = document.getElementById('pages');
    definitions.forEach((definition) => {
      const pageId = definition.page || DEFAULT_PAGE;
      mountWidget(getPageGrid(pagesRoot, pageId), definition);
    });

    startClock();
    startStalenessWatcher();
    startPageRotation();
    startNightThemeWatcher();

    if (!window.dashboardApi) {
      console.error('[dashboard] preload nao carregou: window.dashboardApi ausente');
      return;
    }

    // Pinta a tela imediatamente com o que o main ja coletou, sem esperar o
    // proximo tick de cada collector.
    try {
      const snapshot = await window.dashboardApi.getSnapshot();
      Object.values(snapshot || {}).forEach(applyUpdate);
    } catch (error) {
      console.error('[dashboard] falha ao buscar snapshot inicial', error);
    }

    window.dashboardApi.onUpdate(applyUpdate);
  }

  function mountWidget(grid, definition) {
    const card = ui.el('section', 'widget');
    card.dataset.widgetId = definition.id;
    if (definition.span === 2) {
      card.classList.add('widget--wide');
    }
    if (definition.accent) {
      card.style.setProperty('--accent', definition.accent);
    }

    const head = ui.el('header', 'widget__head');
    if (definition.icon) {
      // O SVG e definido pelo proprio widget (codigo estatico nosso, nao dado
      // externo), entao inseri-lo via innerHTML aqui e seguro.
      const icon = ui.el('span', 'widget__icon');
      icon.innerHTML = definition.icon;
      head.appendChild(icon);
    }
    head.appendChild(ui.el('h2', 'widget__title', definition.title || definition.id));
    const note = ui.el('span', 'widget__note', '');
    head.appendChild(note);

    const body = ui.el('div', 'widget__body');

    card.appendChild(head);
    card.appendChild(body);
    grid.appendChild(card);

    const instance = { definition, card, body, note, lastTs: 0, lastLevel: 'ok' };

    // `ctx` e o que o widget recebe em cada update: alem do payload, ele pode
    // mexer no nivel de alerta do card e no texto auxiliar do cabecalho.
    instance.ctx = {
      setLevel(level) {
        const normalized = level === 'warn' || level === 'critical' ? level : 'ok';

        // Pulso so no INSTANTE da transicao pra critico (nao a cada update
        // enquanto ja esta critico) -- ver DESIGN.md "Estados de alerta".
        if (normalized === 'critical' && instance.lastLevel !== 'critical') {
          triggerCriticalPulse(head);
        }
        instance.lastLevel = normalized;

        card.classList.remove('is-warn', 'is-critical');
        if (normalized !== 'ok') {
          card.classList.add(`is-${normalized}`);
        }
      },
      setNote(text) {
        note.textContent = text || '';
      }
    };

    if (typeof definition.mount === 'function') {
      definition.mount(body, ui);
    }

    instances.set(definition.id, instance);
  }

  /**
   * Reinicia a animacao de pulso na barra de titulo do card. So chamado no
   * instante em que o card ENTRA em critico (ver `setLevel` em mountWidget).
   */
  function triggerCriticalPulse(headEl) {
    headEl.classList.remove('is-pulse');
    // Forca reflow: sem isso, remover+adicionar a mesma classe no mesmo tick
    // nao reinicia a animacao CSS (o navegador nao "ve" a remocao).
    void headEl.offsetWidth;
    headEl.classList.add('is-pulse');
  }

  /** Distribui um update do main para todos os widgets que escutam aquela fonte. */
  function applyUpdate(update) {
    if (!update || !update.source) {
      return;
    }

    for (const instance of instances.values()) {
      if (instance.definition.source !== update.source) {
        continue;
      }

      instance.lastTs = update.ts || Date.now();
      instance.card.classList.remove('is-stale');

      try {
        instance.definition.update(update.data, instance.ctx);
      } catch (error) {
        console.error(`[dashboard] widget "${instance.definition.id}" falhou ao renderizar`, error);
      }
    }
  }

  /**
   * Marca visualmente os cards cujo dado parou de chegar (collector travado,
   * cache sumiu etc.), para nao ficar mostrando numero velho como se fosse novo.
   */
  function startStalenessWatcher() {
    setInterval(() => {
      const now = Date.now();
      for (const instance of instances.values()) {
        const limit = instance.definition.staleAfterMs || DEFAULT_STALE_AFTER_MS;
        const isStale = instance.lastTs > 0 && now - instance.lastTs > limit;
        instance.card.classList.toggle('is-stale', isStale);
      }
    }, 1000);
  }

  /**
   * Alterna qual pagina fica visivel, de tempos em tempos (duracao por pagina
   * -- ver PAGE_DURATIONS_MS). Todas as paginas continuam recebendo updates
   * dos collectors o tempo todo (os widgets so escondem visualmente) -- ao
   * voltar pra uma pagina, o dado ja esta atual.
   *
   * Controles de teclado (sempre ativos, mesmo com 1 pagina so nao fazem nada
   * util pois nao ha nada pra navegar):
   *   Espaco       - pausa/retoma a rotacao automatica
   *   Seta direita - vai pra proxima pagina e reinicia o cronometro dela
   *   Seta esquerda - vai pra pagina anterior e reinicia o cronometro dela
   *
   * Com 1 pagina so (nenhum widget declarou `page` alem do default), nao ha
   * nada pra rotacionar: mostra a unica pagina e sai sem registrar teclado.
   */
  function startPageRotation() {
    const pageIds = Array.from(pages.keys());
    const dotsEl = document.getElementById('page-dots');
    const pauseIconEl = document.getElementById('page-pause-icon');

    if (pageIds.length <= 1) {
      if (dotsEl) {
        dotsEl.hidden = true;
      }
      const only = pages.get(pageIds[0]);
      if (only) {
        only.pageEl.classList.add('is-active');
      }
      return;
    }

    if (dotsEl) {
      dotsEl.hidden = false;
      dotsEl.innerHTML = '';
      pageIds.forEach(() => dotsEl.appendChild(ui.el('span', 'page-dot')));
    }

    const dots = dotsEl ? Array.from(dotsEl.children) : [];

    let index = 0;
    let paused = false;
    let timer = null;

    function show(i) {
      index = i;
      pageIds.forEach((id, pageIndex) => {
        pages.get(id).pageEl.classList.toggle('is-active', pageIndex === i);
        if (dots[pageIndex]) {
          dots[pageIndex].classList.toggle('is-active', pageIndex === i);
        }
      });
    }

    function durationForCurrentPage() {
      return PAGE_DURATIONS_MS[pageIds[index]] || DEFAULT_PAGE_DURATION_MS;
    }

    /** (Re)inicia a contagem pra pagina atual. Nao faz nada se estiver pausado. */
    function scheduleNext() {
      clearTimeout(timer);
      if (paused) {
        return;
      }
      timer = setTimeout(() => {
        show((index + 1) % pageIds.length);
        scheduleNext();
      }, durationForCurrentPage());
    }

    function goTo(i) {
      show((i + pageIds.length) % pageIds.length);
      // Navegacao manual reinicia o cronometro da pagina nova -- assim voce
      // ganha o tempo cheio pra ler antes de rotacionar de novo sozinho.
      scheduleNext();
    }

    document.addEventListener('keydown', (event) => {
      if (event.code === 'Space') {
        event.preventDefault();
        paused = !paused;
        if (pauseIconEl) {
          pauseIconEl.hidden = !paused;
        }
        if (paused) {
          clearTimeout(timer);
        } else {
          scheduleNext();
        }
        return;
      }

      if (event.code === 'ArrowRight') {
        event.preventDefault();
        goTo(index + 1);
        return;
      }

      if (event.code === 'ArrowLeft') {
        event.preventDefault();
        goTo(index - 1);
        return;
      }

      // Cima/baixo rolam a lista de tarefas do Linear (o unico elemento
      // scrollavel do dashboard) na tecla, sem precisar passar o mouse em
      // cima primeiro -- o scroll "por hover" do Chromium so pega o elemento
      // sob o cursor, o que nao ajuda numa telinha kiosk sem mouse.
      if (event.code === 'ArrowDown' || event.code === 'ArrowUp') {
        const list = document.querySelector('.linear-list');
        if (list) {
          event.preventDefault();
          list.scrollBy({ top: event.code === 'ArrowDown' ? 80 : -80, behavior: 'smooth' });
        }
      }
    });

    show(index);
    scheduleNext();
  }

  /**
   * Liga/desliga `body.theme-night` conforme a hora local do sistema.
   * Checa a cada minuto -- nao precisa de mais frequencia que isso pra uma
   * troca de tema baseada em hora cheia.
   */
  function startNightThemeWatcher() {
    if (!NIGHT_THEME_ENABLED) {
      return;
    }

    function isNightHour() {
      const hour = new Date().getHours();
      return hour >= NIGHT_START_HOUR || hour < NIGHT_END_HOUR;
    }

    function apply() {
      document.body.classList.toggle('theme-night', isNightHour());
    }

    apply();
    setInterval(apply, 60000);
  }

  /** Relogio da barra superior. Puramente local, nao depende do processo main. */
  function startClock() {
    const timeEl = document.getElementById('clock-time');
    const dateEl = document.getElementById('clock-date');

    const tick = () => {
      const now = new Date();
      timeEl.textContent = now.toLocaleTimeString('pt-BR', { hour12: false });
      dateEl.textContent = now.toLocaleDateString('pt-BR', {
        weekday: 'short',
        day: '2-digit',
        month: 'short'
      });
    };

    tick();
    setInterval(tick, 1000);
  }
})();
