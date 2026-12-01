import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { HttpErrorResponse } from '@angular/common/http';
import { catchError, forkJoin, of } from 'rxjs';

import { AuthService } from '../../../core/auth/auth.service';
import { CrmService } from '../crm.service';
import {
  ActividadCRM,
  EstadoActividadCRM,
  Lead,
  TipoActividadCRM,
} from '../crm.models';

@Component({
  selector: 'app-crm-actividades',
  standalone: true,
  imports: [DatePipe, FormsModule],
  template: `
    <section class="act-page">
      <header class="page-header">
        <div>
          <h1>Agenda de actividades</h1>
          <p class="subtitle">
            Controla llamadas, WhatsApp, correos, reuniones y tareas de seguimiento comercial.
          </p>
        </div>
        <div class="header-actions">
          <button type="button" class="btn-secondary" (click)="cargarActividades()" [disabled]="loading()">
            {{ loading() ? 'Actualizando...' : 'Actualizar' }}
          </button>
          <button type="button" class="btn-primary" (click)="abrirModalNueva()">
            + Nueva actividad
          </button>
        </div>
      </header>

      @if (exitoMensaje(); as ok) {
        <div class="alert success">{{ ok }}</div>
      }
      @if (errorMensaje(); as err) {
        <div class="alert error">{{ err }}</div>
      }

      <!-- Contadores rápidos -->
      <section class="kpi-strip">
        <div class="kpi-pill">
          <span>Pendientes</span>
          <strong>{{ totalPendientes() }}</strong>
        </div>
        <div class="kpi-pill warn">
          <span>Vencidas</span>
          <strong>{{ totalVencidas() }}</strong>
        </div>
        <div class="kpi-pill ok">
          <span>Completadas</span>
          <strong>{{ totalCompletadas() }}</strong>
        </div>
      </section>

      <!-- Filtros -->
      <section class="filters-bar">
        <select [ngModel]="filtroEstado()" (ngModelChange)="onFiltroEstado($event)">
          <option value="">Todos los estados</option>
          <option value="PENDIENTE">Pendientes</option>
          <option value="COMPLETADA">Completadas</option>
          <option value="CANCELADA">Canceladas</option>
        </select>

        <select [ngModel]="filtroTipo()" (ngModelChange)="onFiltroTipo($event)">
          <option value="">Todos los tipos</option>
          @for (t of tipos; track t.value) {
            <option [value]="t.value">{{ t.label }}</option>
          }
        </select>

        <label class="check-label">
          <input
            type="checkbox"
            [ngModel]="soloVencidas()"
            (ngModelChange)="onSoloVencidas($event)"
          />
          <span>Solo vencidas</span>
        </label>
      </section>

      <!-- Lista de actividades -->
      <section class="table-panel">
        @if (loading()) {
          <div class="empty-box">Cargando agenda de actividades...</div>
        } @else if (actividades().length === 0) {
          <div class="empty-box">
            <p>No hay actividades que coincidan con los filtros actuales.</p>
            <button type="button" class="btn-primary" (click)="abrirModalNueva()">
              Programar actividad
            </button>
          </div>
        } @else {
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Tipo</th>
                  <th>Asunto / Observaciones</th>
                  <th>Lead asociado</th>
                  <th>Programada</th>
                  <th>Vencimiento</th>
                  <th>Estado</th>
                  <th class="actions-col">Acciones</th>
                </tr>
              </thead>
              <tbody>
                @for (act of actividades(); track act.id) {
                  <tr [class.row-overdue]="esVencida(act)">
                    <td>
                      <span class="type-badge" [attr.data-tipo]="act.tipo_actividad">
                        {{ etiquetaTipo(act.tipo_actividad) }}
                      </span>
                    </td>
                    <td>
                      <div class="cell-title">{{ act.asunto }}</div>
                      @if (act.observaciones) {
                        <div class="cell-sub">{{ act.observaciones }}</div>
                      }
                    </td>
                    <td>{{ nombreLead(act.lead_id) }}</td>
                    <td class="nowrap">{{ act.fecha_actividad | date: 'short' }}</td>
                    <td class="nowrap">
                      @if (act.fecha_vencimiento) {
                        <span [class.text-danger]="esVencida(act)">
                          {{ act.fecha_vencimiento | date: 'short' }}
                        </span>
                      } @else {
                        <span class="muted">—</span>
                      }
                    </td>
                    <td>
                      <span class="status-pill" [attr.data-estado]="act.estado">
                        {{ act.estado }}
                      </span>
                    </td>
                    <td class="actions-col">
                      <div class="row-actions">
                        @if (act.estado === 'PENDIENTE') {
                          <button type="button" class="btn-icon ok" (click)="marcarEstado(act, 'COMPLETADA')">
                            ✓ Completar
                          </button>
                          <button type="button" class="btn-icon" (click)="marcarEstado(act, 'CANCELADA')">
                            Cancelar
                          </button>
                        } @else {
                          <button type="button" class="btn-icon" (click)="marcarEstado(act, 'PENDIENTE')">
                            Reabrir
                          </button>
                        }
                        <button type="button" class="btn-icon danger" (click)="eliminar(act)">
                          Eliminar
                        </button>
                      </div>
                    </td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
        }
      </section>
    </section>

    <!-- Modal nueva actividad -->
    @if (modalAbierto()) {
      <div class="modal-backdrop" (click)="cerrarModal()">
        <div class="modal-card" role="dialog" aria-modal="true" (click)="$event.stopPropagation()">
          <header class="modal-header">
            <h2>Programar nueva actividad</h2>
            <button type="button" class="btn-close" (click)="cerrarModal()">×</button>
          </header>

          <div class="modal-body">
            <label class="field">
              <span>Lead asociado *</span>
              <select [(ngModel)]="nuevaLeadId">
                <option [ngValue]="null">Selecciona un lead...</option>
                @for (l of leads(); track l.id) {
                  <option [ngValue]="l.id">
                    {{ l.nombre }} {{ l.apellido }}@if (l.nombre_empresa) { · {{ l.nombre_empresa }} }
                  </option>
                }
              </select>
            </label>

            <div class="grid-2">
              <label class="field">
                <span>Tipo de actividad *</span>
                <select [(ngModel)]="nuevoTipo">
                  @for (t of tipos; track t.value) {
                    <option [value]="t.value">{{ t.label }}</option>
                  }
                </select>
              </label>

              <label class="field">
                <span>Fecha de vencimiento</span>
                <input type="datetime-local" [(ngModel)]="nuevaFechaVenc" />
              </label>
            </div>

            <label class="field">
              <span>Asunto *</span>
              <input type="text" [(ngModel)]="nuevoAsunto" placeholder="Ej. Llamar para revisar propuesta v2" />
            </label>

            <label class="field">
              <span>Observaciones</span>
              <textarea rows="3" [(ngModel)]="nuevasObs" placeholder="Notas o contexto..."></textarea>
            </label>
          </div>

          <footer class="modal-footer">
            <button type="button" class="btn-secondary" (click)="cerrarModal()" [disabled]="saving()">
              Cancelar
            </button>
            <button
              type="button"
              class="btn-primary"
              [disabled]="saving() || !nuevaLeadId || !nuevoAsunto.trim()"
              (click)="guardarActividad()"
            >
              {{ saving() ? 'Guardando...' : 'Guardar actividad' }}
            </button>
          </footer>
        </div>
      </div>
    }
  `,
  styles: `
    .act-page { display: flex; flex-direction: column; gap: 1.25rem; }
    .page-header {
      display: flex; justify-content: space-between; align-items: flex-start; gap: 1rem; flex-wrap: wrap;
      h1 { margin: 0 0 0.25rem; font-size: 1.65rem; font-weight: 700; letter-spacing: -0.025em; }
    }
    .subtitle { margin: 0; font-size: 0.9rem; color: var(--text-secondary); }
    .header-actions { display: flex; gap: 0.65rem; flex-wrap: wrap; }
    .kpi-strip { display: flex; gap: 0.85rem; flex-wrap: wrap; }
    .kpi-pill {
      background: var(--bg-surface); border: 1px solid var(--border-color); border-radius: 12px;
      padding: 0.7rem 1.1rem; display: flex; align-items: center; gap: 0.65rem;
      span { font-size: 0.8rem; color: var(--text-secondary); font-weight: 600; }
      strong { font-size: 1.15rem; }
      &.warn { border-left: 4px solid #dc2626; strong { color: #dc2626; } }
      &.ok { border-left: 4px solid #16a34a; strong { color: #15803d; } }
    }
    .filters-bar {
      display: flex; gap: 0.75rem; align-items: center; flex-wrap: wrap;
      background: var(--bg-surface); border: 1px solid var(--border-color); border-radius: 12px; padding: 0.8rem 1rem;
      select {
        padding: 0.45rem 0.7rem; border-radius: 8px; border: 1px solid var(--border-color);
        background: var(--bg-canvas, #fff); color: var(--text-primary); font-size: 0.85rem;
      }
    }
    .check-label { display: inline-flex; align-items: center; gap: 0.4rem; font-size: 0.85rem; font-weight: 600; cursor: pointer; }
    .table-panel { background: var(--bg-surface); border: 1px solid var(--border-color); border-radius: 14px; overflow: hidden; }
    .table-wrap { overflow-x: auto; }
    .data-table {
      width: 100%; border-collapse: collapse; font-size: 0.86rem;
      th, td { padding: 0.75rem 0.9rem; border-bottom: 1px solid var(--border-color); text-align: left; }
      th { font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.04em; color: var(--text-secondary); background: var(--bg-canvas, #f8fafc); }
      .row-overdue { background: rgba(239, 68, 68, 0.04); }
      .nowrap { white-space: nowrap; }
      .actions-col { text-align: right; }
    }
    .cell-title { font-weight: 600; }
    .cell-sub { font-size: 0.78rem; color: var(--text-secondary); margin-top: 0.15rem; }
    .text-danger { color: #dc2626; font-weight: 700; }
    .muted { color: var(--text-secondary); }
    .type-badge {
      padding: 0.18rem 0.55rem; border-radius: 999px; font-size: 0.72rem; font-weight: 700;
      background: #e2e8f0; color: #334155;
      &[data-tipo='WHATSAPP'] { background: #dcfce7; color: #15803d; }
      &[data-tipo='LLAMADA'] { background: #dbeafe; color: #1d4ed8; }
      &[data-tipo='REUNION'] { background: #ede9fe; color: #6d28d9; }
      &[data-tipo='CORREO'] { background: #fef3c7; color: #b45309; }
    }
    .status-pill {
      padding: 0.18rem 0.55rem; border-radius: 999px; font-size: 0.72rem; font-weight: 700;
      background: #fef3c7; color: #b45309;
      &[data-estado='COMPLETADA'] { background: #dcfce7; color: #15803d; }
      &[data-estado='CANCELADA'] { background: #e2e8f0; color: #475569; }
    }
    .row-actions { display: inline-flex; gap: 0.4rem; flex-wrap: wrap; justify-content: flex-end; }
    .btn-icon {
      border: 1px solid var(--border-color); background: var(--bg-surface); color: var(--text-primary);
      border-radius: 7px; padding: 0.3rem 0.55rem; font-size: 0.76rem; font-weight: 600; cursor: pointer;
      &.ok { color: #15803d; border-color: #86efac; }
      &.danger { color: #dc2626; border-color: #fca5a5; }
    }
    .empty-box { padding: 2.5rem; text-align: center; color: var(--text-secondary); }
    .alert { padding: 0.7rem 1rem; border-radius: 10px; font-size: 0.86rem; &.success { background: #dcfce7; color: #166534; } &.error { background: #fee2e2; color: #991b1b; } }
    .modal-backdrop { position: fixed; inset: 0; background: rgba(15, 23, 42, 0.55); display: flex; align-items: center; justify-content: center; z-index: 1100; padding: 1rem; }
    .modal-card { width: min(560px, 100%); background: var(--bg-surface); border-radius: 14px; overflow: hidden; box-shadow: 0 20px 50px rgba(0,0,0,0.25); }
    .modal-header { padding: 1rem 1.25rem; border-bottom: 1px solid var(--border-color); display: flex; justify-content: space-between; align-items: center; h2 { margin: 0; font-size: 1.1rem; } }
    .modal-body { padding: 1.1rem 1.25rem; display: flex; flex-direction: column; gap: 0.85rem; }
    .modal-footer { padding: 0.9rem 1.25rem; border-top: 1px solid var(--border-color); display: flex; justify-content: flex-end; gap: 0.6rem; }
    .grid-2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.75rem; }
    .field {
      display: flex; flex-direction: column; gap: 0.3rem;
      span { font-size: 0.78rem; font-weight: 600; color: var(--text-secondary); }
      input, select, textarea {
        padding: 0.5rem 0.65rem; border-radius: 8px; border: 1px solid var(--border-color);
        background: var(--bg-canvas, #fff); color: var(--text-primary); font-size: 0.86rem;
      }
    }
    .btn-primary, .btn-secondary, .btn-close { cursor: pointer; border-radius: 9px; font-weight: 600; font-size: 0.85rem; }
    .btn-primary { background: var(--accent, #2563eb); color: #fff; border: 1px solid transparent; padding: 0.5rem 1rem; &:disabled { opacity: 0.55; cursor: not-allowed; } }
    .btn-secondary { background: var(--bg-surface); color: var(--text-primary); border: 1px solid var(--border-color); padding: 0.5rem 0.95rem; }
    .btn-close { background: transparent; border: none; font-size: 1.4rem; color: var(--text-secondary); }
  `,
})
export class CrmActividadesComponent implements OnInit {
  private readonly crm = inject(CrmService);
  private readonly auth = inject(AuthService);

