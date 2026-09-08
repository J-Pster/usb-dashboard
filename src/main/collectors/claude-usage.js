'use strict';

const fs = require('fs/promises');
const { CLAUDE_USAGE_CACHE_PATH, INTERVALS } = require('../config');

/**
 * Collector do uso de limite do Claude/Anthropic.
 *
 * IMPORTANTE: este app NAO autentica na Anthropic e nao faz nenhuma chamada de
 * rede. Ele apenas le um cache local em JSON que outra ferramenta
 * (oh-my-claudecode) mantem atualizado periodicamente em:
 *   ~/.claude/claude-usage-cpe.cache.json
 *
 * Formato esperado:
 * {
 *   "fetchedAt": "2026-08-15T22:23:21+00:00",
 *   "windows": [
 *     { "label": "5-hour window", "percent": 3, "resets_at": "2026-08-16T02:59:59+00:00" },
 *     { "label": "Weekly",        "percent": 1, "resets_at": "2026-08-22T16:59:59+00:00" }
 *   ]
 * }
 *
 * O parse e defensivo: o arquivo pode nao existir, estar sendo reescrito no
 * momento da leitura (JSON truncado) ou vir com campos faltando. Em qualquer
 * desses casos devolvemos algo que a UI consegue renderizar como "N/A".
 */

const claudeUsageCollector = {
  id: 'claudeUsage',
  intervalMs: INTERVALS.claudeUsage,

  async collect() {
    let raw;
    try {
      raw = await fs.readFile(CLAUDE_USAGE_CACHE_PATH, 'utf8');
    } catch (error) {
      return unavailable(
        error.code === 'ENOENT' ? 'cache de uso nao encontrado' : `falha ao ler cache: ${error.code || error.message}`
      );
    }

    let parsed;
    try {
      parsed = JSON.parse(raw);
    } catch (error) {
      // Acontece se pegarmos o arquivo no meio de uma reescrita.
      return unavailable('cache com JSON invalido');
    }

    if (!parsed || typeof parsed !== 'object') {
      return unavailable('cache com formato inesperado');
    }

    const windows = Array.isArray(parsed.windows) ? parsed.windows : [];

    // NUNCA assumimos ordem fixa do array: identificamos cada janela pelo label.
    return {
      available: true,
      fetchedAt: typeof parsed.fetchedAt === 'string' ? parsed.fetchedAt : null,
      fiveHour: normalizeWindow(findWindow(windows, isFiveHourLabel)),
      weekly: normalizeWindow(findWindow(windows, isWeeklyLabel))
    };
  }
};

function findWindow(windows, matcher) {
  return windows.find((w) => w && typeof w.label === 'string' && matcher(w.label.toLowerCase())) || null;
}

function isFiveHourLabel(label) {
  return label.includes('5-hour') || label.includes('5 hour') || label.includes('5h');
}

function isWeeklyLabel(label) {
  return label.includes('week');
}

/** Converte uma janela crua do cache no formato estavel que a UI consome. */
function normalizeWindow(win) {
  if (!win) {
    return null;
  }

  const percent = Number(win.percent);

  return {
    label: typeof win.label === 'string' ? win.label : null,
    percent: Number.isFinite(percent) ? percent : null,
    resetsAt: typeof win.resets_at === 'string' ? win.resets_at : null
  };
}

function unavailable(reason) {
  return { available: false, reason, fetchedAt: null, fiveHour: null, weekly: null };
}

module.exports = { claudeUsageCollector };
