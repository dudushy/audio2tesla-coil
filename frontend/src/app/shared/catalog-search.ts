import {
  ChangeDetectionStrategy,
  Component,
  computed,
  input,
  linkedSignal,
  output,
  signal,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  ButtonComponent,
  FormFieldComponent,
  IconButtonComponent,
  IconComponent,
  InputComponent,
} from '@shyland-dev/ui';
import { messageOf } from '../core/api';

export interface CatalogRow {
  key: string;
  title: string;
  detail?: string;
  /** Com endereço, a linha abre o site; sem ele, o botão gera as variações. */
  href?: string;
}

export interface CatalogPage<T extends CatalogRow = CatalogRow> {
  rows: T[];
  hasNext: boolean;
  message: string;
}

export interface Chip {
  label: string;
  query: string;
}

/** Busca em um acervo: campo, sugestões, lista com "gerar" ou link, e páginas. */
@Component({
  selector: 'coil-catalog-search',
  imports: [
    ButtonComponent,
    FormFieldComponent,
    FormsModule,
    IconButtonComponent,
    IconComponent,
    InputComponent,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <!-- sem <form>: este bloco também é usado dentro do formulário de Gerar -->
    <div class="search-row" role="search" [attr.aria-label]="label()">
      <shy-form-field [label]="label()">
        <input
          shyInput
          type="search"
          autocomplete="off"
          [placeholder]="placeholder()"
          [(ngModel)]="query"
          [ngModelOptions]="{ standalone: true }"
          (keydown.enter)="$event.preventDefault(); search(0)"
        />
      </shy-form-field>
      <button shyButton type="button" class="go" variant="soft" [loading]="busy()" (click)="search(0)">
        <shy-icon slot="start" name="search" /><span class="long">Buscar</span>
      </button>
    </div>
    @if (chips().length) {
      <div class="shy-cluster" role="group" aria-label="Sugestões">
        @for (chip of chips(); track chip.query) {
          <button shyButton type="button" size="sm" variant="outline" intent="neutral" (click)="run(chip.query)">
            {{ chip.label }}
          </button>
        }
      </div>
    }
    @if (rows().length) {
      <ul class="rows">
        @for (row of rows(); track row.key) {
          <li>
            @if (row.href) {
              <a [href]="row.href" target="_blank" rel="noopener noreferrer">{{ row.title }}</a>
            } @else {
              <button
                shyIconButton
                type="button"
                variant="soft"
                intent="primary"
                [label]="'Gerar ' + row.title + (row.detail ? ', ' + row.detail : '')"
                [disabled]="disabled()"
                (click)="chosen.emit(row)"
              >
                <shy-icon name="play-fill" />
              </button>
              <span class="title">{{ row.title }}</span>
            }
            @if (row.detail) {
              <span class="muted small">{{ row.detail }}</span>
            }
          </li>
        }
      </ul>
      @if (page() > 0 || hasNext()) {
        <div class="shy-cluster">
          <button shyButton type="button" size="sm" variant="outline" intent="neutral" [disabled]="page() === 0" (click)="search(page() - 1)">
            Anterior
          </button>
          <button shyButton type="button" size="sm" variant="outline" intent="neutral" [disabled]="!hasNext()" (click)="search(page() + 1)">
            Próxima
          </button>
        </div>
      }
    }
    <p class="muted small" role="status">{{ message() }}</p>
    <ng-content />
  `,
  styles: `
    :host {
      display: flex;
      flex-direction: column;
      row-gap: calc(var(--shy-responsive-unit) * 5);
    }

    /* alinha o botão ao campo, que tem o rótulo em cima */
    .go {
      margin-top: calc(var(--shy-text-sm) * var(--shy-leading-snug) + var(--shy-space-2));
    }

    .rows {
      display: flex;
      flex-direction: column;
      margin-top: 0;
      margin-bottom: 0;
      padding-left: 0;
      list-style-type: none;
    }

    .rows li {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      column-gap: calc(var(--shy-responsive-unit) * 5);
      padding-top: calc(var(--shy-responsive-unit) * 2);
      padding-bottom: calc(var(--shy-responsive-unit) * 2);
      border-bottom-width: var(--shy-border-width);
      border-bottom-style: solid;
      border-bottom-color: var(--shy-color-border);
    }

    .rows a {
      padding-top: calc(var(--shy-responsive-unit) * 3);
      padding-bottom: calc(var(--shy-responsive-unit) * 3);
    }

    .title {
      flex-grow: 1;
      flex-shrink: 1;
      flex-basis: 0;
      min-width: 0;
      overflow-wrap: anywhere;
    }
  `,
})
export class CatalogSearch<T extends CatalogRow = CatalogRow> {
  readonly label = input.required<string>();
  readonly placeholder = input('');
  readonly hint = input('');
  readonly chips = input<Chip[]>([]);
  readonly disabled = input(false);
  readonly fetch = input.required<(query: string, page: number) => Promise<CatalogPage<T>>>();
  readonly chosen = output<T>();
  readonly searched = output<string>();

  protected readonly query = signal('');
  protected readonly busy = signal(false);
  protected readonly page = signal(0);
  private readonly result = signal<CatalogPage<T> | null>(null);
  protected readonly rows = computed(() => this.result()?.rows ?? []);
  protected readonly hasNext = computed(() => this.result()?.hasNext ?? false);
  protected readonly message = linkedSignal(() => this.hint());
  private active = '';

  protected run(query: string): void {
    this.query.set(query);
    void this.search(0);
  }

  protected async search(page: number): Promise<void> {
    // mudar de página continua a busca feita, mesmo que o campo já tenha outro texto
    const query = page === 0 ? this.query().trim() : this.active;
    if (!query) {
      this.message.set('Digite o que buscar.');
      return;
    }
    this.active = query;
    this.searched.emit(query);
    this.busy.set(true);
    this.message.set('Buscando…');
    try {
      const result = await this.fetch()(query, page);
      this.result.set(result);
      this.page.set(page);
      this.message.set(result.message);
    } catch (e) {
      this.message.set(messageOf(e));
    }
    this.busy.set(false);
  }
}
