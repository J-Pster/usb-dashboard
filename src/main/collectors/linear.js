'use strict';

const fs = require('fs/promises');
const https = require('https');
const { INTERVALS, LINEAR_API_KEY_ENV, LOCAL_CONFIG_PATH } = require('../config');

/**
 * Collector de tarefas do Linear atribuidas ao usuario.
 *
 * Unico collector que faz chamada de rede de verdade (todos os outros so lem
 * sensores locais ou um cache em disco) -- ver comentario em `config.js` sobre
 * como a API key e resolvida sem nunca ficar hardcoded/commitada.
 *
 * Devolve os totais por coluna do board (abertas = Todo, em progresso = In
 * Progress, em teste = Ready for Testing + In Review), so do time em
 * `linearTeamName` (config.local.json, opcional) e
 * so issues atribuidas a mim, mais uma lista curta (`issues`, top
 * ISSUE_LIST_LIMIT por prioridade) pra o widget mostrar tickets de verdade em
 * vez de so um numero -- a pagina do Linear tem a tela toda pra ela sozinha,
 * um numero grande flutuando no meio ficava vazio.
 */

const LINEAR_API_URL = 'https://api.linear.app/graphql';
const REQUEST_TIMEOUT_MS = 8000;
/** A lista de tickets so mostra essas colunas -- nunca Ready for Testing/In Review/Backlog/etc. */
const LIST_COLUMN_NAMES = ['Todo', 'In Progress', 'Next'];

/**
 * Filtro de time opcional: `linearTeamName` em config.local.json. Com ele, so
 * conta issues desse time (outros times atribuidos a mim ficam fora); sem ele,
 * conta todas as issues atribuidas a mim. O nome vai como variavel GraphQL,
 * nunca interpolado no texto da query.
 */
function buildQuery(withTeam) {
  return `
  query DashboardAssignedIssues${withTeam ? '($teamName: String!)' : ''} {
    viewer {
      assignedIssues(
        first: 50
        filter: {
          state: { type: { nin: ["completed", "canceled"] } }${withTeam ? '\n          team: { name: { eq: $teamName } }' : ''}
        }
      ) {
        nodes {
          identifier
          title
          priority
          state { type name }
        }
      }
    }
  }
`;
}

const linearCollector = {
  id: 'linear',
  intervalMs: INTERVALS.linear,

  async collect() {
    const apiKey = await resolveApiKey();
    if (!apiKey) {
      // Sem chave configurada: mostra dado de exemplo em vez de "indisponivel",
      // pra dar pra ver o card funcionando (layout, cores, nivel de alerta,
      // lista de tickets) antes de configurar uma chave de verdade. Erros de
      // rede/API key invalida (chave PRESENTE mas quebrada) continuam caindo
      // em `unavailable()` mais abaixo -- so a AUSENCIA de chave vira mock.
      return mockData();
    }

    let payload;
    try {
      payload = await queryLinear(apiKey, await resolveTeamName());
    } catch (error) {
      return unavailable(String(error && error.message ? error.message : error));
    }

    if (payload.errors && payload.errors.length > 0) {
      const message = payload.errors[0] && payload.errors[0].message;
      return unavailable(message ? `Linear: ${message}` : 'Linear devolveu erro');
    }

    const nodes = payload && payload.data && payload.data.viewer && Array.isArray(payload.data.viewer.assignedIssues?.nodes)
      ? payload.data.viewer.assignedIssues.nodes
      : null;

    if (!nodes) {
      return unavailable('resposta do Linear em formato inesperado');
    }

    const byColumn = (name) => nodes.filter((n) => n && n.state && n.state.name === name).length;

    return {
      available: true,
      // "Abertas" = soma das 3 colunas em LIST_COLUMN_NAMES (Todo + In
      // Progress + Next) -- tem que bater com o total de tickets que aparece
      // na lista abaixo, que usa esse mesmo filtro. "Em progresso" = so a
      // coluna In Progress (destaque de uma das 3, nao um total a parte).
      // "Em teste" = soma de Ready for Testing + In Review (revisao de
      // codigo e teste manual contam como a mesma etapa pro dashboard).
      total: LIST_COLUMN_NAMES.reduce((sum, name) => sum + byColumn(name), 0),
      inProgress: byColumn('In Progress'),
      pending: byColumn('Ready for Testing') + byColumn('In Review'),
      issues: topIssues(nodes.filter((n) => n && n.state && LIST_COLUMN_NAMES.includes(n.state.name))),
      mock: false
    };
  }
};

/**
 * TODAS as issues das colunas em `LIST_COLUMN_NAMES` (Todo + In Progress +
 * Next somadas, sem corte), mais urgentes primeiro. Prioridade do Linear:
 * 1 Urgente, 2 Alta, 3 Media, 4 Baixa, 0 Sem prioridade -- 0 teoricamente e
 * "menor" que 1 mas na pratica significa "ninguem classificou", entao ela vai
 * pro fim da lista, nao pro topo.
 */
