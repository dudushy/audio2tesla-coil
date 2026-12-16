import { ChangeDetectionStrategy, Component, inject, input } from '@angular/core';
import { ButtonComponent, IconComponent } from '@shyland-dev/ui';
import { withoutMidiExt } from '../../core/music';
import { Launcher } from './launcher';

/** Movimentos de uma peça que vem em .zip: cada um gera as próprias variações. */
@Component({
  selector: 'coil-movements',
  imports: [ButtonComponent, IconComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="shy-cluster" role="group" [attr.aria-label]="'Movimentos de ' + title()">
      @for (member of members(); track member) {
        <button
          shyButton
          type="button"
          size="sm"
          variant="soft"
          [disabled]="launcher.busy()"
          (click)="generate(member)"
        >
          <shy-icon slot="start" name="play-fill" />{{ name(member) }}
        </button>
      } @empty {
        <p class="muted small">Esta peça não tem MIDI.</p>
      }
    </div>
  `,
})
export class Movements {
  protected readonly launcher = inject(Launcher);
  readonly file = input.required<string>();
  readonly title = input.required<string>();
  readonly members = input.required<string[]>();
  protected readonly name = withoutMidiExt;

  protected generate(member: string): void {
    const title = `${this.title()} ${withoutMidiExt(member)}`;
    void this.launcher.generate(title, '/api/scores/generate', { file: this.file(), member, title });
  }
}
