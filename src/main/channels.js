'use strict';

/**
 * Nomes dos canais IPC usados entre main e preload.
 *
 * Esta e a fonte da verdade dos nomes de canal. O preload roda em sandbox e nao
 * consegue importar este arquivo, entao ele repete as mesmas strings -- se voce
 * mudar algo aqui, atualize tambem src/preload/preload.js.
 *
 * O renderer NUNCA ve estes nomes: ele so enxerga a API do contextBridge.
 */
const CHANNELS = {
  /** main -> renderer: um payload novo de algum collector. */
  UPDATE: 'dashboard:update',
  /** renderer -> main (invoke): pega o ultimo valor conhecido de cada collector. */
  SNAPSHOT: 'dashboard:snapshot'
};

module.exports = { CHANNELS };
