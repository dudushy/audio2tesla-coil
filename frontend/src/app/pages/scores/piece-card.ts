import { ChangeDetectionStrategy, Component, computed, inject, input, signal } from '@angular/core';
import { ButtonComponent, CardComponent, IconComponent } from '@shyland-dev/ui';
import { Api, messageOf } from '../../core/api';
import type { Piece } from '../../core/types';
import { Launcher } from './launcher';
import { Movements } from './movements';

/** Peça clássica do Mutopia: gera direto ou, em .zip, deixa escolher o movimento. */
@Component({
  selector: 'coil-piece-card',
  imports: [ButtonComponent, CardComponent, IconComponent, Movements],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <shy-card>
      <article class="shy-stack" [attr.aria-label]="piece().title">
        <h3 class="shy-h5">{{ piece().title }}</h3>
        <p class="muted small">{{ info() }}</p>
        @if (piece().license) {
          <p class="muted small">
            {{ piece().license }} ·
            <a
              target="_blank"
              rel="noopener noreferrer"
              [href]="piece().url"
              [attr.aria-label]="'Ver ' + piece().title + ' no Mutopia'"
              >ver no Mutopia</a
            >
          </p>
        }
        @if (members(); as list) {
          <coil-movements [file]="piece().file" [title]="piece().title" [members]="list" />
        } @else {
          <div>
            <button
              shyButton
              type="button"
              variant="soft"
              [loading]="loading()"
              [disabled]="launcher.busy()"
              [attr.aria-label]="(zip() ? 'Escolher movimento de ' : 'Gerar para a bobina: ') + piece().title"
              (click)="start()"
            >
              @if (zip()) {
                Escolher movimento
              } @else {
                <shy-icon name="play-fill" /> Gerar para a bobina
              }
            </button>
          </div>
        }
      </article>
    </shy-card>
  `,
  styles: `
    :host,
    shy-card {
      height: 100%;
    }
  `,
})
export class PieceCard {
  private readonly api = inject(Api);
  protected readonly launcher = inject(Launcher);
  readonly piece = input.required<Piece>();

  protected readonly members = signal<string[] | null>(null);
  protected readonly loading = signal(false);
  protected readonly zip = computed(() => this.piece().file.endsWith('.zip'));
  protected readonly info = computed(() => {
    const { composer, opus, instrument } = this.piece();
    return [composer, opus, instrument].filter(Boolean).join(' · ');
  });

  protected async start(): Promise<void> {
    const { file, title, part } = this.piece();
    if (!this.zip()) {
      return this.launcher.generate(title, '/api/scores/generate', {
        file,
        title,
        member: null,
        part: part ?? null,
      });
    }
    this.loading.set(true);
    try {
      const data = await this.api.get<{ members: string[] }>(
        `/api/scores/movements?file=${encodeURIComponent(file)}`,
      );
      this.members.set(data.members);
    } catch (e) {
      this.launcher.fail(messageOf(e));
    }
    this.loading.set(false);
  }
}
