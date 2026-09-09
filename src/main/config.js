'use strict';

const os = require('os');
const path = require('path');
const { app } = require('electron');

/**
 * Configuracao central do app.
 *
 * Tudo que depende do hardware especifico (a telinha USB, o caminho do cache
 * de uso do Claude, os intervalos de coleta) mora aqui, para nao ficar espalhado
 * pelo codigo.
 */

/**
 * Bounds esperados da telinha USB secundaria no espaco de coordenadas virtual
 * do Windows. Serve apenas como "alvo de busca": o display real e localizado em
 * tempo de execucao comparando estes valores com `screen.getAllDisplays()`.
 * O indice do display muda entre boots, entao NUNCA usamos indice fixo.
 */
const TARGET_DISPLAY = {
  x: 528,
  y: 1440,
  width: 960,
  height: 640
};

/** Tolerancia em pixels ao comparar a posicao do display alvo. */
const DISPLAY_POSITION_TOLERANCE = 40;

/**
 * Cache de uso da Anthropic mantido por outra ferramenta (oh-my-claudecode).
 * Este app apenas LE esse arquivo, nunca autentica na Anthropic.
 */
const CLAUDE_USAGE_CACHE_PATH = path.join(
  os.homedir(),
  '.claude',
  'claude-usage-cpe.cache.json'
);

/** Intervalos de coleta, em milissegundos, por collector. */
const INTERVALS = {
  /**
   * CPU + RAM + GPU/VRAM + temperatura: um unico fetch por ciclo ao
   * LibreHardwareMonitor (`collectors/hardware.js`), com fallback por secao
   * (WMI/ticks pra CPU, `systeminformation` pra RAM, `nvidia-smi` pra GPU) se
   * o LHM nao estiver rodando ou faltar algum sensor especifico. Fallback via
   * spawn de processo, entao 2s da folga confortavel sem atrasar a fila.
   */
  hardware: 2000,
  /** Cache do Claude: muda a cada varios minutos, nao precisa correr. */
  claudeUsage: 30000,
  /** Linear: chamada de rede de verdade, mas o board muda rapido o bastante
   * pra valer a pena bater com mais frequencia que os outros coletores de rede. */
  linear: 30000,
  /** WakaTime: le a mesma API que o resumo "hoje" do dashboard deles, muda devagar. */
  wakatime: 120000,
  /** Sentry: spawna o CLI `sentry` (mais pesado que uma chamada HTTP direta). */
  sentry: 120000
};

/**
 * Config do widget do WakaTime (tempo codando hoje). Le a API key do arquivo
 * de config PADRAO do proprio WakaTime -- o mesmo que a extensao do editor e
 * o plugin do Claude Code ja usam. NUNCA escrevemos nesse arquivo, so lemos.
 */
const WAKATIME_CONFIG_PATH = path.join(os.homedir(), '.wakatime.cfg');

/**
 * Config do LibreHardwareMonitor: le o servidor web embutido dele (Options >
 * Remote Web Server > Run no proprio app -- ver README) em vez do WMI/
 * `systeminformation`/`nvidia-smi` -- fonte unica pra CPU, RAM, GPU/VRAM e
 * temperatura (`collectors/hardware.js`), tudo no mesmo fetch por ciclo.
 * Dois motivos pra WMI especificamente nao servir pra CPU:
 *
 * 1. A partir da 0.9.5 o provider WMI do proprio LHM esta quebrado
 *    (github.com/LibreHardwareMonitor/LibreHardwareMonitor/issues/2143) --
 *    o servidor HTTP local continua funcionando normalmente.
 * 2. `Win32_Processor.LoadPercentage` (fallback de CPU se o LHM cair) fica
 *    sistematicamente mais alto que o Gerenciador de Tarefas nesta maquina
 *    (Ryzen com boost) -- comparado ao vivo, WMI reportava 88-99% enquanto o
 *    LHM (que le os contadores certos via a lib especifica de CPU AMD)
 *    reportava 50-90% no mesmo instante, mais perto do Gerenciador de
 *    Tarefas.
 *
 * Os `*_SENSOR_ID` e `TEMPERATURE_SENSORS` mapeiam sensores desta maquina
 * especifica (identificados pelo `SensorId` que o LHM devolve, ex.
 * `/amdcpu/0/load/0`). Numa troca de placa-mae/CPU/GPU os ids mudam -- rode
 * `curl http://localhost:8085/data.json` e ajuste.
 */
