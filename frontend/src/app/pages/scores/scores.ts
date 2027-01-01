import { ChangeDetectionStrategy, Component, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import {
  AccordionComponent,
  AccordionItemComponent,
  AlertComponent,
  ButtonComponent,
  CardComponent,
  FileDropzoneComponent,
  FormFieldComponent,
  IconComponent,
  InputComponent,
  SpinnerComponent,
  TabComponent,
  TabsComponent,
} from '@shyland-dev/ui';
import { Announcer } from '../../core/announcer';
import { Api, messageOf } from '../../core/api';
import { NOTES_ACCEPT, NOTES_FORMATS, isNotesFile } from '../../core/music';
import { storage } from '../../core/storage';
import type { LibrarySource, Shelf } from '../../core/types';
import { Status } from '../../shared/status';
import { HistoryList } from './history-list';
import { Launcher } from './launcher';
import { ShelfCard } from './shelf-card';
import { SourceCard } from './source-card';

const TAB_KEY = 'coil.scores.tab';
const TABS = ['library', 'history', 'upload'];
const RECENT_KEY = 'coil.scores.recent';
const MAX_RECENT = 6;

/** Buscas recentes, da mais nova para a mais antiga, sem repetir (maiúsculas não contam). */
export function pushRecent(list: readonly string[], query: string, max = MAX_RECENT): string[] {
  const q = query.trim();
  if (!q) return [...list];
  return [q, ...list.filter((s) => s.toLowerCase() !== q.toLowerCase())].slice(0, max);
}

function loadRecent(): string[] {
  try {
    const data: unknown = JSON.parse(storage.get(RECENT_KEY) ?? '[]');
    return Array.isArray(data) ? data.filter((s): s is string => typeof s === 'string').slice(0, MAX_RECENT) : [];
  } catch {
    return [];
  }
}

@Component({
  selector: 'coil-scores',
  imports: [
    AccordionComponent,
    AccordionItemComponent,
    AlertComponent,
    ButtonComponent,
    CardComponent,
    FileDropzoneComponent,
    FormFieldComponent,
    FormsModule,
    HistoryList,
    IconComponent,
    InputComponent,
    RouterLink,
    ShelfCard,
    SourceCard,
    SpinnerComponent,
    Status,
    TabComponent,
    TabsComponent,
  ],
  providers: [Launcher],
  templateUrl: './scores.html',
  styleUrl: './scores.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: {
    '(window:dragover)': 'onDragOver($event)',
    '(window:drop)': 'onDrop($event)',
  },
})
export class ScoresPage {
  private readonly api = inject(Api);
  private readonly router = inject(Router);
  private readonly announcer = inject(Announcer);
  protected readonly launcher = inject(Launcher);

  /** `?q=` do endereço. */
  readonly q = input<string>();

  // --- busca única ---
  protected readonly suggestions = ['Mario', 'Zelda', 'Queen', 'Megalovania', 'Tetris', 'Beethoven'];
  protected readonly recent = signal<string[]>(loadRecent());
  /** Resultados por acervo na visão "Todos". */
  protected readonly preview = 4;
  protected readonly text = signal('');
  protected readonly searched = signal('');
  protected readonly searching = signal(false);
  protected readonly searchError = signal<string | null>(null);
  private readonly sources = signal<LibrarySource[] | null>(null);
  /** "all" ou o id de um acervo. */
  protected readonly filter = signal('all');
  protected readonly found = computed(() => (this.sources() ?? []).filter((s) => s.results.length));
  protected readonly visible = computed(() => {
    const id = this.filter();
    return id === 'all' ? this.found() : this.found().filter((s) => s.id === id);
  });
  protected readonly total = computed(() => this.found().reduce((n, s) => n + s.results.length, 0));
  private readonly empty = computed(() => (this.sources() ?? []).filter((s) => !s.results.length && !s.error));
  private readonly failed = computed(() => (this.sources() ?? []).filter((s) => s.error));
  protected readonly emptyText = computed(() =>
    this.empty()
      .map((s) => s.label)
      .join(', '),
  );
  protected readonly failedText = computed(() =>
    this.failed()
      .map((s) => `${s.label} (${s.error})`)
      .join('; '),
  );
  protected readonly summary = computed(() => {
    if (!this.sources()) return '';
    return this.total()
      ? `${this.total()} resultado(s) em ${this.found().length} acervo(s) para "${this.searched()}".`
      : `Nada encontrado para "${this.searched()}". Tente o nome em inglês, só o artista ou outro termo.`;
  });

