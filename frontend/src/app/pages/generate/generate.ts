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
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import {
  AccordionComponent,
  AccordionItemComponent,
  ButtonComponent,
  CardComponent,
  CheckboxComponent,
  DialogService,
  FileDropzoneComponent,
  FormFieldComponent,
  IconComponent,
  InputComponent,
  ProgressComponent,
  RadioComponent,
  RadioGroupComponent,
  TabComponent,
  TabsComponent,
  type ShyFileRejection,
} from '@shyland-dev/ui';
import { Announcer } from '../../core/announcer';
import { Api, ApiError, messageOf } from '../../core/api';
import { NOTES_ACCEPT, NOTES_FORMATS, isNotesFile, parseTime } from '../../core/music';
import { MicRecorder } from '../../core/recorder';
import { SolePlayer } from '../../core/sole-player';
import { storage } from '../../core/storage';
import { type BatchProgress, batchValue, type JobProgress } from '../../core/progress';
import type { AppState, Batch, Job, JobStatus } from '../../core/types';
import {
  HUM_PICK,
  NOTES_PICK,
  PRESETS,
  countVariations,
  type Pick,
  type Preset,
} from '../../core/variations';
import { bitmidiFetch } from '../../shared/bitmidi';
import { CatalogSearch } from '../../shared/catalog-search';
import { ProgressLine } from '../../shared/progress-line';
import { Status, type StatusMessage } from '../../shared/status';
import { learningText } from './learning';
import { METHOD_OPTIONS, PRESET_OPTIONS, SEPARATOR_OPTIONS, STEM_OPTIONS } from './options';
import { VariationCard } from './variation-card';

type Source = 'mic' | 'url' | 'file';
const BATCH_KEY = 'coil.batch';
const MAX_FILE = 100 * 1024 * 1024;
const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

@Component({
  selector: 'coil-generate',
  imports: [
    AccordionComponent,
    AccordionItemComponent,
    ButtonComponent,
    CardComponent,
    CatalogSearch,
    CheckboxComponent,
    FileDropzoneComponent,
    FormFieldComponent,
    FormsModule,
    IconComponent,
    InputComponent,
    ProgressComponent,
    ProgressLine,
    RadioComponent,
    RadioGroupComponent,
    SolePlayer,
    Status,
    TabComponent,
    TabsComponent,
    VariationCard,
  ],
  templateUrl: './generate.html',
  styleUrl: './generate.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { '(document:visibilitychange)': 'onVisible()' },
})
export class Generate {
  private readonly api = inject(Api);
  private readonly router = inject(Router);
  private readonly host: HTMLElement = inject(ElementRef).nativeElement;
  private readonly dialogs = inject(DialogService);
  private readonly announcer = inject(Announcer);

  /** `?batch=` do endereço. */
  readonly batch = input<string>();

  protected readonly presetOptions = PRESET_OPTIONS;
  protected readonly methodOptions = METHOD_OPTIONS;
  protected readonly stemOptions = STEM_OPTIONS;
  protected readonly separatorOptions = SEPARATOR_OPTIONS;
  protected readonly maxFile = MAX_FILE;
  protected readonly searchBitmidi = bitmidiFetch(
    this.api,
    'Abra a página, baixe o .mid e escolha-o no campo acima (ou arraste-o para ele).',
  );

  // --- fonte ---
  protected readonly source = signal<Source>('url');
  protected readonly url = signal('');
  protected readonly files = signal<File[]>([]);
  protected readonly notesAccept = NOTES_ACCEPT;
  protected readonly notesFormats = NOTES_FORMATS;
  protected readonly kind = signal<'hum' | 'music'>('hum');
  protected readonly mic = new MicRecorder();
  protected readonly canRecord = MicRecorder.supported;
  protected readonly secureUrl =
    location.protocol === 'http:' ? `https:${location.href.slice(5)}` : null;

  // --- opções ---
  protected readonly preset = signal<Preset>('auto');
  /** Marcações do "Personalizado", guardadas para voltar a elas depois de gravar ou enviar um .mid. */
  protected readonly custom = signal<Pick | null>(null);
  protected readonly start = signal('');
  protected readonly end = signal('');
  protected readonly notesFile = computed(
    () => this.source() === 'file' && isNotesFile(this.files()[0]?.name ?? ''),
  );
  private readonly humming = computed(() => this.source() === 'mic' && this.kind() === 'hum');
  protected readonly showPresets = computed(() => !this.notesFile() && !this.humming());
  /** Arquivo de notas e cantarolar têm marcações próprias, que a pessoa ainda pode mudar. */
  private readonly override = signal<Pick | null>(null);
  protected readonly pick = computed<Pick>(() => {
    if (!this.showPresets()) {
      return this.override() ?? (this.notesFile() ? NOTES_PICK : HUM_PICK);
    }
    const preset = this.preset();
    return preset === 'custom' ? (this.custom() ?? PRESETS.auto) : PRESETS[preset];
  });
  protected readonly count = computed(() => countVariations(this.pick(), this.notesFile()));

