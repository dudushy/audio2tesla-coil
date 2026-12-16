/*
 * Piano roll monofônico em canvas, sem dependências. Tempos em segundos, alturas em números MIDI.
 * Ferramentas: Selecionar (arrasto = seleção em retângulo) e Desenhar (arrasto = cria nota).
 * Mouse: botão direito exclui, Ctrl+arrasto copia, Alt ignora a grade, roda = rolar, Ctrl+roda = zoom.
 * Toque: arrasto curto = rolar, segurar e arrastar = seleção em retângulo, pinça = zoom, 2 dedos = rolar.
 *
 * As medidas do desenho são múltiplos da responsive-unit (`unit` = quantos pixels ela vale agora).
 */
import { isBlack, noteName } from '../../core/music';
import type { Note } from '../../core/types';
import { unitPx } from '../../core/unit';

export type Tool = 'select' | 'draw';
type Id = Note['id'];
type Clip = Omit<Note, 'id'>;

export interface RollEvents {
  change(): void;
  seek(time: number): void;
  preview(pitch: number): void;
  togglePlay(): void;
  select(notes: Note[]): void;
  tool(tool: Tool): void;
}

interface Point {
  x: number;
  y: number;
}

type Mode = 'seek' | 'pan' | 'pending' | 'marquee' | 'move' | 'resize-start' | 'resize-end' | 'draw';

interface Drag extends Point {
  mode: Mode;
  moved: boolean;
  touch: boolean;
  /** instante e altura sob o ponteiro no início */
  time: number;
  pitch: number;
  scroll: number;
  snap: string;
  pushed: boolean;
  group: Note[];
  orig: Note[];
  ref: Note | null;
  lastPitch: number;
  baseSel: Set<Id>;
}

export const MIN_DUR = 0.02;
const TAP_MS = 350;
const HOLD_MS = 380;
const MIN_PPS = 5;
const MAX_PPS = 400;

const r3 = (v: number): number => Math.round(v * 1000) / 1000;
const clone = (n: Note): Note => ({ id: n.id, start: n.start, end: n.end, pitch: n.pitch });
const coarse = (): boolean => matchMedia('(pointer: coarse)').matches;
const clamp = (v: number, lo: number, hi: number): number => Math.max(lo, Math.min(hi, v));

export class PianoRoll {
  notes: Note[] = [];
  generated: Note[] = [];
  minPitch = 48;
  maxPitch = 84;
  dirty = false;
  follow = true;

  private readonly ctx: CanvasRenderingContext2D;
  private clip: Clip[] = [];
  private unit = 2;
  private pps = 80;
  private scrollX = 0;
  private playTime = 0;
  private duration = 10;
  private audioDuration = 0;
  private tool: Tool = 'select';
  private snapStep = 0.05;
  private playing = false;
  private readonly lastLen = 0.2;
  private sel = new Set<Id>();
  private undoStack: string[] = [];
  private redoStack: string[] = [];
  private drag: Drag | null = null;
  private last: (Point & { alt: boolean }) | null = null;
  private lastTap: (Point & { t: number }) | null = null;
  private created = 0;
  private lastSelKey = '';
  private readonly pointers = new Map<number, Point>();
  private gesture: { distance: number; pps: number; time: number } | null = null;
  private spaceDown = false;
  private hold: ReturnType<typeof setTimeout> | undefined;
  private raf = 0;
  private readonly abort = new AbortController();
  private readonly resizer = new ResizeObserver(() => requestAnimationFrame(() => this.resize()));
  private readonly themes = new MutationObserver(() => this.draw());

  constructor(
    private readonly canvas: HTMLCanvasElement,
    private readonly on: RollEvents,
  ) {
    this.ctx = canvas.getContext('2d')!;
    canvas.tabIndex = 0;
    const { signal } = this.abort;
    canvas.addEventListener('pointerdown', (e) => this.down(e), { signal });
    canvas.addEventListener('pointermove', (e) => this.move(e), { signal });
    canvas.addEventListener('pointerup', (e) => this.up(e), { signal });
    canvas.addEventListener('pointercancel', (e) => this.cancel(e), { signal });
    canvas.addEventListener('contextmenu', (e) => e.preventDefault(), { signal });
    canvas.addEventListener('keydown', (e) => this.key(e), { signal });
    canvas.addEventListener(
      'keyup',
      (e) => {
        if (e.key === ' ') this.spaceDown = false;
      },
      { signal },
    );
    canvas.addEventListener('wheel', (e) => this.wheel(e), { passive: false, signal });
    this.resizer.observe(canvas);
    this.themes.observe(document.documentElement, { attributeFilter: ['data-theme'] });
  }

