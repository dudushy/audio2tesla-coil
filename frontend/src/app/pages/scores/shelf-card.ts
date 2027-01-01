import { ChangeDetectionStrategy, Component, computed, input, output, signal } from '@angular/core';
import { ButtonComponent, CardComponent } from '@shyland-dev/ui';
import type { Shelf } from '../../core/types';
import { LibraryRow } from './library-row';

/** Quantas músicas a prateleira mostra antes de "Mostrar todas". */
export const SHELF_PREVIEW = 5;

/** Uma prateleira da biblioteca: as primeiras músicas e o botão para ver o resto. */
@Component({
  selector: 'coil-shelf-card',
  imports: [ButtonComponent, CardComponent, LibraryRow],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <shy-card>
      <section class="shy-stack" [attr.aria-labelledby]="'shelf-' + shelf().id">
        <div>
          <h3 class="shy-h5" [id]="'shelf-' + shelf().id">
            {{ shelf().title }}
          </h3>
          <p class="muted small">{{ shelf().about }}</p>
        </div>
        @if (shelf().error; as error) {
          <p class="warn small">{{ shelf().source }}: {{ error }}.</p>
        } @else if (!shelf().results.length) {
          <p class="warn small">Não deu para carregar esta lista agora. Tente de novo em alguns minutos.</p>
        } @else {
          <div role="list" [attr.aria-label]="shelf().title">
            @for (item of shown(); track $index) {
              <coil-library-row [item]="item" (lookup)="lookup.emit($event)" />
            }
          </div>
          @if (shelf().results.length > preview) {
            <button
              shyButton
              type="button"
              variant="outline"
              intent="neutral"
              [block]="true"
              [attr.aria-expanded]="open()"
              (click)="open.set(!open())"
            >
              {{ open() ? 'Mostrar menos' : 'Mostrar todas (' + shelf().results.length + ')' }}
            </button>
          }
        }
      </section>
    </shy-card>
  `,
  styles: `
    :host,
    shy-card {
      height: 100%;
    }
  `,
})
export class ShelfCard {
  readonly shelf = input.required<Shelf>();
  readonly lookup = output<string>();
  protected readonly preview = SHELF_PREVIEW;
  protected readonly open = signal(false);
  protected readonly shown = computed(() =>
    this.open() ? this.shelf().results : this.shelf().results.slice(0, SHELF_PREVIEW),
  );
}
