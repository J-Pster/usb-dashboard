'use strict';

const fs = require('fs');
const path = require('path');
const { app, crashReporter } = require('electron');

const { logger } = require('./logger');
const { WATCHDOG } = require('./config');

/**
 * Rede de seguranca de execucao longa: a telinha roda por dias sem ninguem
 * olhando. `logger.js` cobre o que da pra logar em JS e o Task Scheduler
 * cobre "o processo sumiu, sobe de novo" -- mas nenhum dos dois cobre:
 *
 * - crash NATIVO do processo main (segfault, violacao de acesso): nao passa
 *   por `uncaughtException` nenhum, o processo simplesmente some. So um
 *   minidump em disco (crashReporter local) sobrevive pra contar a historia.
 * - o processo TRAVAR sem sair (loop infinito, deadlock): nem crashReporter
 *   nem Task Scheduler percebem isso -- o heartbeat em arquivo, comparado no
 *   boot seguinte, denuncia que a sessao anterior parou de bater sem nunca
 *   ter marcado saida limpa.
 * - loop de crash rapido: um bug que quebra toda vez, imediatamente, ao subir.
 *   Sem guarda, o proprio auto-relaunch de recuperacao vira um loop infinito
 *   consumindo CPU. `crashStreak`, persistido em disco (sobrevive entre
 *   processos), desliga o relaunch automatico depois de `MAX_CRASH_STREAK`
 *   quedas rapidas seguidas.
 * - leak de memoria lento: nada trava, so cresce ao longo de dias. Log
 *   periodico com limiar avisa antes de virar problema visivel na telinha,
 *   e o relaunch diario preventivo (`DAILY_RELAUNCH_HOUR`) reseta o processo
 *   antes do leak importar de verdade.
 */

const STATE_PATH = path.join(app.getPath('userData'), 'watchdog-state.json');

/** Streak de crashes rapidos calculado no boot -- usado por `handleFatalError`. */
let crashStreakAtBoot = 0;
let heartbeatTimer = null;

function readState() {
  try {
    return JSON.parse(fs.readFileSync(STATE_PATH, 'utf8'));
  } catch {
    return null;
  }
}

function writeState(state) {
  try {
    fs.mkdirSync(path.dirname(STATE_PATH), { recursive: true });
    fs.writeFileSync(STATE_PATH, JSON.stringify(state));
  } catch (error) {
    logger.error('[watchdog] falha ao gravar estado em disco:', error);
  }
}

/**
 * Chamar o quanto antes possivel -- ANTES de `app.whenReady()` -- por
 * recomendacao do proprio Electron pro crashReporter conseguir capturar
 * crashes que aconteçam bem no inicio da inicializacao.
 */
function initEarly() {
  crashReporter.start({ uploadToServer: false, compress: true });
}

/** Chamar depois de `app.whenReady()`: so aqui `app.getPath()` e garantido. */
function initAfterReady() {
  const previous = readState();
  const now = Date.now();

  if (previous && !previous.cleanExit) {
    const lastHeartbeat = previous.lastHeartbeat ? new Date(previous.lastHeartbeat) : null;
    const gapMs = lastHeartbeat ? now - lastHeartbeat.getTime() : Infinity;
    const isFastCrash = gapMs < WATCHDOG.FAST_CRASH_WINDOW_MS;
    crashStreakAtBoot = isFastCrash ? (previous.crashStreak || 0) + 1 : 1;

    logger.error(
      '[watchdog] sessao anterior nao terminou de forma limpa -- ultimo sinal de vida:',
      lastHeartbeat ? lastHeartbeat.toISOString() : 'desconhecido',
      `(streak de crashes rapidos: ${crashStreakAtBoot})`
    );
  } else {
    crashStreakAtBoot = 0;
  }

  writeState({ lastHeartbeat: new Date(now).toISOString(), cleanExit: false, crashStreak: crashStreakAtBoot });

  logCrashDumpsIfAny();
  startHeartbeat();
  startMemoryWatch();
  scheduleDailyRelaunch();
  scheduleStreakReset();
}

/** Denuncia crash NATIVO (o unico tipo que uncaughtException nao pega). */
function logCrashDumpsIfAny() {
  try {
    const dir = app.getPath('crashDumps');
    const cutoff = Date.now() - WATCHDOG.CRASH_DUMP_LOOKBACK_MS;
    const recent = fs.readdirSync(dir).filter((name) => {
      try {
        return fs.statSync(path.join(dir, name)).mtimeMs > cutoff;
      } catch {
        return false;
      }
    });
    if (recent.length > 0) {
      logger.error(
        `[watchdog] ${recent.length} crash dump(s) nativo(s) encontrado(s) nas ultimas 24h em`,
        dir
      );
    }
  } catch {
    // Pasta ainda nao existe -- nunca houve crash nativo neste userData. Nada a fazer.
  }
}

