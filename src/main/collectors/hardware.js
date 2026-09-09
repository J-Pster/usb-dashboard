'use strict';

const os = require('os');
const { execFile } = require('child_process');
const si = require('systeminformation');
const { INTERVALS, LHM } = require('../config');
const { fetchSensorTree, indexSensorsByType } = require('./lhm-client');

const CPU_LOAD_TIMEOUT_MS = 3000;
const CPU_LOAD_ARGS = [
  '-NoProfile',
  '-NonInteractive',
  '-Command',
  '(Get-CimInstance Win32_Processor -Property LoadPercentage | Measure-Object -Property LoadPercentage -Average).Average'
];

const NVIDIA_SMI = 'nvidia-smi';
const NVIDIA_QUERY = 'utilization.gpu,memory.used,memory.total,temperature.gpu';
const NVIDIA_ARGS = [`--query-gpu=${NVIDIA_QUERY}`, '--format=csv,noheader,nounits'];
const NVIDIA_TIMEOUT_MS = 4000;

/**
 * Collector unico de hardware: CPU, RAM, GPU/VRAM e temperatura, todos lidos
 * do MESMO fetch ao LibreHardwareMonitor por ciclo (`fetchSensorTree()`, um
 * unico HTTP local) em vez de uma chamada separada por metrica. Cada secao
 * ainda tem sua propria rede de seguranca -- se o LHM nao estiver rodando ou
 * nao tiver aquele sensor especifico, cai pra fonte antiga (WMI/ticks pra
 * CPU, `systeminformation` pra RAM, `nvidia-smi` pra GPU) em vez de ficar sem
 * dado.
 */
const hardwareCollector = {
  id: 'hardware',
  intervalMs: INTERVALS.hardware,

  async collect() {
    let tree = null;
    try {
      tree = await fetchSensorTree();
    } catch {
      tree = null; // LHM fora do ar -- cada secao abaixo cai pro proprio fallback.
    }

    const loadById = tree ? indexSensorsByType(tree, 'Load') : new Map();
    const tempById = tree ? indexSensorsByType(tree, 'Temperature') : new Map();
    const dataById = tree ? indexSensorsByType(tree, 'Data') : new Map();
    const smallDataById = tree ? indexSensorsByType(tree, 'SmallData') : new Map();

    // As tres secoes nao dependem uma da outra -- rodam em paralelo, cada
    // uma so aciona seu proprio fallback (spawn de processo) se faltar o
    // sensor correspondente do LHM.
    const [cpu, memory, gpu] = await Promise.all([
      readCpu(loadById, tempById),
      readMemory(dataById),
      readGpu(loadById, smallDataById, tempById)
    ]);

    return {
      cpu,
      memory,
      gpu,
      temperature: readTemperature(tempById)
    };
  }
};

async function readCpu(loadById, tempById) {
  let percent = loadById.get(LHM.CPU_LOAD_SENSOR_ID);
  if (!Number.isFinite(percent)) {
    percent = await readCpuLoadFallback();
  }

  let temperature = tempById.get(LHM.CPU_TEMP_SENSOR_ID);
  if (!Number.isFinite(temperature)) {
    temperature = await readCpuTemperatureFallback();
  }

  return {
    percent: round(percent),
    cores: os.cpus().length || null,
    // Null quando nem o LHM nem o WMI/ACPI tem o sensor -- a UI so omite o
    // "°C" em vez de mostrar um numero errado.
    temperature: round(temperature)
  };
}

/**
 * `si.currentLoad()` (delta de ticks de `os.cpus()`) fica sistematicamente
 * mais alto que o Gerenciador de Tarefas em CPUs com Turbo Boost/Precision
 * Boost -- so entra em jogo se nem o LHM nem o WMI responderem.
 */
