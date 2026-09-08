'use strict';

const os = require('os');
const { execFile } = require('child_process');
const si = require('systeminformation');
const { INTERVALS } = require('../config');

const CPU_LOAD_TIMEOUT_MS = 3000;
const CPU_LOAD_ARGS = [
  '-NoProfile',
  '-NonInteractive',
  '-Command',
  '(Get-CimInstance Win32_Processor -Property LoadPercentage | Measure-Object -Property LoadPercentage -Average).Average'
];

/**
 * Collector de CPU e RAM.
 *
 * RAM usa `systeminformation` (`si.mem()`): no Windows ela cai no mesmo dado
 * nativo (`os.totalmem()/os.freemem()`, que reflete `GlobalMemoryStatusEx`)
 * que o Gerenciador de Tarefas usa, entao os numeros ja batem.
 */
const systemCollector = {
  id: 'system',
  intervalMs: INTERVALS.system,

  async collect() {
    // Roda as tres leituras em paralelo: nenhuma depende da outra.
    const [cpuPercent, mem, temp] = await Promise.all([
      readCpuLoadPercent(),
      si.mem(),
      readCpuTemperature()
    ]);

    // `mem.active` e a memoria realmente em uso (exclui cache/buffers),
    // que e o numero que o Gerenciador de Tarefas mostra. `mem.used` incluiria cache.
    const usedBytes = typeof mem.active === 'number' && mem.active > 0 ? mem.active : mem.used;

    return {
      cpu: {
        percent: cpuPercent,
        cores: os.cpus().length || null,
        // Null em muitas maquinas Windows: sem sensor de placa-mae exposto por
        // WMI, o Windows so devolve throttling da CPU, nao a temperatura
        // exata. Quando nao da, a UI mostra so as threads e omite o "°C".
        // (O widget de temperaturas cobre esse caso via LibreHardwareMonitor.)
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
 * `si.currentLoad()` calcula a % de CPU a partir do delta de ticks de
 * `os.cpus()` (API `GetSystemTimes` do Windows). Em CPUs modernas com Turbo
 * Boost / escalonamento de frequencia, isso fica sistematicamente mais alto
 * que o Gerenciador de Tarefas -- a mesma maquina reportava 97% aqui contra
 * 57% la.
 *
 * `Win32_Processor.LoadPercentage` (WMI) e a MESMA fonte que o Gerenciador de
 * Tarefas usa, entao lemos ela via PowerShell em vez do calculo de ticks. Se
 * falhar (WMI indisponivel, politica bloqueando PowerShell etc.), caimos pro
 * calculo antigo em vez de mostrar "sem dado".
 */
async function readCpuLoadPercent() {
  try {
    const stdout = await runPowerShell(CPU_LOAD_ARGS);
    const value = Number.parseFloat(String(stdout).trim());
    if (Number.isFinite(value)) {
      return round(value);
    }
  } catch {
    // segue pro fallback abaixo
  }

  try {
    const load = await si.currentLoad();
    return round(load.currentLoad);
  } catch {
    return null;
  }
}

function runPowerShell(args) {
  return new Promise((resolve, reject) => {
    execFile('powershell', args, { timeout: CPU_LOAD_TIMEOUT_MS, windowsHide: true }, (error, stdout) => {
      if (error) {
        reject(error);
        return;
      }
      resolve(stdout);
    });
  });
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