  // --- sem buscar: biblioteca, histórico e envio ---
  protected readonly tab = signal(TABS.includes(storage.get(TAB_KEY) ?? '') ? storage.get(TAB_KEY)! : 'library');
  protected readonly shelves = signal<Shelf[] | null>(null);
  protected readonly shelfError = signal<string | null>(null);
  protected readonly midi = signal<File[]>([]);

  constructor() {
    effect(() => {
      const q = this.q()?.trim();
      untracked(() => {
        if (!q || q === this.searched()) return;
        this.text.set(q);
        void this.searchAll(q);
      });
    });
    this.api
      .get<{ shelves: Shelf[] }>('/api/library/popular')
      .then((d) => this.shelves.set(d.shelves))
      .catch((e) => this.shelfError.set(messageOf(e)));
  }

  protected submit(query = this.text()): void {
    const q = query.trim();
    if (!q) return;
    this.text.set(q);
    void this.searchAll(q);
    void this.router.navigate([], { queryParams: { q }, replaceUrl: true });
  }

  protected clearRecent(): void {
    this.recent.set([]);
    storage.remove(RECENT_KEY);
  }

  /** "Ver todos" de um acervo: mostra só ele e leva o foco ao título dos resultados. */
  protected show(id: string): void {
    this.filter.set(id);
    const title = document.getElementById('h-results');
    title?.focus();
    title?.scrollIntoView({ block: 'start' });
  }

  private async searchAll(q: string): Promise<void> {
    this.searched.set(q);
    this.filter.set('all');
    this.recent.set(pushRecent(this.recent(), q));
    storage.set(RECENT_KEY, JSON.stringify(this.recent()));
    this.searching.set(true);
    this.searchError.set(null);
    this.sources.set(null);
    this.announcer.say('Buscando em todos os acervos…');
    try {
      const data = await this.api.get<{ sources: LibrarySource[] }>(`/api/library/search?q=${encodeURIComponent(q)}`);
      if (q !== this.searched()) return; // já há outra busca em andamento
      this.sources.set(data.sources);
      this.announcer.say(this.summary());
    } catch (e) {
      if (q !== this.searched()) return;
      this.searchError.set(messageOf(e));
    }
    this.searching.set(false);
  }

  protected setTab(value: unknown): void {
    this.tab.set(String(value));
    storage.set(TAB_KEY, this.tab());
  }

  // --- envio de arquivo de notas: pelo campo ou soltando em qualquer ponto da página ---
  protected readonly notesAccept = NOTES_ACCEPT;
  protected readonly notesFormats = NOTES_FORMATS;

  protected send(file: File | undefined): void {
    this.midi.set([]);
    if (!file) return;
    if (!isNotesFile(file.name)) this.launcher.fail(`Envie um arquivo ${NOTES_FORMATS}.`);
    else void this.launcher.upload(file);
  }

  // --- melodia colada: RTTTL, ABC ou código de bipe (Arduino, beep, M300) ---
  protected readonly pasted = signal('');

  protected paste(): void {
    const text = this.pasted().trim();
    if (!text) this.launcher.fail('Cole a melodia antes de gerar.');
    else void this.launcher.paste(text);
  }

  protected onDragOver(event: DragEvent): void {
    event.preventDefault();
  }

  protected onDrop(event: DragEvent): void {
    // o campo de arquivo já tratou (e cancelou) o que foi solto nele
    if (event.defaultPrevented) return;
    event.preventDefault();
    this.send(event.dataTransfer?.files[0]);
  }
}
