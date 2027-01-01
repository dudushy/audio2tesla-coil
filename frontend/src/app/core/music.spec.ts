import { clock, isNotesFile, noteName, parseTime, pitchHz } from './music';

describe('music', () => {
  it('dá nome às notas, inclusive com altura fracionária', () => {
    expect(noteName(60)).toBe('C4');
    expect(noteName(24)).toBe('C1');
    expect(noteName(68.7)).toBe('A4');
    expect(pitchHz(69)).toBe(440);
  });

  it('lê trechos em segundos ou min:seg', () => {
    expect(parseTime('')).toBeNull();
    expect(parseTime('90')).toBe(90);
    expect(parseTime('1:30')).toBe(90);
    expect(parseTime('0:05,5')).toBe(5.5);
    expect(parseTime('abc')).toBeNaN();
    expect(parseTime('1:2:3')).toBeNaN();
  });

  it('formata a duração sem passar de 59 s', () => {
    expect(clock(59.7)).toBe('1:00');
    expect(clock(65)).toBe('1:05');
    expect(clock(null)).toBe('');
  });

  it('reconhece arquivos de notas', () => {
    expect(isNotesFile('a.MID')).toBe(true);
    expect(isNotesFile('a.nbs')).toBe(true);
    expect(isNotesFile('Banda - Música.txt')).toBe(true);
    for (const name of ['a.musicxml', 'a.MXL', 'a.xml', 'a.abc', 'a.rtttl', 'a.kar', 'a.ino', 'a.gcode']) expect(isNotesFile(name)).toBe(true);
    expect(isNotesFile('a.pdf')).toBe(false);
    expect(isNotesFile('a.mp3')).toBe(false);
  });
});