  // --- lote ---
  protected readonly status = signal<StatusMessage | null>(null);
  protected readonly sending = signal(false);
  protected readonly jobs = signal<Job[]>([]);
  protected readonly batchId = signal<string | null>(null);
  protected readonly batchTitle = signal('');
  protected readonly showForm = signal(true);
  protected readonly state = signal<AppState | null>(null);
  protected readonly suggestion = computed(() =>
    (this.state()?.ratings ?? 0) > 0 ? this.state()?.suggestion : null,
  );
  protected readonly picked = signal<string | null>(null);
  private readonly learned = signal<Record<string, number>>({});
  /** A que o app recomenda pelo que aprendeu com as avaliações (só com duas ou mais prontas). */
  protected readonly recommendedId = computed(() => {
    const scores = Object.entries(this.learned());
    if (scores.length < 2) return null;
    return scores.reduce((a, b) => (b[1] > a[1] ? b : a))[0];
  });
  /** Dá para marcar a que soou melhor: duas ou mais prontas e nenhuma marcada ainda. */
  protected readonly canPick = computed(() => !this.picked() && this.by('done') > 1);
  /** Avaliações que o modelo já usa e quantas ele pede (só quando o servidor informa). */
  protected readonly learning = computed(() => this.state()?.learning ?? null);
  protected readonly learnedEnough = computed(() => {
    const l = this.learning();
    return !!l && l.labels >= l.needed;
  });
  protected readonly learningText = computed(() => learningText(this.learning()));
  /** Alguma variação pronta: já dá para ouvir e avaliar. */
  protected readonly anyDone = computed(() => this.by('done') > 0);
  /** Lote inteligente: a variação pronta com a maior nota (só com duas ou mais para comparar). */
  protected readonly bestId = computed(() => {
    const graded = this.jobs().filter((j) => j.status === 'done' && j.result?.grade != null);
    if (graded.length < 2) return null;
    return graded.reduce((a, b) => ((b.result?.grade ?? 0) > (a.result?.grade ?? 0) ? b : a)).id;
  });
  private readonly by = (status: JobStatus) => this.jobs().filter((j) => j.status === status).length;
  protected readonly waiting = computed(() => this.by('queued'));
  private readonly batchProgress = signal<BatchProgress | null>(null);
  /** Maior fração já mostrada no lote: a barra geral nunca volta. */
  private shownValue = 0;
  /** Andamento do lote inteiro, no formato da barra de uma variação. */
  protected readonly overall = computed<JobProgress | null>(() => {
    const p = this.batchProgress();
    const active = this.waiting() + this.by('running');
    // uma variação só já tem a própria barra no cartão
    if (!p || !active || this.jobs().filter((j) => j.status !== 'canceled').length < 2) return null;
    this.shownValue = Math.max(this.shownValue, batchValue(p));
    return { value: this.shownValue, eta: p.eta, elapsed: p.elapsed, stage: null, rough: p.rough };
  });
  protected readonly overallText = computed(() => {
    const ahead = this.batchProgress()?.ahead ?? 0;
    if (ahead) return `Esperando ${ahead} ${ahead === 1 ? 'variação' : 'variações'} de outra música`;
    const total = this.jobs().filter((j) => j.status !== 'canceled').length;
    const current = this.by('done') + this.by('error') + 1;
    return this.by('running') ? `Gerando a variação ${current} de ${total}` : 'Na fila…';
  });
  protected readonly summary = computed(() => {
    const parts = [`${this.by('done')} prontas`];
    if (this.by('running')) parts.push('1 gerando');
    parts.push(`${this.waiting()} na fila`);
    if (this.by('error')) parts.push(`${this.by('error')} com erro`);
    if (this.by('canceled')) parts.push(`${this.by('canceled')} canceladas`);
    return parts.join(' · ');
  });

  private timer: ReturnType<typeof setTimeout> | undefined;
  private fails = 0;
  private alive = true;

