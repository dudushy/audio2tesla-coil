import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { Title } from '@angular/platform-browser';
import { Router, RouterLink } from '@angular/router';
import {
  AccordionComponent,
  AccordionItemComponent,
  AlertComponent,
  ButtonComponent,
  CardComponent,
  CheckboxComponent,
  FormFieldComponent,
  IconButtonComponent,
  IconComponent,
  SelectComponent,
  SnackbarService,
  TooltipDirective,
  type ShySelectOption,
} from '@shyland-dev/ui';
import { Api, ApiError, messageOf } from '../../core/api';
import { Downloader } from '../../core/download';
import { noteName, pitchHz } from '../../core/music';
import { SolePlayer } from '../../core/sole-player';
import { release, setLevel, squareVoice } from '../../core/square-voice';
import type { Job, JobResult, Note, NotesPayload } from '../../core/types';
import { Feedback } from '../../shared/feedback';
import { Status, type StatusMessage } from '../../shared/status';
import { NoteList } from './note-list';
import { PianoRoll, type Tool } from './piano-roll';

const percent = (v: number): string => `${Math.round(v * 100)}%`;

@Component({
  selector: 'coil-track',
  imports: [
    AccordionComponent,
    AccordionItemComponent,
    AlertComponent,
    ButtonComponent,
    CardComponent,
    CheckboxComponent,
    Feedback,
    FormFieldComponent,
    IconButtonComponent,
    IconComponent,
    NoteList,
    RouterLink,
    SelectComponent,
    SolePlayer,
    Status,
    TooltipDirective,
  ],
  templateUrl: './track.html',
  styleUrl: './track.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class Track {
  private readonly api = inject(Api);
  private readonly router = inject(Router);
  private readonly title = inject(Title);
  private readonly downloader = inject(Downloader);
  private readonly snackbar = inject(SnackbarService);

  /** `/track/:id`. */
  readonly id = input.required<string>();

  private readonly canvas = viewChild<ElementRef<HTMLCanvasElement>>('canvas');
  private readonly audio = viewChild<ElementRef<HTMLAudioElement>>('audio');

  protected readonly status = signal<StatusMessage | null>(null);
  protected readonly job = signal<Job | null>(null);
  protected readonly result = computed<JobResult | null>(() => {
    const job = this.job();
    return job?.status === 'done' ? (job.result ?? null) : null;
  });
  protected readonly heading = computed(() => {
    const variant = this.job()?.variant;
    return variant ? `Faixa · ${variant}` : 'Faixa';
  });
  protected readonly tags = signal<string[]>([]);

  // --- editor ---
  protected readonly roll = signal<PianoRoll | null>(null);
  protected readonly revision = signal(0);
  private readonly playButton = viewChild('playButton', { read: ElementRef<HTMLElement> });
  protected readonly dirty = signal(false);
  protected readonly tool = signal<Tool>('select');
  protected readonly snap = signal(0.05);
  protected readonly preview = signal(true);
  protected readonly follow = signal(true);
  protected readonly selection = signal('');
  protected readonly message = signal('');
  protected readonly applying = signal(false);
  protected readonly playing = signal(false);
  protected readonly listOpen = signal(false);

  // --- som ---
  protected readonly speed = signal(1);
  private readonly version = signal(0);
  protected readonly edited = signal<string | null>(null);
  protected readonly downloading = signal<string | null>(null);
  private readonly base = computed(() => `/api/jobs/${this.id()}`);
  private readonly speedQuery = computed(() => (this.speed() === 1 ? '' : `&speed=${this.speed()}`));
  protected readonly src = computed(
    () => `${this.base()}/audio/result?v=${this.version()}${this.speedQuery()}`,
  );
  protected readonly originalSrc = computed(() => `${this.base()}/audio/original`);
  protected readonly exports = computed(() => [
    {
      id: 'wav',
      label: 'WAV',
      about: 'melhor qualidade para a bobina',
      url: `${this.base()}/audio/result?download=true${this.speedQuery()}`,
    },
    {
      id: 'mp3',
      label: 'MP3',
      about: 'menor, com perdas',
      url: `${this.base()}/audio/result?format=mp3&download=true`,
    },
    { id: 'mid', label: 'MIDI', about: 'as notas', url: `${this.base()}/midi` },
    { id: 'nbs', label: 'NBS', about: 'Minecraft', url: `${this.base()}/nbs` },
  ]);

  protected readonly snapOptions: ShySelectOption[] = [
    { value: 0, label: 'Grade livre' },
    { value: 0.01, label: 'Grade 10 ms' },
    { value: 0.05, label: 'Grade 50 ms' },
    { value: 0.1, label: 'Grade 100 ms' },
    { value: 0.25, label: 'Grade 250 ms' },
  ];
  protected readonly speedOptions: ShySelectOption[] = [0.5, 0.75, 1, 1.25, 1.5].map((v) => ({
    value: v,
    label: `${String(v).replace('.', ',')}x`,
  }));
  private readonly presets = computed(() => this.result()?.fidelity?.presets ?? []);
  protected readonly styleOptions = computed<ShySelectOption[]>(() =>
    this.presets().map((p) => {
      const auto = p.id === 'auto' ? ` → ${percent(p.duty)}/${percent(p.gate)}` : '';
      const score = p.scores ? ` · ${Math.round(p.scores.total * 100)} pontos` : '';
      return { value: p.id, label: `${p.label}${auto}${score}` };
    }),
  );
  protected readonly styleInfo = computed(() => {
    const s = this.presets().find((p) => p.id === this.result()?.style)?.scores;
    if (!s) return 'Sem medida para este estilo; teste de ouvido.';
    const bright = s.brightness == null ? '' : ` · brilho ${percent(s.brightness)}`;
    return (
      `Nota ${percent(s.note)} · início ${percent(s.onset)} · envelope ${percent(s.envelope)}${bright} ` +
      '(parecença com o original, medida no computador; só o seu ouvido na bobina decide). ' +
      'Duty = largura do pulso; "notas N%" = quanto de cada nota soa.'
    );
  });
  protected readonly partOptions = computed<ShySelectOption[]>(() => {
    const parts = this.result()?.parts ?? [];
    if (parts.length < 2) return [];
    return [
      { value: 'auto', label: 'Automático: combina as trilhas que parecem melodia' },
      ...parts.map((p) => ({
        value: p.id,
        label:
          `${p.name} · ${p.notes} notas · ${noteName(p.lo)}–${noteName(p.hi)}` +
          (p.used > 0 ? ` · usada ${Math.round(p.used)} s` : ''),
      })),
      { value: -1, label: 'Todas as trilhas misturadas' },
    ];
  });
  protected readonly part = computed(() => this.result()?.part ?? 'auto');

  protected readonly summary = computed(() => {
    const r = this.result();
    if (!r) return '';
    const parts = [
      `${r.notes} notas → ${r.segments} trechos`,
      `faixa ${r.min_hz}–${r.max_hz} Hz`,
      `pico ${r.peak_db} dBFS`,
    ];
    if (r.shift) parts.push(`transposta ${r.shift > 0 ? '+' : ''}${r.shift} semitons`);
    if (r.bpm) parts.push(`ritmo na grade de ${r.bpm} BPM`);
    return parts.join(' · ');
  });
  protected readonly warnings = computed(() => {
    const r = this.result();
    if (!r) return [];
    const list: string[] = [];
    if (r.overlap_warning) {
      list.push(
        `${percent(r.overlap)} do tempo tem notas sobrepostas; a melodia pode sair errada. Volte às variações e compare outra.`,
      );
    }
    if (r.range_warning) {
      list.push(
        `${percent(r.out_of_range)} do tempo ficou fora da faixa mesmo após transpor; essas notas foram dobradas de oitava e podem soar com saltos.`,
      );
    }
    if (r.moved_warning) {
      list.push(
        `${percent(r.moved)} do tempo teve notas movidas de oitava para caber em ${r.min_hz}–${r.max_hz} Hz (a nota é a mesma, só a oitava muda). Se a bobina aguentar, aumente o "Maior Hz" em Calibrar.`,
      );
    }
    if (r.fast_warning) {
      list.push(
        `Notas curtas (mediana ${r.median_note_ms} ms): a bobina pode não formar o arco; tente velocidade 0,75x ou 0,5x.`,
      );
    }
    if (!r.ok) list.push('Pico acima de -3 dBFS ou clipping.');
    return list;
  });

  private timer: ReturnType<typeof setTimeout> | undefined;
  private tones: AudioContext | null = null;
  private alive = true;

  constructor() {
    inject(DestroyRef).onDestroy(() => {
      this.alive = false;
      clearTimeout(this.timer);
      this.roll()?.destroy();
      void this.tones?.close();
    });
    effect(() => {
      this.id();
      untracked(() => this.reset());
    });
    // o canvas só existe com a faixa pronta, e é outro quando a faixa muda
    effect(() => {
      const canvas = this.canvas()?.nativeElement;
      untracked(() => {
        this.roll()?.destroy();
        this.roll.set(canvas ? this.createRoll(canvas) : null);
        if (canvas) void this.loadNotes();
      });
    });
    effect(() => this.title.setTitle(`${this.heading()} · coil-prep`));
    void this.api.state().then((s) => this.tags.set(s?.tags ?? []));
  }

  private reset(): void {
    clearTimeout(this.timer);
    this.job.set(null);
    this.status.set(null);
    this.speed.set(1);
    this.edited.set(null);
    this.message.set('');
    this.dirty.set(false);
    void this.poll();
  }

  private async poll(): Promise<void> {
    const id = this.id();
    try {
      const job = await this.api.get<Job>(`/api/jobs/${id}`);
      if (!this.alive || id !== this.id()) return;
      this.job.set(job);
      if (job.status === 'done') return this.status.set(null);
      if (job.status === 'canceled') {
        return this.status.set({ text: 'Esta variação foi cancelada.', error: true });
      }
      if (job.status === 'error') {
        return this.status.set({ text: `Não consegui gerar: ${job.error}`, error: true });
      }
      this.status.set({ text: job.status === 'queued' ? 'Na fila…' : job.message, progress: job.progress });
    } catch (e) {
      if (!this.alive || id !== this.id()) return;
      if (e instanceof ApiError && !e.network) {
        const gone = e.status === 404;
        const text = gone
          ? 'Faixa não encontrada (o servidor reiniciou?). Volte e gere de novo.'
          : e.message;
        return this.status.set({ text, error: true });
      }
      this.status.set({ text: 'Conexão perdida; tentando de novo…', error: true });
      this.timer = setTimeout(() => void this.poll(), 4000);
      return;
    }
    this.timer = setTimeout(() => void this.poll(), 1000);
  }

  // --- notas ---
  private createRoll(canvas: HTMLCanvasElement): PianoRoll {
    const roll = new PianoRoll(canvas, {
      change: () => {
        this.dirty.set(roll.dirty);
        this.message.set(roll.dirty ? 'Alterações ainda não aplicadas ao áudio.' : '');
        this.revision.update((v) => v + 1);
      },
      seek: (t) => {
        const audio = this.audio()?.nativeElement;
        if (audio) audio.currentTime = t / this.speed();
        roll.setPlayhead(t);
      },
      preview: (pitch) => this.playTone(pitch),
      togglePlay: () => this.togglePlay(),
      select: (notes) => this.selection.set(describe(notes)),
      tool: (tool) => this.tool.set(tool),
    });
    roll.setSnap(this.snap());
    roll.follow = this.follow();
    return roll;
  }

  private async loadNotes(): Promise<void> {
    const roll = this.roll();
    try {
      this.fill(roll, await this.api.get<NotesPayload>(`${this.base()}/notes`));
    } catch (e) {
      this.message.set(`Não consegui carregar as notas: ${messageOf(e)}`);
    }
  }

  private fill(roll: PianoRoll | null, d: NotesPayload): void {
    if (!roll || roll !== this.roll()) return;
    roll.setData({
      notes: d.notes,
      generated: d.generated,
      minPitch: d.min_pitch,
      maxPitch: d.max_pitch,
    });
    this.dirty.set(false);
    this.revision.update((v) => v + 1);
  }

  private async put(notes: Note[]): Promise<void> {
    this.applying.set(true);
    try {
      const d = await this.api.put<NotesPayload>(`${this.base()}/notes`, { notes });
      this.fill(this.roll(), d);
      this.edited.set(
        `${d.notes.length} trechos · faixa ${d.min_hz}–${d.max_hz} Hz · pico ${d.peak_db} dBFS`,
      );
      this.message.set('Áudio atualizado.');
      this.reloadAudio();
    } catch (e) {
      this.message.set(messageOf(e));
    }
    this.applying.set(false);
  }

  /** Sem mudanças o botão desabilita e perderia o foco, que segue para Tocar. */
  protected async apply(): Promise<void> {
    const roll = this.roll();
    if (!roll || !this.dirty()) return;
    await this.put(roll.getNotes());
    if (!this.dirty()) this.playButton()?.nativeElement.focus({ preventScroll: true });
  }

  protected restore(): void {
    const roll = this.roll();
    if (roll) void this.put(roll.generated);
  }

  protected setSnap(value: unknown): void {
    this.snap.set(Number(value));
    this.roll()?.setSnap(this.snap());
  }

  protected setFollow(on: boolean): void {
    this.follow.set(on);
    const roll = this.roll();
    if (roll) roll.follow = on;
  }

  private playTone(pitch: number): void {
    if (!this.preview()) return;
    const ctx = (this.tones ??= new AudioContext());
    const voice = squareVoice(ctx, pitch);
    setLevel(voice, 0.05, ctx.currentTime);
    voice.osc.start();
    setTimeout(() => ctx.state !== 'closed' && release(ctx, voice), 150);
  }

  // --- player ---
  protected togglePlay(): void {
    const audio = this.audio()?.nativeElement;
    if (!audio) return;
    if (audio.paused) void audio.play().catch(() => undefined);
    else audio.pause();
  }

  protected onPlay(on: boolean): void {
    this.playing.set(on);
    this.roll()?.setPlaying(on);
    if (on) this.tick();
  }

  private tick(): void {
    const audio = this.audio()?.nativeElement;
    if (!audio) return;
    this.roll()?.setPlayhead(audio.currentTime * this.speed());
    if (!audio.paused && !audio.ended) requestAnimationFrame(() => this.tick());
  }

  protected onTime(audio: HTMLAudioElement): void {
    if (audio.paused) this.roll()?.setPlayhead(audio.currentTime * this.speed());
  }

  protected onMetadata(audio: HTMLAudioElement): void {
    this.roll()?.setAudioDuration(audio.duration * this.speed());
  }

  private reloadAudio(): void {
    this.version.update((v) => v + 1);
    // espera o novo endereço chegar ao player
    setTimeout(() => void this.audio()?.nativeElement.play().catch(() => undefined));
  }

  // --- som ---
  protected async setStyle(style: unknown): Promise<void> {
    if (style === this.result()?.style) return;
    const id = this.id();
    try {
      await this.api.put(`${this.base()}/style`, { style });
      const job = await this.api.get<Job>(`/api/jobs/${id}`);
      if (id !== this.id()) return;
      this.job.set(job);
      this.reloadAudio();
    } catch (e) {
      this.snackbar.show(`Não consegui trocar o estilo: ${messageOf(e)}`, { intent: 'danger' });
    }
  }

  protected async setPart(part: unknown): Promise<void> {
    if (part === this.part()) return;
    try {
      const job = await this.api.post<Job>(`${this.base()}/part`, {
        part: part === 'auto' ? null : part,
      });
      await this.router.navigate(['/track', job.id]);
    } catch (e) {
      this.snackbar.show(messageOf(e), { intent: 'danger' });
    }
  }

  protected async download(item: { id: string; url: string }): Promise<void> {
    if (this.downloading()) return;
    this.downloading.set(item.id);
    try {
      await this.downloader.save(item.url, `melodia.${item.id}`);
    } catch (e) {
      this.snackbar.show(`Não consegui baixar: ${messageOf(e)}`, { intent: 'danger' });
    }
    this.downloading.set(null);
  }
}

function describe(notes: Note[]): string {
  if (!notes.length) return '';
  if (notes.length > 1) return `${notes.length} notas selecionadas`;
  const [n] = notes;
  const ms = Math.round((n.end - n.start) * 1000);
  return `${noteName(n.pitch)} (${Math.round(pitchHz(n.pitch))} Hz) · início ${n.start.toFixed(2)} s · duração ${ms} ms`;
}
