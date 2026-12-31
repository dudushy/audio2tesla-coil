import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  computed,
  inject,
  signal,
  viewChild,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  AccordionComponent,
  AccordionItemComponent,
  ButtonComponent,
  CardComponent,
  CheckboxComponent,
  FormFieldComponent,
  IconComponent,
  InputComponent,
  ProgressComponent,
} from '@shyland-dev/ui';
import { Announcer } from '../../core/announcer';
import { BackupCard, type RestoreSummary } from './backup-card';
import { Api, messageOf } from '../../core/api';
import { gainOf, noteName, pitchHz } from '../../core/music';
import { RAMP, release, squareVoice, type Voice } from '../../core/square-voice';
import { storage } from '../../core/storage';
import type { Profile } from '../../core/types';

const SECONDS = 2;
/** Descanso da bobina entre notas (s). */
const REST = 3;
const DRAFT_KEY = 'coil.calibration';
const KEYS_KEY = 'coil.keys';

type Answers = Record<number, boolean>;

@Component({
  selector: 'coil-calibrate',
  imports: [
    AccordionComponent,
    AccordionItemComponent,
    BackupCard,
    ButtonComponent,
    CardComponent,
    CheckboxComponent,
    FormFieldComponent,
    FormsModule,
    IconComponent,
    InputComponent,
    ProgressComponent,
  ],
  templateUrl: './calibrate.html',
  styleUrl: './calibrate.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { '(document:keydown)': 'onKey($event)' },
})
export class Calibrate {
  private readonly api = inject(Api);
  private readonly announcer = inject(Announcer);
  private readonly review = viewChild.required<ElementRef<HTMLElement>>('review');
  private readonly top = viewChild.required<ElementRef<HTMLElement>>('top');

  private readonly range = signal<[number, number]>([24, 119]);
  protected readonly total = computed(() => this.range()[1] - this.range()[0] + 1);
  protected readonly answers = signal<Answers>({});
  protected readonly current = signal<number | null>(null);
  protected readonly resumeAt = signal<number | null>(null);
  protected readonly pause = signal('');
  protected readonly ready = signal(false);
  protected readonly message = signal('');
  protected readonly keys = signal(storage.get(KEYS_KEY) !== 'off');
  protected readonly profile = signal<Profile | null>(null);
  protected readonly minHz = signal<number | null>(null);
  protected readonly maxHz = signal<number | null>(null);
  protected readonly manualMessage = signal('');

  protected readonly noteName = noteName;
  protected readonly index = computed(() => (this.current() ?? this.range()[0]) - this.range()[0]);
  protected readonly frequency = computed(() => pitchHz(this.current() ?? 69).toFixed(1));
  private readonly heard = computed(() =>
    Object.entries(this.answers())
      .filter(([, yes]) => yes)
      .map(([p]) => Number(p))
      .sort((a, b) => a - b),
  );
  protected readonly heardText = computed(() => {
    const h = this.heard();
    if (!h.length) return 'nenhuma ainda';
    return `${h.length} (${noteName(h[0])} a ${noteName(h[h.length - 1])})`;
  });
  protected readonly canSave = computed(() => this.heard().length > 0);
  protected readonly cells = computed(() => {
    const [low] = this.range();
    const answers = this.answers();
    return Array.from({ length: this.total() }, (_, i) => {
      const pitch = low + i;
      const answer = answers[pitch];
      const text = answer === undefined ? 'sem resposta' : answer ? 'ouvida' : 'não ouvida';
      return { pitch, answer, label: `${noteName(pitch)}: ${text}` };
    });
  });
  protected readonly profileText = computed(() => {
    const p = this.profile();
    if (!p) return 'nenhuma (padrão: 100–800 Hz)';
    const how = p.notes ? `${p.notes.length} notas ouvidas` : 'faixa manual';
    return `${p.min_hz}–${p.max_hz} Hz (${how})`;
  });

  private amp = gainOf(-8);
  private ctx: AudioContext | null = null;
  private tone: Voice | null = null;
  /** Quando o último som acaba (ms, `performance.now`). */
  private quietAt = 0;
  private waiting: ReturnType<typeof setTimeout> | undefined;

  constructor() {
    inject(DestroyRef).onDestroy(() => {
      clearTimeout(this.waiting);
      void this.ctx?.close();
    });
    void this.load();
  }

  private async load(): Promise<void> {
    const state = await this.api.state();
    if (state) {
      this.range.set(state.coil_notes);
      this.amp = gainOf(state.peak_db);
      this.showProfile(state.profile);
      const notes = state.profile?.notes;
      if (notes) this.fillAnswers((p) => notes.includes(p));
    }
    // rascunho só neste navegador, para continuar uma calibragem interrompida
    const draft = readDraft();
    if (!draft) return;
    this.answers.set(draft.answers);
    this.resumeAt.set(draft.current);
  }

  private fillAnswers(of: (pitch: number) => boolean): void {
    const [low, high] = this.range();
    const next: Answers = {};
    for (let p = low; p <= high; p++) next[p] = of(p);
    this.answers.set(next);
  }

  private showProfile(p: Profile | null): void {
    this.profile.set(p);
    this.minHz.set(p?.min_hz ?? null);
    this.maxHz.set(p?.max_hz ?? null);
  }

  // --- som ---
  private stopTone(): void {
    clearTimeout(this.waiting);
    if (!this.tone || !this.ctx) return;
    this.quietAt = Math.min(this.quietAt, performance.now()); // cortado antes do fim: a pausa conta daqui
    release(this.ctx, this.tone);
    this.tone = null;
  }