  constructor() {
    inject(DestroyRef).onDestroy(() => {
      this.alive = false;
      clearTimeout(this.timer);
      this.mic.destroy();
    });
    void this.refreshState();
    // trocar a fonte ou o arquivo volta às marcações próprias dela
    effect(() => {
      this.source();
      this.kind();
      this.files();
      untracked(() => {
        this.override.set(null);
        if (this.source() !== 'mic') this.mic.stop();
      });
    });
    effect(() => {
      const id = this.batch() ?? storage.get(BATCH_KEY);
      untracked(() => {
        if (id && id !== this.batchId()) void this.restore(id);
      });
    });
    effect(() => {
      if (this.batchId()) this.announcer.say(this.summary());
    });
  }

  protected has(list: keyof Pick, value: string): boolean {
    return this.pick()[list].includes(value);
  }

  /** Mexeu nas opções avançadas: a escolha simples passa a ser "Personalizado". */
  protected toggle(list: keyof Pick, value: string, on: boolean): void {
    // o inteligente escolhe as próprias formas: mexer nelas volta para a escolha manual
    const current = this.pick();
    const pick = { ...current, methods: current.methods.filter((m) => m !== 'smart') };
    const next = { ...pick, [list]: on ? [...pick[list], value] : pick[list].filter((v) => v !== value) };
    if (!this.showPresets()) {
      this.override.set(next);
      return;
    }
    this.custom.set(next);
    this.preset.set('custom');
  }

  protected toggleRecording(): void {
    if (this.mic.recording()) this.mic.stop();
    else void this.mic.start(this.kind() === 'music');
  }

  protected onRejected([first]: ShyFileRejection[]): void {
    this.fail(
      first.reason === 'size'
        ? `${first.file.name} passa de 100 MB.`
        : `${first.file.name} não é um formato aceito. Envie áudio, ${NOTES_FORMATS}.`,
    );
  }

  private fail(text: string): void {
    this.status.set({ text, error: true });
  }

  /** Monta o envio; com algo faltando, mostra o motivo e devolve `null`. */
  private buildForm(): FormData | null {
    const form = new FormData();
    const start = parseTime(this.start());
    const end = parseTime(this.end());
    if (Number.isNaN(start) || Number.isNaN(end)) {
      this.fail('Trecho inválido: use segundos (90) ou min:seg (1:30).');
      return null;
    }
    if (start !== null) form.append('start', String(start));
    if (end !== null) form.append('end', String(end));
    const pick = this.pick();
    if (!pick.separators.length) {
      this.fail('Marque pelo menos um separador.');
      return null;
    }
    if (!this.count()) {
      this.fail(
        this.notesFile()
          ? 'Para .mid/.nbs marque Transcrição, Note Block ou Todas as trilhas.'
          : 'Marque pelo menos uma parte e uma forma de conversão.',
      );
      return null;
    }
    if (pick.stems.length) form.append('stems', pick.stems.join(','));
    form.append('methods', pick.methods.join(','));
    form.append('separators', pick.separators.join(','));
    if (this.source() === 'mic') {
      const file = this.mic.file();
      if (!file) {
        this.fail('Grave um áudio primeiro.');
        return null;
      }
      form.append('file', file);
      form.append('recording', 'true');
    } else if (this.source() === 'url') {
      const url = this.url().trim();
      if (!url) {
        this.fail('Cole o link do vídeo.');
        this.host.querySelector<HTMLElement>('input[name=url]')?.focus();
        return null;
      }
      form.append('url', url);
    } else {
      const file = this.files()[0];
      if (!file) {
        this.fail('Escolha um arquivo.');
        return null;
      }
      form.append('file', file);
    }
    return form;
  }

  protected async submit(): Promise<void> {
    if (this.sending()) return;
    const form = this.buildForm();
    if (!form) return;
    const n = this.count();
    if (
      n > 12 &&
      !(await this.dialogs.confirm({
        title: `Gerar ${n} variações?`,
        message:
          'Cada uma separa e transcreve a música de novo: numa música inteira, com YourMT3+, RoFormer ou Demucs fino, isso leva bem mais de uma hora. Elas aparecem uma a uma, e o computador fica ocupado até o fim.',
        confirmLabel: `Gerar ${n}`,
        cancelLabel: 'Voltar',
      }))
    ) {
      return;
    }
    this.sending.set(true);
    this.status.set({ text: 'Enviando…' });
    try {
      this.open(await this.api.upload(form));
    } catch (e) {
      const found = e instanceof ApiError && e.network ? await this.findRecent() : null;
      if (found) this.open(found);
      else this.fail(messageOf(e));
    }
    this.sending.set(false);
  }

