'use strict';

const { contextBridge, ipcRenderer } = require('electron');

/**
 * Ponte entre o processo main e o renderer.
 *
 * O renderer roda com contextIsolation ON e nodeIntegration OFF, ou seja: ele
 * NAO enxerga `require`, `fs`, `process` nem o `ipcRenderer` cru. A unica coisa
 * exposta e a API minima abaixo, que so sabe fazer duas coisas: pegar o estado
 * atual e escutar updates.
 *
 * Os nomes dos canais estao duplicados aqui de proposito: este preload roda em
 * sandbox, onde `require` so aceita modulos do Electron -- nao da para importar
 * `../main/channels.js`. MANTENHA EM SINCRONIA com src/main/channels.js.
 */
const CHANNEL_UPDATE = 'dashboard:update';
const CHANNEL_SNAPSHOT = 'dashboard:snapshot';

contextBridge.exposeInMainWorld('dashboardApi', {
  /**
   * Estado atual de todos os collectors, no formato:
   *   { [source]: { source, data, ts } }
   * @returns {Promise<Record<string, {source: string, data: unknown, ts: number}>>}
   */
  getSnapshot: () => ipcRenderer.invoke(CHANNEL_SNAPSHOT),

  /**
   * Escuta updates vindos do main.
   * @param {(update: {source: string, data: unknown, ts: number}) => void} callback
   * @returns {() => void} funcao para cancelar a inscricao
   */
  onUpdate: (callback) => {
    // Repassamos apenas o payload, nunca o objeto `event` do Electron:
    // ele carrega referencias internas que nao devem vazar para o renderer.
    const listener = (_event, update) => callback(update);
    ipcRenderer.on(CHANNEL_UPDATE, listener);
    return () => ipcRenderer.removeListener(CHANNEL_UPDATE, listener);
  }
});
