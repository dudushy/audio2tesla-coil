import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  afterNextRender,
  computed,
  inject,
  signal,
  viewChild,
} from '@angular/core';
import {
  AccordionComponent,
  AccordionItemComponent,
  ButtonComponent,
  CardComponent,
  CheckboxComponent,
  IconButtonComponent,
  IconComponent,
  MenuComponent,
  MenuDirective,
  MenuItemComponent,
  SelectComponent,
  SnackbarService,
  type ShySelectOption,
} from '@shyland-dev/ui';
import { Api, jsonInit, messageOf } from '../../core/api';
import { Downloader } from '../../core/download';
import { Immersive } from '../../core/immersive';
import { isBlack, noteName, pitchHz } from '../../core/music';
import { storage } from '../../core/storage';
import type { Profile } from '../../core/types';
import { unitPx } from '../../core/unit';
import { SoundpadEngine } from './engine';
import { ALL_NOTES, HIGH, LOW, hueOf, padColumns, pianoRows, type Size } from './layout';

type View = 'pads' | 'piano';

/** Teclas do computador: linha A-L = C a D da oitava seguinte; Z/X trocam a oitava. */
const KEYS: Record<string, number> = {
  a: 0, w: 1, s: 2, e: 3, d: 4, f: 5, t: 6, g: 7, y: 8, h: 9, u: 10, j: 11, k: 12, o: 13, l: 14,
};
const VIEW_KEY = 'coil.kb.view';
const HOLD_KEY = 'coil.kb.hold';

@Component({
  selector: 'coil-soundpad',
  imports: [
    AccordionComponent,
    AccordionItemComponent,
    ButtonComponent,
    CardComponent,
    CheckboxComponent,
    IconButtonComponent,
    IconComponent,
    MenuComponent,
    MenuDirective,
    MenuItemComponent,
    SelectComponent,
  ],
  templateUrl: './soundpad.html',
  styleUrl: './soundpad.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: {
    '[class.full]': 'immersive.on()',
    '(document:keydown)': 'onKey($event)',
    '(document:keyup)': 'onKeyUp($event)',
    '(document:fullscreenchange)': 'onFullscreenChange()',
    '(window:blur)': 'engine.stopAll()',
  },
})
export class Soundpad {
  private readonly api = inject(Api);
  private readonly downloader = inject(Downloader);
  private readonly snackbar = inject(SnackbarService);
  protected readonly immersive = inject(Immersive);
  private readonly board = viewChild.required<ElementRef<HTMLElement>>('board');

  protected readonly engine = new SoundpadEngine();
  protected readonly noteName = noteName;
  protected readonly viewOptions: ShySelectOption[] = [
    { value: 'pads', label: 'Pads' },
    { value: 'piano', label: 'Piano' },
  ];
  protected readonly holdOptions: ShySelectOption[] = [
    { value: 0, label: 'Sem toque mínimo' },
    { value: 150, label: 'Mínimo 0,15 s' },
    { value: 300, label: 'Mínimo 0,3 s' },
    { value: 500, label: 'Mínimo 0,5 s' },
    { value: 800, label: 'Mínimo 0,8 s' },
  ];
  protected readonly formats = [
    { id: 'wav', label: 'WAV (melhor para a bobina)' },
    { id: 'mp3', label: 'MP3' },
    { id: 'mid', label: 'MIDI' },
    { id: 'nbs', label: 'NBS (Minecraft)' },
  ];

  protected readonly view = signal<View>(storage.get(VIEW_KEY) === 'piano' ? 'piano' : 'pads');
  protected readonly hold = signal(300);
  protected readonly fit = signal(true);
  protected readonly exporting = signal(false);
  private readonly profile = signal<Profile | null>(null);
  /** Oitava das teclas do computador (nota C dela). */
  private readonly base = signal(60);
  private readonly size = signal<Size>({ width: 0, height: 0, unit: 2 }, {
    equal: (a, b) => a.width === b.width && a.height === b.height && a.unit === b.unit,
  });