  destroy(): void {
    this.abort.abort();
    this.resizer.disconnect();
    this.themes.disconnect();
    clearTimeout(this.hold);
    cancelAnimationFrame(this.raf);
    this.drag = null;
  }

  // ---------- dados ----------
  setData(data: { notes: Note[]; generated: Note[]; minPitch: number; maxPitch: number }): void {
    this.notes = data.notes.map(clone);
    this.generated = data.generated.map(clone);
    this.minPitch = data.minPitch;
    this.maxPitch = data.maxPitch;
    this.sel.clear();
    this.undoStack = [];
    this.redoStack = [];
    this.dirty = false;
    this.updateDuration();
    this.scrollX = 0;
    this.resize();
  }

  /** Notas novas ainda não têm id inteiro: o servidor atribui. */
  getNotes(): Note[] {
    return this.notes.map((n) => ({ ...clone(n), id: Number.isInteger(n.id) ? n.id : null }));
  }

  sorted(): Note[] {
    return [...this.notes].sort((a, b) => a.start - b.start || a.pitch - b.pitch);
  }

  undo(): void {
    this.travel(this.undoStack, this.redoStack);
  }

  redo(): void {
    this.travel(this.redoStack, this.undoStack);
  }

  private travel(from: string[], to: string[]): void {
    const snap = from.pop();
    if (snap === undefined) return;
    to.push(this.snapshot());
    this.notes = JSON.parse(snap);
    this.sel.clear();
    this.markDirty();
  }

  deleteSelected(): void {
    if (!this.sel.size) return;
    this.pushUndo(this.snapshot());
    this.notes = this.notes.filter((n) => !this.sel.has(n.id));
    this.sel.clear();
    this.markDirty();
  }

  /** Edição por valores (lista de notas): mesmos limites do arrastar; `false` = valor recusado. */
  edit(id: Id, change: Partial<Clip>): boolean {
    const note = this.notes.find((n) => n.id === id);
    if (!note) return false;
    const next = { ...note, ...change };
    if (![next.start, next.end, next.pitch].every(Number.isFinite)) return false;
    if (next.start < 0 || next.end - next.start < MIN_DUR - 1e-9) return false;
    if (next.pitch < this.minPitch || next.pitch > this.maxPitch) return false;
    this.pushUndo(this.snapshot());
    note.start = r3(next.start);
    note.end = r3(next.end);
    note.pitch = next.pitch;
    this.sel = new Set([id]);
    this.revealTime(note.start);
    this.markDirty();
    this.on.preview(note.pitch);
    return true;
  }

  remove(id: Id): void {
    this.sel = new Set([id]);
    this.deleteSelected();
  }

  addAtEnd(): Id {
    this.pushUndo(this.snapshot());
    const last = this.notes.reduce<Note | null>((m, n) => (!m || n.end > m.end ? n : m), null);
    const id = this.newId();
    const start = last ? r3(last.end + MIN_DUR) : 0;
    const pitch = last ? last.pitch : Math.round((this.minPitch + this.maxPitch) / 2);
    this.notes.push({ id, start, end: r3(start + this.lastLen), pitch });
    this.sel = new Set([id]);
    this.markDirty();
    this.revealTime(start);
    return id;
  }

  /** Duplica a seleção logo depois dela mesma. */
  duplicate(): void {
    const group = this.selected();
    if (!group.length) return;
    const t0 = Math.min(...group.map((n) => n.start));
    const t1 = Math.max(...group.map((n) => n.end));
    this.paste(t1, this.relative(group, t0));
  }

  private relative(group: Note[], t0: number): Clip[] {
    return group.map((n) => ({ start: r3(n.start - t0), end: r3(n.end - t0), pitch: n.pitch }));
  }

  private copy(): boolean {
    const group = this.selected();
    if (!group.length) return false;
    this.clip = this.relative(group, Math.min(...group.map((n) => n.start)));
    return true;
  }

  private paste(at = this.playTime, items = this.clip): void {
    if (!items.length) return;
    this.pushUndo(this.snapshot());
    const t0 = Math.max(0, r3(at));
    const ids = new Set<Id>();
    for (const c of items) {
      const id = this.newId();
      ids.add(id);
      this.notes.push({ id, start: r3(t0 + c.start), end: r3(t0 + c.end), pitch: c.pitch });
    }
    this.sel = ids;
    this.markDirty();
    this.revealTime(t0);
  }

