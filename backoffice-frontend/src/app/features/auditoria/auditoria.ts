import { CommonModule } from '@angular/common';
import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';

import { BackofficeApiService } from '../../core/backoffice-api.service';
import { AuditoriaBO } from '../../core/platform-auth.models';

@Component({
  selector: 'bo-auditoria',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <header class="page-header">
      <div>
        <h1>Auditoría de plataforma</h1>
        <p class="subtitle">Registro inmutable (append-only) de acciones ejecutadas por operadores Backoffice.</p>
      </div>
      <div class="header-actions">
        <input
          type="search"
          placeholder="Filtrar por acción (ej: EMPRESA_CREADA)..."
          [ngModel]="filtroAccion()"
          (ngModelChange)="filtroAccion.set($event)"
          (keyup.enter)="cargar()"
          style="padding: 0.48rem 0.72rem; border-radius: 8px; border: 1px solid var(--bo-border);"
        />
        <button type="button" class="btn-secondary" (click)="cargar()">Actualizar</button>
      </div>
    </header>

    <section class="panel">
      @if (loading()) {
        <div class="empty-box">Cargando auditoría...</div>
      } @else if (items().length === 0) {
        <div class="empty-box">No hay eventos registrados aún.</div>
      } @else {
        <div class="table-wrapper">
          <table class="data-table">
            <thead>
              <tr>
                <th>Fecha</th>
                <th>Operador</th>
                <th>Acción</th>
                <th>Empresa objetivo</th>
                <th>Entidad</th>
                <th>IP</th>
              </tr>
            </thead>
            <tbody>
              @for (a of items(); track a.id) {
                <tr>
                  <td class="nowrap">{{ a.created_at | date: 'yyyy-MM-dd HH:mm:ss' }}</td>
                  <td>
                    <strong>{{ a.operador_username }}</strong>
                    <div><small class="subtitle">{{ a.operador_nombre }}</small></div>
                  </td>
                  <td><span class="code-pill">{{ a.accion }}</span></td>
                  <td>{{ a.empresa_objetivo_nombre || '—' }}</td>
                  <td class="nowrap">{{ a.entidad_tipo }}{{ a.entidad_id ? ' #' + a.entidad_id : '' }}</td>
                  <td class="nowrap">{{ a.ip_origen || '—' }}</td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      }
    </section>
  `,
})
export class BackofficeAuditoriaComponent implements OnInit {
  private readonly api = inject(BackofficeApiService);
  readonly loading = signal(true);
  readonly filtroAccion = signal('');
  readonly items = signal<AuditoriaBO[]>([]);

  ngOnInit(): void {
    this.cargar();
  }

  cargar(): void {
    this.loading.set(true);
    this.api.listarAuditoria(this.filtroAccion()).subscribe({
      next: (rows) => {
        this.items.set(rows);
        this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
  }
}
