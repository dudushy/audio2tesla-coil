import { HUM_PICK, NOTES_PICK, PRESETS, countVariations } from './variations';

describe('countVariations', () => {
  it('conta as escolhas simples', () => {
    expect(countVariations(PRESETS.auto, false)).toBe(1);
    expect(countVariations(PRESETS.voice, false)).toBe(1);
    expect(countVariations(PRESETS.instrument, false)).toBe(2);
    expect(countVariations(HUM_PICK, false)).toBe(1);
  });

  it('em arquivo de notas ignora os métodos só de áudio', () => {
    expect(countVariations(NOTES_PICK, true)).toBe(2);
    expect(countVariations(PRESETS.auto, true)).toBe(0);
  });

  it('conta uma vez só as combinações que usam o mesmo modelo', () => {
    const separators = ['demucs', 'roformer'];
    // mix não separa; piano usa sempre o de 6 partes; other com RoFormer cai no Demucs
    expect(countVariations({ methods: ['melody'], stems: ['mix'], separators }, false)).toBe(1);
    expect(countVariations({ methods: ['melody'], stems: ['piano'], separators }, false)).toBe(1);
    expect(countVariations({ methods: ['melody'], stems: ['other'], separators }, false)).toBe(1);
    expect(countVariations({ methods: ['melody'], stems: ['vocals'], separators }, false)).toBe(2);
  });

  it('gera o automático uma vez, com quantas partes forem', () => {
    const pick = { methods: ['auto', 'melody'], stems: ['mix', 'other'], separators: ['demucs'] };
    expect(countVariations(pick, false)).toBe(3);
  });

  it('gera melodia + baixo uma vez, como o automático', () => {
    const pick = { methods: ['auto', 'melobass', 'melody'], stems: ['mix', 'other'], separators: ['demucs'] };
    expect(countVariations(pick, false)).toBe(4);
    expect(countVariations({ ...pick, methods: ['melobass'] }, true)).toBe(1);
  });

  it('o inteligente tem um número fixo de variações', () => {
    expect(countVariations(PRESETS.smart, false)).toBe(6);
    expect(countVariations(PRESETS.smart, true)).toBe(4);
  });
});
