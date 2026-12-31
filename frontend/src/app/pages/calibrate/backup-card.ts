import { ChangeDetectionStrategy, Component, ElementRef, inject, output, signal, viewChild } from '@angular/core';
import { ButtonComponent, IconComponent } from '@shyland-dev/ui';
import { Api, messageOf } from '../../core/api';
import { Downloader } from '../../core/download';

/** Resposta de POST /api/backup: quanto entrou de cada coisa. */
export interface RestoreSummary {
  feedback: number;
  ratings: number;
  feedback_notes: number;
  history: number;
  device: 'restored' | 'kept' | 'none';
}

const plural = (n: number, one: string, many: string): string => `${n} ${n === 1 ? one : many}`;

/** Frase do resultado da restauração, para a tela e o leitor de tela. */
export function restoreText(s: RestoreSummary): string {
  const parts = [
    s.feedback ? plural(s.feedback, 'avaliação nova', 'avaliações novas') : '',
    s.feedback_notes ? plural(s.feedback_notes, 'nota editada', 'notas editadas') : '',
    s.history ? plural(s.history, 'música nova no histórico', 'músicas novas no histórico') : '',
    s.device === 'restored' ? 'a calibragem' : '',
  ].filter(Boolean);
  const head = parts.length
    ? `Backup restaurado: ${parts.join(', ').replace(/, ([^,]*)$/, ' e $1')}.`
    : 'Nada novo neste backup: tudo já estava aqui.';
  const kept = s.device === 'kept' ? ' A calibragem atual foi mantida.' : '';
  return `${head}${kept} Total de avaliações: ${s.ratings}.`;
}

type Busy = 'export' | 'restore' | null;

/** Baixar e restaurar o backup do que não dá para gerar de novo (avaliações, histórico, calibragem). */
@Component({
  selector: 'coil-backup-card',
  imports: [ButtonComponent, IconComponent],
  template: `
    <div class="shy-stack backup">
      <p>
        O servidor não guarda cópia dos seus dados. O backup é um arquivo com as
        <strong>avaliações</strong>, o <strong>histórico de músicas</strong> e a <strong>calibragem</strong>.
        Áudio e partes separadas ficam de fora: o app gera de novo.
      </p>
      <p class="muted small">
        Restaurar junta o arquivo ao que já existe, sem apagar nada. Se o app já tem uma calibragem, ela é
        mantida.
      </p>
      <div class="shy-cluster">
        <button shyButton type="button" variant="soft" [attr.aria-disabled]="busy() !== null" (click)="download()">
          <shy-icon slot="start" name="download" />{{ busy() === 'export' ? 'Baixando...' : 'Baixar backup' }}
        </button>
        <button
          shyButton
          type="button"
          variant="outline"
          intent="neutral"
          [attr.aria-disabled]="busy() !== null"
          (click)="choose()"
        >
          <shy-icon slot="start" name="upload" />{{ busy() === 'restore' ? 'Restaurando...' : 'Restaurar backup' }}
        </button>
        <!-- escondido: o botão acima abre a escolha do arquivo -->
        <input
          #file
          type="file"
          class="shy-sr-only"
          accept="application/json,.json"
          tabindex="-1"
          aria-hidden="true"
          (change)="restore($event)"
        />
      </div>
      <p role="status" [class.error]="failed()" [class.ok]="!failed() && message() !== ''">{{ message() }}</p>
    </div>
  `,
  styles: `
    .backup {
      --shy-stack-gap: calc(var(--shy-responsive-unit) * 6);
    }

    .error {
      color: var(--shy-color-danger-text);
    }

    .ok {
      color: var(--shy-color-success-text);
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class BackupCard {
  private readonly api = inject(Api);
  private readonly downloader = inject(Downloader);
  private readonly file = viewChild.required<ElementRef<HTMLInputElement>>('file');

  /** Restauração terminou bem (a tela relê a calibragem se ela voltou). */
  readonly restored = output<RestoreSummary>();

  protected readonly busy = signal<Busy>(null);
  protected readonly message = signal('');
  protected readonly failed = signal(false);

  protected choose(): void {
    // aria-disabled mantém o foco no botão durante a espera; o clique é ignorado aqui
    if (this.busy() !== null) return;
    this.file().nativeElement.click();
  }

  protected async download(): Promise<void> {
    if (this.busy() !== null) return;
    this.start('export');
    try {
      await this.downloader.save('/api/backup', 'coil-prep-backup.json');
      this.finish('Backup baixado. Guarde o arquivo fora do servidor.');
    } catch (e) {
      this.finish(messageOf(e), true);
    }
  }

  protected async restore(event: Event): Promise<void> {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = ''; // o mesmo arquivo pode ser escolhido de novo
    if (!file) return;
    this.start('restore');
    try {
      const form = new FormData();
      form.append('file', file);
      const response = await this.api.request('/api/backup', { method: 'POST', body: form });
      const summary: RestoreSummary = await response.json();
      this.finish(restoreText(summary));
      this.restored.emit(summary);
    } catch (e) {
      this.finish(messageOf(e), true);
    }
  }

  private start(kind: Busy): void {
    this.busy.set(kind);
    this.failed.set(false);
    this.message.set('');
  }

  private finish(text: string, failed = false): void {
    this.busy.set(null);
    this.failed.set(failed);
    this.message.set(text); // a região role=status já avisa o leitor de tela
  }
}