  private nudge(dt: number, dp: number): void {
    const group = this.selected();
    if (!group.length) return;
    const snap = this.snapshot();
    if (!this.shift(group, group.map(clone), dt, dp)) return;
    this.pushUndo(snap);
    this.markDirty();
    if (dp) this.on.preview(group[0].pitch);
  }

  /** Move o grupo a partir dos originais, respeitando início >= 0 e a faixa da bobina. */
  private shift(group: Note[], orig: Note[], dt: number, dp: number): boolean {
    const pitches = orig.map((n) => n.pitch);
    const time = Math.max(dt, -Math.min(...orig.map((n) => n.start)));
    const pitch = Math.max(
      this.minPitch - Math.min(...pitches),
      Math.min(this.maxPitch - Math.max(...pitches), dp),
    );
    let changed = false;
    group.forEach((n, i) => {
      const start = r3(orig[i].start + time);
      const p = orig[i].pitch + pitch;
      if (n.start !== start || n.pitch !== p) changed = true;
      n.start = start;
      n.end = r3(orig[i].end + time);
      n.pitch = p;
    });
    return changed;
  }

  private overlapping(): Set<Id> {
    const bad = new Set<Id>();
    const s = this.sorted();
    for (let i = 1; i < s.length; i++) {
      if (s[i].start < s[i - 1].end - 1e-6) bad.add(s[i].id).add(s[i - 1].id);
    }
    return bad;
  }

  private newId(): string {
    return `n${++this.created}`;
  }

  private selected(): Note[] {
    return this.notes.filter((n) => this.sel.has(n.id));
  }

  private snapshot(): string {
    return JSON.stringify(this.notes);
  }

  private pushUndo(snap: string): void {
    this.undoStack.push(snap);
    if (this.undoStack.length > 200) this.undoStack.shift();
    this.redoStack = [];
  }

  private lastEnd(): number {
    return this.notes.reduce((m, n) => Math.max(m, n.end), 0);
  }

  private updateDuration(): void {
    this.duration = Math.max(this.lastEnd() + 1, this.audioDuration, 5);
  }

  private markDirty(): void {
    this.dirty = true;
    this.updateDuration();
    this.on.change();
    this.draw();
  }

  private snapT(t: number, bypass = false): number {
    return this.snapStep && !bypass ? r3(Math.round(t / this.snapStep) * this.snapStep) : r3(t);
  }

  // ---------- vista ----------
  private get labelW(): number {
    return 17 * this.unit;
  }
  private get rulerH(): number {
    return 9 * this.unit;
  }
  private get viewW(): number {
    return this.canvas.clientWidth - this.labelW;
  }
  private get rowH(): number {
    const rows = this.maxPitch - this.minPitch + 1;
    const [lo, hi, total] = coarse() ? [7, 11, 240] : [3.5, 8, 170];
    return clamp(Math.floor((total * this.unit) / rows), lo * this.unit, hi * this.unit);
  }

  private clampScroll(): void {
    const max = Math.max(0, this.duration * this.pps - this.viewW * 0.5);
    this.scrollX = clamp(this.scrollX, 0, max);
  }

  /** Zoom que mantém parado na tela o instante sob a coordenada `ax`. */
  zoom(factor: number, ax = this.labelW + this.viewW / 2): void {
    const t = this.t(ax);
    this.pps = clamp(this.pps * factor, MIN_PPS, MAX_PPS);
    this.scrollX = t * this.pps - (ax - this.labelW);
    this.clampScroll();
    this.draw();
  }

  fit(): void {
    this.pps = clamp(
      (this.viewW - 8 * this.unit) / (this.lastEnd() || this.duration),
      MIN_PPS,
      MAX_PPS,
    );
    this.scrollX = 0;
    this.draw();
  }

  private revealTime(t: number): void {
    const x = this.x(t);
    if (x >= this.labelW && x <= this.canvas.clientWidth - 10 * this.unit) return;
    this.scrollX = Math.max(0, t * this.pps - this.viewW * 0.25);
    this.clampScroll();
    this.draw();
  }

  setTool(tool: Tool): void {
    this.tool = tool;
    this.on.tool(tool);
    this.draw();
  }

  setSnap(step: number): void {
    this.snapStep = step;
    this.draw();
  }

