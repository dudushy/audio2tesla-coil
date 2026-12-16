import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  inject,
  input,
  signal,
} from '@angular/core';
import {
  ButtonComponent,
  IconButtonComponent,
  IconComponent,
  InputComponent,
  PaginationComponent,
  SelectComponent,
  TableComponent,
  type ShySelectOption,
} from '@shyland-dev/ui';
import { noteName } from '../../core/music';
import type { Note } from '../../core/types';
import type { PianoRoll } from './piano-roll';

const PAGE = 25;

/** A mesma edição do piano roll com campos comuns: teclado, toque e leitor de tela, sem arrastar. */
@Component({
  selector: 'coil-note-list',
  imports: [
    ButtonComponent,
    IconButtonComponent,
    IconComponent,
    InputComponent,
    PaginationComponent,
    SelectComponent,
    TableComponent,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './note-list.html',
  styleUrl: './note-list.scss',
})
export class NoteList {
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
  private readonly injector = inject(Injector);

  readonly roll = input.required<PianoRoll>();
  /** Muda a cada edição: o piano roll é mutável e avisa por aqui. */
  readonly revision = input.required<number>();

  protected readonly noteName = noteName;
  private readonly wanted = signal(1);
  private readonly retry = signal(0);
  private readonly all = computed(() => {
    this.revision();
    this.retry();
    return this.roll().sorted();
  });
  protected readonly total = computed(() => this.all().length);
  protected readonly pages = computed(() => Math.max(1, Math.ceil(this.total() / PAGE)));
  protected readonly page = computed(() => Math.min(Math.max(1, this.wanted()), this.pages()));
  protected readonly rows = computed(() => {
    const from = (this.page() - 1) * PAGE;
    return this.all()
      .slice(from, from + PAGE)
      .map((n, i) => ({
        note: n,
        number: from + i + 1,
        pitch: n.pitch,
        start: n.start.toFixed(2),
        ms: Math.round((n.end - n.start) * 1000),
        options: this.optionsFor(n),
      }));
  });
  private readonly pitches = computed<ShySelectOption[]>(() => {
    this.revision();
    const { minPitch, maxPitch } = this.roll();
    const first = Math.ceil(minPitch);
    return Array.from({ length: Math.floor(maxPitch) - first + 1 }, (_, i) => ({
      value: first + i,
      label: noteName(first + i),
    }));
  });

  private optionsFor(n: Note): ShySelectOption[] {
    if (Number.isInteger(n.pitch)) return this.pitches();
    return [{ value: n.pitch, label: `${noteName(n.pitch)} (exata)` }, ...this.pitches()];
  }

  protected go(page: number): void {
    this.wanted.set(page);
  }

  protected setPitch(n: Note, value: unknown): void {
    if (value !== n.pitch) this.apply(n, { pitch: Number(value) });
  }

  protected setStart(n: Note, event: Event): void {
    const field = event.target as HTMLInputElement;
    const start = parseFloat(field.value);
    if (!this.apply(n, { start, end: start + n.end - n.start })) field.value = n.start.toFixed(2);
  }

  protected setLength(n: Note, event: Event): void {
    const field = event.target as HTMLInputElement;
    const ok = this.apply(n, { end: n.start + parseFloat(field.value) / 1000 });
    if (!ok) field.value = String(Math.round((n.end - n.start) * 1000));
  }

  private apply(n: Note, change: Partial<Omit<Note, 'id'>>): boolean {
    const ok = this.roll().edit(n.id, change);
    if (!ok) this.retry.update((v) => v + 1);
    return ok;
  }

  protected remove(n: Note, index: number): void {
    this.roll().remove(n.id);
    // o foco segue na mesma posição da lista
    this.focus(() => {
      const left = this.host.querySelectorAll<HTMLElement>('.delete');
      return left[Math.min(index, left.length - 1)] ?? this.host.querySelector('.add');
    });
  }

  protected add(): void {
    this.roll().addAtEnd();
    this.wanted.set(Infinity);
    this.focus(() => this.host.querySelector('tbody tr:last-child input'));
  }

  private focus(find: () => HTMLElement | null): void {
    afterNextRender(() => find()?.focus(), { injector: this.injector });
  }
}
