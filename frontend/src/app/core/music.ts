const NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
const BLACK = new Set([1, 3, 6, 8, 10]);

/** Nome da nota; altura fracionária (voz com afinação exata) mostra a nota mais próxima. */
export function noteName(pitch: number): string {
  const p = Math.round(pitch);
  return NAMES[((p % 12) + 12) % 12] + (Math.floor(p / 12) - 1);
}

export const isBlack = (pitch: number): boolean => BLACK.has(((pitch % 12) + 12) % 12);
export const pitchHz = (pitch: number): number => 440 * 2 ** ((pitch - 69) / 12);
export const gainOf = (db: number): number => 10 ** (db / 20);

/** "1:30" ou "90" em segundos; vazio = `null`; inválido = `NaN`. */
export function parseTime(text: string): number | null {
  const value = text.trim().replace(',', '.');
  if (!value) return null;
  const match = /^(?:(\d+):)?(\d+(?:\.\d+)?)$/.exec(value);
  return match ? Number(match[1] ?? 0) * 60 + Number(match[2]) : NaN;
}

export function clock(seconds: number | null | undefined): string {
  if (!seconds) return '';
  const total = Math.round(seconds);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
}

// .txt = música do UltraStar (karaokê): o servidor converte a voz em .mid
export const isNotesFile = (name: string): boolean => /\.(midi?|nbs|txt)$/i.test(name);
export const withoutMidiExt = (name: string): string => name.replace(/\.midi?$/i, '');
