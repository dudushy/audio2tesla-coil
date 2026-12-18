import { Injectable } from '@angular/core';
import type { AppState, Batch } from './types';

/** Erro de uma chamada: `network` = sem conexão (celular bloqueou a tela, Wi-Fi caiu); `status` = resposta do servidor. */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number | null = null,
    readonly network = false,
  ) {
    super(message);
  }
}

export const messageOf = (error: unknown): string =>
  error instanceof Error && error.message ? error.message : 'Algo deu errado. Tente de novo.';

@Injectable({ providedIn: 'root' })
export class Api {
  async request(url: string, init?: RequestInit): Promise<Response> {
    let response: Response;
    try {
      response = await fetch(url, init);
    } catch {
      throw new ApiError(
        'Sem conexão com o servidor (o computador está ligado e na mesma rede?).',
        null,
        true,
      );
    }
    if (response.ok) return response;
    const body = await response.json().catch(() => ({}));
    const detail = typeof body?.detail === 'string' ? body.detail : `Erro ${response.status}`;
    throw new ApiError(detail, response.status);
  }

  async get<T>(url: string): Promise<T> {
    return (await this.request(url)).json();
  }

  async send<T>(method: 'POST' | 'PUT', url: string, data: unknown): Promise<T> {
    return (await this.request(url, jsonInit(method, data))).json();
  }

  post<T>(url: string, data: unknown): Promise<T> {
    return this.send<T>('POST', url, data);
  }

  put<T>(url: string, data: unknown): Promise<T> {
    return this.send<T>('PUT', url, data);
  }

  async remove(url: string): Promise<void> {
    await this.request(url, { method: 'DELETE' });
  }

  async upload(form: FormData): Promise<Batch> {
    return (await this.request('/api/batches', { method: 'POST', body: form })).json();
  }

  /** Estado do servidor; `null` quando não dá para ler (as telas funcionam sem ele). */
  state(): Promise<AppState | null> {
    return this.get<AppState>('/api/state').catch(() => null);
  }
}

export const jsonInit = (method: string, data: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(data),
});