const LHM = {
  URL: 'http://localhost:8085/data.json',
  // "CPU Total" -- mesma leitura de conjunto que o Gerenciador de Tarefas
  // mostra, ao contrario do WMI (ver comentario acima).
  CPU_LOAD_SENSOR_ID: '/amdcpu/0/load/0',
  // Mesmo id da entrada "CPU" em `TEMPERATURE_SENSORS` abaixo -- duplicado
  // aqui de proposito pra nao depender da ordem/existencia daquele array.
  CPU_TEMP_SENSOR_ID: '/amdcpu/0/temperature/2',
  RAM_USED_SENSOR_ID: '/ram/data/0',
  RAM_AVAILABLE_SENSOR_ID: '/ram/data/1',
  GPU_LOAD_SENSOR_ID: '/gpu-nvidia/0/load/0',
  GPU_MEM_USED_SENSOR_ID: '/gpu-nvidia/0/smalldata/1',
  GPU_MEM_TOTAL_SENSOR_ID: '/gpu-nvidia/0/smalldata/2',
  GPU_TEMP_SENSOR_ID: '/gpu-nvidia/0/temperature/0',
  // O widget de temperatura so mostra media geral + pico (nao um medidor por
  // sensor), entao da pra somar mais pontos aqui sem se preocupar em caber
  // numa grade -- quanto mais sensores, mais representativa a media "do
  // computador todo".
  TEMPERATURE_SENSORS: [
    { id: '/amdcpu/0/temperature/2', label: 'CPU' },
    { id: '/gpu-nvidia/0/temperature/0', label: 'GPU' },
    { id: '/gpu-nvidia/0/temperature/2', label: 'GPU Hot Spot' },
    { id: '/lpc/nct6687d/0/temperature/1', label: 'Placa-mae' },
    { id: '/lpc/nct6687d/0/temperature/2', label: 'VRM' },
    { id: '/nvme/0/temperature/0', label: 'SSD 1' },
    { id: '/nvme/1/temperature/0', label: 'SSD 2' }
  ]
};

/**
 * Config do widget do Sentry (issues/alertas/monitors/feedback do projeto).
 * Diferente do Linear, nao gerenciamos nenhuma API key aqui: o collector
 * spawna o binario `sentry` (CLI oficial), que ja cuida da propria
 * autenticacao OAuth (sessao local em `~/.sentry/cli.db`, com auto-refresh).
 * Mesma logica do collector de GPU chamando `nvidia-smi` -- um binario local
 * ja configurado, sem token pra gerenciar no nosso lado.
 *
 * Org e projeto tem default fixo (a org/projeto que este dashboard foi feito
 * pra acompanhar), mas podem ser sobrescritos em `config.local.json`
 * (`sentryOrg` / `sentryProject`) sem precisar mexer em codigo.
 */
const SENTRY_DEFAULT_ORG = 'bidchex';
const SENTRY_DEFAULT_PROJECT = 'bidchex-backend';

/**
 * Segredos e overrides locais (chave do Linear, org/projeto do Sentry) vivem
 * em `config.local.json` -- arquivo no .gitignore, nunca commitado. Ver
 * `config.local.example.json` pro formato esperado.
 *
 * O diretorio onde procurar esse arquivo MUDA dependendo de como o app esta
 * rodando: em dev, `__dirname` e `src/main` dentro do projeto, entao subir
 * dois niveis chega na raiz. Empacotado, `__dirname` fica DENTRO do
 * `app.asar` (que nunca inclui `config.local.json` -- ver `package.json`,
 * `files` so lista `src/**` e `package.json`), entao usar o mesmo caminho
 * relativo apontaria pra dentro do asar e nunca acharia o arquivo -- por
 * isso o Linear sempre caia no mock mesmo com a chave configurada.
 *
 * Empacotado, procuramos ao lado do executavel real:
 * - build "portable" (electron-builder): a cada execucao o exe se
 *   autoextrai pra uma pasta nova em %TEMP%, entao `process.execPath`
 *   muda a cada boot -- inutil como referencia. O proprio electron-builder
 *   exporta `PORTABLE_EXECUTABLE_DIR` apontando pra pasta ESTAVEL onde o
 *   `.exe` portable de verdade mora (ex: `dist/`), entao usamos essa var
 *   quando presente.
 * - build "unpacked" (pasta `win-unpacked`, o formato recomendado pra rodar
 *   com o Windows -- ver secao "Iniciar junto com o Windows" do README):
 *   `process.execPath` e estavel (aponta pro `.exe` dentro da propria pasta
 *   `win-unpacked`), entao usamos o diretorio dele direto.
 */
