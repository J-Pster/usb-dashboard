'use strict';

const { execFile } = require('child_process');
const { INTERVALS } = require('../config');

/**
 * Collector de GPU via `nvidia-smi`.
 *
 * Nao usamos a lib systeminformation aqui porque o `nvidia-smi` devolve os
 * numeros exatos que a NVIDIA reporta (utilizacao, VRAM e temperatura) num CSV
 * trivial de parsear, sem depender de WMI.
 *
 * Se o binario nao existir (maquina sem GPU NVIDIA), falhar ou demorar demais,
 * o collector devolve `{ available: false }` e a UI mostra "N/A" -- nunca quebra.
 */

const NVIDIA_SMI = 'nvidia-smi';
const QUERY = 'utilization.gpu,memory.used,memory.total,temperature.gpu';
const ARGS = [`--query-gpu=${QUERY}`, '--format=csv,noheader,nounits'];
const TIMEOUT_MS = 4000;

const gpuCollector = {
  id: 'gpu',
  intervalMs: INTERVALS.gpu,

  async collect() {
    let stdout;
    try {
      stdout = await runNvidiaSmi();
    } catch (error) {
      return { available: false, reason: error.code === 'ENOENT' ? 'nvidia-smi nao encontrado' : String(error.message || error) };
    }

    // Pegamos apenas a primeira GPU: a maquina alvo tem uma unica placa.
    const line = String(stdout).split('\n').map((l) => l.trim()).find(Boolean);
    if (!line) {
      return { available: false, reason: 'nvidia-smi devolveu saida vazia' };
    }

    // Formato com --nounits: "32, 5570, 12282, 49"
    const parts = line.split(',').map((p) => p.trim());
    if (parts.length < 4) {
      return { available: false, reason: 'formato inesperado do nvidia-smi' };
    }

    const [utilization, memUsedMiB, memTotalMiB, temperature] = parts.map(toNumber);

    return {
      available: true,
      percent: utilization,
      memUsedBytes: memUsedMiB === null ? null : memUsedMiB * 1024 * 1024,
      memTotalBytes: memTotalMiB === null ? null : memTotalMiB * 1024 * 1024,
      memPercent: memUsedMiB !== null && memTotalMiB ? Math.round((memUsedMiB / memTotalMiB) * 1000) / 10 : null,
      temperature
    };
  }
};

function runNvidiaSmi() {
  return new Promise((resolve, reject) => {
    execFile(NVIDIA_SMI, ARGS, { timeout: TIMEOUT_MS, windowsHide: true }, (error, stdout) => {
      if (error) {
        reject(error);
        return;
      }
      resolve(stdout);
    });
  });
}

function toNumber(raw) {
  // "[N/A]" aparece em algumas GPUs (notebooks, virtualizadas) -> vira null.
  const value = Number.parseFloat(raw);
  return Number.isFinite(value) ? value : null;
}

module.exports = { gpuCollector };
