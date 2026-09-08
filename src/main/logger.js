'use strict';

const fs = require('fs');
const path = require('path');
const { app } = require('electron');

/**
 * Logger simples que escreve no console (como antes) e tambem num arquivo em
 * disco, com rotacao de um arquivo so.
 *
 * Por que isso existe: a telinha roda o app por dias sem ninguem olhando o
 * terminal. Se algo der errado (collector falhando toda hora, crash do
 * renderer), o unico jeito de descobrir depois era reabrir o app com terminal
 * visivel e esperar o problema acontecer de novo. Com log em arquivo da pra
 * simplesmente abrir `app.log`.
 *
 * Rotacao: quando o arquivo passa de MAX_LOG_BYTES, vira `app.log.1` e comeca
 * um `app.log` novo. So um nivel de historico -- e log de HUD, nao auditoria.
 */

const LOG_DIR = path.join(app.getPath('userData'), 'logs');
const LOG_FILE = path.join(LOG_DIR, 'app.log');
const MAX_LOG_BYTES = 2 * 1024 * 1024;

let stream = null;
/** Se a escrita em disco falhar (permissao, disco cheio), desiste em vez de tentar a cada linha. */
let fileLoggingDisabled = false;

function ensureStream() {
  if (stream || fileLoggingDisabled) {
    return stream;
  }

  try {
    fs.mkdirSync(LOG_DIR, { recursive: true });
    rotateIfNeeded();
    stream = fs.createWriteStream(LOG_FILE, { flags: 'a' });
    stream.on('error', () => {
      fileLoggingDisabled = true;
      stream = null;
    });
  } catch {
    fileLoggingDisabled = true;
  }

  return stream;
}

function rotateIfNeeded() {
  try {
    const stat = fs.statSync(LOG_FILE);
    if (stat.size > MAX_LOG_BYTES) {
      const rotated = path.join(LOG_DIR, 'app.log.1');
      fs.rmSync(rotated, { force: true });
      fs.renameSync(LOG_FILE, rotated);
    }
  } catch {
    // Arquivo ainda nao existe -- nada para rotacionar.
  }
}

function stringify(value) {
  if (typeof value === 'string') {
    return value;
  }
  if (value instanceof Error) {
    return value.stack || value.message;
  }
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

function writeLine(level, args) {
  const s = ensureStream();
  if (!s) {
    return;
  }
  const line = `[${new Date().toISOString()}] [${level}] ${args.map(stringify).join(' ')}`;
  s.write(line + '\n');
}

const logger = {
  log(...args) {
    console.log(...args);
    writeLine('info', args);
  },
  warn(...args) {
    console.warn(...args);
    writeLine('warn', args);
  },
  error(...args) {
    console.error(...args);
    writeLine('error', args);
  },
  /** Caminho do arquivo de log atual, util para mensagens de diagnostico. */
  get filePath() {
    return LOG_FILE;
  }
};

module.exports = { logger };