function topIssues(nodes) {
  const rank = (priority) => (priority === 0 || !Number.isFinite(priority) ? 99 : priority);

  return nodes
    .slice()
    .sort((a, b) => rank(a.priority) - rank(b.priority))
    .map((n) => ({
      identifier: typeof n.identifier === 'string' ? n.identifier : '?',
      title: typeof n.title === 'string' ? n.title : '(sem titulo)',
      priority: Number.isFinite(n.priority) ? n.priority : 0,
      stateType: n.state && typeof n.state.type === 'string' ? n.state.type : null,
      // Nome de verdade da coluna no board do Linear (ex: "Todo", "In Progress",
      // "Backlog") -- vem como o time configurou, nao e uma string fixa nossa.
      stateName: n.state && typeof n.state.name === 'string' ? n.state.name : '?'
    }));
}

/** Le `linearTeamName` de config.local.json; null se ausente. Nunca lanca. */
async function resolveTeamName() {
  try {
    const parsed = JSON.parse(await fs.readFile(LOCAL_CONFIG_PATH, 'utf8'));
    const name = parsed && typeof parsed.linearTeamName === 'string' ? parsed.linearTeamName.trim() : '';
    return name || null;
  } catch {
    return null;
  }
}

/** Le a API key da env var primeiro, depois de config.local.json. Nunca lanca. */
async function resolveApiKey() {
  const fromEnv = process.env[LINEAR_API_KEY_ENV];
  if (typeof fromEnv === 'string' && fromEnv.trim()) {
    return fromEnv.trim();
  }

  try {
    const raw = await fs.readFile(LOCAL_CONFIG_PATH, 'utf8');
    const parsed = JSON.parse(raw);
    const key = parsed && typeof parsed.linearApiKey === 'string' ? parsed.linearApiKey.trim() : '';
    return key || null;
  } catch {
    // Arquivo nao existe ou JSON invalido -- tratado como "sem chave configurada".
    return null;
  }
}

function queryLinear(apiKey, teamName) {
  return new Promise((resolve, reject) => {
    const body = JSON.stringify(
      teamName ? { query: buildQuery(true), variables: { teamName } } : { query: buildQuery(false) }
    );

    const req = https.request(
      LINEAR_API_URL,
      {
        method: 'POST',
        headers: {
          Authorization: apiKey,
          'Content-Type': 'application/json',
          'Content-Length': Buffer.byteLength(body)
        },
        timeout: REQUEST_TIMEOUT_MS
      },
      (res) => {
        let data = '';
        res.on('data', (chunk) => {
          data += chunk;
        });
        res.on('end', () => {
          if (res.statusCode === 401 || res.statusCode === 403) {
            reject(new Error('API key do Linear invalida ou sem permissao'));
            return;
          }
          if (res.statusCode !== 200) {
            reject(new Error(`Linear respondeu HTTP ${res.statusCode}`));
            return;
          }
          try {
            resolve(JSON.parse(data));
          } catch {
            reject(new Error('resposta do Linear nao e JSON valido'));
          }
        });
      }
    );

    req.on('timeout', () => {
      req.destroy(new Error('timeout ao chamar a API do Linear'));
    });
    req.on('error', reject);
    req.end(body);
  });
}

function unavailable(reason) {
  return { available: false, reason, total: null, inProgress: null, pending: null, issues: [], mock: false };
}

/** Numeros e tickets fixos, so pra o widget nao ficar vazio antes de uma chave real ser configurada. */
function mockData() {
  return {
    available: true,
    total: 5,
    inProgress: 2,
    pending: 3,
    mock: true,
    reason: `defina ${LINEAR_API_KEY_ENV} ou linearApiKey em config.local.json para dados reais`,
    issues: [
      { identifier: 'ENG-482', title: 'Corrigir crash ao abrir configuracoes', priority: 1, stateType: 'started', stateName: 'In Progress' },
      { identifier: 'ENG-479', title: 'Atualizar dependencias do backend', priority: 2, stateType: 'unstarted', stateName: 'Todo' },
      { identifier: 'ENG-475', title: 'Revisar fluxo de onboarding', priority: 3, stateType: 'started', stateName: 'In Progress' },
      { identifier: 'ENG-468', title: 'Escrever testes do modulo de pagamentos', priority: 3, stateType: 'unstarted', stateName: 'Todo' },
      { identifier: 'ENG-461', title: 'Melhorar performance da listagem', priority: 4, stateType: 'backlog', stateName: 'Backlog' }
    ]
  };
}

module.exports = { linearCollector };
