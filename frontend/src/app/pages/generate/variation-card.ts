import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core';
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
  readonly tags = input<string[]>([]);
  readonly rated = output<void>();

  protected readonly name = computed(() => this.job().variant || this.job().stem);
  protected readonly info = computed(() => {
    const r = this.job().result;
    if (!r) return '';
    const preset = r.fidelity?.presets?.find((p) => p.id === r.style);
    const parts = [`${r.segments} trechos`, `${r.min_hz}–${r.max_hz} Hz`];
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
