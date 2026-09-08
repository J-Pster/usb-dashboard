'use strict';

const { collectors } = require('./collectors');
const { logger } = require('./logger');

/**
 * Orquestra os collectors e empurra os resultados para o renderer.
 *
 * Cada collector roda no seu proprio ciclo, com o proprio intervalo, e de forma
 * independente dos outros: um `nvidia-smi` lento nao atrasa a leitura de CPU.
 * Usamos setTimeout encadeado (e nao setInterval) para nunca disparar uma nova
 * coleta enquanto a anterior ainda esta em andamento.
 */
class MetricsHub {
  constructor() {
    /** Ultimo payload conhecido de cada collector, por id. */
    this.snapshot = {};
    /** Handles de timer ativos, para conseguir parar tudo no shutdown. */
    this.timers = new Set();
    this.stopped = false;
    /** Funcao que entrega um update ao renderer; injetada no start(). */
    this.deliver = () => {};
  }

  /**
   * @param {(payload: {source: string, data: any, ts: number}) => void} deliver
   */
  start(deliver) {
    this.deliver = deliver;
    this.stopped = false;

    for (const collector of collectors) {
      this.runLoop(collector);
    }
  }

  stop() {
    this.stopped = true;
    for (const timer of this.timers) {
      clearTimeout(timer);
    }
    this.timers.clear();
  }

  /** Estado atual de todos os collectors, usado no boot do renderer. */
  getSnapshot() {
    return this.snapshot;
  }

  async runLoop(collector) {
    if (this.stopped) {
      return;
    }

    let data;
    try {
      data = await collector.collect();
    } catch (error) {
      // Rede de seguranca: um collector com bug nao derruba o app nem o loop.
      data = { available: false, error: String(error && error.message ? error.message : error) };
      logger.error(`[metrics] collector "${collector.id}" falhou:`, error);
    }

    if (this.stopped) {
      return;
    }

    const update = { source: collector.id, data, ts: Date.now() };
    this.snapshot[collector.id] = update;
    this.deliver(update);

    const timer = setTimeout(() => {
      this.timers.delete(timer);
      this.runLoop(collector);
    }, collector.intervalMs);

    this.timers.add(timer);
  }
}

module.exports = { MetricsHub };
