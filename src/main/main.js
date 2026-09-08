'use strict';

const path = require('path');
const { app, BrowserWindow, ipcMain, screen } = require('electron');

const { CHANNELS } = require('./channels');
const { TARGET_DISPLAY, ENV_PATH } = require('./config');
const { findTargetDisplay, describeDisplays } = require('./display');
const { MetricsHub } = require('./metrics-hub');
const { logger } = require('./logger');
const watchdog = require('./watchdog');

// Carrega `.env` (se existir) pra dentro de `process.env` -- e daqui que
// `LINEAR_API_KEY` normalmente vem. Silencioso se o arquivo nao existir
// (config.local.json continua funcionando como alternativa).
require('dotenv').config({ path: ENV_PATH });

// A telinha so mostra HTML/CSS (nenhum widget usa WebGL, video ou canvas) --
// sem hardware acceleration o Chromium usa renderizacao via software (WARP)
// em vez do driver de GPU real -- sem VRAM alocada, sem contexto grafico
// dedicado. Precisa ser chamado ANTES de `app.whenReady()`. Perde: aceleracao
// de video/3D (nao usamos). Mantem: todas as transicoes CSS (barra,
// sparkline, pulso), so renderizadas via Skia/CPU em vez de GPU --
// imperceptivel numa tela 960x640 com poucos elementos.
app.disableHardwareAcceleration();

// Teto do heap V8: evita que o processo retenha paginas de memoria de sobra
// depois de um pico pontual (ex.: parse de uma resposta grande do Sentry/
// Linear) -- forca o GC a devolver memoria ao SO mais cedo em vez de deixar o
// heap "descansar" grande. 128MB e generoso pro que este app realmente aloca
// (JSON pequenos, sem estado acumulado).
app.commandLine.appendSwitch('js-flags', '--max-old-space-size=128');
// Pagina e 100% local (`loadFile`), sem navegacao nem recursos de rede pra
// cachear -- o cache HTTP em disco do Chromium so ocupa memoria/IO a toa aqui.
app.commandLine.appendSwitch('disable-http-cache');

// O quanto antes possivel, antes de qualquer outra coisa do Electron: o
// crashReporter so pega crashes que acontecem DEPOIS dele estar armado.
watchdog.initEarly();

/**
 * Processo main do usb-dashboard.
 *
 * Responsabilidades:
 * - abrir a janela kiosk (sem moldura, sempre no topo) na telinha USB;
 * - rodar os collectors e empurrar os dados para o renderer via IPC.
 *
 * Toda leitura de sistema (systeminformation, nvidia-smi, arquivos) acontece
 * AQUI. O renderer nao tem acesso a Node: ele so recebe objetos ja prontos.
 */

/** `--windowed` forca janela normal, util para desenvolver sem a telinha ligada. */
const forceWindowed = process.argv.includes('--windowed');
/** `--dev` abre o DevTools automaticamente. */
const devMode = process.argv.includes('--dev');

// Rede de seguranca do processo main: sem isso, uma excecao nao tratada aqui
// derruba o app inteiro em silencio (sem log, sem log em arquivo). O motivo
// fica registrado em app.log, e o `watchdog` tenta se recuperar sozinho via
// relaunch (com guarda contra loop de crash rapido -- ver watchdog.js).
process.on('uncaughtException', (error) => {
  logger.error('[main] excecao nao tratada:', error);
  watchdog.handleFatalError();
});
process.on('unhandledRejection', (reason) => {
  logger.error('[main] promise rejeitada sem catch:', reason);
  watchdog.handleFatalError();
});

// GPU/utility process caindo nao dispara `render-process-gone` (esse e so pra
// renderer) -- sem isso, um crash do processo de GPU deixa a telinha preta
// pra sempre, sem log nenhum e sem recuperacao.
app.on('child-process-gone', (_event, details) => {
  if (details.reason === 'clean-exit') {
    return;
  }
  logger.error('[watchdog] processo filho morreu:', details.type, '-', details.reason);
  if (details.type === 'GPU' && mainWindow && !mainWindow.isDestroyed()) {
    logger.warn('[watchdog] GPU process caiu -- recarregando janela');
    scheduleReload(mainWindow, 500);
  }
});