  setPlaying(on: boolean): void {
    this.playing = on;
  }

  setPlayhead(t: number): void {
    this.playTime = t;
    if (this.follow && this.playing && !this.drag && !this.gesture) {
      const x = this.x(t);
      if (x > this.canvas.clientWidth - 15 * this.unit || x < this.labelW) {
        this.scrollX = Math.max(0, t * this.pps - this.viewW * 0.15);
        this.clampScroll();
      }
    }
    this.draw();
  }

  setAudioDuration(d: number): void {
    this.audioDuration = Number.isFinite(d) ? d : 0;
    this.updateDuration();
    this.draw();
  }

  // ---------- geometria ----------
  private x(t: number): number {
    return this.labelW + t * this.pps - this.scrollX;
  }
  private t(x: number): number {
    return (x - this.labelW + this.scrollX) / this.pps;
  }
  private y(p: number): number {
    return this.rulerH + (this.maxPitch - p) * this.rowH;
  }
  private pitchAt(y: number): number {
    return this.maxPitch - Math.floor((y - this.rulerH) / this.rowH);
  }

  /** Nota mais próxima do ponto, com tolerância `slop` em pixels (dedo). */
  private noteAt(x: number, y: number, slop = 0): Note | null {
    let best: Note | null = null;
    let distance = Infinity;
    const rh = this.rowH;
    for (const n of this.notes) {
      const ny = this.y(n.pitch);
      const x0 = this.x(n.start);
      const x1 = Math.max(this.x(n.end), x0 + 4);
      const dx = x < x0 ? x0 - x : x > x1 ? x - x1 : 0;
      const dy = y < ny ? ny - y : y > ny + rh ? y - ny - rh : 0;
      if (dx > slop || dy > slop || dx + dy >= distance) continue;
      distance = dx + dy;
      best = n;
    }
    return best;
  }

  private pos(e: MouseEvent): Point {
    const r = this.canvas.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  }

  // ---------- entrada ----------
  private newDrag(mode: Mode, { x, y }: Point, extra: Partial<Drag> = {}): Drag {
    return {
      mode,
      x,
      y,
      moved: false,
      touch: false,
      time: this.t(x),
      pitch: this.pitchAt(y),
      scroll: this.scrollX,
      snap: '',
      pushed: false,
      group: [],
      orig: [],
      ref: null,
      lastPitch: 0,
      baseSel: new Set(),
      ...extra,
    };
  }

  private down(e: PointerEvent): void {
    this.canvas.focus();
    this.canvas.setPointerCapture(e.pointerId);
    const p = this.pos(e);
    const { x, y } = p;
    this.pointers.set(e.pointerId, p);
    if (this.pointers.size === 2) return this.startGesture();
    if (this.pointers.size > 2) return;
    if (e.button === 2) {
      const n = this.noteAt(x, y);
      if (n) this.remove(n.id);
      return;
    }
    if (e.button === 1 || this.spaceDown) {
      this.drag = this.newDrag('pan', p);
      this.canvas.style.cursor = 'grabbing';
      return;
    }
    if (x < this.labelW && y >= this.rulerH) return this.on.preview(this.pitchAt(y));
    if (y < this.rulerH && x > this.labelW) {
      this.drag = this.newDrag('seek', p);
      return this.on.seek(Math.max(0, this.t(x)));
    }

    const touch = e.pointerType === 'touch';
    this.last = { x, y, alt: e.altKey };
    const base = { touch, snap: this.snapshot() };
    const hit = this.noteAt(x, y, touch ? 4 * this.unit : 0);
    if (hit) {
      if (!this.grab(e, p, hit, base)) return;
    } else if (this.tool === 'draw') {
      const pitch = this.pitchAt(y);
      if (pitch < this.minPitch || pitch > this.maxPitch) return;
      this.pushUndo(base.snap);
      const note = this.insert(Math.max(0, this.snapT(this.t(x), e.altKey)), pitch);
      this.drag = this.newDrag('draw', p, {
        ...base,
        group: [note],
        orig: [clone(note)],
        ref: clone(note),
        pushed: true,
      });
      this.markDirty();
    } else {
      if (!e.shiftKey) this.sel.clear();
      const drag = this.newDrag(touch ? 'pending' : 'marquee', p, {
        ...base,
        baseSel: new Set(this.sel),
      });
      this.drag = drag;
      if (touch) {
        // toque: segurar e arrastar = seleção em retângulo
        this.hold = setTimeout(() => {
          if (this.drag !== drag || drag.moved) return;
          drag.mode = 'marquee';
          navigator.vibrate?.(12);
          this.draw();
        }, HOLD_MS);
      }
    }
    this.startLoop();
    this.draw();
  }

