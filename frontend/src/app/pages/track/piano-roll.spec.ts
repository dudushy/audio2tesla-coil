import { PianoRoll, type RollEvents } from './piano-roll';

const noop = () => undefined;

function setup(events: Partial<RollEvents> = {}) {
  // jsdom não tem canvas, matchMedia nem ResizeObserver: o desenho vira um buraco negro
  const ctx = new Proxy({}, { get: () => noop, set: () => true });
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(ctx as never);
  vi.stubGlobal('matchMedia', () => ({ matches: false }));
  vi.stubGlobal('ResizeObserver', class { observe = noop; disconnect = noop; });
  const canvas = document.createElement('canvas');
  const all = { change: noop, seek: noop, preview: noop, togglePlay: noop, select: noop, tool: noop };
  const roll = new PianoRoll(canvas, { ...all, ...events });
  const notes = [
    { id: 1, start: 0, end: 0.5, pitch: 60 },
    { id: 2, start: 1, end: 1.5, pitch: 62 },
  ];
  roll.setData({ notes, generated: notes, minPitch: 55, maxPitch: 72 });
  const press = (key: string, init: KeyboardEventInit = {}) =>
    canvas.dispatchEvent(new KeyboardEvent('keydown', { key, cancelable: true, ...init }));
  return { roll, press };
}

describe('PianoRoll', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('edita por valores e recusa o que sai dos limites', () => {
    const { roll } = setup();
    expect(roll.edit(1, { pitch: 65 })).toBe(true);
    expect(roll.edit(1, { pitch: 80 })).toBe(false);
    expect(roll.edit(1, { start: -1 })).toBe(false);
    expect(roll.edit(1, { end: 0.01 })).toBe(false);
    expect(roll.edit(1, { start: NaN })).toBe(false);
    expect(roll.notes[0]).toEqual({ id: 1, start: 0, end: 0.5, pitch: 65 });
    expect(roll.dirty).toBe(true);
  });

  it('aceita a duração mínima de 20 ms', () => {
    const { roll } = setup();
    expect(roll.edit(2, { end: 1 + 20 / 1000 })).toBe(true);
  });

  it('desfaz e refaz', () => {
    const { roll } = setup();
    roll.remove(1);
    expect(roll.notes).toHaveLength(1);
    roll.undo();
    expect(roll.notes).toHaveLength(2);
    roll.redo();
    expect(roll.notes).toHaveLength(1);
  });

  it('cria nota no fim, e o servidor é quem dá o id', () => {
    const { roll } = setup();
    roll.addAtEnd();
    const last = roll.getNotes().at(-1)!;
    expect(last).toMatchObject({ id: null, start: 1.52, pitch: 62 });
  });

  it('move a seleção pelo teclado sem sair da faixa', () => {
    const { roll, press } = setup();
    press('a', { ctrlKey: true });
    press('ArrowUp', { shiftKey: true });
    expect(roll.notes.map((n) => n.pitch)).toEqual([70, 72]);
    press('ArrowLeft');
    expect(roll.notes[0].start).toBe(0);
    press('z', { ctrlKey: true });
    expect(roll.notes.map((n) => n.pitch)).toEqual([60, 62]);
  });

  it('toca e pausa com a barra de espaço', () => {
    const togglePlay = vi.fn();
    const { press } = setup({ togglePlay });
    press(' ');
    press(' ', { repeat: true });
    expect(togglePlay).toHaveBeenCalledTimes(1);
  });
});
