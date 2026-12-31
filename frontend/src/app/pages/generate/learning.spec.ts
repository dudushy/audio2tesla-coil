import { learningText } from './learning';

describe('learningText', () => {
  it('diz quantas avaliações faltam, no singular e no plural', () => {
    expect(learningText({ labels: 0, needed: 10 })).toBe('Faltam 10 avaliações para o app começar a recomendar.');
    expect(learningText({ labels: 9, needed: 10 })).toBe('Faltam 1 avaliação para o app começar a recomendar.');
  });

  it('diz quando o app já aprendeu e fica vazio sem dados do servidor', () => {
    expect(learningText({ labels: 12, needed: 10 })).toBe(
      'O app já aprendeu com 12 avaliações e recomenda uma das variações.',
    );
    expect(learningText(null)).toBe('');
  });
});
