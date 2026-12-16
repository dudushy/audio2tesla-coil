import { Directive, ElementRef, inject } from '@angular/core';

/** Um áudio por vez: tocar um player pausa os outros da página. */
@Directive({ selector: 'audio[coilSole]', host: { '(play)': 'pauseOthers()' } })
export class SolePlayer {
  private readonly el = inject<ElementRef<HTMLAudioElement>>(ElementRef).nativeElement;

  protected pauseOthers(): void {
    document.querySelectorAll('audio').forEach((other) => {
      if (other !== this.el) other.pause();
    });
  }
}
