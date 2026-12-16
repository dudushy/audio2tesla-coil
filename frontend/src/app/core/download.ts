import { Injectable, inject } from '@angular/core';
import { Api } from './api';

const fileNameOf = (disposition: string): string | null => {
  const encoded = /filename\*=utf-8''([^;]+)/i.exec(disposition);
  if (encoded) return decodeURIComponent(encoded[1]);
  return /filename="?([^";]+)"?/i.exec(disposition)?.[1] ?? null;
};

/**
 * Baixa pela própria página (fetch + arquivo local): no celular, um link comum entrega o download ao gerenciador do
 * sistema, que recusa o certificado autoassinado e falha calado.
 */
@Injectable({ providedIn: 'root' })
export class Downloader {
  private readonly api = inject(Api);

  async save(url: string, fallbackName: string, init?: RequestInit): Promise<void> {
    const response = await this.api.request(url, init);
    const name = fileNameOf(response.headers.get('content-disposition') ?? '') ?? fallbackName;
    const link = document.createElement('a');
    link.href = URL.createObjectURL(await response.blob());
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
  }
}
