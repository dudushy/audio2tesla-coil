/** Andamento de uma variação, como o servidor mede (ver `progress.py`). */
export interface JobProgress {
  /** 0..1; só chega a 1 quando a variação fica pronta. */
  value: number;
  /** Segundos que faltam; `null` = ainda calculando. */
  eta: number | null;
  elapsed: number;
  stage: string | null;
  /** A duração da música ainda é desconhecida (link não baixado): a previsão é grosseira. */
  rough?: boolean;
}

/** Previsão do lote inteiro, contando a fila de outros lotes à frente. */
export interface BatchProgress {
  eta: number;
  elapsed: number;
  /** Variações de outros lotes que rodam antes destas. */
  ahead: number;
  rough: boolean;
}

/** "~40 s", "~3 min", "~1 h 10 min": arredonda para cima, sem prometer precisão que não há. */
export function remainingText(seconds: number | null | undefined): string {
  if (seconds == null) return 'calculando o tempo…';
  if (seconds < 5) return 'quase pronto';
  if (seconds < 60) return `~${Math.ceil(seconds / 5) * 5} s restantes`;
  const minutes = Math.ceil(seconds / 60);
  if (minutes < 60) return `~${minutes} min restantes`;
  const rest = minutes % 60;
  return `~${Math.floor(minutes / 60)} h${rest ? ` ${rest} min` : ''} restantes`;
}

/** Tempo decorrido como relógio: "0:35", "12:05", "1:02:09". */
export function elapsedText(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`;
}

/** Fração do lote pelo tempo: decorrido / (decorrido + restante). */
export const batchValue = (p: BatchProgress): number =>
  p.elapsed + p.eta > 0 ? Math.min(p.elapsed / (p.elapsed + p.eta), 0.99) : 0;
