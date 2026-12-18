import { ChangeDetectionStrategy, Component, computed, inject, input, output, signal } from '@angular/core';
import { ButtonComponent, IconButtonComponent, IconComponent } from '@shyland-dev/ui';
import { Api, messageOf } from '../../core/api';
import type { LibraryItem } from '../../core/types';
import { Launcher } from './launcher';
import { Movements } from './movements';

/** Um resultado da busca única: gerar, escolher movimento, abrir o site ou indisponível. */
@Component({
  selector: 'coil-library-row',
  imports: [ButtonComponent, IconButtonComponent, IconComponent, Movements],
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { role: 'listitem' },
  template: `
    @switch (item().action.type) {
      @case ('link') {
        <a
          class="open"
          target="_blank"
          rel="noopener noreferrer"
          [href]="link()"
          [attr.aria-label]="'Abrir ' + item().title + ' no site'"
        >
          <shy-icon name="box-arrow-up-right" />
        </a>
      }
      @default {
        <button
          shyIconButton
          type="button"
          [variant]="reason() ? 'soft' : 'solid'"
          [intent]="reason() ? 'neutral' : 'primary'"
          [label]="(reason() ? 'Indisponível: ' : 'Gerar ') + item().title"
          [disabled]="!!reason() || launcher.busy() || !!members()"
          (click)="start()"
        >
          <shy-icon [name]="reason() ? 'slash-circle' : 'play-fill'" />
        </button>
      }
    }
    <div class="text">
      <b>{{ item().title }}</b>
      @if (extra()) {
        <span class="muted small">{{ extra() }}</span>
      }
      @if (reason()) {
        <span class="warn small" role="status">{{ reason() }}</span>
        <button shyButton type="button" class="other" variant="link" size="sm" (click)="lookup.emit(item().title)">
          Procurar nos outros acervos
        </button>
      }
      @if (members(); as list) {
        <coil-movements [file]="file()" [title]="item().title" [members]="list" />
      }
    </div>
  `,
  styles: `
    :host {
      display: flex;
      align-items: flex-start;
      column-gap: calc(var(--shy-responsive-unit) * 5);
      padding-top: calc(var(--shy-responsive-unit) * 3);
      padding-bottom: calc(var(--shy-responsive-unit) * 3);
      border-bottom-width: var(--shy-border-width);
      border-bottom-style: solid;
      border-bottom-color: var(--shy-color-border);
    }

    .text {
      display: flex;
      flex-direction: column;
      flex-grow: 1;
      min-width: 0;
      overflow-wrap: anywhere;
    }

    .open {
      display: inline-flex;
      flex-shrink: 0;
      align-items: center;
      justify-content: center;
      width: var(--shy-size-control-md);
      height: var(--shy-size-control-md);
      border-top-left-radius: var(--shy-radius-md);
      border-top-right-radius: var(--shy-radius-md);
      border-bottom-right-radius: var(--shy-radius-md);
      border-bottom-left-radius: var(--shy-radius-md);
      background-color: var(--shy-color-neutral-soft);
      color: var(--shy-color-on-neutral-soft);
    }

    .other {
      align-self: flex-start;
    }
  `,
})
export class LibraryRow {
  private readonly api = inject(Api);
  protected readonly launcher = inject(Launcher);
  readonly item = input.required<LibraryItem>();
  readonly lookup = output<string>();

  protected readonly members = signal<string[] | null>(null);
  private readonly missing = signal<string | null>(null);
  protected readonly reason = computed(() => {
    const action = this.item().action;
    return action.type === 'unavailable' ? action.reason : this.missing();
  });
  protected readonly link = computed(() => {
    const action = this.item().action;
    return action.type === 'link' ? action.url : '';
  });
  protected readonly file = computed(() => {
    const action = this.item().action;
    return action.type === 'movements' ? action.file : '';
  });
  protected readonly extra = computed(() => [this.item().subtitle, this.item().detail].filter(Boolean).join(' · '));

  protected async start(): Promise<void> {
    const { action, title } = this.item();
    if (action.type === 'generate') {
      return this.launcher.generate(title, action.endpoint, action.body, (r) => this.missing.set(r));
    }
    if (action.type !== 'movements') return;
    try {
      const data = await this.api.get<{ members: string[] }>(
        `/api/scores/movements?file=${encodeURIComponent(action.file)}`,
      );
      this.members.set(data.members);
    } catch (e) {
      this.launcher.fail(messageOf(e));
    }
  }
}