  protected readonly rangeText = computed(() => {
    const p = this.profile();
    if (!p) return 'Sem calibragem: todas as notas aparecem (a exportação usa 100–800 Hz).';
    const heard = p.notes ? ` (${p.notes.length} notas ouvidas)` : '';
    return `Faixa calibrada: ${p.min_hz}–${p.max_hz} Hz${heard}.`;
  });
  private readonly outside = computed<(p: number) => boolean>(() => {
    const profile = this.profile();
    if (!profile) return () => false;
    if (profile.notes?.length) {
      const heard = new Set(profile.notes);
      return (p) => !heard.has(p);
    }
    return (p) => pitchHz(p) < profile.min_hz || pitchHz(p) > profile.max_hz;
  });
  private readonly shown = computed(() => {
    const outside = this.outside();
    return this.fit() ? ALL_NOTES.filter((p) => !outside(p)) : ALL_NOTES;
  });

  private face(pitch: number) {
    return {
      pitch,
      name: noteName(pitch),
      hz: Math.round(pitchHz(pitch)),
      hue: hueOf(pitch),
      out: this.outside()(pitch),
    };
  }

  protected readonly pads = computed(() => {
    const shown = this.shown();
    const size = this.size();
    const cols = padColumns(shown.length, size);
    const rows = Math.ceil(shown.length / cols);
    return {
      cols,
      rows,
      dense: size.height / rows < 21 * size.unit, // pad baixa: só o nome da nota
      keys: shown.map((pitch, i) => ({
        ...this.face(pitch),
        sharp: isBlack(pitch),
        col: (i % cols) + 1,
        row: rows - Math.floor(i / cols), // grave embaixo
      })),
    };
  });
  protected readonly piano = computed(() =>
    pianoRows(this.shown(), this.size()).map((row) =>
      row.map((key) => ({ ...this.face(key.pitch), ...key })),
    ),
  );

  protected readonly info = computed(() => {
    const on = [...this.engine.sounding()].sort((a, b) => a - b);
    if (!on.length) return 'Toque uma ou mais notas.';
    if (on.length > 1) return on.map(noteName).join(' · ');
    const out = this.outside()(on[0]) ? ' · fora da faixa calibrada' : '';
    return `${noteName(on[0])} · ${pitchHz(on[0]).toFixed(1)} Hz${out}`;
  });
  protected readonly hasNotes = computed(() => this.engine.notes().length > 0);
  protected readonly recordingInfo = computed(() => {
    const n = this.engine.notes().length;
    const recording = this.engine.recording();
    if (!n) return recording ? 'Gravando: toque uma nota para começar' : 'Sem gravação';
    const text = `${n} ${n === 1 ? 'nota' : 'notas'} · ${this.engine.total().toFixed(1)} s`;
    return recording ? `Gravando · ${text}` : text;
  });

