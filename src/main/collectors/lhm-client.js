'use strict';

const { LHM } = require('../config');

const FETCH_TIMEOUT_MS = 3000;

/**
 * Cliente compartilhado do servidor web local do LibreHardwareMonitor.
 * Usado pelo collector de CPU (`system.js`, leitura de carga) e pelo de
 * temperaturas (`temperatures.js`) -- os dois so precisam da arvore de
 * sensores crua, cada um filtra o `Type` que interessa.
 */
async function fetchSensorTree() {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
  try {
    const response = await fetch(LHM.URL, { signal: controller.signal });
    if (!response.ok) {
      throw new Error(`LHM respondeu ${response.status}`);
    }
    return await response.json();
  } finally {
    clearTimeout(timeout);
  }
}

/** Percorre a arvore de sensores do LHM e indexa os de um `Type` (Temperature, Load, ...) por `SensorId`. */
function indexSensorsByType(tree, type) {
  const out = new Map();

  (function walk(node) {
    if (!node) {
      return;
    }
    if (node.Type === type && typeof node.SensorId === 'string') {
      const value = Number.parseFloat(node.Value);
      if (Number.isFinite(value)) {
        out.set(node.SensorId, value);
      }
    }
    if (Array.isArray(node.Children)) {
      node.Children.forEach(walk);
    }
  })(tree);

  return out;
}

module.exports = { fetchSensorTree, indexSensorsByType };
