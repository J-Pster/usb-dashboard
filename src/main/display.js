'use strict';

const { screen } = require('electron');
const { TARGET_DISPLAY, DISPLAY_POSITION_TOLERANCE } = require('./config');

/**
 * Localiza a telinha USB secundaria entre os monitores conectados.
 *
 * Por que nao usar indice fixo (`getAllDisplays()[1]`): a ordem do array muda
 * entre boots, dependendo de qual monitor o Windows enumera primeiro e de a
 * telinha USB ter subido antes ou depois dos outros. Entao procuramos pelas
 * caracteristicas do display (posicao e resolucao), do criterio mais forte para
 * o mais fraco:
 *
 *   1. Posicao + resolucao batem com TARGET_DISPLAY (dentro da tolerancia).
 *   2. So a resolucao bate (a telinha foi movida no arranjo de monitores).
 *   3. Nada bate -> devolve null e o app abre em janela normal.
 *
 * @returns {{display: Electron.Display, matchedBy: string} | null}
 */
function findTargetDisplay() {
  const displays = screen.getAllDisplays();

  const exact = displays.find((d) => matchesSize(d) && matchesPosition(d));
  if (exact) {
    return { display: exact, matchedBy: 'posicao+resolucao' };
  }

  const bySize = displays.find((d) => matchesSize(d));
  if (bySize) {
    return { display: bySize, matchedBy: 'resolucao' };
  }

  return null;
}

function matchesSize(display) {
  const { width, height } = display.bounds;
  return width === TARGET_DISPLAY.width && height === TARGET_DISPLAY.height;
}

function matchesPosition(display) {
  const { x, y } = display.bounds;
  return (
    Math.abs(x - TARGET_DISPLAY.x) <= DISPLAY_POSITION_TOLERANCE &&
    Math.abs(y - TARGET_DISPLAY.y) <= DISPLAY_POSITION_TOLERANCE
  );
}

/** Resumo legivel dos monitores, util para diagnosticar quando a telinha some. */
function describeDisplays() {
  return screen.getAllDisplays().map((d) => ({
    id: d.id,
    bounds: d.bounds,
    scaleFactor: d.scaleFactor,
    internal: d.internal
  }));
}

module.exports = { findTargetDisplay, describeDisplays };
