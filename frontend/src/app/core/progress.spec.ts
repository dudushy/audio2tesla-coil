import { batchValue, elapsedText, remainingText } from './progress';

describe('progress', () => {
  it('diz o tempo restante arredondado para cima', () => {
    expect(remainingText(null)).toBe('calculando o tempo…');
    expect(remainingText(3)).toBe('quase pronto');
    expect(remainingText(41)).toBe('~45 s restantes');
    expect(remainingText(61)).toBe('~2 min restantes');
    expect(remainingText(3600)).toBe('~1 h restantes');
    expect(remainingText(4210)).toBe('~1 h 11 min restantes');
  });

  it('mostra o decorrido como relógio', () => {
    expect(elapsedText(35)).toBe('0:35');
    expect(elapsedText(725)).toBe('12:05');
    expect(elapsedText(3729)).toBe('1:02:09');
  });

  it('calcula a fração do lote sem chegar a 100% antes do fim', () => {
    expect(batchValue({ eta: 30, elapsed: 30, ahead: 0, rough: false })).toBe(0.5);
    expect(batchValue({ eta: 0, elapsed: 0, ahead: 0, rough: false })).toBe(0);
    expect(batchValue({ eta: 0, elapsed: 90, ahead: 0, rough: false })).toBe(0.99);
  });
});
