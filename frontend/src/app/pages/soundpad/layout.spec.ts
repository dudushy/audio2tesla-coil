import { ALL_NOTES, padColumns, pianoRows } from './layout';

const phone = { width: 380, height: 600, unit: 2 };
const desktop = { width: 1800, height: 600, unit: 3 };

describe('layout do Soundpad', () => {
  it('mostra uma oitava por linha, ou meia no celular em pé', () => {
    expect(padColumns(ALL_NOTES.length, desktop)).toBe(12);
    expect(padColumns(ALL_NOTES.length, phone)).toBe(6);
  });

  it('escolhe colunas que cabem com poucas notas', () => {
    expect(padColumns(1, desktop)).toBe(1);
    const cols = padColumns(20, phone);
    expect(cols).toBeGreaterThan(1);
    expect(cols).toBeLessThanOrEqual(12);
  });

  it('começa e termina o piano em tecla branca e apaga as não calibradas', () => {
    const keys = pianoRows([61, 62, 66], desktop).flat();
    expect(keys[0].pitch).toBe(60);
    expect(keys[keys.length - 1].pitch).toBe(67);
    expect(keys.filter((k) => !k.off).map((k) => k.pitch)).toEqual([61, 62, 66]);
  });

  it('desenha sem notas calibradas', () => {
    expect(pianoRows([], desktop).flat().every((k) => k.off)).toBe(true);
  });
});