  /** A resposta pode ter se perdido depois de o lote ser criado: procura um recém-criado (relógio do servidor). */
  private async findRecent(): Promise<Batch | null> {
    for (let i = 0; i < 5 && this.alive; i++) {
      await wait(2000);
      try {
        const list = await this.api.get<{ now: number; batches: { id: string; created: number }[] }>(
          '/api/batches',
        );
        const recent = list.batches.find((b) => list.now - b.created < 120);
        if (recent) return await this.api.get<Batch>(`/api/batches/${recent.id}`);
      } catch {
        /* ainda sem conexão */
      }
    }
    return null;
  }

  private open(batch: Batch): void {
    if (!this.alive) return;
    this.status.set(null);
    this.batchId.set(batch.id);
    this.jobs.set(batch.jobs);
    this.batchTitle.set(batch.title ?? '');
    this.picked.set(batch.picked ?? null);
    this.learned.set(batch.learned ?? {});
    this.shownValue = 0;
    this.batchProgress.set(batch.progress ?? null);
    storage.set(BATCH_KEY, batch.id);
    // com resultado na tela, o formulário recolhe e as variações sobem para o topo
    this.showForm.set(false);
    void this.router.navigate([], { queryParams: { batch: batch.id }, replaceUrl: true });
    void this.poll();
  }

  private async restore(id: string): Promise<void> {
    try {
      this.open(await this.api.get<Batch>(`/api/batches/${id}`));
    } catch (e) {
      // lote antigo (o servidor reiniciou): começa vazio
      if (e instanceof ApiError && e.status === 404) {
        storage.remove(BATCH_KEY);
        if (this.alive) void this.router.navigate([], { queryParams: {}, replaceUrl: true });
      }
    }
  }

  protected onVisible(): void {
    // tela desbloqueada: atualiza na hora em vez de esperar o próximo ciclo
    if (document.visibilityState === 'visible' && this.batchId()) void this.poll();
  }

  protected async poll(): Promise<void> {
    clearTimeout(this.timer);
    const id = this.batchId();
    let batch: Batch;
    try {
      batch = await this.api.get<Batch>(`/api/batches/${id}`);
    } catch (e) {
      if (!this.alive || id !== this.batchId()) return;
      if (e instanceof ApiError && e.status === 404) {
        this.batchId.set(null);
        this.jobs.set([]);
        storage.remove(BATCH_KEY);
        this.showForm.set(true);
        this.fail('Este lote não existe mais (o servidor reiniciou?). Gere de novo.');
        return;
      }
      // conexão caiu (tela bloqueada, Wi-Fi...): o servidor continua gerando; tenta de novo
      this.fails += 1;
      this.fail(
        'Conexão perdida; tentando de novo… (as variações continuam sendo geradas no computador)',
      );
      this.schedule(Math.min(15_000, 1000 * 2 ** Math.min(this.fails, 4)));
      return;
    }
    if (!this.alive || id !== this.batchId()) return;
    if (this.fails) {
      this.fails = 0;
      this.status.set(null);
    }
    this.jobs.set(batch.jobs);
    this.batchProgress.set(batch.progress ?? null);
    this.picked.set(batch.picked ?? null);
    this.learned.set(batch.learned ?? {});
    if (batch.title) this.batchTitle.set(batch.title);
    if (batch.jobs.some((j) => j.status === 'queued' || j.status === 'running')) this.schedule(1000);
  }

  private schedule(ms: number): void {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => void this.poll(), ms);
  }

  protected async cancel(): Promise<void> {
    const ok = await this.dialogs.confirm({
      title: 'Cancelar o que falta?',
      message: 'As variações que ainda não começaram não serão geradas. A que está sendo gerada agora termina.',
      confirmLabel: 'Cancelar variações',
      cancelLabel: 'Voltar',
      intent: 'danger',
    });
    if (!ok) return;
    try {
      await this.api.post(`/api/batches/${this.batchId()}/cancel`, {});
      void this.poll();
    } catch (e) {
      this.fail(messageOf(e));
    }
  }

  /** Marca a variação que soou melhor: ela vence as outras prontas do lote. */
  protected async pickBest(jobId: string): Promise<void> {
    try {
      await this.api.post(`/api/batches/${this.batchId()}/best`, { job_id: jobId });
      this.picked.set(jobId);
      this.announcer.say('Escolha salva. Ela ensina o app a escolher melhor nas próximas.');
      await this.refreshState();
      void this.poll();
    } catch (e) {
      this.fail(messageOf(e));
    }
  }

  protected async refreshState(): Promise<void> {
    const state = await this.api.state();
    if (state) this.state.set(state);
  }
}