async function readCpuLoadFallback() {
  try {
    const stdout = await runPowerShell(CPU_LOAD_ARGS);
    const value = Number.parseFloat(String(stdout).trim());
    if (Number.isFinite(value)) {
      return value;
    }
  } catch {
    // segue pro fallback final
  }

  try {
    const load = await si.currentLoad();
    return load.currentLoad;
  } catch {
    return null;
  }
}

/** `si.cpuTemperature()`: sensor via WMI/ACPI, costuma vir vazio sem software do fabricante da placa-mae. */
async function readCpuTemperatureFallback() {
  try {
    const result = await si.cpuTemperature();
    return result && result.main > 0 ? result.main : null;
  } catch {
    return null;
  }
}

async function readMemory(dataById) {
  const usedGB = dataById.get(LHM.RAM_USED_SENSOR_ID);
  const availableGB = dataById.get(LHM.RAM_AVAILABLE_SENSOR_ID);

  if (Number.isFinite(usedGB) && Number.isFinite(availableGB)) {
    const usedBytes = usedGB * 1024 ** 3;
    const totalBytes = usedBytes + availableGB * 1024 ** 3;
    return { usedBytes, totalBytes, percent: round((usedBytes / totalBytes) * 100) };
  }

  try {
    const mem = await si.mem();
    // `mem.active` e a memoria realmente em uso (exclui cache/buffers), que e
    // o numero que o Gerenciador de Tarefas mostra. `mem.used` incluiria cache.
    const usedBytes = typeof mem.active === 'number' && mem.active > 0 ? mem.active : mem.used;
    return {
      usedBytes,
      totalBytes: mem.total,
      percent: mem.total ? round((usedBytes / mem.total) * 100) : null
    };
  } catch {
    return { usedBytes: null, totalBytes: null, percent: null };
  }
}

async function readGpu(loadById, smallDataById, tempById) {
  const percent = loadById.get(LHM.GPU_LOAD_SENSOR_ID);
  const memUsedMiB = smallDataById.get(LHM.GPU_MEM_USED_SENSOR_ID);
  const memTotalMiB = smallDataById.get(LHM.GPU_MEM_TOTAL_SENSOR_ID);
  const temperature = tempById.get(LHM.GPU_TEMP_SENSOR_ID);

  if (Number.isFinite(percent) && Number.isFinite(memUsedMiB) && Number.isFinite(memTotalMiB)) {
    return {
      available: true,
      percent: round(percent),
      memUsedBytes: memUsedMiB * 1024 * 1024,
      memTotalBytes: memTotalMiB * 1024 * 1024,
      temperature: round(temperature)
    };
  }

  return readGpuFallback();
}

/** `nvidia-smi`: usado se o LHM nao estiver rodando ou nao tiver GPU NVIDIA indexada. */
async function readGpuFallback() {
  let stdout;
  try {
    stdout = await runNvidiaSmi();
  } catch (error) {
    return {
      available: false,
      reason: error.code === 'ENOENT' ? 'nvidia-smi nao encontrado' : String(error.message || error)
    };
  }

  const line = String(stdout)
    .split('\n')
    .map((l) => l.trim())
    .find(Boolean);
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
    temperature
  };
}

function readTemperature(tempById) {
  const values = LHM.TEMPERATURE_SENSORS.map(({ id }) => tempById.get(id)).filter((value) =>
    Number.isFinite(value)
  );

  if (!values.length) {
    return {
      available: false,
      reason: 'LibreHardwareMonitor indisponivel (Options > Remote Web Server > Run)'
    };
  }

  return {
    available: true,
    average: round(values.reduce((sum, v) => sum + v, 0) / values.length),
    max: round(Math.max(...values))
  };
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

function runNvidiaSmi() {
  return new Promise((resolve, reject) => {
    execFile(NVIDIA_SMI, NVIDIA_ARGS, { timeout: NVIDIA_TIMEOUT_MS, windowsHide: true }, (error, stdout) => {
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

function round(value) {
  return typeof value === 'number' && Number.isFinite(value) ? Math.round(value * 10) / 10 : null;
}

module.exports = { hardwareCollector };
