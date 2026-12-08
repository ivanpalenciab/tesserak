import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { CurrencyPipe, DatePipe, DecimalPipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { HttpErrorResponse } from '@angular/common/http';

import { ApiErrorBody } from '../../../core/auth/auth.models';
import { VentasService } from '../ventas.service';
import {
  EntregaVenta,
  EstadoEntrega,
  TipoEntrega,
} from '../ventas.models';

export const ESTADOS_ENTREGA: { value: EstadoEntrega; label: string }[] = [
  { value: 'PENDIENTE', label: 'Pendiente' },
  { value: 'CONFIRMADO', label: 'Confirmado' },
  { value: 'EMPACANDO', label: 'Empacando' },
  { value: 'LISTO_PARA_ENVIO', label: 'Listo para envío' },
  { value: 'EN_CAMINO', label: 'En camino' },
  { value: 'ENTREGADO', label: 'Entregado' },
  { value: 'ENTREGA_PARCIAL', label: 'Entrega parcial' },
  { value: 'DEVUELTO', label: 'Devuelto' },
  { value: 'CANCELADO', label: 'Cancelado' },
];

export const TIPOS_ENTREGA: { value: TipoEntrega; label: string }[] = [
  { value: 'RETIRO_TIENDA', label: 'Retiro en tienda' },
  { value: 'DOMICILIO', label: 'Domicilio' },
  { value: 'TRANSPORTADORA', label: 'Transportadora' },
];

@Component({
  selector: 'app-entregas',
  standalone: true,
  imports: [CurrencyPipe, DatePipe, DecimalPipe, FormsModule],
  template: `
    <section class="entregas-page">
      <header class="page-header">
        <div>
          <h1>Control de entregas</h1>
          <p class="subtitle">
            Gestiona el alistamiento, empaque, despacho y entrega de cada venta con historial
            completo de cambios.
          </p>
        </div>
        <div class="header-actions">
          <button type="button" class="btn-secondary" (click)="cargar()" [disabled]="loading()">
            {{ loading() ? 'Actualizando...' : 'Actualizar' }}
          </button>
        </div>
      </header>

      @if (exitoMensaje(); as ok) {
        <div class="alert success" role="status">{{ ok }}</div>
      }
      @if (errorMensaje(); as err) {
        <div class="alert error" role="alert">{{ err }}</div>
      }

      <!-- Pills KPI por estado -->
      <section class="status-strip" aria-label="Resumen por estado de entrega">
        <button
          type="button"
          class="status-card"
          [class.active]="filtroEstado() === ''"
          (click)="onFiltrarEstado('')"
        >
          <span class="st-label">Todas</span>
          <strong class="st-count">{{ totalGeneralEstados() }}</strong>
        </button>

        @for (st of estados; track st.value) {
          <button
            type="button"
            class="status-card"
            [attr.data-estado]="st.value"
            [class.active]="filtroEstado() === st.value"
            (click)="onFiltrarEstado(st.value)"
          >
            <span class="st-label">{{ st.label }}</span>
            <strong class="st-count">{{ conteoEstado(st.value) }}</strong>
          </button>
        }
      </section>

      <!-- Filtros -->
      <section class="filters-bar">
        <input
          type="search"
          class="search-input"
          [ngModel]="filtroTexto()"
          (ngModelChange)="onBuscar($event)"
          placeholder="Buscar por consecutivo de venta, cliente, cédula, guía o receptor..."
        />

        <select [ngModel]="filtroTipo()" (ngModelChange)="onFiltrarTipo($event)">
          <option value="">Todas las modalidades</option>
          @for (t of tipos; track t.value) {
            <option [value]="t.value">{{ t.label }}</option>
          }
        </select>
      </section>

      <!-- Tabla de entregas -->
      <section class="table-panel">
        <div class="table-meta">
          Mostrando <strong>{{ entregas().length }}</strong> de <strong>{{ total() }}</strong> entregas
        </div>

        @if (loading()) {
          <div class="empty-box">Cargando entregas...</div>
        } @else if (entregas().length === 0) {
          <div class="empty-box">No se encontraron entregas con los filtros actuales.</div>
        } @else {
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Venta</th>
                  <th>Cliente</th>
                  <th>Modalidad</th>
                  <th>Guía / Destino</th>
                  <th>Estado de entrega</th>
                  <th>Actualizado</th>
                  <th class="actions-col">Acciones</th>
                </tr>
              </thead>
              <tbody>
                @for (e of entregas(); track e.id) {
                  <tr>
                    <td class="nowrap">
                      <span class="code-pill">{{ e.venta_consecutivo || ('Venta #' + e.venta_id) }}</span>
                      @if (e.venta_total !== undefined) {
                        <div class="cell-sub">{{ e.venta_total | currency: 'USD' : 'symbol' : '1.0-0' }}</div>
                      }
                    </td>

                    <td>
                      <div class="cell-title">{{ e.cliente_nombre || 'Cliente #' + e.cliente_id }}</div>
                      @if (e.cliente_identificacion) {
                        <div class="cell-sub">{{ e.cliente_identificacion }}</div>
                      }
                    </td>

                    <td class="nowrap">
                      <span class="type-pill">{{ etiquetaTipo(e.tipo_entrega) }}</span>
                    </td>

                    <td>
                      @if (e.numero_guia || e.transportadora) {
                        <div class="cell-title">{{ e.transportadora || 'Envío' }}</div>
                        <div class="cell-sub">Guía: {{ e.numero_guia || '—' }}</div>
                      } @else if (e.direccion_entrega) {
                        <div class="cell-sub">{{ e.direccion_entrega }}</div>
                      } @else {
                        <span class="muted">—</span>
                      }
                    </td>

                    <td>
                      <select
                        class="estado-select"
                        [attr.data-estado]="e.estado_entrega"
                        [ngModel]="e.estado_entrega"
                        (ngModelChange)="cambioEstadoRapido(e, $event)"
                      >
                        @for (st of estados; track st.value) {
                          <option [value]="st.value">{{ st.label }}</option>
                        }
                      </select>
                      @if (e.fecha_entrega_real) {
                        <div class="cell-sub ok-text">Entregado: {{ e.fecha_entrega_real | date: 'short' }}</div>
                      }
                    </td>

                    <td class="nowrap">
                      <div class="cell-sub">{{ e.updated_at | date: 'short' }}</div>
                      @if (e.usuario_responsable_nombre) {
                        <div class="cell-sub">{{ e.usuario_responsable_nombre }}</div>
                      }
                    </td>

                    <td class="actions-col">
                      <button type="button" class="btn-icon" (click)="abrirDetalle(e)">
                        Gestionar / Historial
                      </button>
                    </td>
                  </tr>
                }
              </tbody>
            </table>
          </div>

          @if (totalPaginas() > 1) {
            <footer class="pagination">
              <button
                type="button"
                class="btn-secondary"
                [disabled]="page() <= 1"
                (click)="irPagina(page() - 1)"
              >
                ← Anterior
              </button>
              <span class="page-info">Página {{ page() }} de {{ totalPaginas() }}</span>
              <button
                type="button"
                class="btn-secondary"
                [disabled]="page() >= totalPaginas()"
                (click)="irPagina(page() + 1)"
              >
                Siguiente →
              </button>
            </footer>
          }
        }
      </section>
    </section>

    <!-- Drawer lateral de Gestión y Timeline de Entrega -->
    @if (detalle(); as det) {
      <div class="drawer-backdrop" (click)="cerrarDetalle()">
        <aside class="drawer" role="dialog" aria-modal="true" (click)="$event.stopPropagation()">
          <header class="drawer-header">
            <div>
              <div class="drawer-kicker">Entrega #{{ det.id }} · {{ det.venta_consecutivo }}</div>
              <h2>{{ det.cliente_nombre || 'Cliente' }}</h2>
              <div class="drawer-meta">
                <span class="estado-badge" [attr.data-estado]="det.estado_entrega">
                  {{ etiquetaEstado(det.estado_entrega) }}
                </span>
                <span class="chip">{{ etiquetaTipo(det.tipo_entrega) }}</span>
                @if (det.venta_total !== undefined) {
                  <span class="chip">{{ det.venta_total | currency: 'USD' : 'symbol' : '1.0-2' }}</span>
                }
              </div>
            </div>
            <button type="button" class="btn-close" (click)="cerrarDetalle()">×</button>
          </header>

          <div class="drawer-body">
            <!-- Cambio de estado con observación -->
            <section class="panel-box">
              <h3>Actualizar estado de entrega</h3>
              <label class="field">
                <span>Nota / observación del cambio (opcional)</span>
                <input
                  type="text"
                  [(ngModel)]="notaCambioEstado"
                  placeholder="Ej: Empacado en 2 cajas, entregado a portería, cliente ausente..."
                />
              </label>

              <div class="state-buttons">
                @for (st of estados; track st.value) {
                  <button
                    type="button"
                    class="state-btn"
                    [attr.data-estado]="st.value"
                    [class.current]="det.estado_entrega === st.value"
                    [disabled]="saving() || det.estado_entrega === st.value"
                    (click)="cambiarEstadoConNota(det, st.value)"
                  >
                    {{ st.label }}
                  </button>
                }
              </div>
            </section>

            <!-- Productos del pedido -->
            @if (det.detalles_venta && det.detalles_venta.length > 0) {
              <section class="panel-box">
                <h3>Productos a alistar / entregar ({{ det.detalles_venta.length }})</h3>
                <table class="mini-table">
                  <thead>
                    <tr>
                      <th>Código</th>
                      <th>Artículo</th>
                      <th class="num">Cant.</th>
                    </tr>
                  </thead>
                  <tbody>
                    @for (it of det.detalles_venta; track it.id) {
                      <tr>
                        <td>{{ it.articulo_codigo || '#' + it.articulo_id }}</td>
                        <td>{{ it.articulo_nombre || it.descripcion || '—' }}</td>
                        <td class="num"><strong>{{ it.cantidad | number: '1.0-2' }}</strong></td>
                      </tr>
                    }
                  </tbody>
                </table>
              </section>
            }

            <!-- Datos logísticos -->
            <section class="panel-box">
              <h3>Datos logísticos del despacho</h3>
              <div class="form-grid">
                <label class="field">
                  <span>Modalidad de entrega</span>
                  <select [(ngModel)]="editTipo">
                    @for (t of tipos; track t.value) {
                      <option [value]="t.value">{{ t.label }}</option>
                    }
                  </select>
                </label>

                <label class="field">
                  <span>Fecha estimada de entrega</span>
                  <input type="date" [(ngModel)]="editFechaEst" />
                </label>

                <label class="field span-2">
                  <span>Dirección de entrega</span>
                  <input type="text" [(ngModel)]="editDireccion" placeholder="Ej: Calle 100 # 15-20 Apto 401" />
                </label>

                <label class="field">
                  <span>Nombre de quien recibe</span>
                  <input type="text" [(ngModel)]="editReceptorNombre" placeholder="Nombre del receptor" />
                </label>

                <label class="field">
                  <span>Teléfono de contacto</span>
                  <input type="text" [(ngModel)]="editReceptorTelefono" placeholder="+57 300..." />
                </label>

                <label class="field">
                  <span>Transportadora / Mensajero</span>
                  <input type="text" [(ngModel)]="editTransportadora" placeholder="Ej: Servientrega, Mensajero propio" />
                </label>

                <label class="field">
                  <span>Número de guía / tracking</span>
                  <input type="text" [(ngModel)]="editGuia" placeholder="Ej: GUIA-992011" />
                </label>

                <label class="field span-2">
                  <span>Observaciones logísticas</span>
                  <input type="text" [(ngModel)]="editObservaciones" placeholder="Indicaciones para la entrega..." />
                </label>
              </div>

              <div class="panel-actions">
                <button
                  type="button"
                  class="btn-primary"
                  [disabled]="saving()"
                  (click)="guardarLogistica(det)"
                >
                  {{ saving() ? 'Guardando...' : 'Guardar datos de despacho' }}
                </button>
              </div>
            </section>

            <!-- Timeline / Historial -->
            <section class="panel-box">
              <h3>Historial de estados</h3>
              @if (!det.historial || det.historial.length === 0) {
                <p class="muted">Sin movimientos registrados aún.</p>
              } @else {
                <div class="timeline">
                  @for (h of det.historial; track h.id) {
                    <div class="timeline-item">
                      <div class="tl-dot" [attr.data-estado]="h.estado_nuevo"></div>
                      <div class="tl-content">
                        <div class="tl-head">
                          <strong>
                            @if (h.estado_anterior) {
                              {{ etiquetaEstado(h.estado_anterior) }} →
                            }
                            {{ etiquetaEstado(h.estado_nuevo) }}
                          </strong>
                          <span class="tl-date">{{ h.created_at | date: 'short' }}</span>
                        </div>
                        @if (h.observaciones) {
                          <div class="tl-obs">{{ h.observaciones }}</div>
                        }
                        @if (h.usuario_nombre) {
                          <div class="tl-user">Por: {{ h.usuario_nombre }}</div>
                        }
                      </div>
                    </div>
                  }
                </div>
              }
            </section>
          </div>
        </aside>
      </div>
    }
  `,
  styles: `
    .entregas-page { display: flex; flex-direction: column; gap: 1.25rem; }
    .page-header {
      display: flex; justify-content: space-between; align-items: flex-start; gap: 1rem; flex-wrap: wrap;
      h1 { margin: 0 0 0.25rem; font-size: 1.65rem; font-weight: 700; letter-spacing: -0.025em; }
    }
    .subtitle { margin: 0; font-size: 0.9rem; color: var(--text-secondary); }
    .status-strip {
      display: flex; gap: 0.55rem; flex-wrap: wrap;
    }
    .status-card {
      background: var(--bg-surface); border: 1px solid var(--border-color); border-radius: 10px;
      padding: 0.55rem 0.85rem; cursor: pointer; display: flex; align-items: center; gap: 0.5rem;
      color: var(--text-primary); font-size: 0.82rem;
      &.active { border-color: var(--accent, #2563eb); background: rgba(37, 99, 235, 0.08); }
      .st-label { color: var(--text-secondary); font-weight: 600; }
      .st-count { font-size: 0.95rem; font-weight: 700; }
    }
    .filters-bar {
      display: flex; gap: 0.75rem; flex-wrap: wrap; align-items: center;
      background: var(--bg-surface); border: 1px solid var(--border-color); border-radius: 12px; padding: 0.8rem 1rem;
      input, select {
        padding: 0.48rem 0.75rem; border-radius: 8px; border: 1px solid var(--border-color);
        background: var(--bg-canvas, #fff); color: var(--text-primary); font-size: 0.85rem;
      }
      .search-input { flex: 1; min-width: 260px; }
    }
    .table-panel { background: var(--bg-surface); border: 1px solid var(--border-color); border-radius: 14px; overflow: hidden; }
    .table-meta { padding: 0.75rem 1rem; font-size: 0.82rem; color: var(--text-secondary); border-bottom: 1px solid var(--border-color); }
    .table-wrap { overflow-x: auto; }
    .data-table {
      width: 100%; border-collapse: collapse; font-size: 0.85rem;
      th, td { padding: 0.75rem 0.9rem; border-bottom: 1px solid var(--border-color); text-align: left; }
      th { font-size: 0.74rem; text-transform: uppercase; letter-spacing: 0.04em; color: var(--text-secondary); background: var(--bg-canvas, #f8fafc); }
      .nowrap { white-space: nowrap; }
      .actions-col { text-align: right; }
    }
    .code-pill { font-weight: 700; font-family: monospace; font-size: 0.84rem; }
    .cell-title { font-weight: 600; }
    .cell-sub { font-size: 0.76rem; color: var(--text-secondary); margin-top: 0.12rem; }
    .ok-text { color: #15803d; font-weight: 600; }
    .type-pill {
      display: inline-block; padding: 0.16rem 0.55rem; border-radius: 999px; font-size: 0.73rem; font-weight: 600;
      background: var(--bg-canvas, #f1f5f9); color: var(--text-secondary);
    }
    .estado-select {
      padding: 0.32rem 0.55rem; border-radius: 8px; border: 1px solid var(--border-color);
      font-size: 0.8rem; font-weight: 600; cursor: pointer;
      background: #f8fafc; color: #334155;
      &[data-estado='PENDIENTE'] { background: #fef3c7; color: #92400e; border-color: #fcd34d; }
      &[data-estado='CONFIRMADO'] { background: #e0e7ff; color: #3730a3; border-color: #a5b4fc; }
      &[data-estado='EMPACANDO'] { background: #ffedd5; color: #9a3412; border-color: #fdba74; }
      &[data-estado='LISTO_PARA_ENVIO'] { background: #dbeafe; color: #1e40af; border-color: #93c5fd; }
      &[data-estado='EN_CAMINO'] { background: #cffafe; color: #155e75; border-color: #67e8f9; }
      &[data-estado='ENTREGADO'] { background: #dcfce7; color: #166534; border-color: #86efac; }
      &[data-estado='ENTREGA_PARCIAL'] { background: #fef9c3; color: #854d0e; border-color: #fde047; }
      &[data-estado='DEVUELTO'], &[data-estado='CANCELADO'] { background: #fee2e2; color: #991b1b; border-color: #fca5a5; }
    }
    .estado-badge {
      padding: 0.22rem 0.65rem; border-radius: 999px; font-size: 0.75rem; font-weight: 700;
      background: #e2e8f0; color: #334155;
      &[data-estado='PENDIENTE'] { background: #fef3c7; color: #92400e; }
      &[data-estado='EMPACANDO'] { background: #ffedd5; color: #9a3412; }
      &[data-estado='EN_CAMINO'] { background: #cffafe; color: #155e75; }
      &[data-estado='ENTREGADO'] { background: #dcfce7; color: #166534; }
      &[data-estado='DEVUELTO'], &[data-estado='CANCELADO'] { background: #fee2e2; color: #991b1b; }
    }
    .pagination {
      padding: 0.85rem 1rem; display: flex; justify-content: space-between; align-items: center;
      .page-info { font-size: 0.82rem; color: var(--text-secondary); }
    }
    .drawer-backdrop {
      position: fixed; inset: 0; background: rgba(15, 23, 42, 0.55); display: flex; justify-content: flex-end; z-index: 1200;
    }
    .drawer {
      width: min(760px, 100vw); height: 100vh; background: var(--bg-surface, #fff); color: var(--text-primary);
      display: flex; flex-direction: column; box-shadow: -12px 0 40px rgba(0,0,0,0.22);
    }
    .drawer-header {
      padding: 1.2rem 1.4rem; border-bottom: 1px solid var(--border-color); display: flex; justify-content: space-between; align-items: flex-start;
      h2 { margin: 0.2rem 0 0.45rem; font-size: 1.2rem; }
    }
    .drawer-kicker { font-size: 0.75rem; font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em; color: var(--text-secondary); }
    .drawer-meta { display: flex; gap: 0.45rem; flex-wrap: wrap; }
    .drawer-body { flex: 1; overflow-y: auto; padding: 1.2rem 1.4rem 2rem; display: flex; flex-direction: column; gap: 1rem; }
    .panel-box {
      border: 1px solid var(--border-color); border-radius: 12px; padding: 1rem 1.1rem;
      h3 { margin: 0 0 0.75rem; font-size: 0.96rem; }
    }
    .state-buttons { display: flex; flex-wrap: wrap; gap: 0.45rem; margin-top: 0.75rem; }
    .state-btn {
      padding: 0.4rem 0.75rem; border-radius: 8px; border: 1px solid var(--border-color);
      background: var(--bg-canvas, #f8fafc); color: var(--text-primary); font-size: 0.8rem; font-weight: 600; cursor: pointer;
      &:hover:not(:disabled) { border-color: var(--accent, #2563eb); }
      &.current { background: var(--accent, #2563eb); color: #fff; border-color: transparent; }
      &:disabled { opacity: 0.6; cursor: not-allowed; }
    }
    .form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.75rem; }
    .span-2 { grid-column: 1 / -1; }
    .field {
      display: flex; flex-direction: column; gap: 0.28rem;
      span { font-size: 0.76rem; font-weight: 600; color: var(--text-secondary); }
      input, select {
        padding: 0.48rem 0.65rem; border-radius: 8px; border: 1px solid var(--border-color);
        background: var(--bg-canvas, #fff); color: var(--text-primary); font-size: 0.85rem;
      }
    }
    .panel-actions { margin-top: 0.85rem; display: flex; justify-content: flex-end; }
    .mini-table {
      width: 100%; border-collapse: collapse; font-size: 0.83rem;
      th, td { padding: 0.45rem 0.4rem; border-bottom: 1px solid var(--border-color); text-align: left; }
      .num { text-align: right; }
    }
    .timeline { display: flex; flex-direction: column; gap: 0.75rem; }
    .timeline-item { display: flex; gap: 0.75rem; align-items: flex-start; }
    .tl-dot {
      width: 10px; height: 10px; border-radius: 999px; margin-top: 0.35rem; flex-shrink: 0;
      background: var(--accent, #2563eb);
      &[data-estado='ENTREGADO'] { background: #16a34a; }
      &[data-estado='DEVUELTO'], &[data-estado='CANCELADO'] { background: #dc2626; }
    }
    .tl-content { flex: 1; padding-bottom: 0.65rem; border-bottom: 1px dashed var(--border-color); }
    .tl-head { display: flex; justify-content: space-between; gap: 0.5rem; font-size: 0.84rem; }
    .tl-date { font-size: 0.75rem; color: var(--text-secondary); }
    .tl-obs { font-size: 0.82rem; color: var(--text-primary); margin-top: 0.2rem; }
    .tl-user { font-size: 0.74rem; color: var(--text-secondary); margin-top: 0.15rem; }
    .chip { padding: 0.18rem 0.55rem; border-radius: 999px; font-size: 0.74rem; font-weight: 600; background: var(--bg-canvas, #f1f5f9); color: var(--text-secondary); }
    .empty-box { padding: 2.5rem; text-align: center; color: var(--text-secondary); }
    .muted { color: var(--text-secondary); font-size: 0.84rem; margin: 0; }
    .alert { padding: 0.7rem 1rem; border-radius: 10px; font-size: 0.86rem; &.success { background: #dcfce7; color: #166534; } &.error { background: #fee2e2; color: #991b1b; } }
    .btn-primary, .btn-secondary, .btn-icon, .btn-close { cursor: pointer; border-radius: 8px; font-weight: 600; font-size: 0.84rem; }
    .btn-primary { background: var(--accent, #2563eb); color: #fff; border: 1px solid transparent; padding: 0.5rem 1rem; &:disabled { opacity: 0.55; } }
    .btn-secondary { background: var(--bg-surface); color: var(--text-primary); border: 1px solid var(--border-color); padding: 0.48rem 0.9rem; &:disabled { opacity: 0.5; } }
    .btn-icon { background: var(--bg-surface); color: var(--accent, #2563eb); border: 1px solid var(--border-color); padding: 0.35rem 0.65rem; font-size: 0.78rem; }
    .btn-close { background: transparent; border: none; font-size: 1.5rem; color: var(--text-secondary); }
  `,
})
export class EntregasComponent implements OnInit {
  private readonly ventasSvc = inject(VentasService);

  readonly estados = ESTADOS_ENTREGA;
  readonly tipos = TIPOS_ENTREGA;

  readonly loading = signal(true);
  readonly saving = signal(false);
  readonly errorMensaje = signal<string | null>(null);
  readonly exitoMensaje = signal<string | null>(null);

  readonly entregas = signal<EntregaVenta[]>([]);
  readonly total = signal(0);
  readonly page = signal(1);
  readonly pageSize = 20;
  readonly resumenEstados = signal<Record<string, number>>({});

  readonly filtroEstado = signal<EstadoEntrega | ''>('');
  readonly filtroTipo = signal<TipoEntrega | ''>('');
  readonly filtroTexto = signal('');

  readonly detalle = signal<EntregaVenta | null>(null);

  // Campos de edición en drawer
  notaCambioEstado = '';
  editTipo: TipoEntrega = 'RETIRO_TIENDA';
  editDireccion = '';
  editReceptorNombre = '';
  editReceptorTelefono = '';
  editTransportadora = '';
  editGuia = '';
  editFechaEst = '';
  editObservaciones = '';

  readonly totalPaginas = computed(() => Math.max(1, Math.ceil(this.total() / this.pageSize)));
  readonly totalGeneralEstados = computed(() =>
    Object.values(this.resumenEstados()).reduce((acc, n) => acc + n, 0),
  );

  ngOnInit(): void {
    this.cargar();
  }

  cargar(): void {
    this.loading.set(true);
    this.errorMensaje.set(null);

    this.ventasSvc
      .listarEntregas({
        estado_entrega: this.filtroEstado(),
        tipo_entrega: this.filtroTipo(),
        q: this.filtroTexto(),
        page: this.page(),
        page_size: this.pageSize,
      })
      .subscribe({
        next: (res) => {
          this.entregas.set(res.data ?? []);
          this.total.set(res.total ?? 0);
          this.resumenEstados.set(res.resumen_estados ?? {});
          this.loading.set(false);
        },
        error: (err: HttpErrorResponse) => {
          this.loading.set(false);
          this.errorMensaje.set(this.extraerError(err, 'No se pudieron cargar las entregas.'));
        },
      });
  }

  onFiltrarEstado(estado: EstadoEntrega | ''): void {
    this.filtroEstado.set(estado);
    this.page.set(1);
    this.cargar();
  }

  onFiltrarTipo(tipo: string): void {
    this.filtroTipo.set(tipo as TipoEntrega | '');
    this.page.set(1);
    this.cargar();
  }

  onBuscar(q: string): void {
    this.filtroTexto.set(q);
    this.page.set(1);
    this.cargar();
  }

  irPagina(p: number): void {
    if (p < 1 || p > this.totalPaginas()) return;
    this.page.set(p);
    this.cargar();
  }

  abrirDetalle(e: EntregaVenta): void {
    this.notaCambioEstado = '';
    this.ventasSvc.obtenerEntrega(e.id).subscribe({
      next: (full) => {
        this.detalle.set(full);
        this.editTipo = full.tipo_entrega;
        this.editDireccion = full.direccion_entrega ?? '';
        this.editReceptorNombre = full.receptor_nombre ?? '';
        this.editReceptorTelefono = full.receptor_telefono ?? '';
        this.editTransportadora = full.transportadora ?? '';
        this.editGuia = full.numero_guia ?? '';
        this.editFechaEst = full.fecha_estimada_entrega
          ? full.fecha_estimada_entrega.slice(0, 10)
          : '';
        this.editObservaciones = full.observaciones ?? '';
      },
      error: (err: HttpErrorResponse) => {
        this.errorMensaje.set(this.extraerError(err, 'No se pudo cargar el detalle de la entrega.'));
      },
    });
  }

  cerrarDetalle(): void {
    this.detalle.set(null);
  }

  cambioEstadoRapido(e: EntregaVenta, nuevoEstado: EstadoEntrega): void {
    if (nuevoEstado === e.estado_entrega) return;
    this.ventasSvc.cambiarEstadoEntrega(e.id, { estado_entrega: nuevoEstado }).subscribe({
      next: (upd) => {
        this.mostrarExito(
          `Venta ${upd.venta_consecutivo ?? '#' + upd.venta_id} actualizada a "${this.etiquetaEstado(upd.estado_entrega)}".`,
        );
        this.cargar();
      },
      error: (err: HttpErrorResponse) => {
        this.errorMensaje.set(this.extraerError(err, 'No se pudo cambiar el estado de entrega.'));
        this.cargar();
      },
    });
  }

  cambiarEstadoConNota(det: EntregaVenta, nuevoEstado: EstadoEntrega): void {
    this.saving.set(true);
    this.errorMensaje.set(null);
    this.ventasSvc
      .cambiarEstadoEntrega(det.id, {
        estado_entrega: nuevoEstado,
        observaciones: this.notaCambioEstado.trim() || null,
      })
      .subscribe({
        next: (upd) => {
          this.detalle.set(upd);
          this.notaCambioEstado = '';
          this.saving.set(false);
          this.mostrarExito(`Estado cambiado a "${this.etiquetaEstado(upd.estado_entrega)}".`);
          this.cargar();
        },
        error: (err: HttpErrorResponse) => {
          this.saving.set(false);
          this.errorMensaje.set(this.extraerError(err, 'No se pudo actualizar el estado.'));
        },
      });
  }

  guardarLogistica(det: EntregaVenta): void {
    this.saving.set(true);
    this.errorMensaje.set(null);
    this.ventasSvc
      .actualizarEntrega(det.id, {
        tipo_entrega: this.editTipo,
        direccion_entrega: this.editDireccion.trim() || null,
        receptor_nombre: this.editReceptorNombre.trim() || null,
        receptor_telefono: this.editReceptorTelefono.trim() || null,
        transportadora: this.editTransportadora.trim() || null,
        numero_guia: this.editGuia.trim() || null,
        fecha_estimada_entrega: this.editFechaEst || null,
        observaciones: this.editObservaciones.trim() || null,
      })
      .subscribe({
        next: (upd) => {
          this.detalle.set(upd);
          this.saving.set(false);
          this.mostrarExito('Datos logísticos guardados correctamente.');
          this.cargar();
        },
        error: (err: HttpErrorResponse) => {
          this.saving.set(false);
          this.errorMensaje.set(this.extraerError(err, 'No se pudieron guardar los datos logísticos.'));
        },
      });
  }

  conteoEstado(estado: EstadoEntrega): number {
    return this.resumenEstados()[estado] ?? 0;
  }

  etiquetaEstado(estado: EstadoEntrega): string {
    return this.estados.find((e) => e.value === estado)?.label ?? estado;
  }

  etiquetaTipo(tipo: TipoEntrega): string {
    return this.tipos.find((t) => t.value === tipo)?.label ?? tipo;
  }

  private mostrarExito(msg: string): void {
    this.exitoMensaje.set(msg);
    setTimeout(() => {
      if (this.exitoMensaje() === msg) this.exitoMensaje.set(null);
    }, 4000);
  }

  private extraerError(err: HttpErrorResponse, fallback: string): string {
    const body = err.error as ApiErrorBody | null;
    if (body?.error?.message) return body.error.message;
    return fallback;
  }
}
