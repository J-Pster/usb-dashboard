'use strict';

const fs = require('fs/promises');
const { execFile } = require('child_process');
const { INTERVALS, LOCAL_CONFIG_PATH, SENTRY_DEFAULT_ORG, SENTRY_DEFAULT_PROJECT } = require('../config');

/**
 * Collector de saude do projeto no Sentry: issues (erros) nao resolvidos,
 * alertas configurados, cron monitors e feedback de usuario.
 *
 * Diferente do Linear, NAO gerenciamos nenhuma API key aqui. O collector
 * spawna o CLI `sentry` (oficial, instalado via npm global), que ja esta
 * autenticado nesta maquina (sessao OAuth propria, com auto-refresh, em
 * `~/.sentry/cli.db`) -- mesma ideia do collector de GPU chamando
 * `nvidia-smi`: um binario local ja configurado, sem segredo pra guardar do
 * nosso lado.
 *
 * Org/projeto tem default fixo (ver `config.js`), sobrescrevivel via
 * `sentryOrg`/`sentryProject` em `config.local.json`.
 */

const CLI_TIMEOUT_MS = 15000;
/**
 * Slugs do Sentry sao sempre minusculas/numeros/hifen (mesma regra do
 * Linear/GitHub) -- validamos org/projeto contra isso antes de usa-los no
 * comando do CLI. Existe por causa do `shell: true` abaixo: sem essa
 * validacao, um `config.local.json` malicioso poderia injetar argumentos de
 * shell. Como e sempre o mesmo valor (nao dado de usuario em tempo real),
 * validar uma vez aqui fecha o risco de vez.
 */
const SLUG_PATTERN = /^[a-z0-9][a-z0-9-]{0,63}$/i;
/** Quantas issues sao buscadas pra contar o total (aproximado -- ver comentario abaixo). */
const ISSUE_FETCH_LIMIT = 50;
/** Quantas issues aparecem na lista do widget. */
/** Lista em grade de 2 colunas -- cabe o dobro na mesma altura que 1 coluna. */
const ISSUE_LIST_LIMIT = 6;

const sentryCollector = {
  id: 'sentry',
  intervalMs: INTERVALS.sentry,

  async collect() {
    const org = await resolveConfigValue('sentryOrg', SENTRY_DEFAULT_ORG);
    const project = await resolveConfigValue('sentryProject', SENTRY_DEFAULT_PROJECT);
    if (!org || !project) {
      return unavailable('configure sentryOrg e sentryProject em config.local.json');
    }
    const target = `${org}/${project}`;

    let issuesPayload;
    try {
      issuesPayload = await runSentryJson([
        'issue',
        'list',
        target,
        '--json',
        '--query',
        'is:unresolved',
        '--limit',
        String(ISSUE_FETCH_LIMIT),
        '--fields',
        'shortId,title,level,permalink'
      ]);
    } catch (error) {
      return unavailable(sentryErrorReason(error));
    }

    const rawIssues = issuesPayload && Array.isArray(issuesPayload.data) ? issuesPayload.data : [];

    // As secoes abaixo sao "bonus": se uma falhar (endpoint mudou, plano nao
    // suporta, etc.), o widget continua mostrando o resto -- so essa
    // contagem especifica vira null ("--" na tela), igual ao padrao de
    // temperatura da CPU.
    const [alertsTotal, crons, feedbackTotal] = await Promise.all([
      countIssueAlertRules(org, project),
      summarizeMonitors(org, project),
      countUserFeedback(org, project)
    ]);

    return {
      available: true,
      org,
      project,
      issuesTotal: rawIssues.length,
      // O CLI so devolve `hasMore`, nao um total exato -- ISSUE_FETCH_LIMIT
      // e o teto que tratamos como "total" (aproximado quando ha muito mais
      // que isso, mas suficiente pra um indicador de saude na telinha).
      issuesMore: Boolean(issuesPayload.hasMore),
      issues: rawIssues.slice(0, ISSUE_LIST_LIMIT).map((issue) => ({
        shortId: typeof issue.shortId === 'string' ? issue.shortId : '?',
        title: typeof issue.title === 'string' ? issue.title : '(sem titulo)',
        level: typeof issue.level === 'string' ? issue.level : 'error'
      })),
      alertsTotal,
      cronsTotal: crons ? crons.total : null,
      cronsFailing: crons ? crons.failing : null,
      feedbackTotal
    };
  }
};

