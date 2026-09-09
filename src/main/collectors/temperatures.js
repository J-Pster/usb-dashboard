'use strict';

const { INTERVALS, LHM } = require('../config');
const { fetchSensorTree, indexSensorsByType } = require('./lhm-client');

/**
 * Collector de temperaturas via LibreHardwareMonitor.
 *
 * O Windows nao expoe sensores de placa-mae/CPU/SSD sem software de terceiro
 * (ver comentario em `config.js`). O LibreHardwareMonitor, rodando com
 * "Options > Remote Web Server > Run" ligado, publica um JSON local com a
 * arvore inteira de sensores da maquina -- e o que lemos aqui.
 *
 * Se o LHM nao estiver rodando (app fechado, servidor desligado), o fetch
 * falha e devolvemos `{ available: false }`, igual ao padrao do collector de
 * GPU quando o `nvidia-smi` nao existe.
 */
const temperaturesCollector = {
  id: 'temperatures',
  intervalMs: INTERVALS.temperatures,

  async collect() {
    let tree;
    try {
      tree = await fetchSensorTree();
    } catch (error) {
      return {
        available: false,
        reason: 'LibreHardwareMonitor indisponivel (Options > Remote Web Server > Run)'
      };
    }

    const bySensorId = indexSensorsByType(tree, 'Temperature');

    const values = LHM.TEMPERATURE_SENSORS.map(({ id }) => bySensorId.get(id)).filter((value) =>
      Number.isFinite(value)
    );

    if (!values.length) {
      return { available: false, reason: 'nenhum sensor de temperatura encontrado' };
    }

    const average = round(values.reduce((sum, v) => sum + v, 0) / values.length);
    const max = round(Math.max(...values));

    return { available: true, average, max };
  }
};

function round(value) {
  return typeof value === 'number' && Number.isFinite(value) ? Math.round(value * 10) / 10 : null;
}

module.exports = { temperaturesCollector };
