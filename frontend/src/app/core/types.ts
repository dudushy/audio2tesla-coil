import type { BatchProgress, JobProgress } from './progress';

/** Formatos da API do servidor (FastAPI, `src/coil_prep/web/app.py`). */
export type JobStatus = 'queued' | 'running' | 'done' | 'error' | 'canceled';

export interface Scores {
  total: number;
  note: number;
  onset: number;
  envelope: number;
  brightness: number | null;
}

export interface StylePreset {
  id: string;
  label: string;
  duty: number;
  gate: number;
  scores: Scores | null;
}

export interface MidiPart {
  id: number;
  name: string;
  notes: number;
  lo: number;
  hi: number;
  used: number;
}

export interface JobResult {
  min_hz: number;
  max_hz: number;
  notes: number;
  segments: number;
  overlap: number;
  overlap_warning: boolean;
  shift: number;
  out_of_range: number;
  median_note_ms: number;
  moved: number;
  moved_warning: boolean;
  range_warning: boolean;
  fast_warning: boolean;
  peak_db: number;
  ok: boolean;
  has_original: boolean;
  parts: MidiPart[];
  part: number | null;
  style: string;
  fidelity: { presets?: StylePreset[] } | null;
  lead: 'voice' | 'instrument' | '';
  bpm: number | null;
  /** Nota comum entre as formas do lote inteligente (0..1); null = não medida. */
  grade?: number | null;
}

export interface Job {
  id: string;
  status: JobStatus;
  message: string;
  error: string | null;
  batch: string | null;
  variant: string;
  source: string;
  stem: string;
  /** Só enquanto gera. */
  progress?: JobProgress;
  result?: JobResult;
}

export interface Batch {
  id: string;
  jobs: Job[];
  /** Nome legível da música (sem o hash do arquivo); vazio = link ainda não baixado. */
  title?: string;
  progress?: BatchProgress;
  /** Variação marcada como a que soou melhor (uma por lote). */
  picked?: string | null;
  /** Chance de 👍 que o app aprendeu a dar a cada variação pronta (vazio = ainda aprendendo). */
  learned?: Record<string, number>;
}

export interface Profile {
  min_hz: number;
  max_hz: number;
  notes?: number[];
}

export interface AppState {
  tags: string[];
  suggestion: string | null;
  ratings: number;
  /** Avaliações que o modelo já usa e quantas ele pede antes de recomendar. */
  learning?: { labels: number; needed: number };
  profile: Profile | null;
  /** Menor e maior nota MIDI testadas na calibragem. */
  coil_notes: [number, number];
  peak_db: number;
}

/** Nota em segundos e número MIDI; `id` de texto = criada na tela, ainda sem id do servidor. */
export interface Note {
  id: number | string | null;
  start: number;
  end: number;
  pitch: number;
}

export interface NotesPayload {
  notes: Note[];
  generated: Note[];
  min_pitch: number;
  max_pitch: number;
  min_hz: number;
  max_hz: number;
  peak_db: number;
}

export type LibraryAction =
  | { type: 'unavailable'; reason: string }
  | { type: 'link'; url: string }
  | { type: 'movements'; file: string }
  | { type: 'generate'; endpoint: string; body: unknown };

export interface LibraryItem {
  title: string;
  subtitle?: string;
  detail?: string;
  action: LibraryAction;
}

export interface LibrarySource {
  id: string;
  label: string;
  kind: string;
  url: string;
  about: string;
  results: LibraryItem[];
  total?: number | null;
  has_next?: boolean;
  error?: string | null;
}

/** Prateleira da biblioteca: o que é mais baixado em um acervo. */
export interface Shelf {
  id: string;
  title: string;
  about: string;
  source: string;
  results: LibraryItem[];
  error?: string | null;
}

/** Música já usada (acervo, link, arquivo ou gravação), guardada no servidor. */
export interface HistoryEntry {
  id: string;
  kind: 'acervo' | 'link' | 'arquivo' | 'gravação';
  title: string;
  origin: string;
  used: number;
  uses: number;
  url: string;
  /** O arquivo está no servidor: gerar de novo não baixa nada. */
  cached: boolean;
  available: boolean;
}

export interface Piece {
  file: string;
  title: string;
  composer?: string;
  opus?: string;
  instrument?: string;
  license?: string;
  url?: string;
  part?: number;
}