/** Regras de alerta de issue configuradas no projeto (`.../rules/`). */
async function countIssueAlertRules(org, project) {
  try {
    const data = await runSentryJson(['api', `/api/0/projects/${org}/${project}/rules/`]);
    return Array.isArray(data) ? data.length : null;
  } catch {
    return null;
  }
}

/**
 * Cron monitors do projeto. `status` documentado inclui variacoes como
 * "ok"/"active"/"disabled" (saudavel) vs "error"/"missed_checkin"/"timeout"
 * (problema) -- tratamos qualquer coisa fora da lista saudavel como
 * "falhando", entao um status novo/desconhecido some do lado seguro (conta
 * como problema em vez de ser ignorado silenciosamente).
 */
async function summarizeMonitors(org, project) {
  try {
    const data = await runSentryJson(['api', `/api/0/organizations/${org}/monitors/?project=${project}`]);
    if (!Array.isArray(data)) {
      return null;
    }
    const healthy = new Set(['ok', 'active', 'disabled']);
    const failing = data.filter((m) => m && typeof m.status === 'string' && !healthy.has(m.status)).length;
    return { total: data.length, failing };
  } catch {
    return null;
  }
}

/** Feedback de usuario reportado no projeto. */
async function countUserFeedback(org, project) {
  try {
    const data = await runSentryJson(['api', `/api/0/organizations/${org}/user-feedback/?project=${project}`]);
    return Array.isArray(data) ? data.length : null;
  } catch {
    return null;
  }
}

/**
 * Le `sentryOrg`/`sentryProject` de config.local.json; usa o default se o
 * arquivo/campo nao existir OU se o valor nao parecer um slug valido (ver
 * SLUG_PATTERN) -- nunca deixamos um valor fora do formato esperado chegar
 * no comando do CLI.
 */
async function resolveConfigValue(key, fallback) {
  try {
    const raw = await fs.readFile(LOCAL_CONFIG_PATH, 'utf8');
    const parsed = JSON.parse(raw);
    const value = parsed && typeof parsed[key] === 'string' ? parsed[key].trim() : '';
    return value && SLUG_PATTERN.test(value) ? value : fallback;
  } catch {
    return fallback;
  }
}

/**
 * Roda o CLI e faz parse do stdout como JSON.
 *
 * `shell: true` e NECESSARIO aqui: o CLI `sentry` e instalado via npm
 * global, entao o binario de verdade e um shim `.cmd`/`.ps1` (nao um `.exe`
 * solto como o `nvidia-smi` do collector de GPU) -- o Node se recusa a
 * spawnar `.cmd`/`.bat` sem `shell: true` (erro EINVAL, protecao de
 * seguranca desde a correcao da CVE-2024-27980). Como `shell: true` nao
 * escapa os argumentos sozinho, todo argumento que chega aqui e sempre
 * literal fixo (nomes de comando, flags, JSON de query) OU ja validado
 * contra SLUG_PATTERN (org/projeto) -- nunca dado externo bruto.
 */
function runSentryJson(args) {
  return new Promise((resolve, reject) => {
    execFile(
      'sentry',
      args,
      { timeout: CLI_TIMEOUT_MS, windowsHide: true, maxBuffer: 10 * 1024 * 1024, shell: true },
      (error, stdout) => {
        if (error) {
          reject(error);
          return;
        }
        try {
          resolve(JSON.parse(stdout));
        } catch {
          reject(new Error('saida do sentry cli nao e JSON valido'));
        }
      }
    );
  });
}

function sentryErrorReason(error) {
  const message = String(error && error.message ? error.message : error);
  // cmd.exe devolve essa mensagem (em ingles ou portugues, dependendo do
  // idioma do Windows) quando o CLI nao existe/nao esta no PATH -- normaliza
  // pra uma dica acionavel em vez do erro cru do shell.
  if (/not recognized|nao e reconhecido|comando nao encontrado/i.test(message)) {
    return 'CLI "sentry" nao encontrado (instale com "npm install -g sentry")';
  }
  return message;
}

function unavailable(reason) {
  return {
    available: false,
    reason,
    org: null,
    project: null,
    issuesTotal: null,
    issuesMore: false,
    issues: [],
    alertsTotal: null,
    cronsTotal: null,
    cronsFailing: null,
    feedbackTotal: null
  };
}

module.exports = { sentryCollector };