  /** Toca depois de `REST` s de silêncio; até lá não dá para responder sobre a nota. */
  private play(pitch: number): void {
    this.ctx ??= new AudioContext(); // precisa ser dentro do clique
    void this.ctx.resume();
    this.stopTone();
    this.ready.set(false);
    const tick = (): void => {
      const left = this.quietAt + REST * 1000 - performance.now();
      if (left > 0 && this.quietAt > 0) {
        this.pause.set(`Pausa para a bobina descansar… ${Math.ceil(left / 1000)} s`);
        this.waiting = setTimeout(tick, left % 1000 || 1000);
        return;
      }
      this.pause.set('');
      this.ready.set(true);
      this.sound(pitch);
      const n = pitch - this.range()[0] + 1;
      this.announcer.say(`Nota ${noteName(pitch)}, ${n} de ${this.total()}. Você ouviu?`);
    };
    tick();
  }

  private sound(pitch: number): void {
    const ctx = this.ctx!;
    const at = ctx.currentTime + 0.05;
    const voice = squareVoice(ctx, pitch);
    this.quietAt = performance.now() + (SECONDS + 0.05) * 1000;
    voice.gain.gain.setTargetAtTime(this.amp, at, RAMP);
    voice.gain.gain.setTargetAtTime(0, at + SECONDS, RAMP);
    voice.osc.start(at);
    voice.osc.stop(at + SECONDS + 0.03);
    this.tone = voice;
  }

  // --- passo a passo ---
  protected restart(): void {
    this.answers.set({});
    this.show(this.range()[0]);
  }

  protected resume(): void {
    const at = this.resumeAt();
    if (at !== null) this.show(at);
  }

  private show(pitch: number): void {
    this.current.set(pitch);
    this.message.set('');
    this.play(pitch);
    this.saveDraft();
  }

  protected repeat(): void {
    const pitch = this.current();
    if (pitch !== null) this.play(pitch);
  }

  protected back(): void {
    const pitch = this.current();
    if (pitch !== null && pitch > this.range()[0]) this.show(pitch - 1);
  }

  protected answer(heard: boolean): void {
    const pitch = this.current();
    if (pitch === null || !this.ready()) return;
    this.stopTone();
    this.answers.update((a) => ({ ...a, [pitch]: heard }));
    if (pitch >= this.range()[1]) this.finish();
    else this.show(pitch + 1);
  }

  protected finish(): void {
    this.stopTone();
    const answers = this.answers();
    this.fillAnswers((p) => answers[p] ?? false);
    this.current.set(null);
    this.resumeAt.set(null);
    this.saveDraft();
    this.message.set('Confira as notas e salve a calibragem.');
    const review = this.review().nativeElement;
    review.focus();
    review.scrollIntoView();
  }

  protected tapNote(pitch: number): void {
    if (this.current() !== null) {
      this.show(pitch);
      this.top().nativeElement.scrollIntoView();
      return;
    }
    // revisão: o 1º toque numa nota sem resposta marca como ouvida; depois alterna
    this.answers.update((a) => ({ ...a, [pitch]: !a[pitch] }));
    this.play(pitch);
    this.saveDraft();
  }

  protected setKeys(on: boolean): void {
    this.keys.set(on);
    storage.set(KEYS_KEY, on ? 'on' : 'off');
  }

  protected onKey(e: KeyboardEvent): void {
    if (!this.keys() || this.current() === null) return;
    if (e.ctrlKey || e.altKey || e.metaKey || e.repeat) return;
    if (e.target instanceof HTMLInputElement && e.target.type !== 'checkbox') return;
    const key = e.key.toLowerCase();
    if (key === 's') this.answer(true);
    else if (key === 'n') this.answer(false);
    else if (key === 'r') this.repeat();
  }

  private saveDraft(): void {
    storage.set(DRAFT_KEY, JSON.stringify({ answers: this.answers(), current: this.current() }));
  }

  // --- salvar ---
  protected async save(): Promise<void> {
    try {
      this.showProfile(await this.api.put<Profile>('/api/profile', { notes: this.heard() }));
      storage.remove(DRAFT_KEY);
      this.message.set('Calibragem salva. O Soundpad e as próximas músicas usam essas notas.');
    } catch (e) {
      this.message.set(messageOf(e));
    }
  }

  /** O backup trouxe a calibragem de volta: mostra a faixa e as notas restauradas. */
  protected async onRestored(summary: RestoreSummary): Promise<void> {
    if (summary.device !== 'restored') return;
    const state = await this.api.state();
    if (!state?.profile) return;
    this.showProfile(state.profile);
    const notes = state.profile.notes;
    if (notes) this.fillAnswers((p) => notes.includes(p));
  }

  protected async saveManual(): Promise<void> {
    if (!this.minHz() || !this.maxHz()) {
      this.manualMessage.set('Preencha o menor e o maior Hz.');
      return;
    }
    try {
      const body = { min_hz: this.minHz(), max_hz: this.maxHz() };
      this.showProfile(await this.api.put<Profile>('/api/profile', body));
      this.manualMessage.set('Faixa salva.');
    } catch (e) {
      this.manualMessage.set(messageOf(e));
    }
  }
}

function readDraft(): { answers: Answers; current: number | null } | null {
  try {
    const draft = JSON.parse(storage.get(DRAFT_KEY) ?? 'null');
    return draft?.answers ? { answers: draft.answers, current: draft.current ?? null } : null;
  } catch {
    return null;
  }
}
