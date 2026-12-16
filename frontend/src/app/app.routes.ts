import type { Routes } from '@angular/router';

export const routes: Routes = [
  {
    path: '',
    pathMatch: 'full',
    title: 'Gerar · coil-prep',
    loadComponent: () => import('./pages/generate/generate').then((m) => m.Generate),
  },
  {
    path: 'track/:id',
    title: 'Faixa · coil-prep',
    loadComponent: () => import('./pages/track/track').then((m) => m.Track),
  },
  {
    path: 'scores',
    title: 'Partituras · coil-prep',
    loadComponent: () => import('./pages/scores/scores').then((m) => m.ScoresPage),
  },
  {
    path: 'soundpad',
    title: 'Soundpad · coil-prep',
    loadComponent: () => import('./pages/soundpad/soundpad').then((m) => m.Soundpad),
  },
  {
    path: 'calibrate',
    title: 'Calibrar · coil-prep',
    loadComponent: () => import('./pages/calibrate/calibrate').then((m) => m.Calibrate),
  },
  { path: '**', redirectTo: '' },
];
