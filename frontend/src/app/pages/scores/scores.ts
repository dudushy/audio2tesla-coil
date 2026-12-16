import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import {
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
import { clock, isNotesFile } from '../../core/music';
import { storage } from '../../core/storage';
import type { LibrarySource, Piece } from '../../core/types';
import { bitmidiFetch } from '../../shared/bitmidi';
import { CatalogSearch, type CatalogPage, type CatalogRow } from '../../shared/catalog-search';
import { Status } from '../../shared/status';
import { Launcher } from './launcher';
import { PieceCard } from './piece-card';
import { SourceCard } from './source-card';

const TAB_KEY = 'coil.scores.tab';
const TABS = ['hits', 'pop', 'classic'];

interface SongRow extends CatalogRow {
  body: unknown;
}
interface PiecePage {
  results: Piece[];
  has_next: boolean;
  page_size: number;
}

@Component({
  selector: 'coil-scores',
  imports: [
    AlertComponent,
    ButtonComponent,
    CardComponent,
    CatalogSearch,
    FileDropzoneComponent,
    FormFieldComponent,
    FormsModule,
    IconComponent,
    InputComponent,
    PieceCard,
    RouterLink,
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
  protected readonly suggestions = [
    'Mario',
    'Zelda',
    'Queen',
    'ABBA',
    'Megalovania',
    'Pokemon',
    'Beethoven',
    'Tetris',
  ];
  protected readonly text = signal('');
  protected readonly searched = signal('');
  protected readonly searching = signal(false);
  protected readonly searchError = signal<string | null>(null);
  private readonly sources = signal<LibrarySource[] | null>(null);
  protected readonly found = computed(() => (this.sources() ?? []).filter((s) => s.results.length));
  private readonly empty = computed(() =>
    (this.sources() ?? []).filter((s) => !s.results.length && !s.error),
  );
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
    const total = this.found().reduce((n, s) => n + s.results.length, 0);
    return total
      ? `${total} resultado(s) em ${this.found().length} acervo(s) para "${this.searched()}".`
      : `Nada encontrado para "${this.searched()}". Tente o nome em inglês, só o artista ou outro termo.`;
  });

  // --- categorias ---
  protected readonly tab = signal(
    TABS.includes(storage.get(TAB_KEY) ?? '') ? storage.get(TAB_KEY)! : 'hits',
  );
  protected readonly freemidi = signal('https://freemidi.org/');
  protected readonly gameChips = [
    ['Mario', 'mario'],
    ['Zelda', 'zelda'],
    ['Sonic', 'sonic'],
    ['Pokémon', 'pokemon'],
    ['Tetris', 'tetris'],
    ['Rickroll', 'never gonna give you up'],
    ['Megalovania', 'megalovania'],
    ['Nyan Cat', 'nyan cat'],
  ].map(([label, query]) => ({ label, query }));
  protected readonly searchBitmidi = bitmidiFetch(
    this.api,
    'Abra um resultado, baixe o .mid e envie no passo 2.',
  );
  protected readonly midi = signal<File[]>([]);

  protected readonly featured = signal<Piece[]>([]);
  protected readonly pieceQuery = signal('');
  private activePieceQuery = '';
  protected readonly pieces = signal<PiecePage | null>(null);
  protected readonly pieceStart = signal(0);
  protected readonly pieceMessage = signal(
    'Busque pelo nome original ou em inglês. Em peça com vários instrumentos, confira a trilha escolhida no editor.',
  );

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
      .get<{ results: Piece[] }>('/api/scores/featured')
      .then((d) => this.featured.set(d.results))
      .catch((e) => this.launcher.fail(messageOf(e)));
  }

  protected submit(query = this.text()): void {
    const q = query.trim();
    if (!q) return;
    this.text.set(q);
    void this.searchAll(q);
    void this.router.navigate([], { queryParams: { q }, replaceUrl: true });
  }

  private async searchAll(q: string): Promise<void> {
    this.searched.set(q);
    this.searching.set(true);
    this.searchError.set(null);
    this.sources.set(null);
    this.announcer.say('Buscando em todos os acervos…');
    try {
      const data = await this.api.get<{ sources: LibrarySource[] }>(
        `/api/library/search?q=${encodeURIComponent(q)}`,
      );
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

  // pop e rock: Lakh MIDI Dataset
  protected readonly searchLakh = async (
    query: string,
    page: number,
  ): Promise<CatalogPage<SongRow>> => {
    const data = await this.api.get<{
      results: { path: string; artist: string; title: string; version: number }[];
      total: number;
      has_next: boolean;
    }>(`/api/lakh/search?q=${encodeURIComponent(query)}&page=${page}`);
    return {
      rows: data.results.map((s) => ({
        key: s.path,
        title: s.title,
        detail: s.artist + (s.version > 1 ? ` · versão ${s.version}` : ''),
        body: { path: s.path },
      })),
      hasNext: data.has_next,
      message: data.total
        ? `${data.total} resultado(s). Se uma versão soar mal, tente outra.`
        : 'Nada encontrado neste acervo. Tente o nome em inglês, só o artista ou os links abaixo.',
    };
  };

  // acervo de note block
  protected readonly searchNbs = async (
    query: string,
    page: number,
  ): Promise<CatalogPage<SongRow>> => {
    const data = await this.api.get<{
      results: { name: string; title: string; seconds: number | null }[];
      total: number;
      has_next: boolean;
    }>(`/api/nbs-songs/search?q=${encodeURIComponent(query)}&page=${page}`);
    return {
      rows: data.results.map((s) => ({
        key: s.name,
        title: s.title,
        detail: clock(s.seconds),
        body: { name: s.name },
      })),
      hasNext: data.has_next,
      message: data.total
        ? `${data.total} música(s).`
        : 'Nada encontrado. Tente outro nome (em inglês costuma achar mais).',
    };
  };

  protected generate(row: SongRow, endpoint: string): void {
    void this.launcher.generate(row.title, endpoint, row.body);
  }

  protected onFreemidi(query: string): void {
    this.freemidi.set(`https://freemidi.org/search?q=${encodeURIComponent(query)}`);
  }

  protected async searchPieces(start: number): Promise<void> {
    if (start === 0) this.activePieceQuery = this.pieceQuery().trim();
    if (!this.activePieceQuery) return;
    this.pieceMessage.set('Buscando…');
    try {
      const page = await this.api.get<PiecePage>(
        `/api/scores/search?q=${encodeURIComponent(this.activePieceQuery)}&start=${start}`,
      );
      this.pieces.set(page);
      this.pieceStart.set(start);
      this.pieceMessage.set(
        page.results.length
          ? `${page.results.length} partitura(s) nesta página.`
          : 'Nada encontrado. Tente o nome original ou o compositor.',
      );
    } catch (e) {
      this.pieceMessage.set(messageOf(e));
    }
  }

  // --- envio de .mid: pelo campo ou soltando em qualquer ponto da página ---
  protected send(file: File | undefined): void {
    this.midi.set([]);
    if (!file) return;
    if (!isNotesFile(file.name)) this.launcher.fail('Envie um arquivo .mid, .midi ou .nbs.');
    else void this.launcher.upload(file);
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