  /** Começa a mover ou redimensionar a nota tocada; `false` = só tirou da seleção. */
  private grab(e: PointerEvent, p: Point, hit: Note, base: Partial<Drag>): boolean {
    if (e.shiftKey) {
      if (!this.sel.delete(hit.id)) this.sel.add(hit.id);
    } else if (!this.sel.has(hit.id)) {
      this.sel = new Set([hit.id]);
    }
    if (!this.sel.has(hit.id)) {
      this.drag = null;
      this.draw();
      return false;
    }
    const edge = (e.pointerType === 'touch' ? 7 : 3) * this.unit;
    let mode: Mode = 'move';
    if (this.x(hit.end) - this.x(hit.start) >= 2.5 * edge) {
      if (p.x > this.x(hit.end) - edge) mode = 'resize-end';
      else if (p.x < this.x(hit.start) + edge) mode = 'resize-start';
    }
    let group = this.selected();
    let pushed = false;
    if ((e.ctrlKey || e.metaKey) && mode === 'move') {
      // Ctrl+arrastar copia
      this.pushUndo(base.snap!);
      pushed = true;
      group = group.map((n) => ({ ...clone(n), id: this.newId() }));
      this.notes.push(...group);
      this.sel = new Set(group.map((n) => n.id));
      this.markDirty();
    }
    this.drag = this.newDrag(mode, p, {
      ...base,
      pushed,
      group,
      orig: group.map(clone),
      ref: clone(hit),
      lastPitch: hit.pitch,
    });
    this.on.preview(hit.pitch);
    return true;
  }

  private insert(start: number, pitch: number): Note {
    const note = { id: this.newId(), start, end: r3(start + this.lastLen), pitch };
    this.notes.push(note);
    this.sel = new Set([note.id]);
    this.on.preview(pitch);
    return note;
  }

  private move(e: PointerEvent): void {
    const p = this.pos(e);
    if (this.pointers.has(e.pointerId)) this.pointers.set(e.pointerId, p);
    if (this.gesture) return this.updateGesture();
    const d = this.drag;
    this.canvas.style.cursor = !d
      ? this.cursorAt(p.x, p.y)
      : d.mode === 'pan'
        ? 'grabbing'
        : d.mode === 'marquee'
          ? 'crosshair'
          : '';
    if (!d) return;
    this.last = { ...p, alt: e.altKey };
    this.update();
  }

  private update(): void {
    const d = this.drag;
    if (!d || !this.last) return;
    const { x, y, alt } = this.last;
    if (d.mode === 'seek') return this.on.seek(Math.max(0, this.t(x)));
    const slack = (d.touch ? 4 : 1.5) * this.unit;
    if (Math.abs(x - d.x) > slack || Math.abs(y - d.y) > slack) d.moved = true;
    if (d.mode === 'pending' && d.moved) {
      clearTimeout(this.hold);
      d.mode = 'pan';
    }
    if (d.mode === 'pan') {
      this.scrollX = d.scroll - (x - d.x);
      this.clampScroll();
      return this.draw();
    }
    if (d.mode === 'marquee') return this.marquee(d, x, y);
    if (!d.moved || !d.ref) return;

    const raw = this.t(x) - d.time;
    let changed = false;
    if (d.mode === 'move') {
      const dt = this.snapT(d.ref.start + raw, alt) - d.ref.start;
      changed = this.shift(d.group, d.orig, dt, this.pitchAt(y) - d.pitch);
      const pitch = (d.group.find((n) => n.id === d.ref!.id) ?? d.group[0]).pitch;
      if (pitch !== d.lastPitch) {
        d.lastPitch = pitch;
        this.on.preview(pitch);
      }
    } else if (d.mode === 'resize-end') {
      const dt = Math.max(
        this.snapT(d.ref.end + raw, alt) - d.ref.end,
        ...d.orig.map((o) => MIN_DUR - (o.end - o.start)),
      );
      d.group.forEach((n, i) => {
        const end = r3(d.orig[i].end + dt);
        changed ||= end !== n.end;
        n.end = end;
      });
    } else if (d.mode === 'resize-start') {
      const wanted = this.snapT(d.ref.start + raw, alt) - d.ref.start;
      const dt = Math.min(
        Math.max(wanted, -Math.min(...d.orig.map((o) => o.start))),
        ...d.orig.map((o) => o.end - o.start - MIN_DUR),
      );
      d.group.forEach((n, i) => {
        const start = r3(d.orig[i].start + dt);
        changed ||= start !== n.start;
        n.start = start;
      });
    } else if (d.mode === 'draw') {
      const n = d.group[0];
      const end = Math.max(r3(n.start + (this.snapStep || MIN_DUR)), this.snapT(this.t(x), alt));
      changed = end !== n.end;
      n.end = end;
    }
    if (!changed) return;
    if (!d.pushed) {
      this.pushUndo(d.snap);
      d.pushed = true;
    }
    this.markDirty();
  }

