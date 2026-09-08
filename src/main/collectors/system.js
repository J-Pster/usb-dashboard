'use strict';

const si = require('systeminformation');
const { INTERVALS } = require('../config');

/**
 * Collector de CPU e RAM.
 *
 * Usa a lib `systeminformation` em vez de parsear wmic/PowerShell na mao:
 * e mais confiavel, ja normaliza os numeros e funciona cross-platform.
 */
const systemCollector = {
  id: 'system',
  intervalMs: INTERVALS.system,

  async collect() {
    // Roda as tres leituras em paralelo: nenhuma depende da outra.
    const [load, mem, temp] = await Promise.all([si.currentLoad(), si.mem(), readCpuTemperature()]);

    // `mem.active` e a memoria realmente em uso (exclui cache/buffers),
    // que e o numero que o Gerenciador de Tarefas mostra. `mem.used` incluiria cache.
    const usedBytes = typeof mem.active === 'number' && mem.active > 0 ? mem.active : mem.used;

    return {
      cpu: {
        percent: round(load.currentLoad),
        cores: Array.isArray(load.cpus) ? load.cpus.length : null,
        // Null em muitas maquinas Windows: sem sensor de placa-mae exposto por
        // WMI, o Windows so devolve throttling da CPU, nao a temperatura
        // exata. Quando nao da, a UI mostra so as threads e omite o "°C".
        temperature: temp
      },
      memory: {
        usedBytes,
        totalBytes: mem.total,
        percent: mem.total ? round((usedBytes / mem.total) * 100) : null
      }
    };
  }
};

function round(value) {
  return typeof value === 'number' && Number.isFinite(value) ? Math.round(value * 10) / 10 : null;
}

/**
 * `si.cpuTemperature()` depende de sensores expostos via WMI/ACPI; em muitas
 * maquinas Windows (principalmente desktops sem software do fabricante da
 * placa-mae instalado) isso vem vazio. Nunca deixamos essa leitura derrubar o
 * resto do collector: erro ou valor invalido vira `null`, que a UI trata como
 * "sem dado" em vez de mostrar um numero errado.
 */
async function readCpuTemperature() {
  try {
    const result = await si.cpuTemperature();
    return round(result && result.main > 0 ? result.main : null);
  } catch {
    return null;
  }
}

module.exports = { systemCollector };
