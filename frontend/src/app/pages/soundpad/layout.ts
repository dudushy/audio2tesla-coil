/** Geometria do Soundpad: quais notas aparecem e como elas ocupam a tela. Só contas, sem DOM. */
import { isBlack } from '../../core/music';

/** C1 a B8 em MIDI, as mesmas notas testadas na calibragem. */
export const LOW = 24;
export const HIGH = 119;
export const ALL_NOTES = Array.from({ length: HIGH - LOW + 1 }, (_, i) => LOW + i);

/** Uma cor (matiz) por oitava, de C1 a C8. */
const HUES = [270, 215, 185, 140, 90, 45, 10, 325];
export const hueOf = (p: number): number =>
  HUES[Math.min(Math.floor((p - LOW) / 12), HUES.length - 1)];

export interface Size {
  width: number;
  height: number;
  /** pixels de uma responsive-unit */
  unit: number;
}

/**
 * Colunas das pads. Todas as notas: 12 (uma oitava por linha), ou 6 em tela estreita. Só a faixa calibrada: o número
 * que deixa as pads maiores no espaço disponível.
 */
export function padColumns(count: number, { width, height, unit }: Size): number {
  if (count === ALL_NOTES.length) return width < 280 * unit && height > width * 0.8 ? 6 : 12;
  let best = 1;
  let score = 0;
  for (let cols = 1; cols <= Math.min(count, 12); cols++) {
    const rows = Math.ceil(count / cols);
    // lado menor da pad, preferindo a última linha completa
    const side = Math.min(width / cols, height / rows) * (0.7 + (0.3 * count) / (cols * rows));
    if (side > score) {
      score = side;
      best = cols;
    }
  }
  return best;
}

export interface PianoKey {
  pitch: number;
  black: boolean;
  /** não calibrada: continua no desenho, mas não toca */
  off: boolean;
  /** posição e largura em % da fileira */
  left: number;
  width: number;
}

/**
 * O teclado inteiro não cabe numa linha: é dividido em fileiras de oitavas (a mais grave primeiro; o CSS empilha de
 * baixo para cima), com o número de oitavas por fileira que deixa as teclas maiores.
 */
export function pianoRows(shown: readonly number[], { width, height }: Size): PianoKey[][] {
  let lo = shown[0] ?? 60;
  let hi = shown[shown.length - 1] ?? 72;
  if (isBlack(lo)) lo -= 1; // começa e termina em tecla branca
  if (isBlack(hi)) hi += 1;
  const octaves: number[][] = [];
  for (let p = lo; p <= hi; p++) {
    if (p === lo || p % 12 === 0) octaves.push([]);
    octaves[octaves.length - 1].push(p);
  }
  let perRow = 1;
  let score = 0;
  for (let n = 1; n <= octaves.length; n++) {
    // tecla de piano: cerca de 3,5 vezes mais alta que larga
    const side = Math.min((width / (7 * n)) * 3.5, height / Math.ceil(octaves.length / n));
    if (side > score) {
      score = side;
      perRow = n;
    }
  }
  const rows: number[][] = [];
  for (let i = 0; i < octaves.length; i += perRow) rows.push(octaves.slice(i, i + perRow).flat());
  const whites = (row: number[]) => row.filter((p) => !isBlack(p)).length;
  const white = 100 / Math.max(...rows.map(whites)); // mesma largura de tecla em todas as fileiras
  const playable = new Set(shown);
  return rows.map((row) => {
    let placed = 0;
    return row.map((pitch) => {
      const black = isBlack(pitch);
      const left = (black ? placed - 0.32 : placed) * white;
      if (!black) placed += 1;
      return { pitch, black, off: !playable.has(pitch), left, width: (black ? 0.64 : 1) * white };
    });
  });
}
