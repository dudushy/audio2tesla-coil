import { computed, signal } from '@angular/core';
import { gainOf } from '../../core/music';
import { RAMP, release, setLevel, squareVoice, type Voice } from '../../core/square-voice';

export interface RecordedNote {
  start: number;
  end: number;
  pitch: number;
}

const now = (): number => performance.now() / 1000;

/**
 * Som do Soundpad: ondas quadradas no navegador, várias ao mesmo tempo, com o pico do servidor dividido entre as vozes
 * (como na render do servidor); gravação em notas e reprodução.
 */
export class SoundpadEngine {
  /** Notas soando pelas entradas. */
  readonly sounding = signal<ReadonlySet<number>>(new Set());
  /** Notas acesas pela reprodução da gravação. */
  readonly lit = signal<ReadonlySet<number>>(new Set());
  readonly recording = signal(false);
  readonly playing = signal(false);
  readonly notes = signal<RecordedNote[]>([]);
  private readonly first = computed(() => Math.min(...this.notes().map((n) => n.start)));
  readonly total = computed(() =>
    this.notes().length ? Math.max(...this.notes().map((n) => n.end)) - this.first() : 0,
  );

  /** Toque mínimo em ms: caixas e receptores Bluetooth engolem sons muito curtos. */
  hold = 300;
  private amp = gainOf(-8);
  private ctx: AudioContext | null = null;
  /** dedo/mouse ("p<id>") ou tecla ("k<letra>") -> nota (`null` = fora das pads) */
  private readonly inputs = new Map<string, number | null>();
  private readonly since = new Map<string, number>();
  private readonly tails = new Map<string, ReturnType<typeof setTimeout>>();
  private tailId = 0;
  private readonly voices = new Map<number, Voice>();
  private readonly open = new Map<number, number>();
  private t0 = 0;
  private playVoices: Voice[] = [];
  private playTimers: ReturnType<typeof setTimeout>[] = [];

  setPeak(db: number): void {
    this.amp = gainOf(db);
  }

  private audio(): AudioContext {
    const ctx = (this.ctx ??= new AudioContext());
    void ctx.resume();
    return ctx;
  }

  // --- entradas ---
  isHeld(id: string): boolean {
    return this.inputs.has(id);
  }

  press(id: string, pitch: number | null): void {
    if (this.inputs.get(id) === pitch) return;
    if (pitch !== null && this.tails.size) {
      // a sobra do toque anterior é cortada; repetir a mesma nota rearticula
      this.dropTails();
      this.sync();
    }
    this.inputs.set(id, pitch);
    this.since.set(id, performance.now());
    this.sync();
  }

  lift(id: string): void {
    if (!this.inputs.has(id)) return;
    const pitch = this.inputs.get(id) ?? null;
    const left = this.hold - (performance.now() - (this.since.get(id) ?? 0));
    this.inputs.delete(id);
    this.since.delete(id);
    const others = [...this.inputs.values()].some((p) => p !== null);
    if (pitch !== null && left > 0 && !others) {
      const tail = `t${this.tailId++}`;
      this.inputs.set(tail, pitch);
      this.tails.set(
        tail,
        setTimeout(() => {
          this.tails.delete(tail);
          this.inputs.delete(tail);
          this.sync();
        }, left),
      );
    }
    this.sync();
  }

  stopAll(): void {
    this.dropTails();
    this.inputs.clear();
    this.since.clear();
    this.sync();
  }

  private dropTails(): void {
    for (const [id, timer] of this.tails) {
      clearTimeout(timer);
      this.inputs.delete(id);
    }
    this.tails.clear();
  }

  /** Faz as vozes soando baterem com o que está apertado. */
  private sync(): void {
    const want = new Set([...this.inputs.values()].filter((p) => p !== null));
    for (const [pitch, voice] of this.voices) {
      if (want.has(pitch)) continue;
      release(this.ctx!, voice);
      this.voices.delete(pitch);
      this.recordOff(pitch);
    }
    for (const pitch of want) {
      if (this.voices.has(pitch)) continue;
      const voice = squareVoice(this.audio(), pitch);
      voice.osc.start();
      this.voices.set(pitch, voice);
      this.recordOn(pitch);
    }
    for (const voice of this.voices.values()) {
      setLevel(voice, this.amp / this.voices.size, this.ctx!.currentTime);
    }
    this.sounding.set(new Set(this.voices.keys()));
  }

  // --- gravação ---
  private recordOn(pitch: number): void {
    if (!this.recording()) return;
    if (!this.notes().length && !this.open.size) this.t0 = now(); // começa na 1ª nota
    this.open.set(pitch, now() - this.t0);
  }

  private recordOff(pitch: number): void {
    const start = this.open.get(pitch);
    if (start === undefined) return;
    this.open.delete(pitch);
    const end = now() - this.t0;
    // menos que isso o servidor recusa
    if (end - start >= 0.02) this.notes.update((list) => [...list, { start, end, pitch }]);
  }

  toggleRecording(): void {
    this.stopAll();
    if (this.recording()) {
      this.recording.set(false);
      return;
    }
    this.clear();
    this.recording.set(true);
  }

  clear(): void {
    this.stopPlayback();
    this.notes.set([]);
    this.open.clear();
    this.recording.set(false);
  }

  // --- reprodução ---
  togglePlayback(): void {
    if (this.playing()) {
      this.stopPlayback();
      return;
    }
    this.stopAll();
    const notes = this.notes();
    const ctx = this.audio();
    const t = ctx.currentTime + 0.05;
    const off = this.first();
    const later = (at: number, run: () => void) =>
      this.playTimers.push(setTimeout(run, (at - ctx.currentTime) * 1000));
    // cada mudança no conjunto de notas ajusta o volume das vozes (pico dividido entre elas)
    const edges = [...new Set(notes.flatMap((n) => [n.start, n.end]))].sort((a, b) => a - b);
    for (const n of notes) {
      const from = t + n.start - off;
      const to = t + n.end - off;
      const voice = squareVoice(ctx, n.pitch);
      for (const e of edges) {
        if (e < n.start || e >= n.end) continue;
        const count = notes.filter((m) => m.start <= e && m.end > e).length;
        voice.gain.gain.setTargetAtTime(this.amp / count, t + e - off, RAMP);
      }
      voice.gain.gain.setTargetAtTime(0, to, RAMP);
      voice.osc.start(from);
      voice.osc.stop(to + 0.03);
      this.playVoices.push(voice);
      later(from, () => this.lit.update((s) => new Set(s).add(n.pitch)));
      later(to, () => this.lit.update((s) => new Set([...s].filter((p) => p !== n.pitch))));
    }
    later(t + this.total() + 0.1, () => this.stopPlayback());
    this.playing.set(true);
  }

  private stopPlayback(): void {
    this.playTimers.forEach(clearTimeout);
    this.playTimers = [];
    for (const voice of this.playVoices) release(this.ctx!, voice);
    this.playVoices = [];
    this.lit.set(new Set());
    this.playing.set(false);
  }

  destroy(): void {
    this.stopPlayback();
    this.stopAll();
    void this.ctx?.close();
  }
}