  readonly loading = signal(true);
  readonly saving = signal(false);
  readonly errorMensaje = signal<string | null>(null);
  readonly exitoMensaje = signal<string | null>(null);

  readonly actividades = signal<ActividadCRM[]>([]);
  readonly leads = signal<Lead[]>([]);
  readonly leadsMap = computed(() => new Map(this.leads().map((l) => [l.id, l])));

  readonly filtroEstado = signal<EstadoActividadCRM | ''>('');
  readonly filtroTipo = signal<TipoActividadCRM | ''>('');
  readonly soloVencidas = signal(false);

  readonly modalAbierto = signal(false);
  nuevaLeadId: number | null = null;
  nuevoTipo: TipoActividadCRM = 'LLAMADA';
  nuevaFechaVenc = '';
  nuevoAsunto = '';
  nuevasObs = '';

  readonly tipos: { value: TipoActividadCRM; label: string }[] = [
    { value: 'LLAMADA', label: 'Llamada' },
    { value: 'WHATSAPP', label: 'WhatsApp' },
    { value: 'CORREO', label: 'Correo' },
    { value: 'REUNION', label: 'Reunión' },
    { value: 'TAREA', label: 'Tarea' },
    { value: 'NOTA', label: 'Nota' },
  ];

  readonly totalPendientes = computed(
    () => this.actividades().filter((a) => a.estado === 'PENDIENTE').length,
  );
  readonly totalVencidas = computed(() => this.actividades().filter((a) => this.esVencida(a)).length);
  readonly totalCompletadas = computed(
    () => this.actividades().filter((a) => a.estado === 'COMPLETADA').length,
  );