const hub = new MetricsHub();

/** @type {BrowserWindow | null} */
let mainWindow = null;

// Uma instancia so: abrir duas janelas na mesma telinha nao faz sentido.
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (mainWindow) {
      mainWindow.show();
      mainWindow.focus();
    }
  });

  app.whenReady().then(onReady);
}

function onReady() {
  watchdog.initAfterReady();
  createWindow();
  registerIpc();
  watchDisplays();

  // macOS: recria a janela ao clicar no dock. Irrelevante no Windows, mas barato.
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
}

function createWindow() {
  const target = forceWindowed ? null : findTargetDisplay();

  if (target) {
    logger.log(
      `[display] telinha encontrada por ${target.matchedBy}:`,
      JSON.stringify(target.display.bounds)
    );
  } else {
    logger.warn('[display] telinha alvo nao encontrada; abrindo em janela normal.');
    logger.warn('[display] monitores detectados:', JSON.stringify(describeDisplays()));
  }

  const bounds = target ? target.display.bounds : fallbackBounds();

  mainWindow = new BrowserWindow({
    x: bounds.x,
    y: bounds.y,
    width: bounds.width,
    height: bounds.height,
    // Modo kiosk: sem moldura, sem barra de titulo, colado no topo.
    frame: Boolean(!target),
    resizable: !target,
    movable: !target,
    alwaysOnTop: Boolean(target),
    skipTaskbar: Boolean(target),
    autoHideMenuBar: true,
    backgroundColor: '#070a0f',
    show: false,
    title: 'USB Dashboard',
    webPreferences: {
      preload: path.join(__dirname, '..', 'preload', 'preload.js'),
      // Sem furos de seguranca: o renderer roda isolado e sem Node.
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      spellcheck: false
    }
  });

  if (target) {
    // 'screen-saver' e o nivel mais alto: mantem o HUD acima ate de janelas
    // fullscreen de outros apps nos monitores principais.
    mainWindow.setAlwaysOnTop(true, 'screen-saver');
    // Garante os bounds exatos: alguns drivers ajustam a janela na criacao.
    mainWindow.setBounds(bounds);
    mainWindow.setMenu(null);
  }

  mainWindow.once('ready-to-show', () => mainWindow.show());
  mainWindow.on('closed', () => {
    mainWindow = null;
  });

  registerShortcuts(mainWindow);

  // A telinha nao tem DevTools aberto no dia a dia: repassamos erros e avisos
  // do renderer para o log do processo main, senao eles somem silenciosamente.
  mainWindow.webContents.on('console-message', (event) => {
    if (event.level === 'error' || event.level === 'warning') {
      logger.error(`[renderer:${event.level}] ${event.message} (${event.sourceId}:${event.lineNumber})`);
    }
  });

  registerCrashRecovery(mainWindow);

  mainWindow.loadFile(path.join(__dirname, '..', 'renderer', 'index.html'));

  if (devMode) {
    mainWindow.webContents.openDevTools({ mode: 'detach' });
  }

  // So comeca a coletar depois que o renderer terminou de carregar, senao os
  // primeiros updates chegam antes de existir alguem escutando.
  mainWindow.webContents.once('did-finish-load', () => {
    hub.start(deliverUpdate);
  });
}

/** Fontes que ja entregaram pelo menos um update (so para o log de boot). */
const seenSources = new Set();

