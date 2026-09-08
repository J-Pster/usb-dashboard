'use strict';

const si = require('systeminformation');
const { INTERVALS } = require('../config');

/**
 * Collector da contagem de processos.
 *
 * Fica separado do collector de CPU/RAM de proposito: no Windows a enumeracao
 * de processos e uma consulta cara (ordem de centenas de ms), entao ela roda
 * num intervalo bem maior sem segurar as metricas rapidas.
 */
const processesCollector = {
  id: 'processes',
  intervalMs: INTERVALS.processes,

  async collect() {
    const procs = await si.processes();

    return {
      total: numberOrNull(procs.all),
      running: numberOrNull(procs.running),
      sleeping: numberOrNull(procs.sleeping)
    };
  }
};

function numberOrNull(value) {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

module.exports = { processesCollector };