  private get empresaId(): number {
    return this.auth.usuario()?.empresa_id ?? 1;
  }

  ngOnInit(): void {
    forkJoin({
      leads: this.crm
        .listarLeads({ empresa_id: this.empresaId, page: 1, page_size: 100 })
        .pipe(catchError(() => of({ data: [] as Lead[], page: 1, page_size: 100, total: 0 }))),
    }).subscribe(({ leads }) => {
      this.leads.set(leads.data ?? []);
      this.cargarActividades();
    });
  }

  cargarActividades(): void {
    this.loading.set(true);
    this.errorMensaje.set(null);

    this.crm
      .listarActividades({
        empresa_id: this.empresaId,
        estado: this.filtroEstado(),
        tipo_actividad: this.filtroTipo(),
        solo_vencidas: this.soloVencidas(),
        page: 1,
        page_size: 100,
      })
      .subscribe({
        next: (res) => {
          this.actividades.set(res.data ?? []);
          this.loading.set(false);
        },
        error: (err: HttpErrorResponse) => {
          this.loading.set(false);
          this.errorMensaje.set(
            err.error?.error?.message ?? 'No se pudieron cargar las actividades.',
          );
        },
      });
  }

  onFiltroEstado(v: string): void {
    this.filtroEstado.set(v as EstadoActividadCRM | '');
    this.cargarActividades();
  }