  private marquee(d: Drag, x: number, y: number): void {
    const ax = this.x(d.time);
    const [xa, xb] = [Math.min(x, ax), Math.max(x, ax)];
    const [ya, yb] = [Math.min(y, d.y), Math.max(y, d.y)];
    this.sel = new Set(d.baseSel);
    for (const n of this.notes) {
      const ny = this.y(n.pitch);
      const inside =
        this.x(n.end) >= xa && this.x(n.start) <= xb && ny + this.rowH >= ya && ny <= yb;
      if (inside) this.sel.add(n.id);
    }
    this.draw();
  }

  /** Rola sozinho quando o ponteiro fica perto da borda durante um arrasto. */
  private startLoop(): void {
    if (this.raf) return;
    const tick = (): void => {
      this.raf = 0;
      const d = this.drag;
      if (!d || !this.last) return;
      if (!['seek', 'pan', 'pending'].includes(d.mode) && (d.moved || d.mode === 'draw')) {
        const zone = 14 * this.unit;
        const { x } = this.last;
        const right = x - (this.canvas.clientWidth - zone);
        const left = this.labelW + zone - x;
        const v =
          right > 0 ? Math.min(zone, right) * 0.6 : left > 0 ? -Math.min(zone, left) * 0.6 : 0;
        if (v > 0 || (v < 0 && this.scrollX > 0)) {
          this.scrollX = Math.max(0, this.scrollX + v);
          this.update();
        }
      }
      this.raf = requestAnimationFrame(tick);
    };
    this.raf = requestAnimationFrame(tick);
  }

  private up(e: PointerEvent): void {
    const { x, y } = this.pos(e);
    this.pointers.delete(e.pointerId);
    clearTimeout(this.hold);
    const d = this.drag;
    this.drag = null;
    if (this.gesture) {
      if (this.pointers.size < 2) this.gesture = null;
      return;
    }
    if (!d || d.mode === 'seek') return;
    const empty = d.mode === 'pending' || d.mode === 'pan' || d.mode === 'marquee';
    if (empty && !d.moved && y >= this.rulerH && x >= this.labelW) {
      const now = performance.now();
      const tap = this.lastTap;
      if (tap && now - tap.t < TAP_MS && Math.hypot(x - tap.x, y - tap.y) < 7 * this.unit) {
        this.lastTap = null;
        this.addNote(x, y);
      } else {
        this.lastTap = { t: now, x, y };
        this.on.seek(Math.max(0, this.t(x)));
      }
    }
    this.draw();
  }

  private cancel(e: PointerEvent): void {
    this.pointers.delete(e.pointerId);
    clearTimeout(this.hold);
    this.drag = null;
    if (this.pointers.size < 2) this.gesture = null;
    this.draw();
  }

  private addNote(x: number, y: number): void {
    const pitch = this.pitchAt(y);
    if (pitch < this.minPitch || pitch > this.maxPitch) return;
    this.pushUndo(this.snapshot());
    this.insert(Math.max(0, this.snapT(this.t(x))), pitch);
    this.markDirty();
  }

  /** Pinça: zoom ancorado entre os dedos; arrastar com dois dedos também rola. */
  private startGesture(): void {
    clearTimeout(this.hold);
    this.drag = null;
    const [a, b] = [...this.pointers.values()];
    this.gesture = {
      distance: Math.max(20, Math.hypot(a.x - b.x, a.y - b.y)),
      pps: this.pps,
      time: this.t((a.x + b.x) / 2),
    };
  }

