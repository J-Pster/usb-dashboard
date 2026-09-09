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
 * Cadeia de fallback pra % de CPU, da leitura mais fiel pra mais rudimentar:
 *
 * 1. **LibreHardwareMonitor** (`LHM.CPU_LOAD_SENSOR_ID`, sensor "CPU Total"):
 *    a mesma biblioteca especifica de CPU (AMD/Intel) que ferramentas tipo
 *    Ryzen Master/HWiNFO usam. Testado ao vivo nesta maquina contra o
 *    Gerenciador de Tarefas: e a fonte que mais bate.
 * 2. **WMI** (`Win32_Processor.LoadPercentage`, via PowerShell): fica
 *    sistematicamente mais alto que o Gerenciador de Tarefas em CPUs com
 *    Turbo Boost/Precision Boost -- nesta maquina (Ryzen) chegava a reportar
 *    88-99% enquanto o LHM (e o Gerenciador de Tarefas) mostravam 50-90% no
 *    mesmo instante. Serve so de rede de seguranca se o LHM nao estiver
 *    rodando.
 * 3. **`si.currentLoad()`** (delta de ticks de `os.cpus()`, sem dependencia
 *    externa nenhuma): pior dos tres (mesmo problema de Turbo Boost do WMI,
 *    ver historico), mas sempre disponivel -- ultimo recurso se nem WMI
 *    responder.
 */
async function readCpuLoadPercent() {
  try {
    const tree = await fetchSensorTree();
    const byId = indexSensorsByType(tree, 'Load');
    const value = byId.get(LHM.CPU_LOAD_SENSOR_ID);
    if (Number.isFinite(value)) {
      return round(value);
    }
  } catch {
    // segue pro fallback abaixo
  }

  try {
    const stdout = await runPowerShell(CPU_LOAD_ARGS);
    const value = Number.parseFloat(String(stdout).trim());
    if (Number.isFinite(value)) {
      return round(value);
    }
  } catch {
    // segue pro fallback final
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
