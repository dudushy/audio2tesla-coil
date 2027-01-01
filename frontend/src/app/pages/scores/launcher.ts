import { Injectable, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { Api, ApiError, messageOf } from '../../core/api';
import type { Batch } from '../../core/types';
import type { StatusMessage } from '../../shared/status';

/** Baixa uma música de um acervo (ou envia um arquivo) e abre o lote gerado; uma por vez. */
@Injectable()
export class Launcher {
  private readonly api = inject(Api);
  private readonly router = inject(Router);

  readonly busy = signal(false);
  readonly status = signal<StatusMessage | null>(null);

  fail(text: string): void {
    this.status.set({ text, error: true });
  }

  /** `onMissing`: o acervo não tem mais o arquivo (422); quem chamou mostra isso na própria linha. */
  async generate(
    title: string,
    endpoint: string,
    body: unknown,
    onMissing?: (reason: string) => void,
  ): Promise<void> {
    await this.run(`Baixando "${title}"…`, () => this.api.post<Batch>(endpoint, body), onMissing);
  }

  async upload(file: File): Promise<void> {
    const form = new FormData();
    form.append('file', file);
    await this.run(`Enviando ${file.name}…`, () => this.api.upload(form));
  }

  /** Melodia em texto (RTTTL, ABC, Arduino, beep ou M300) colada na página. */
  async paste(text: string): Promise<void> {
    await this.run('Convertendo a melodia colada…', () => this.api.post<Batch>('/api/paste/generate', { text }));
  }

  private async run(
    text: string,
    request: () => Promise<Batch>,
    onMissing?: (reason: string) => void,
  ): Promise<void> {
    if (this.busy()) return;
    this.busy.set(true);
    this.status.set({ text });
    try {
      const batch = await request();
      await this.router.navigate(['/'], { queryParams: { batch: batch.id } });
    } catch (e) {
      if (onMissing && e instanceof ApiError && e.status === 422) {
        this.status.set(null);
        onMissing(e.message);
      } else {
        this.fail(messageOf(e));
      }
    }
    this.busy.set(false);
  }
}
