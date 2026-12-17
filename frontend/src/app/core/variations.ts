/** Regras de quais variações serão geradas (as mesmas do servidor, `batch_plan`). */
export interface Pick {
  methods: readonly string[];
  stems: readonly string[];
  separators: readonly string[];
}

export type Preset = 'auto' | 'smart' | 'voice' | 'instrument' | 'custom';

const make = (methods: string[], stems: string[]): Pick => ({
  methods,
  stems,
  separators: ['demucs'],
});

export const PRESETS: Record<Exclude<Preset, 'custom'>, Pick> = {
  auto: make(['auto'], ['mix']),
  smart: make(['smart'], ['mix']),
  voice: make(['exact'], ['vocals']),
  instrument: make(['melody'], ['mix', 'other']),
};
/** Arquivo de notas não tem voz nem partes: transcrição e todas as trilhas. */
export const NOTES_PICK = make(['melody', 'all'], ['mix']);
/** Cantarolar é uma voz só: afinação exata, sem separar. */
export const HUM_PICK = make(['exact'], ['mix']);

const AUDIO_ONLY = new Set(['exact', 'vocalpitch', 'mt3', 'auto']);

/** Separam a música por conta própria: uma variação só, seja qual for a parte. */
const WHOLE_SONG = new Set(['auto', 'melobass']);

/** Mesmo modelo = mesmo resultado: só combinações diferentes contam. */
function modelFor(stem: string, separator: string): string {
  if (stem === 'mix') return 'none';
  if (stem === 'piano' || stem === 'guitar') return '6s';
  if (separator === 'roformer') return stem === 'vocals' ? 'roformer' : 'demucs';
  return separator;
}

/** Variações do lote inteligente (as mesmas de `SMART_AUDIO` e `SMART_NOTES` no servidor). */
export const SMART_COUNT = { audio: 6, notes: 4 };

export function countVariations(pick: Pick, notesFile: boolean): number {
  if (pick.methods.includes('smart')) return notesFile ? SMART_COUNT.notes : SMART_COUNT.audio;
  if (notesFile) return pick.methods.filter((m) => !AUDIO_ONLY.has(m)).length;
  const combos = new Set(
    pick.stems.flatMap((stem) => pick.separators.map((sep) => `${stem}:${modelFor(stem, sep)}`)),
  );
  const perStem = pick.methods.filter((m) => m !== 'all' && !WHOLE_SONG.has(m)).length;
  return combos.size * perStem + pick.methods.filter((m) => WHOLE_SONG.has(m)).length;
}
