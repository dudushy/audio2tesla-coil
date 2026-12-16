import { Injectable, signal } from '@angular/core';

/**
 * Avisos para leitor de tela. A região viva é única, existe desde o início (em `App`) e só muda quando o texto muda:
 * o andamento é atualizado a cada segundo e não pode ser relido toda vez.
 */
@Injectable({ providedIn: 'root' })
export class Announcer {
  readonly text = signal('');

  say(text: string): void {
    this.text.set(text);
  }
}
