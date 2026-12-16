import { ChangeDetectionStrategy, Component, effect, inject, input } from '@angular/core';
import { AlertComponent, SpinnerComponent } from '@shyland-dev/ui';
import { Announcer } from '../core/announcer';

export interface StatusMessage {
  text: string;
  error?: boolean;
}

/** Andamento (com spinner, lido pela região viva única) ou erro (alerta). */
@Component({
  selector: 'coil-status',
  imports: [AlertComponent, SpinnerComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (message(); as m) {
      @if (m.error) {
        <shy-alert intent="danger" [urgent]="true">{{ m.text }}</shy-alert>
      } @else {
        <p class="progress"><shy-spinner aria-hidden="true" size="sm" />{{ m.text }}</p>
      }
    }
  `,
  styles: `
    :host:empty {
      display: none;
    }

    .progress {
      display: flex;
      align-items: center;
      column-gap: var(--shy-space-4);
      color: var(--shy-color-text-muted);
    }
  `,
})
export class Status {
  private readonly announcer = inject(Announcer);
  readonly message = input<StatusMessage | null>(null);

  constructor() {
    effect(() => {
      const m = this.message();
      if (m && !m.error) this.announcer.say(m.text);
    });
  }
}