  private updateGesture(): void {
    const [a, b] = [...this.pointers.values()];
    const g = this.gesture;
    if (!b || !g) return;
    const spread = Math.hypot(a.x - b.x, a.y - b.y) / g.distance;
    this.pps = clamp(g.pps * spread, MIN_PPS, MAX_PPS);
    this.scrollX = g.time * this.pps - ((a.x + b.x) / 2 - this.labelW);
    this.clampScroll();
    this.draw();
  }

  private cursorAt(x: number, y: number): string {
    if (this.spaceDown) return 'grab';
    if (x < this.labelW && y >= this.rulerH) return 'pointer';
    const n = this.noteAt(x, y);
    if (!n) return y < this.rulerH ? 'pointer' : this.tool === 'draw' ? 'crosshair' : 'default';
    const edge = 3 * this.unit;
    return x > this.x(n.end) - edge || x < this.x(n.start) + edge ? 'ew-resize' : 'move';
  }

  private key(e: KeyboardEvent): void {
    const action = this.keyAction(e);
    if (!action) return;
    e.preventDefault();
    action();
  }

  private keyAction(e: KeyboardEvent): (() => void) | undefined {
    const step = (this.snapStep || 0.01) * (e.shiftKey ? 10 : 1);
    if (e.ctrlKey || e.metaKey) {
      const withMod: Record<string, () => void> = {
        z: () => (e.shiftKey ? this.redo() : this.undo()),
        y: () => this.redo(),
        a: () => {
          this.sel = new Set(this.notes.map((n) => n.id));
          this.draw();
        },
        c: () => this.copy(),
        x: () => {
          if (this.copy()) this.deleteSelected();
        },
        v: () => this.paste(),
        d: () => this.duplicate(),
      };
      return withMod[e.key.toLowerCase()];
    }
    const plain: Record<string, () => void> = {
      Delete: () => this.deleteSelected(),
      Backspace: () => this.deleteSelected(),
      Escape: () => {
        this.sel.clear();
        this.draw();
      },
      ' ': () => {
        this.spaceDown = true;
        if (!e.repeat) this.on.togglePlay();
      },
      ArrowUp: () => this.nudge(0, e.shiftKey ? 12 : 1),
      ArrowDown: () => this.nudge(0, e.shiftKey ? -12 : -1),
      ArrowLeft: () => this.nudge(-step, 0),
      ArrowRight: () => this.nudge(step, 0),
      e: () => this.setTool('select'),
      p: () => this.setTool('draw'),
      d: () => this.setTool('draw'),
      f: () => this.fit(),
      '+': () => this.zoom(1.25),
      '=': () => this.zoom(1.25),
      '-': () => this.zoom(1 / 1.25),
    };
    return plain[e.key.length === 1 ? e.key.toLowerCase() : e.key];
  }

  private wheel(e: WheelEvent): void {
    if (e.ctrlKey || e.metaKey) {
      e.preventDefault();
      return this.zoom(e.deltaY < 0 ? 1.15 : 1 / 1.15, this.pos(e).x);
    }
    e.preventDefault();
    this.scrollX += e.deltaX || e.deltaY;
    this.clampScroll();
    this.draw();
  }

  // ---------- desenho ----------
  private resize(): void {
    this.unit = unitPx();
    const dpr = window.devicePixelRatio || 1;
    const width = this.canvas.clientWidth;
    const height = this.rulerH + (this.maxPitch - this.minPitch + 1) * this.rowH;
    this.canvas.style.height = `calc(var(--shy-responsive-unit) * ${height / this.unit})`;
    this.canvas.width = Math.round(width * dpr);
    this.canvas.height = Math.round(height * dpr);
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.draw();
  }

  private emitSelection(): void {
    const group = this.selected();
    const key = JSON.stringify(group);
    if (key === this.lastSelKey) return;
    this.lastSelKey = key;
    this.on.select(group);
  }

