/** Avaliações que o modelo já usa e quantas ele pede antes de recomendar (de /api/state). */
export interface Learning {
  labels: number;
  needed: number;
}

/** Quanto falta para o app aprender com as avaliações, ou o que ele já aprendeu. */
export function learningText(l: Learning | null): string {
  if (!l) return '';
  if (l.labels >= l.needed) return `O app já aprendeu com ${l.labels} avaliações e recomenda uma das variações.`;
  const left = l.needed - l.labels;
  return `Faltam ${left} ${left === 1 ? 'avaliação' : 'avaliações'} para o app começar a recomendar.`;
}