  onFiltroTipo(v: string): void {
    this.filtroTipo.set(v as TipoActividadCRM | '');
    this.cargarActividades();
  }

  onSoloVencidas(v: boolean): void {
    this.soloVencidas.set(v);
    this.cargarActividades();
  }

  abrirModalNueva(): void {
    this.nuevaLeadId = this.leads()[0]?.id ?? null;
    this.nuevoTipo = 'LLAMADA';
    this.nuevaFechaVenc = '';
    this.nuevoAsunto = '';
    this.nuevasObs = '';
    this.modalAbierto.set(true);
  }

  cerrarModal(): void {
    if (this.saving()) return;
    this.modalAbierto.set(false);
  }

  guardarActividad(): void {
    if (!this.nuevaLeadId || !this.nuevoAsunto.trim()) return;
    this.saving.set(true);
    this.errorMensaje.set(null);

    const vencIso = this.nuevaFechaVenc ? new Date(this.nuevaFechaVenc).toISOString() : null;

    this.crm
      .crearActividadLead(Number(this.nuevaLeadId), {
        usuario_id: this.auth.usuario()?.id ?? 1,
        tipo_actividad: this.nuevoTipo,
        fecha_vencimiento: vencIso,
        asunto: this.nuevoAsunto.trim(),
        observaciones: this.nuevasObs.trim() || undefined,
      })
      .subscribe({
        next: () => {
          this.saving.set(false);
          this.modalAbierto.set(false);
          this.mostrarExito('Actividad programada correctamente.');
          this.cargarActividades();
        },
        error: (err: HttpErrorResponse) => {
          this.saving.set(false);
          this.errorMensaje.set(err.error?.error?.message ?? 'No se pudo guardar la actividad.');
        },
      });
  }