/** Empurra um update para o renderer, ignorando janelas ja destruidas. */
function deliverUpdate(update) {
  if (!mainWindow || mainWindow.isDestroyed()) {
    return;
  }

  // Log unico por fonte: confirma no boot que cada collector esta vivo,
  // sem poluir o console a cada tick.
  if (!seenSources.has(update.source)) {
    seenSources.add(update.source);
    logger.log(`[metrics] primeira leitura de "${update.source}" entregue ao renderer`);
  }

  mainWindow.webContents.send(CHANNELS.UPDATE, update);
}

function registerIpc() {
  // Boot do renderer: entrega tudo que ja foi coletado, sem esperar o proximo tick.
  ipcMain.handle(CHANNELS.SNAPSHOT, () => hub.getSnapshot());
}

/**
 * Atalhos de teclado. Como a janela nao tem moldura, sem isso nao ha como
 * fechar o app pela telinha.
 */
function registerShortcuts(win) {
  win.webContents.on('before-input-event', (event, input) => {
    if (input.type !== 'keyDown') {
      return;
    }

    const key = String(input.key || '').toLowerCase();

    if (key === 'escape' || (input.control && key === 'q')) {
      event.preventDefault();
      app.quit();
      return;
    }

    if (input.control && input.shift && key === 'i') {
      event.preventDefault();
      win.webContents.toggleDevTools();
      return;
    }

    if (key === 'f5' || (input.control && key === 'r')) {
      event.preventDefault();
      win.webContents.reload();
    }
  });
}

/**
 * Recuperacao de crash: a telinha roda sozinha por dias, sem ninguem pra
 * apertar F5. Se o processo do renderer morrer (crash de verdade, falta de
 * memoria) ou travar (unresponsive), recarregamos sozinhos em vez de deixar
 * o HUD congelado ou uma tela preta ate alguem notar fisicamente.
 */
function registerCrashRecovery(win) {
  win.webContents.on('render-process-gone', (_event, details) => {
    logger.error('[crash] renderer morreu:', details.reason, '- recarregando em 2s');
    scheduleReload(win, 2000);
  });

  win.webContents.on('unresponsive', () => {
    logger.warn('[crash] renderer nao responde havia varios segundos - recarregando');
    scheduleReload(win, 0);
  });

  win.on('unresponsive', () => {
    logger.warn('[crash] janela nao responde - recarregando');
    scheduleReload(win, 0);
  });
}

function scheduleReload(win, delayMs) {
  setTimeout(() => {
    if (!win || win.isDestroyed()) {
      return;
    }
    try {
      win.webContents.reload();
    } catch (error) {
      logger.error('[crash] falha ao recarregar:', error);
    }
  }, delayMs);
}

/**
 * Se a telinha for desconectada e reconectada (acontece com telas USB), o
 * Windows recria o display com bounds novos. Reposicionamos a janela em vez de
 * deixar o HUD orfao num canto do monitor principal.
 */
function watchDisplays() {
  const reposition = () => {
    if (!mainWindow || mainWindow.isDestroyed() || forceWindowed) {
      return;
    }

    const target = findTargetDisplay();
    if (target) {
      mainWindow.setBounds(target.display.bounds);
      mainWindow.setAlwaysOnTop(true, 'screen-saver');
    }
  };

  screen.on('display-added', reposition);
  screen.on('display-removed', reposition);
  screen.on('display-metrics-changed', reposition);
}

/** Janela de fallback quando a telinha nao esta conectada: mesmo tamanho, centrada. */
function fallbackBounds() {
  const primary = screen.getPrimaryDisplay().workArea;
  return {
    x: Math.round(primary.x + (primary.width - TARGET_DISPLAY.width) / 2),
    y: Math.round(primary.y + (primary.height - TARGET_DISPLAY.height) / 2),
    width: TARGET_DISPLAY.width,
    height: TARGET_DISPLAY.height
  };
}

app.on('window-all-closed', () => {
  hub.stop();
  if (process.platform !== 'darwin') {
    app.quit();
  }
});

app.on('before-quit', () => {
  hub.stop();
  watchdog.markCleanExit();
});
