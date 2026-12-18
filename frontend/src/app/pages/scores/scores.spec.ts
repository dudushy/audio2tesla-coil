import { whenText } from './history-list';
import { pushRecent } from './scores';

describe('pushRecent', () => {
  it('põe a busca no topo sem repetir e corta no máximo', () => {
    expect(pushRecent(['Zelda', 'mario'], 'Mario')).toEqual(['Mario', 'Zelda']);
    expect(pushRecent(['a', 'b', 'c'], 'd', 3)).toEqual(['d', 'a', 'b']);
    expect(pushRecent(['a'], '   ')).toEqual(['a']);
  });
});

describe('whenText', () => {
  const now = Date.UTC(2026, 11, 18, 12);
  it('diz quando a música foi usada', () => {
    expect(whenText(now / 1000 - 20, now)).toBe('agora');
    expect(whenText(now / 1000 - 5 * 60, now)).toBe('há 5 min');
    expect(whenText(now / 1000 - 3 * 3600, now)).toBe('há 3 h');
    expect(whenText(now / 1000 - 30 * 3600, now)).toBe('ontem');
    expect(whenText(now / 1000 - 6 * 86400, now)).toBe('12/12');
  });
});
