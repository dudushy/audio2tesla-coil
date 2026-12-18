import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { ButtonComponent, IconComponent, SpinnerComponent } from '@shyland-dev/ui';
import { Announcer } from '../../core/announcer';
import { Api, messageOf } from '../../core/api';
import type { HistoryEntry } from '../../core/types';
import { Launcher } from './launcher';

const KIND_ICON: Record<HistoryEntry['kind'], string> = {
  acervo: 'music-note-list',
  link: 'link-45deg',
  arquivo: 'file-earmark-music',
  gravação: 'mic',
};

/** "há 5 min", "ontem", "12/12": quando a música foi usada pela última vez. */
export function whenText(seconds: number, now = Date.now()): string {
  const minutes = Math.round((now / 1000 - seconds) / 60);
  if (minutes < 1) return 'agora';
  if (minutes < 60) return `há ${minutes} min`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `há ${hours} h`;
  if (hours < 48) return 'ontem';
  return new Date(seconds * 1000).toLocaleDateString('pt-BR', {
    day: '2-digit',
    month: '2-digit',
  });
}

/** Músicas já usadas: gerar de novo (sem baixar outra vez), no modo inteligente, ou tirar da lista. */
@Component({
  selector: 'coil-history-list',
  imports: [ButtonComponent, IconComponent, RouterLink, SpinnerComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (entries(); as list) {
      @if (list.length) {
        <ul class="list" aria-label="Músicas usadas">
          @for (e of list; track e.id) {
            <li>
              <span class="kind" aria-hidden="true"><shy-icon [name]="icon(e)" /></span>
              <div class="text">
                <b>{{ e.title }}</b>
                <span class="muted small">{{ meta(e) }}</span>
                @if (!e.available) {
                  <span class="warn small">O arquivo não está mais no servidor.</span>
                }
              </div>
              <div class="actions">
                <button
                  shyButton
                  type="button"
                  size="sm"
                  [disabled]="!e.available || launcher.busy()"
                  [attr.aria-label]="'Gerar de novo: ' + e.title"
                  (click)="generate(e, '')"
                >
                  <shy-icon slot="start" name="play-fill" /><span class="long">Gerar</span>
                </button>
                <button
                  shyButton
                  type="button"
                  size="sm"
                  variant="outline"
                  [disabled]="!e.available || launcher.busy()"
                  [attr.aria-label]="'Gerar no modo inteligente: ' + e.title"
                  (click)="generate(e, 'smart')"
                >
                  <shy-icon slot="start" name="stars" /><span class="long">Inteligente</span>
                </button>
                <button
                  shyButton
                  type="button"
                  size="sm"
                  variant="ghost"
                  intent="neutral"
                  [attr.aria-label]="'Tirar do histórico: ' + e.title"
                  (click)="remove(e)"
                >
                  <shy-icon slot="start" name="trash" /><span class="long">Tirar</span>
                </button>
              </div>
            </li>
          }
        </ul>
      } @else {
        <p class="muted">
          Nada por aqui ainda. Tudo o que você gerar (de um acervo, link, arquivo ou gravação) aparece nesta lista para
          gerar de novo sem baixar outra vez. Comece pela busca acima, pela Biblioteca ou em
          <a routerLink="/">Gerar</a>.
        </p>
      }
    } @else if (error(); as text) {
      <p class="warn">{{ text }}</p>
    } @else {
      <p class="waiting muted"><shy-spinner size="sm" />Carregando o histórico…</p>
    }
  `,
  styles: `
    @use 'coil' as *;

    .list {
      display: flex;
      flex-direction: column;
      margin-top: 0;
      margin-bottom: 0;
      padding-left: 0;
      list-style-type: none;
    }

    li {
      display: grid;
      grid-template-columns: auto minmax(0, 1fr);
      align-items: center;
      row-gap: calc(var(--shy-responsive-unit) * 3);
      column-gap: calc(var(--shy-responsive-unit) * 5);
      padding-top: calc(var(--shy-responsive-unit) * 4);
      padding-bottom: calc(var(--shy-responsive-unit) * 4);
      border-bottom-width: var(--shy-border-width);
      border-bottom-style: solid;
      border-bottom-color: var(--shy-color-border);

      @include wide {
        grid-template-columns: auto minmax(0, 1fr) auto;
      }
    }

    .kind {
      display: inline-flex;
      color: var(--shy-color-text-muted);
    }

    .text {
      display: flex;
      flex-direction: column;
      min-width: 0;
      overflow-wrap: anywhere;
    }

    .actions {
      display: flex;
      flex-wrap: wrap;
      justify-content: flex-end;
      column-gap: calc(var(--shy-responsive-unit) * 3);
      row-gap: calc(var(--shy-responsive-unit) * 3);
      grid-column-start: 2;

      @include wide {
        grid-column-start: 3;
      }
    }

    .waiting {
      display: flex;
      align-items: center;
      column-gap: calc(var(--shy-responsive-unit) * 4);
    }
  `,
})
export class HistoryList {
  private readonly api = inject(Api);
  private readonly announcer = inject(Announcer);
  protected readonly launcher = inject(Launcher);
  protected readonly entries = signal<HistoryEntry[] | null>(null);
  protected readonly error = signal<string | null>(null);

  constructor() {
    void this.load();
  }

  async load(): Promise<void> {
    try {
      const data = await this.api.get<{ entries: HistoryEntry[] }>('/api/history');
      this.entries.set(data.entries);
      this.error.set(null);
    } catch (e) {
      this.error.set(messageOf(e));
    }
  }

  protected icon(e: HistoryEntry): string {
    return KIND_ICON[e.kind] ?? 'music-note';
  }

  protected meta(e: HistoryEntry): string {
    const from = e.kind === 'acervo' ? e.origin || 'acervo' : e.kind;
    const parts = [from, whenText(e.used)];
    if (e.uses > 1) parts.push(`${e.uses} vezes`);
    if (e.kind === 'link') parts.push(e.cached ? 'já baixado' : 'baixa ao gerar');
    return parts.join(' · ');
  }

  protected generate(e: HistoryEntry, methods: string): void {
    void this.launcher.generate(e.title, `/api/history/${e.id}/generate`, {
      methods,
    });
  }

  protected async remove(e: HistoryEntry): Promise<void> {
    try {
      await this.api.remove(`/api/history/${e.id}`);
      this.entries.update((list) => list?.filter((x) => x.id !== e.id) ?? null);
      this.announcer.say(`"${e.title}" saiu do histórico.`);
    } catch (err) {
      this.launcher.fail(messageOf(err));
    }
  }
}
