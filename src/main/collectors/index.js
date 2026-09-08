'use strict';

const { systemCollector } = require('./system');
const { gpuCollector } = require('./gpu');
const { temperaturesCollector } = require('./temperatures');
const { claudeUsageCollector } = require('./claude-usage');
const { linearCollector } = require('./linear');
const { wakatimeCollector } = require('./wakatime');
const { sentryCollector } = require('./sentry');

/**
 * Registro de collectors.
 *
 * Para adicionar uma fonte de dados nova (ex.: mensagens do WhatsApp), crie um
 * arquivo nesta pasta exportando um objeto com o contrato abaixo e adicione-o
 * a esta lista. Nada mais precisa mudar no processo main.
 *
 * Contrato de um collector:
 *   {
 *     id: string,              // identificador unico; e o "source" no IPC
 *     intervalMs: number,      // de quanto em quanto tempo coletar
 *     collect(): Promise<any>  // devolve o payload que vai para o renderer
 *   }
 *
 * Regras:
 * - `collect()` nunca deve lancar para erros esperados; devolva um payload com
 *   `available: false` para que a UI mostre "N/A" em vez de sumir com o widget.
 * - Excecoes inesperadas sao capturadas pelo runner e viram `{ error }`.
 */
const collectors = [
  systemCollector,
  gpuCollector,
  temperaturesCollector,
  claudeUsageCollector,
  linearCollector,
  wakatimeCollector,
  sentryCollector
];

module.exports = { collectors };
