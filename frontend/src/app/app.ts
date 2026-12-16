import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { takeUntilDestroyed, toSignal } from '@angular/core/rxjs-interop';
import { NavigationEnd, Router, RouterLink, RouterOutlet } from '@angular/router';
import {
  AppShellComponent,
  IconButtonComponent,
  IconComponent,
  ThemeService,
} from '@shyland-dev/ui';
import { filter, map } from 'rxjs';
import { Announcer } from './core/announcer';
import { Immersive } from './core/immersive';

const pathOf = (url: string): string => url.split(/[?#]/)[0];

@Component({
  selector: 'coil-root',
  imports: [AppShellComponent, IconButtonComponent, IconComponent, RouterLink, RouterOutlet],
  templateUrl: './app.html',
  styleUrl: './app.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class App {
  private readonly router = inject(Router);
  private readonly theme = inject(ThemeService);
  protected readonly announcer = inject(Announcer);
  protected readonly immersive = inject(Immersive);

  protected readonly tabs = [
    { path: '/', label: 'Gerar', icon: 'lightning-charge' },
    { path: '/scores', label: 'Partituras', icon: 'music-note-list' },
    { path: '/soundpad', label: 'Soundpad', icon: 'grid-3x3-gap-fill' },
    { path: '/calibrate', label: 'Calibrar', icon: 'ear' },
  ];

  private readonly path$ = this.router.events.pipe(
    filter((e) => e instanceof NavigationEnd),
    map((e) => pathOf(e.urlAfterRedirects)),
  );
  private readonly path = toSignal(this.path$, { initialValue: '/' });
  /** A página da faixa pertence ao fluxo "Gerar". */
  protected readonly current = computed(() =>
    this.path().startsWith('/track/') ? '/' : this.path(),
  );
  protected readonly light = computed(() => this.theme.resolved() === 'light');

  constructor() {
    let last: string | null = null;
    this.path$.pipe(takeUntilDestroyed()).subscribe((path) => {
      // Trocar de tela move o foco para o título novo, como faria uma página comum. Só a busca (?q=) não conta.
      if (last !== null && last !== path) setTimeout(focusTitle);
      last = path;
    });
  }

  protected toggleTheme(): void {
    this.theme.setMode(this.light() ? 'dark' : 'light');
  }
}

function focusTitle(): void {
  const title = document.querySelector('h1');
  if (!title) return;
  title.tabIndex = -1;
  title.focus({ preventScroll: true });
}
