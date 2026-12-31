import { ChangeDetectionStrategy, Component, computed, input, output, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import {
  AlertComponent,
  BadgeComponent,
  ButtonComponent,
  CardComponent,
  IconComponent,
  SpinnerComponent,
} from '@shyland-dev/ui';
import { SolePlayer } from '../../core/sole-player';
import type { Job } from '../../core/types';
import { Feedback } from '../../shared/feedback';
import { ProgressLine } from '../../shared/progress-line';

/** Nota de 0 a 10 com uma casa decimal, como se escreve no Brasil. */
export function gradeText(grade: number): string {
  return (Math.round(grade * 100) / 10).toLocaleString('pt-BR', { minimumFractionDigits: 1 });
}

/** Uma variação do lote: andamento, player, avisos, avaliação e o caminho para o editor. */
@Component({
  selector: 'coil-variation-card',
  imports: [
    AlertComponent,
    BadgeComponent,
    ButtonComponent,
    CardComponent,
    Feedback,
    IconComponent,
    ProgressLine,
    RouterLink,
    SolePlayer,
    SpinnerComponent,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './variation-card.html',
  styles: `
    :host,
    shy-card {
      height: 100%;
    }

    h3 {
      font-size: var(--shy-text-lg);
    }

    /* depois de tocar, o bloco de avaliação ganha destaque até ser respondido */
    .rate {
      display: flex;
      flex-direction: column;
      row-gap: calc(var(--shy-responsive-unit) * 3);
    }

    .ask {
      padding-top: calc(var(--shy-responsive-unit) * 4);
      padding-right: calc(var(--shy-responsive-unit) * 4);
      padding-bottom: calc(var(--shy-responsive-unit) * 4);
      padding-left: calc(var(--shy-responsive-unit) * 4);
      border-top-left-radius: var(--shy-radius-md);
      border-top-right-radius: var(--shy-radius-md);
      border-bottom-right-radius: var(--shy-radius-md);
      border-bottom-left-radius: var(--shy-radius-md);
      background-color: var(--shy-color-primary-soft);
    }

    .ask-text {
      color: var(--shy-color-primary-text);
      font-weight: var(--shy-weight-semibold);
    }

    .waiting {
      display: flex;
      align-items: center;
      column-gap: calc(var(--shy-responsive-unit) * 4);
    }
  `,
})
export class VariationCard {
  readonly job = input.required<Job>();
  readonly suggested = input(false);
  /** Maior nota do lote inteligente. */
  readonly best = input(false);
  /** A que o app recomenda pelo que aprendeu com as avaliações. */
  readonly recommended = input(false);
  /** Marcada pela pessoa como a que soou melhor no lote. */
  readonly chosen = input(false);
  readonly canPick = input(false);
  readonly tags = input<string[]>([]);
  readonly rated = output<void>();
  readonly pick = output<void>();

  /** A pessoa já tocou esta variação: é a hora de pedir a avaliação. */
  protected readonly listened = signal(false);
  private readonly ratedHere = signal(false);
  protected readonly asking = computed(() => this.listened() && !this.ratedHere());

  protected readonly name = computed(() => this.job().variant || this.job().stem);

  protected onRated(): void {
    this.ratedHere.set(true);
    this.rated.emit();
  }
  protected readonly info = computed(() => {
    const r = this.job().result;
    if (!r) return '';
    const preset = r.fidelity?.presets?.find((p) => p.id === r.style);
    const parts = [`${r.segments} trechos`, `${r.min_hz}–${r.max_hz} Hz`];
    if (r.grade != null) parts.unshift(`nota ${gradeText(r.grade)}`);
    if (preset?.scores) parts.push(`parecença ${Math.round(preset.scores.total * 100)}%`);
    if (r.bpm) parts.push(`${r.bpm} BPM`);
    if (r.lead) parts.push(r.lead === 'voice' ? 'melodia da voz' : 'sem voz detectada');
    return parts.join(' · ');
  });
  protected readonly warnings = computed(() => {
    const r = this.job().result;
    if (!r) return [];
    return [
      r.overlap_warning && 'polifônica',
      (r.range_warning || r.moved_warning) && 'oitavas movidas',
      r.fast_warning && 'notas rápidas',
      !r.ok && 'pico/clipping',
    ].filter((w): w is string => !!w);
  });
}
