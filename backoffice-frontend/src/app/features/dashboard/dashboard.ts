import { CommonModule } from '@angular/common';
import { Component, OnInit, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { BackofficeApiService } from '../../core/backoffice-api.service';
import { ResumenPlataforma } from '../../core/platform-auth.models';

@Component({
  selector: 'bo-dashboard',
  standalone: true,
  imports: [CommonModule, RouterLink],
  template: `
    <header class="page-header">
      <div>
        <h1>Panel de Control Plane</h1>
        <p class="subtitle">Estado general de empresas clientes, módulos contratados y planes del sistema.</p>
      </div>
      <div class="header-actions">
        <button type="button" class="btn-secondary" (click)="cargar()" [disabled]="loading()">
          {{ loading() ? 'Actualizando...' : 'Actualizar' }}
        </button>
      </div>
    </header>

    @if (resumen(); as r) {
      <div class="kpi-grid">
        <article class="kpi-card">
          <span>Empresas registradas</span>
          <strong>{{ r.total_empresas }}</strong>
          <small>{{ r.empresas_activas }} activas</small>
        </article>
        <article class="kpi-card">
          <span>Usuarios clientes</span>
          <strong>{{ r.total_usuarios_cliente }}</strong>
          <small>Data Plane (tesserak.com)</small>
        </article>
        <article class="kpi-card">
          <span>Planes de lealtad</span>
          <strong>{{ r.total_planes_lealtad }}</strong>
          <small>Globales, coalición y locales</small>
        </article>
        <article class="kpi-card">
          <span>Operadores Backoffice</span>
          <strong>{{ r.operadores_activos }}</strong>
          <small>Control Plane activos</small>
        </article>
      </div>
    }

    <div class="quick-grid">
      <a class="quick-card" routerLink="/empresas">
        <h3>Empresas y módulos</h3>
        <p>Crear empresas con onboarding completo (sucursal, bodega, Consumidor Final y admin) y activar/desactivar módulos.</p>
      </a>
      <a class="quick-card" routerLink="/planes">
        <h3>Planes del sistema</h3>
        <p>Administrar Lealtad Tesserak y planes globales, reglas de acumulación y conciliación de coalición.</p>
      </a>
      <a class="quick-card" routerLink="/operadores">
        <h3>Operadores Backoffice</h3>
        <p>Gestionar cuentas internas del equipo Tesserak y sus roles (SUPER_ADMIN, ONBOARDING, SOPORTE, FACTURACION).</p>
      </a>
      <a class="quick-card" routerLink="/auditoria">
        <h3>Auditoría inmutable</h3>
        <p>Consultar el registro de todas las acciones administrativas ejecutadas desde admin.tesserak.com.</p>
      </a>
    </div>
  `,
  styles: [
    `
      .kpi-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
        gap: 1rem;
        margin-bottom: 1.5rem;
      }
      .kpi-card {
        background: #fff;
        border: 1px solid var(--bo-border);
        border-radius: 14px;
        padding: 1.15rem 1.25rem;
        display: flex;
        flex-direction: column;
        gap: 0.25rem;
        span {
          font-size: 0.76rem;
          font-weight: 600;
          text-transform: uppercase;
          color: var(--bo-muted);
        }
        strong {
          font-size: 1.7rem;
        }
        small {
          font-size: 0.78rem;
          color: var(--bo-muted);
        }
      }
      .quick-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
        gap: 1rem;
      }
      .quick-card {
        background: #fff;
        border: 1px solid var(--bo-border);
        border-radius: 14px;
        padding: 1.2rem 1.3rem;
        transition: border-color 0.15s, transform 0.15s;
        &:hover {
          border-color: var(--bo-primary);
          transform: translateY(-2px);
        }
        h3 {
          margin: 0 0 0.35rem;
          font-size: 1rem;
        }
        p {
          margin: 0;
          font-size: 0.84rem;
          color: var(--bo-muted);
          line-height: 1.45;
        }
      }
    `,
  ],
})
export class BackofficeDashboardComponent implements OnInit {
  private readonly api = inject(BackofficeApiService);
  readonly loading = signal(false);
  readonly resumen = signal<ResumenPlataforma | null>(null);

  ngOnInit(): void {
    this.cargar();
  }

  cargar(): void {
    this.loading.set(true);
    this.api.obtenerResumen().subscribe({
      next: (r) => {
        this.resumen.set(r);
        this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
  }
}
