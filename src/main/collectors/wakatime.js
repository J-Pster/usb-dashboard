'use strict';

const fs = require('fs/promises');
const https = require('https');
const { INTERVALS, WAKATIME_CONFIG_PATH } = require('../config');

/**
 * Collector de tempo codando (WakaTime): hoje, ultimos 7 dias, e os projetos
 * mais codados na semana.
 *
 * Le a API key do arquivo de config PADRAO do WakaTime (`~/.wakatime.cfg`,
 * formato INI) -- o mesmo arquivo que o plugin de editor e a extensao do
 * Claude Code ja usam nesta maquina. Nunca escrevemos nele, so lemos.
 *
 * Duas chamadas: o resumo de hoje (`/summaries?range=Today`, obrigatorio --
 * se falhar, o widget inteiro vira "indisponivel") e as estatisticas dos
 * ultimos 7 dias (`/stats/last_7_days`, "bonus": se falhar, so essa parte
 * fica em branco, igual ao padrao de alertas/crons do Sentry).
 */

const TODAY_URL = 'https://wakatime.com/api/v1/users/current/summaries?range=Today';
const LAST_7_DAYS_URL = 'https://wakatime.com/api/v1/users/current/stats/last_7_days';
const REQUEST_TIMEOUT_MS = 8000;
/** Quantos projetos aparecem na grade de "mais codados na semana". */
const PROJECT_LIST_LIMIT = 8;

const wakatimeCollector = {
  id: 'wakatime',
  intervalMs: INTERVALS.wakatime,

  async collect() {
    const apiKey = await readApiKey();
    if (!apiKey) {
      return unavailable(`sem api_key em ${WAKATIME_CONFIG_PATH}`);
    }

    let todayPayload;
    try {
      todayPayload = await queryWakatime(apiKey, TODAY_URL);
    } catch (error) {
      return unavailable(String(error && error.message ? error.message : error));
    }

    // A API devolve um array de dias; com `range=Today` e so 1 elemento.
    const day = todayPayload && Array.isArray(todayPayload.data) ? todayPayload.data[0] : null;
    if (!day || !day.grand_total) {
      return unavailable('resposta do WakaTime em formato inesperado');
    }

    // "Bonus": se essa segunda chamada falhar (rate limit, stats ainda
    // processando etc.), o widget continua com o total de hoje e so a
    // semana/projetos ficam vazios -- nao derruba o card inteiro.
    let week = null;
    try {
      const weekPayload = await queryWakatime(apiKey, LAST_7_DAYS_URL);
      week = weekPayload && weekPayload.data ? weekPayload.data : null;
    } catch {
      week = null;
    }

    return {
      available: true,
      todayHours: Number.isFinite(day.grand_total.total_seconds) ? day.grand_total.total_seconds / 3600 : null,
      // So o numero cru (nao o texto "X hrs Y mins" da API): o widget formata
      // sempre no formato compacto "Xh Ym", pra nunca correr risco de quebrar
      // linha num card pequeno -- ver comentario em `formatHours()` no widget.
      weekHours: week && Number.isFinite(week.total_seconds) ? week.total_seconds / 3600 : null,
      // "pending_update": a Wakatime ainda esta recalculando a semana --
      // nao e erro, so ainda nao tem numero pra mostrar.
      weekPending: Boolean(week && week.status === 'pending_update'),
      projects: topProjects(week && week.projects)
    };
  }
};

/** As `PROJECT_LIST_LIMIT` entradas mais usadas na semana. */
function topProjects(list) {
  if (!Array.isArray(list)) {
    return [];
  }

  return list
    .filter((entry) => entry && typeof entry.name === 'string')
    .slice()
    .sort((a, b) => (b.total_seconds || 0) - (a.total_seconds || 0))
    .slice(0, PROJECT_LIST_LIMIT)
    .map((entry) => ({
      name: entry.name,
      text: typeof entry.text === 'string' ? entry.text : null,
      percent: Number.isFinite(entry.percent) ? Math.round(entry.percent) : null
    }));
}

/** Le e faz parse manual do `~/.wakatime.cfg` (INI simples, sem dependencia externa). Nunca lanca. */
async function readApiKey() {
  let raw;
  try {
    raw = await fs.readFile(WAKATIME_CONFIG_PATH, 'utf8');
  } catch {
    return null;
  }

  // INI bem simples: procura a linha "api_key = ..." dentro (ou fora) de secoes.
  const match = raw.match(/^\s*api_key\s*=\s*(.+?)\s*$/m);
  return match ? match[1].trim() : null;
}

function queryWakatime(apiKey, url) {
  return new Promise((resolve, reject) => {
    const auth = Buffer.from(apiKey).toString('base64');

    const req = https.request(
      url,
      {
        method: 'GET',
        headers: { Authorization: `Basic ${auth}` },
        timeout: REQUEST_TIMEOUT_MS
      },
      (res) => {
        let data = '';
        res.on('data', (chunk) => {
          data += chunk;
        });
        res.on('end', () => {
          if (res.statusCode === 401 || res.statusCode === 403) {
            reject(new Error('API key do WakaTime invalida ou sem permissao'));
            return;
          }
          if (res.statusCode !== 200) {
            reject(new Error(`WakaTime respondeu HTTP ${res.statusCode}`));
            return;
          }
          try {
            resolve(JSON.parse(data));
          } catch {
            reject(new Error('resposta do WakaTime nao e JSON valido'));
          }
        });
      }
    );

    req.on('timeout', () => {
      req.destroy(new Error('timeout ao chamar a API do WakaTime'));
    });
    req.on('error', reject);
    req.end();
  });
}

function unavailable(reason) {
  return {
    available: false,
    reason,
    todayHours: null,
    weekHours: null,
    weekPending: false,
    projects: []
  };
}

module.exports = { wakatimeCollector };
