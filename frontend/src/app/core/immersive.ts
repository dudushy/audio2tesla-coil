import { Injectable, signal } from '@angular/core';

/** Tela cheia do Soundpad: a casca esconde o cabeçalho e a navegação. */
@Injectable({ providedIn: 'root' })
export class Immersive {
  readonly on = signal(false);
}
