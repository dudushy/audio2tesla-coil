import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { ProgressComponent } from '@shyland-dev/ui';
import { elapsedText, type JobProgress, remainingText } from '../core/progress';

/** Etapa atual, barra de andamento e previsão de fim de uma variação. */
@Component({
  selector: 'coil-progress-line',
  imports: [ProgressComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <p class="stage">{{ message() }}</p>
    <shy-progress [value]="percent()" [label]="label()" [attr.aria-valuetext]="valueText()" />
    @if (progress(); as p) {
      <p class="meta">
        <span>{{ remaining() }}</span>
        <span>{{ elapsed() }} decorridos</span>
      </p>
    }
  `,
  styles: `
    :host {
      display: flex;
      flex-direction: column;
      row-gap: var(--shy-space-2);
    }

    .stage {
      color: var(--shy-color-text-muted);
    }

    .meta {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      column-gap: var(--shy-space-4);
      color: var(--shy-color-text-muted);
      font-size: var(--shy-text-sm);
      font-variant-numeric: tabular-nums;
    }
  `,
})
export class ProgressLine {
  readonly message = input('');
  readonly progress = input<JobProgress | null | undefined>(null);
  /** Nome acessível da barra. */
  readonly label = input('Andamento');

  /** Sem andamento medido a barra fica indeterminada. */
  protected readonly percent = computed(() => {
    const p = this.progress();
    return p ? Math.round(p.value * 100) : null;
  });
  protected readonly remaining = computed(() => {
    const p = this.progress();
    return p ? (p.rough && p.eta != null ? `${remainingText(p.eta)} (estimativa inicial)` : remainingText(p.eta)) : '';
  });
  protected readonly elapsed = computed(() => elapsedText(this.progress()?.elapsed ?? 0));
  protected readonly valueText = computed(() => {
    const pct = this.percent();
    return pct == null ? null : `${pct}%, ${this.remaining()}`;
  });
}
