import { Routes } from '@angular/router';

import { platformAuthGuard, platformGuestGuard } from './core/platform-auth.guard';

export const routes: Routes = [
  {
    path: 'login',
    canActivate: [platformGuestGuard],
    loadComponent: () => import('./features/login/login').then((m) => m.BackofficeLoginComponent),
    title: 'Acceso Backoffice — Tesserak Admin',
  },
  {
    path: '',
    canActivate: [platformAuthGuard],
    loadComponent: () =>
      import('./layout/backoffice-layout').then((m) => m.BackofficeLayoutComponent),
    children: [
      {
        path: 'dashboard',
        loadComponent: () =>
          import('./features/dashboard/dashboard').then((m) => m.BackofficeDashboardComponent),
        title: 'Resumen — Tesserak Admin',
      },
      {
        path: 'empresas',
        loadComponent: () =>
          import('./features/empresas/empresas').then((m) => m.BackofficeEmpresasComponent),
        title: 'Empresas y módulos — Tesserak Admin',
      },
      {
        path: 'planes',
        loadComponent: () =>
          import('./features/planes/planes').then((m) => m.BackofficePlanesComponent),
        title: 'Planes del sistema — Tesserak Admin',
      },
      {
        path: 'operadores',
        loadComponent: () =>
          import('./features/operadores/operadores').then((m) => m.BackofficeOperadoresComponent),
        title: 'Operadores — Tesserak Admin',
      },
      {
        path: 'auditoria',
        loadComponent: () =>
          import('./features/auditoria/auditoria').then((m) => m.BackofficeAuditoriaComponent),
        title: 'Auditoría — Tesserak Admin',
      },
      { path: '', pathMatch: 'full', redirectTo: 'dashboard' },
    ],
  },
  { path: '**', redirectTo: 'login' },
];