  marcarEstado(act: ActividadCRM, estado: EstadoActividadCRM): void {
    this.crm.actualizarActividad(act.id, { estado }).subscribe({
      next: (upd) => {
        this.actividades.update((list) => list.map((a) => (a.id === upd.id ? upd : a)));
        this.mostrarExito(`Actividad marcada como ${estado.toLowerCase()}.`);
      },
      error: (err: HttpErrorResponse) => {
        this.errorMensaje.set(err.error?.error?.message ?? 'No se pudo actualizar la actividad.');
      },
    });
  }

  eliminar(act: ActividadCRM): void {
    this.crm.eliminarActividad(act.id).subscribe({
      next: () => {
        this.actividades.update((list) => list.filter((a) => a.id !== act.id));
        this.mostrarExito('Actividad eliminada.');
      },
      error: (err: HttpErrorResponse) => {
        this.errorMensaje.set(err.error?.error?.message ?? 'No se pudo eliminar la actividad.');
      },
    });
  }

  esVencida(act: ActividadCRM): boolean {
    if (act.estado !== 'PENDIENTE' || !act.fecha_vencimiento) return false;
    return new Date(act.fecha_vencimiento).getTime() < Date.now();
  }

  nombreLead(leadId: number): string {
    const l = this.leadsMap().get(leadId);
    if (!l) return `Lead #${leadId}`;
    return l.nombre_empresa ? `${l.nombre} ${l.apellido} · ${l.nombre_empresa}` : `${l.nombre} ${l.apellido}`;
  }

  etiquetaTipo(t: TipoActividadCRM): string {
    return this.tipos.find((x) => x.value === t)?.label ?? t;
  }

  private mostrarExito(msg: string): void {
    this.exitoMensaje.set(msg);
    setTimeout(() => {
      if (this.exitoMensaje() === msg) this.exitoMensaje.set(null);
    }, 3500);
  }
}