function startHeartbeat() {
  heartbeatTimer = setInterval(() => {
    writeState({ lastHeartbeat: new Date().toISOString(), cleanExit: false, crashStreak: crashStreakAtBoot });
  }, WATCHDOG.HEARTBEAT_INTERVAL_MS);
}

/** Depois de um tempo de pe sem cair, a sessao provou que esta estavel -- zera o streak. */
function scheduleStreakReset() {
  if (crashStreakAtBoot === 0) {
    return;
  }
  setTimeout(() => {
    crashStreakAtBoot = 0;
    writeState({ lastHeartbeat: new Date().toISOString(), cleanExit: false, crashStreak: 0 });
    logger.log('[watchdog] sessao estavel ha alguns minutos -- streak de crash-loop zerado');
  }, WATCHDOG.STABLE_UPTIME_MS);
}

function startMemoryWatch() {
  setInterval(() => {
    let totalKb = 0;
    try {
      for (const metric of app.getAppMetrics()) {
        totalKb += (metric.memory && metric.memory.workingSetSize) || 0;
      }
    } catch (error) {
      logger.error('[watchdog] falha ao ler metricas de memoria:', error);
      return;
    }
    const totalMb = Math.round(totalKb / 1024);
    if (totalMb > WATCHDOG.MEMORY_WARN_MB) {
      logger.warn(`[watchdog] uso de memoria alto: ${totalMb}MB (limite: ${WATCHDOG.MEMORY_WARN_MB}MB)`);
    }
  }, WATCHDOG.MEMORY_CHECK_INTERVAL_MS);
}

/**
 * Reinicio preventivo numa janela de baixo uso (madrugada), pra nao deixar
 * um leak lento acumular por dias a fio. `app.relaunch()` agenda um processo
 * novo antes de `app.exit()` derrubar este -- e uma saida LIMPA (marcada como
 * tal), nao um crash, entao nao conta pro `crashStreak`.
 */
function scheduleDailyRelaunch() {
  const target = new Date();
  target.setHours(WATCHDOG.DAILY_RELAUNCH_HOUR, 0, 0, 0);
  if (target.getTime() <= Date.now()) {
    target.setDate(target.getDate() + 1);
  }
  const delay = Math.max(60000, target.getTime() - Date.now());

  setTimeout(() => {
    logger.log('[watchdog] relaunch diario programado -- reiniciando para evitar acumulo de leak em execucao longa');
    markCleanExit();
    app.relaunch();
    app.exit(0);
  }, delay);
}

/** Marca a saida como limpa. Chamar em `before-quit` e antes de relaunches intencionais. */
function markCleanExit() {
  clearInterval(heartbeatTimer);
  writeState({ lastHeartbeat: new Date().toISOString(), cleanExit: true, crashStreak: 0 });
}

/**
 * Chamado pelos handlers de `uncaughtException`/`unhandledRejection` do
 * main.js (o `logger.error` da excecao em si ja aconteceu la, antes de
 * chegar aqui -- este modulo so decide o que fazer DEPOIS de logado).
 *
 * Decide entre se recuperar sozinho (relaunch) ou desistir: se ja houve
 * `MAX_CRASH_STREAK` quedas rapidas seguidas, relançar de novo so
 * alimentaria um loop infinito comendo CPU -- melhor deixar o processo
 * morrer de vez (o Task Scheduler ainda cobre o proximo logon) e registrar
 * bem claro no log que a recuperacao automatica desistiu.
 */
function handleFatalError() {
  if (crashStreakAtBoot >= WATCHDOG.MAX_CRASH_STREAK) {
    logger.error(
      `[watchdog] ${crashStreakAtBoot} crashes em sequencia rapida -- NAO vou relançar sozinho ` +
        '(evitando loop infinito). Verifique app.log antes de reabrir manualmente.'
    );
    app.exit(1);
    return;
  }

  logger.warn('[watchdog] tentando se recuperar via relaunch...');
  app.relaunch();
  app.exit(1);
}

module.exports = { initEarly, initAfterReady, markCleanExit, handleFatalError };
