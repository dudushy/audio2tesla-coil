import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  input,
  linkedSignal,
  output,
  signal,
} from '@angular/core';
import { BadgeComponent, ButtonComponent, CardComponent } from '@shyland-dev/ui';
import { Api, messageOf } from '../../core/api';
import type { LibrarySource } from '../../core/types';
import { Launcher } from './launcher';
import { LibraryRow } from './library-row';

/** Resultados de um acervo na busca única, com "mais resultados". */
@Component({
  selector: 'coil-source-card',
  imports: [BadgeComponent, ButtonComponent, CardComponent, LibraryRow],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <shy-card>
      <section class="shy-stack" [attr.aria-labelledby]="'src-' + source().id">
        <div class="shy-cluster">
          <h3 class="shy-h5" [id]="'src-' + source().id">
            <a target="_blank" rel="noopener noreferrer" [href]="source().url">{{ source().label }}</a>
          </h3>
          <shy-badge>{{ source().kind }}</shy-badge>
          <span class="muted small">{{ count() }}</span>
        </div>
        @if (!limit()) {
          <p class="muted small">{{ source().about }}</p>
        }
        <div role="list" [attr.aria-label]="'Resultados de ' + source().label">
          @for (item of shown(); track $index) {
            <coil-library-row [item]="item" (lookup)="lookup.emit($event)" />
          }
        </div>
        @if (limit() && items().length > limit()!) {
          <button
            shyButton
            type="button"
            variant="outline"
            intent="neutral"
            [block]="true"
            [attr.aria-label]="'Ver todos os resultados de ' + source().label"
            (click)="expand.emit(source().id)"
          >
            Ver todos ({{ count() }})
          </button>
        } @else if (hasNext()) {
          <button
            shyButton
            type="button"
            variant="outline"
            intent="neutral"
            [block]="true"
            [loading]="loading()"
            [attr.aria-label]="'Mais resultados de ' + source().label"
            (click)="more()"
          >
            Mais resultados
          </button>
        }
      </section>
    </shy-card>
  `,
})
export class SourceCard {
  private readonly api = inject(Api);
  private readonly launcher = inject(Launcher);
  readonly source = input.required<LibrarySource>();
  readonly query = input.required<string>();
  readonly lookup = output<string>();
  /** Na visão "Todos": quantos mostrar; o resto fica atrás de "Ver todos". */
  readonly limit = input<number | null>(null);
  readonly expand = output<string>();

  protected readonly items = linkedSignal(() => this.source().results);
  protected readonly hasNext = linkedSignal(() => !!this.source().has_next);
  private readonly page = linkedSignal({
    source: this.source,
    computation: () => 0,
  });
  protected readonly loading = signal(false);
  protected readonly shown = computed(() => {
    const max = this.limit();
    return max ? this.items().slice(0, max) : this.items();
  });
  protected readonly count = computed(() => {
    const shown = this.items().length;
    const total = this.source().total;
    return total ? `${shown} de ${total}` : `${shown}${this.hasNext() ? '+' : ''}`;
  });

  protected async more(): Promise<void> {
    this.loading.set(true);
    try {
      const params = new URLSearchParams({
        q: this.query(),
        source: this.source().id,
        page: String(this.page() + 1),
      });
      const data = await this.api.get<{ sources: LibrarySource[] }>(`/api/library/search?${params}`);
      this.page.update((p) => p + 1);
      this.items.update((list) => [...list, ...data.sources[0].results]);
      this.hasNext.set(!!data.sources[0].has_next);
    } catch (e) {
      this.launcher.fail(messageOf(e));
    }
    this.loading.set(false);
  }
}
