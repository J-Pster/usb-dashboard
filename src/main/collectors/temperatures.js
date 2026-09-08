'use strict';

const { INTERVALS, TEMPERATURES } = require('../config');

const FETCH_TIMEOUT_MS = 3000;

/**
 * Collector de temperaturas via LibreHardwareMonitor.
 *
 * O Windows nao expoe sensores de placa-mae/CPU/SSD sem software de terceiro
 * (ver comentario em `system.js`). O LibreHardwareMonitor, rodando com
 * "Options > Remote Web Server > Run" ligado, publica um JSON local em
 * `http://localhost:8085/data.json` com a arvore inteira de sensores da
 * maquina -- e o que lemos aqui.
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

    const bySensorId = new Map();
    indexTemperatureSensors(tree, bySensorId);

    const values = TEMPERATURES.SENSORS.map(({ id }) => bySensorId.get(id)).filter((value) =>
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

async function fetchSensorTree() {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
  try {
    const response = await fetch(TEMPERATURES.LHM_URL, { signal: controller.signal });
    if (!response.ok) {
      throw new Error(`LHM respondeu ${response.status}`);
    }
    return await response.json();
  } finally {
    clearTimeout(timeout);
  }
}

/** Percorre a arvore de sensores do LHM e indexa os de temperatura por `SensorId`. */
function indexTemperatureSensors(node, out) {
  if (!node) {
    return;
  }
  if (node.Type === 'Temperature' && typeof node.SensorId === 'string') {
    const value = Number.parseFloat(node.Value);
    if (Number.isFinite(value)) {
      out.set(node.SensorId, value);
    }
  }
  if (Array.isArray(node.Children)) {
    node.Children.forEach((child) => indexTemperatureSensors(child, out));
  }
}

function round(value) {
  return typeof value === 'number' && Number.isFinite(value) ? Math.round(value * 10) / 10 : null;
}

module.exports = { temperaturesCollector };