  private draw(): void {
    const c = this.ctx;
    const u = this.unit;
    const w = this.canvas.clientWidth;
    const h = this.canvas.clientHeight;
    const { rowH: rh, labelW, rulerH } = this;
    const css = getComputedStyle(this.canvas);
    const color = (name: string) => css.getPropertyValue(`--shy-color-${name}`).trim();
    const bg = color('surface-sunken');
    const blackRow = color('surface-raised');
    const line = color('line');
    const fg = color('text');
    const muted = color('text-muted');
    const accent = color('primary-text');
    const bad = color('danger-text');

    c.clearRect(0, 0, w, h);
    c.fillStyle = bg;
    c.fillRect(0, 0, w, h);
    for (let p = this.minPitch; p <= this.maxPitch; p++) {
      const y = this.y(p);
      if (isBlack(p)) {
        c.fillStyle = blackRow;
        c.fillRect(labelW, y, w - labelW, rh);
      }
      if (p % 12 === 0) {
        c.fillStyle = line;
        c.fillRect(labelW, y + rh - 1, w - labelW, 1);
      }
    }
    c.font = `${5.5 * u}px ${css.fontFamily}`;
    c.textBaseline = 'middle';

    // linhas da grade: subdivisões (só se couberem) e segundos
    const vertical = (step: number, visit: (x: number, s: number) => void): void => {
      for (let i = Math.floor(this.t(labelW) / step); this.x(i * step) < w; i++) {
        const x = this.x(i * step);
        if (x >= labelW) visit(x, i * step);
      }
    };
    c.fillStyle = line;
    if (this.snapStep && this.snapStep * this.pps >= 7) {
      c.globalAlpha = 0.45;
      vertical(this.snapStep, (x) => c.fillRect(Math.round(x), rulerH, 1, h - rulerH));
      c.globalAlpha = 1;
    }
    const second = this.pps >= 60 ? 1 : this.pps >= 30 ? 2 : this.pps >= 12 ? 5 : 10;
    vertical(second, (x) => c.fillRect(x, rulerH, 1, h - rulerH));

    // notas geradas que mudaram ou foram apagadas
    c.setLineDash([4, 3]);
    c.lineWidth = 1;
    c.strokeStyle = muted;
    const now = new Map(this.notes.map((n) => [n.id, n]));
    for (const g of this.generated) {
      const n = now.get(g.id);
      if (n && n.start === g.start && n.end === g.end && n.pitch === g.pitch) continue;
      const width = Math.max(2, (g.end - g.start) * this.pps);
      c.strokeRect(this.x(g.start) + 0.5, this.y(g.pitch) + 0.5, width, rh - 2);
    }
    c.setLineDash([]);

    const over = this.overlapping();
    for (const n of this.notes) {
      const x = this.x(n.start);
      const nw = Math.max(2, (n.end - n.start) * this.pps);
      const y = this.y(n.pitch);
      if (x + nw < labelW || x > w) continue;
      c.fillStyle = over.has(n.id) ? bad : accent;
      c.fillRect(x, y + 1, nw, rh - 2);
      if (this.sel.has(n.id)) {
        c.strokeStyle = fg;
        c.lineWidth = u;
        c.strokeRect(x + u / 2, y + 1 + u / 2, Math.max(1, nw - u), rh - 2 - u);
      }
      if (nw >= 17 * u && rh >= 5.5 * u) {
        c.fillStyle = bg;
        c.fillText(noteName(n.pitch), x + 3 * u, y + rh / 2 + 0.5);
      }
    }

    // retângulo de seleção
    const d = this.drag;
    if (d?.mode === 'marquee' && this.last) {
      const x0 = this.x(d.time);
      const xa = Math.min(this.last.x, x0);
      const ya = Math.min(this.last.y, d.y);
      const mw = Math.abs(this.last.x - x0);
      const mh = Math.abs(this.last.y - d.y);
      c.fillStyle = accent;
      c.globalAlpha = 0.15;
      c.fillRect(xa, ya, mw, mh);
      c.globalAlpha = 1;
      c.strokeStyle = accent;
      c.lineWidth = 1;
      c.strokeRect(xa + 0.5, ya + 0.5, mw, mh);
    }

    // teclado e régua por cima (ficam fixos ao rolar)
    c.fillStyle = bg;
    c.fillRect(0, 0, labelW, h);
    c.fillRect(labelW, 0, w - labelW, rulerH);
    c.fillStyle = muted;
    for (let p = this.minPitch; p <= this.maxPitch; p++) {
      if (p % 12 === 0 || p === this.minPitch || p === this.maxPitch) {
        c.fillText(noteName(p), 1.5 * u, this.y(p) + rh / 2);
      }
    }
    vertical(second, (x, s) => c.fillText(`${s}s`, x + 1.5 * u, rulerH / 2));
    c.fillStyle = line;
    c.fillRect(0, rulerH - 1, w, 1);
    c.fillRect(labelW - 1, 0, 1, h);
    const px = this.x(this.playTime);
    if (px >= labelW && px <= w) {
      c.fillStyle = fg;
      c.fillRect(px, 0, u, h);
    }
    this.emitSelection();
  }
}
