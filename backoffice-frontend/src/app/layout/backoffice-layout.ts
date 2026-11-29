import { Component, inject } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';

import { PlatformAuthService } from '../core/platform-auth.service';

@Component({
  selector: 'bo-layout',
  standalone: true,
  imports: [RouterOutlet, RouterLink, RouterLinkActive],
  template: `
    <div class="bo-shell">
      <aside class="bo-sidebar">
        <div class="bo-brand">
          <span class="bo-tag">CONTROL PLANE</span>
          <strong>Tesserak Admin</strong>
          <small>admin.tesserak.com</small>
        </div>

        <nav class="bo-nav">
          <a routerLink="/dashboard" routerLinkActive="active">Resumen</a>
          @if (auth.hasPermiso('empresas:ver')) {
            <a routerLink="/empresas" routerLinkActive="active">Empresas y módulos</a>
          }
          @if (auth.hasPermiso('planes:administrar')) {
            <a routerLink="/planes" routerLinkActive="active">Planes del sistema</a>
          }
          @if (auth.hasPermiso('usuarios_plataforma:administrar')) {
            <a routerLink="/operadores" routerLinkActive="active">Operadores</a>
          }
          @if (auth.hasPermiso('auditoria:ver')) {
            <a routerLink="/auditoria" routerLinkActive="active">Auditoría</a>
          }
        </nav>

        @if (auth.operador(); as op) {
          <div class="bo-user">
            <div class="bo-user-meta">
              <strong>{{ op.nombres }} {{ op.apellidos }}</strong>
              <small>{{ op.rol_codigo }} · {{ op.nombre_usuario }}</small>
            </div>
            <button type="button" class="bo-logout" (click)="auth.logout()">Cerrar sesión</button>
          </div>
        }
      </aside>

      <main class="bo-main">
        <router-outlet />
      </main>
    </div>
  `,
  styles: [
    `
      .bo-shell {
        min-height: 100vh;
        display: grid;
        grid-template-columns: 250px minmax(0, 1fr);
        @media (max-width: 820px) {
          grid-template-columns: 1fr;
        }
      }
      .bo-sidebar {
        background: var(--bo-sidebar);
        color: #e2e8f0;
        display: flex;
        flex-direction: column;
        padding: 1.25rem 1rem;
        gap: 1.25rem;
      }
      .bo-brand {
        display: flex;
        flex-direction: column;
        gap: 0.2rem;
        padding-bottom: 1rem;
        border-bottom: 1px solid #1e293b;
        strong {
          font-size: 1.15rem;
          color: #fff;
        }
        small {
          font-size: 0.74rem;
          color: #94a3b8;
        }
      }
      .bo-tag {
        align-self: flex-start;
        padding: 0.14rem 0.48rem;
        border-radius: 999px;
        background: rgba(99, 102, 241, 0.22);
        color: #a5b4fc;
        font-size: 0.65rem;
        font-weight: 700;
        letter-spacing: 0.06em;
      }
      .bo-nav {
        display: flex;
        flex-direction: column;
        gap: 0.3rem;
        flex: 1;
        a {
          padding: 0.6rem 0.8rem;
          border-radius: 9px;
          font-size: 0.88rem;
          font-weight: 500;
          color: #cbd5e1;
          &:hover {
            background: var(--bo-sidebar-hover);
            color: #fff;
          }
          &.active {
            background: var(--bo-primary);
            color: #fff;
            font-weight: 600;
          }
        }
      }
      .bo-user {
        border-top: 1px solid #1e293b;
        padding-top: 0.9rem;
        display: flex;
        flex-direction: column;
        gap: 0.6rem;
      }
      .bo-user-meta {
        display: flex;
        flex-direction: column;
        gap: 0.12rem;
        strong {
          font-size: 0.85rem;
          color: #fff;
        }
        small {
          font-size: 0.74rem;
          color: #94a3b8;
        }
      }
      .bo-logout {
        padding: 0.48rem 0.75rem;
        border-radius: 8px;
        border: 1px solid #334155;
        background: transparent;
        color: #e2e8f0;
        font-size: 0.8rem;
        font-weight: 600;
        cursor: pointer;
        &:hover {
          background: #1e293b;
        }
      }
      .bo-main {
        padding: 1.6rem 1.8rem;
        min-width: 0;
      }
    `,
  ],
})
export class BackofficeLayoutComponent {
  readonly auth = inject(PlatformAuthService);
}