const LOCAL_CONFIG_PATH = path.join(resolveLocalConfigDir(), 'config.local.json');

/**
 * Arquivo `.env` (formato dotenv padrao), na mesma pasta que `config.local.json`.
 * Serve pra `LINEAR_API_KEY` -- ver `main.js`, que carrega este arquivo via
 * `dotenv` antes de qualquer collector rodar. Tambem fica de fora do pacote
 * final (mesma razao do `config.local.json`) e no .gitignore.
 */
const ENV_PATH = path.join(resolveLocalConfigDir(), '.env');

function resolveLocalConfigDir() {
  if (!app.isPackaged) {
    return path.join(__dirname, '..', '..');
  }
  return process.env.PORTABLE_EXECUTABLE_DIR || path.dirname(process.execPath);
}

/**
 * Config do widget do Linear. E um dos poucos collectors que faz chamada de
 * rede de verdade, entao a chave de API nunca fica hardcoded nem commitada:
 *
 * 1. Variavel de ambiente LINEAR_API_KEY (prioridade), ou
 * 2. `linearApiKey` em `config.local.json`
 *
 * Sem nenhuma das duas, o widget mostra "indisponivel" com instrucao de como
 * configurar -- igual ao padrao do widget de GPU quando nao ha nvidia-smi.
 */
const LINEAR_API_KEY_ENV = 'LINEAR_API_KEY';

/**
 * Constantes do `watchdog.js` (rede de seguranca de execucao longa: crash
 * nativo, travamento sem crash, loop de crash rapido, leak de memoria).
 * Ver comentario no topo de `watchdog.js` pro raciocinio completo.
 */
const WATCHDOG = {
  /** Intervalo do "sinal de vida" gravado em disco. */
  HEARTBEAT_INTERVAL_MS: 30000,
  /** Intervalo de checagem de memoria total do app (todos os processos). */
  MEMORY_CHECK_INTERVAL_MS: 5 * 60 * 1000,
  /** Acima disso, loga aviso -- app pessoal pequeno, nao deveria passar disso. */
  MEMORY_WARN_MB: 500,
  /** Hora local (0-23) do relaunch diario preventivo -- 4h, janela de uso minimo. */
  DAILY_RELAUNCH_HOUR: 4,
  /** Saida anormal com heartbeat mais recente que isso conta como "crash rapido". */
  FAST_CRASH_WINDOW_MS: 30000,
  /** Streak de crashes rapidos a partir do qual o auto-relaunch desiste (evita loop infinito). */
  MAX_CRASH_STREAK: 3,
  /** Tempo de pe sem cair necessario pra considerar a sessao estavel e zerar o streak. */
  STABLE_UPTIME_MS: 5 * 60 * 1000,
  /** Janela pra reportar crash dumps nativos "recentes" no boot. */
  CRASH_DUMP_LOOKBACK_MS: 24 * 60 * 60 * 1000
};

module.exports = {
  TARGET_DISPLAY,
  DISPLAY_POSITION_TOLERANCE,
  CLAUDE_USAGE_CACHE_PATH,
  INTERVALS,
  LOCAL_CONFIG_PATH,
  ENV_PATH,
  LINEAR_API_KEY_ENV,
  WAKATIME_CONFIG_PATH,
  LHM,
  SENTRY_DEFAULT_ORG,
  SENTRY_DEFAULT_PROJECT,
  WATCHDOG
};
