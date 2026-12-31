import { restoreText } from './backup-card';

describe('restoreText', () => {
  const base = { feedback: 0, ratings: 4, feedback_notes: 0, history: 0, device: 'none' as const };

  it('conta o que entrou, no singular e no plural', () => {
    expect(restoreText({ ...base, feedback: 1, history: 3, device: 'restored' })).toBe(
      'Backup restaurado: 1 avaliação nova, 3 músicas novas no histórico e a calibragem. Total de avaliações: 4.',
    );
    expect(restoreText({ ...base, feedback: 2 })).toBe(
      'Backup restaurado: 2 avaliações novas. Total de avaliações: 4.',
    );
  });

  it('conta as notas editadas, mesmo sem avaliação nova', () => {
    expect(restoreText({ ...base, feedback_notes: 1 })).toBe(
      'Backup restaurado: 1 nota editada. Total de avaliações: 4.',
    );
    expect(restoreText({ ...base, feedback: 1, feedback_notes: 2, history: 1 })).toBe(
      'Backup restaurado: 1 avaliação nova, 2 notas editadas e 1 música nova no histórico. Total de avaliações: 4.',
    );
  });

  it('diz quando não havia nada novo e quando a calibragem foi mantida', () => {
    expect(restoreText({ ...base, device: 'kept' })).toBe(
      'Nada novo neste backup: tudo já estava aqui. A calibragem atual foi mantida. Total de avaliações: 4.',
    );
  });
});