  constructor() {
    const saved = Number(storage.get(HOLD_KEY) ?? 300);
    if (this.holdOptions.some((o) => o.value === saved)) this.hold.set(saved);
    this.engine.hold = this.hold();

    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      this.size.set({ width, height, unit: unitPx() });
    });
    afterNextRender(() => observer.observe(this.board().nativeElement));
    inject(DestroyRef).onDestroy(() => {
      observer.disconnect();
      this.engine.destroy();
      this.setFull(false);
    });
    void this.api.state().then((s) => {
      if (!s) return;
      this.engine.setPeak(s.peak_db);
      this.profile.set(s.profile);
    });
  }

  protected isOn(pitch: number): boolean {
    return this.engine.sounding().has(pitch) || this.engine.lit().has(pitch);
  }

  protected isBase(pitch: number): boolean {
    return pitch >= this.base() && pitch < this.base() + 12;
  }

  // --- opções ---
  protected setView(value: unknown): void {
    this.engine.stopAll();
    this.view.set(value === 'piano' ? 'piano' : 'pads');
    storage.set(VIEW_KEY, this.view());
  }

  protected setHold(value: unknown): void {
    this.engine.stopAll();
    this.hold.set(Number(value));
    this.engine.hold = this.hold();
    storage.set(HOLD_KEY, String(value));
  }

  protected setFit(on: boolean): void {
    this.engine.stopAll();
    this.fit.set(on);
  }

  protected record(): void {
    this.engine.toggleRecording();
    if (this.engine.recording()) this.board().nativeElement.focus();
  }

  protected async export(format: string): Promise<void> {
    this.exporting.set(true);
    try {
      const body = { format, fit: this.fit(), notes: this.engine.notes() };
      await this.downloader.save('/api/live/export', `soundpad.${format}`, jsonInit('POST', body));
    } catch (e) {
      this.snackbar.show(`Não consegui exportar: ${messageOf(e)}`, { intent: 'danger' });
    }
    this.exporting.set(false);
  }

  // --- tela cheia: no iPhone não há tela cheia nativa, mas o layout só com as pads funciona igual ---
  protected toggleFull(): void {
    const on = !this.immersive.on();
    this.setFull(on);
    if (on) void document.documentElement.requestFullscreen?.().catch(() => undefined);
  }

  private setFull(on: boolean): void {
    this.immersive.on.set(on);
    if (!on && document.fullscreenElement) void document.exitFullscreen();
  }

  protected onFullscreenChange(): void {
    if (!document.fullscreenElement) this.immersive.on.set(false);
  }

  // --- entrada ---
  private pitchAt(x: number, y: number): number | null {
    const key = document.elementFromPoint(x, y)?.closest<HTMLButtonElement>('[data-pitch]');
    if (!key || key.disabled || !this.board().nativeElement.contains(key)) return null;
    return Number(key.dataset['pitch']);
  }

  // cada dedo (pointerId) segura a sua própria nota
  protected onDown(e: PointerEvent): void {
    if (e.button !== 0) return;
    e.preventDefault();
    const board = this.board().nativeElement;
    board.setPointerCapture(e.pointerId);
    board.focus();
    this.engine.press(`p${e.pointerId}`, this.pitchAt(e.clientX, e.clientY));
  }

  protected onMove(e: PointerEvent): void {
    const id = `p${e.pointerId}`;
    if (this.engine.isHeld(id)) this.engine.press(id, this.pitchAt(e.clientX, e.clientY));
  }

  protected onUp(e: PointerEvent): void {
    this.engine.lift(`p${e.pointerId}`);
  }

  /** Clique sem ponteiro (leitor de tela): um toque curto. */
  protected onClick(e: MouseEvent): void {
    if (e.detail !== 0) return;
    const key = (e.target as HTMLElement).closest<HTMLElement>('[data-pitch]');
    if (!key) return;
    this.engine.press('sr', Number(key.dataset['pitch']));
    setTimeout(() => this.engine.lift('sr'), 300);
  }

  protected onKey(e: KeyboardEvent): void {
    const target = e.target as HTMLElement;
    if (target.closest?.('input, select, textarea, button, [role=menu], [role=listbox]')) return;
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    const key = e.key.toLowerCase();
    if (key === 'z' || key === 'x') {
      const step = key === 'x' ? 12 : -12;
      this.base.update((b) => Math.min(Math.max(b + step, LOW), HIGH - 11));
      e.preventDefault();
      return;
    }
    if (!(key in KEYS) || e.repeat) return;
    const pitch = this.base() + KEYS[key];
    if (!this.shown().includes(pitch)) return;
    this.engine.press(`k${key}`, pitch);
    e.preventDefault();
  }

  protected onKeyUp(e: KeyboardEvent): void {
    this.engine.lift(`k${e.key.toLowerCase()}`);
  }
}
