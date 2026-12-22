import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  computed,
  inject,
  input,
  output,
  signal,
  viewChild,
} from '@angular/core';
import { ButtonComponent, IconComponent, SelectComponent } from '@shyland-dev/ui';
import { Api, messageOf } from '../core/api';

/** Avaliação de uma faixa: soou bem, ou soou ruim com o motivo. */
@Component({
  selector: 'coil-feedback',
  imports: [ButtonComponent, IconComponent, SelectComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (!done()) {
      <div class="buttons">
        <button shyButton type="button" variant="outline" intent="neutral" (click)="send(1, null)">
          <shy-icon slot="start" name="hand-thumbs-up" />Soou bem
        </button>
        <button
          shyButton
          type="button"
          variant="outline"
          intent="neutral"
          [attr.aria-expanded]="asking()"
          (click)="asking.set(!asking())"
        >
          <shy-icon slot="start" name="hand-thumbs-down" />Soou ruim
        </button>
      </div>
      @if (asking()) {
        <div class="shy-stack">
          <shy-select label="O que deu errado?" [options]="options()" [(value)]="tag" />
          <button shyButton type="button" variant="soft" [block]="true" (click)="send(-1, reason())">
            Salvar avaliação
          </button>
        </div>
      }
    }
    <p #note class="muted small" role="status" tabindex="-1">{{ message() }}</p>
  `,
  styles: `
    :host {
      display: flex;
      flex-direction: column;
      row-gap: calc(var(--shy-responsive-unit) * 4);
    }

    .buttons {
      display: flex;
      flex-wrap: wrap;
      row-gap: calc(var(--shy-responsive-unit) * 3);
      column-gap: calc(var(--shy-responsive-unit) * 3);
    }

    p:focus {
      outline-style: none;
    }

    .buttons > button {
      flex-grow: 1;
    }
  `,
})
export class Feedback {
  private readonly api = inject(Api);

  readonly jobId = input.required<string>();
  readonly tags = input<string[]>([]);
  readonly saved = output<void>();

  private readonly note = viewChild.required<ElementRef<HTMLElement>>('note');
  protected readonly asking = signal(false);
  protected readonly done = signal(false);
  protected readonly message = signal('');
  protected readonly tag = signal<unknown>(null);
  protected readonly options = computed(() => this.tags().map((t) => ({ value: t, label: t })));
  protected readonly reason = computed(() => (this.tag() as string | null) ?? this.tags()[0] ?? null);

  protected async send(rating: 1 | -1, tag: string | null): Promise<void> {
    try {
      const info = await this.api.post<{ edit_recorded?: boolean }>(
        `/api/jobs/${this.jobId()}/feedback`,
        { rating, tag },
      );
      this.done.set(true);
      this.message.set(
        `Avaliação salva: soou ${rating === 1 ? 'bem' : 'ruim'}. Ela ensina o app a escolher melhor nas próximas.` +
          (info.edit_recorded ? ' Suas edições também foram registradas como comparação.' : ''),
      );
      // os botões somem: o foco vai para a confirmação
      this.note().nativeElement.focus({ preventScroll: true });
      this.saved.emit();
    } catch (e) {
      this.message.set(messageOf(e));
    }
  }
}
