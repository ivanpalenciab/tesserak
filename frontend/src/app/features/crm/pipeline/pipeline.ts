import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { CurrencyPipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { HttpErrorResponse } from '@angular/common/http';
import { catchError, forkJoin, of } from 'rxjs';

import { AuthService } from '../../../core/auth/auth.service';
import { TercerosService } from '../../terceros/terceros.service';
import { Tercero } from '../../terceros/terceros.models';
import { CrmService } from '../crm.service';
import {
  Campana,
  EtapaOportunidad,
  Oportunidad,
  PrioridadOportunidad,
} from '../crm.models';
import { OportunidadErpDrawerComponent } from '../oportunidades/oportunidad-erp-drawer';

interface ColumnaKanban {
  etapa: EtapaOportunidad;
  oportunidades: Oportunidad[];
  totalValor: number;
  totalPonderado: number;
}

@Component({
  selector: 'app-crm-pipeline',
  standalone: true,
  imports: [CurrencyPipe, FormsModule, RouterLink, OportunidadErpDrawerComponent],
  template: `
    <section class="pipeline-page">
      <header class="page-header">
        <div>
          <h1>Pipeline comercial</h1>
          <p class="subtitle">
            Arrastra oportunidades entre etapas para actualizar su avance y abre el panel ERP para
            cotizar o convertir a venta.
          </p>
        </div>
        <div class="header-actions">
          <button type="button" class="btn-secondary" (click)="cargar()" [disabled]="loading()">
            {{ loading() ? 'Actualizando...' : 'Actualizar' }}
          </button>
          <a class="btn-primary" routerLink="/crm/oportunidades">+ Administrar oportunidades</a>
        </div>
      </header>

      @if (exitoMensaje(); as ok) {
        <div class="alert success">{{ ok }}</div>
      }
      @if (errorMensaje(); as err) {
        <div class="alert error">{{ err }}</div>
      }

      <!-- Filtros y totales globales -->
      <section class="toolbar">
        <div class="filters">
          <input
            type="search"
            [ngModel]="filtroTexto()"
            (ngModelChange)="filtroTexto.set($event)"
            placeholder="Buscar oportunidad o cliente..."
          />
          <select [ngModel]="filtroPrioridad()" (ngModelChange)="filtroPrioridad.set($event)">
            <option value="">Todas las prioridades</option>
            <option value="ALTA">Alta</option>
            <option value="MEDIA">Media</option>
            <option value="BAJA">Baja</option>
          </select>
          <select [ngModel]="filtroCampanaId()" (ngModelChange)="filtroCampanaId.set($event ? +$event : null)">
            <option [ngValue]="null">Todas las campañas</option>
            @for (c of campanas(); track c.id) {
              <option [ngValue]="c.id">{{ c.nombre }}</option>
            }
          </select>
        </div>

        <div class="totals-strip">
          <span>Negocios: <strong>{{ oportunidadesFiltradas().length }}</strong></span>
          <span>Total: <strong>{{ totalGlobal() | currency: 'USD' : 'symbol' : '1.0-0' }}</strong></span>
          <span>Ponderado: <strong>{{ totalPonderadoGlobal() | currency: 'USD' : 'symbol' : '1.0-0' }}</strong></span>
        </div>
      </section>

      @if (loading()) {
        <div class="empty-box">Cargando tablero Kanban...</div>
      } @else if (etapas().length === 0) {
        <div class="empty-box">
          <p>No hay etapas de oportunidad configuradas.</p>
          <a class="btn-primary" routerLink="/crm/configuracion">Configurar etapas →</a>
        </div>
      } @else {
        <div class="kanban-board">
          @for (col of columnas(); track col.etapa.id) {
            <section
              class="kanban-col"
              [class.drag-over]="dragOverEtapaId() === col.etapa.id"
              [class.col-win]="col.etapa.es_ganada"
              [class.col-lost]="col.etapa.es_perdida"
              (dragover)="onDragOver($event, col.etapa.id)"
              (dragleave)="onDragLeave(col.etapa.id)"
              (drop)="onDrop($event, col.etapa)"
            >
              <header class="col-header">
                <div class="col-title-row">
                  <h3>{{ col.etapa.nombre }}</h3>
                  <span class="count-badge">{{ col.oportunidades.length }}</span>
                </div>
                <div class="col-metrics">
                  <span>{{ col.totalValor | currency: 'USD' : 'symbol' : '1.0-0' }}</span>
                  <span class="muted">Pond. {{ col.totalPonderado | currency: 'USD' : 'symbol' : '1.0-0' }}</span>
                </div>
              </header>

              <div class="col-cards">
                @for (op of col.oportunidades; track op.id) {
                  <article
                    class="deal-card"
                    draggable="true"
                    (dragstart)="onDragStart(op)"
                    (dragend)="onDragEnd()"
                  >
                    <div class="deal-top">
                      <span class="prio" [attr.data-prio]="op.prioridad">{{ op.prioridad }}</span>
                      <span class="prob">{{ op.probabilidad_pct }}%</span>
                    </div>

                    <div class="deal-title">{{ op.titulo }}</div>

                    @if (op.tercero_nombre || op.nombre_cliente) {
                      <div class="deal-client">{{ op.tercero_nombre || op.nombre_cliente }}</div>
                    }

                    <div class="deal-amount">
                      {{ op.valor_estimado | currency: 'USD' : 'symbol' : '1.0-0' }}
                    </div>

                    <div class="deal-footer">
                      @if (op.venta_consecutivo) {
                        <span class="sale-chip">✓ {{ op.venta_consecutivo }}</span>
                      } @else if (op.fecha_cierre_estimada) {
                        <span class="date-chip" [class.overdue]="estaVencida(op, col.etapa)">
                          Cierre: {{ op.fecha_cierre_estimada }}
                        </span>
                      } @else {
                        <span class="date-chip">Sin fecha</span>
                      }

                      <button type="button" class="btn-erp" (click)="abrirErp(op)">
                        ERP / Cotizar
                      </button>
                    </div>
                  </article>
                } @empty {
                  <div class="empty-col">Arrastra una oportunidad aquí</div>
                }
              </div>
            </section>
          }
        </div>
      }
    </section>

    <app-oportunidad-erp-drawer
      [oportunidad]="oportunidadErpActiva()"
      [empresaId]="empresaId"
      [terceros]="terceros()"
      (cerrar)="oportunidadErpActiva.set(null)"
      (oportunidadActualizada)="cargar()"
    />
  `,
  styles: `
    .pipeline-page { display: flex; flex-direction: column; gap: 1.25rem; }
    .page-header {
      display: flex; justify-content: space-between; align-items: flex-start; gap: 1rem; flex-wrap: wrap;
      h1 { margin: 0 0 0.25rem; font-size: 1.65rem; font-weight: 700; letter-spacing: -0.025em; }
    }
    .subtitle { margin: 0; font-size: 0.9rem; color: var(--text-secondary); }
    .header-actions { display: flex; gap: 0.65rem; flex-wrap: wrap; }
    .toolbar {
      display: flex; justify-content: space-between; align-items: center; gap: 1rem; flex-wrap: wrap;
      background: var(--bg-surface); border: 1px solid var(--border-color); border-radius: 12px; padding: 0.85rem 1rem;
    }
    .filters {
      display: flex; gap: 0.6rem; flex-wrap: wrap;
      input, select {
        padding: 0.45rem 0.7rem; border-radius: 8px; border: 1px solid var(--border-color);
        background: var(--bg-canvas, #fff); color: var(--text-primary); font-size: 0.85rem;
      }
    }
    .totals-strip { display: flex; gap: 1.1rem; flex-wrap: wrap; font-size: 0.86rem; color: var(--text-secondary); strong { color: var(--text-primary); } }
    .kanban-board {
      display: flex; gap: 1rem; overflow-x: auto; padding-bottom: 0.75rem; align-items: flex-start;
    }
    .kanban-col {
      flex: 0 0 290px;
      background: var(--bg-surface);
      border: 1px solid var(--border-color);
      border-radius: 14px;
      display: flex;
      flex-direction: column;
      max-height: calc(100vh - 250px);
      transition: border-color 0.15s ease, box-shadow 0.15s ease;
      &.drag-over { border-color: var(--accent, #2563eb); box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.2); }
      &.col-win .col-header { border-top: 3px solid #16a34a; border-radius: 13px 13px 0 0; }
      &.col-lost .col-header { border-top: 3px solid #ef4444; border-radius: 13px 13px 0 0; }
    }
    .col-header {
      padding: 0.85rem 1rem;
      border-bottom: 1px solid var(--border-color);
      display: flex; flex-direction: column; gap: 0.35rem;
    }
    .col-title-row {
      display: flex; justify-content: space-between; align-items: center; gap: 0.5rem;
      h3 { margin: 0; font-size: 0.94rem; font-weight: 700; }
    }
    .count-badge {
      padding: 0.1rem 0.5rem; border-radius: 999px; font-size: 0.74rem; font-weight: 700;
      background: var(--bg-canvas, #f1f5f9); color: var(--text-secondary);
    }
    .col-metrics { display: flex; justify-content: space-between; font-size: 0.78rem; font-weight: 600; }
    .muted { color: var(--text-secondary); font-weight: 500; }
    .col-cards {
      padding: 0.75rem; display: flex; flex-direction: column; gap: 0.65rem; overflow-y: auto;
    }
    .deal-card {
      background: var(--bg-canvas, #f8fafc);
      border: 1px solid var(--border-color);
      border-radius: 10px;
      padding: 0.75rem 0.85rem;
      cursor: grab;
      display: flex; flex-direction: column; gap: 0.35rem;
      &:active { cursor: grabbing; opacity: 0.8; }
    }
    .deal-top { display: flex; justify-content: space-between; align-items: center; font-size: 0.7rem; font-weight: 700; }
    .prio {
      padding: 0.1rem 0.45rem; border-radius: 999px; background: #e2e8f0; color: #334155;
      &[data-prio='ALTA'] { background: #fee2e2; color: #b91c1c; }
      &[data-prio='MEDIA'] { background: #fef3c7; color: #b45309; }
      &[data-prio='BAJA'] { background: #dbeafe; color: #1d4ed8; }
    }
    .prob { color: var(--text-secondary); }
    .deal-title { font-weight: 700; font-size: 0.9rem; color: var(--text-primary); }
    .deal-client { font-size: 0.78rem; color: var(--text-secondary); }
    .deal-amount { font-size: 1rem; font-weight: 700; color: var(--text-primary); margin-top: 0.15rem; }
    .deal-footer {
      display: flex; justify-content: space-between; align-items: center; gap: 0.4rem;
      margin-top: 0.3rem; padding-top: 0.45rem; border-top: 1px solid var(--border-color);
    }
    .date-chip { font-size: 0.72rem; color: var(--text-secondary); &.overdue { color: #dc2626; font-weight: 700; } }
    .sale-chip { font-size: 0.72rem; font-weight: 700; color: #15803d; }
    .btn-erp {
      border: 1px solid var(--border-color); background: var(--bg-surface); color: var(--accent, #2563eb);
      border-radius: 6px; padding: 0.25rem 0.5rem; font-size: 0.73rem; font-weight: 600; cursor: pointer;
    }
    .empty-col {
      padding: 1.5rem 0.75rem; text-align: center; font-size: 0.8rem; color: var(--text-secondary);
      border: 1px dashed var(--border-color); border-radius: 8px;
    }
    .empty-box { padding: 2.5rem; text-align: center; border: 1px dashed var(--border-color); border-radius: 14px; color: var(--text-secondary); }
    .alert { padding: 0.7rem 1rem; border-radius: 10px; font-size: 0.86rem; &.success { background: #dcfce7; color: #166534; } &.error { background: #fee2e2; color: #991b1b; } }
    .btn-primary, .btn-secondary {
      padding: 0.55rem 1rem; border-radius: 9px; font-weight: 600; font-size: 0.86rem;
      text-decoration: none; cursor: pointer; display: inline-flex; align-items: center;
    }
    .btn-primary { background: var(--accent, #2563eb); color: #fff; border: 1px solid transparent; }
    .btn-secondary { background: var(--bg-surface); color: var(--text-primary); border: 1px solid var(--border-color); }
  `,
})
export class PipelineComercialComponent implements OnInit {
  private readonly crm = inject(CrmService);
  private readonly tercerosSvc = inject(TercerosService);
  private readonly auth = inject(AuthService);

  readonly loading = signal(true);
  readonly errorMensaje = signal<string | null>(null);
  readonly exitoMensaje = signal<string | null>(null);

  readonly etapas = signal<EtapaOportunidad[]>([]);
  readonly oportunidades = signal<Oportunidad[]>([]);
  readonly campanas = signal<Campana[]>([]);
  readonly terceros = signal<Tercero[]>([]);

  readonly filtroTexto = signal('');
  readonly filtroPrioridad = signal<PrioridadOportunidad | ''>('');
  readonly filtroCampanaId = signal<number | null>(null);

  readonly draggingOp = signal<Oportunidad | null>(null);
  readonly dragOverEtapaId = signal<number | null>(null);
  readonly oportunidadErpActiva = signal<Oportunidad | null>(null);

  get empresaId(): number {
    return this.auth.usuario()?.empresa_id ?? 1;
  }

  readonly oportunidadesFiltradas = computed(() => {
    const q = this.filtroTexto().trim().toLowerCase();
    const prio = this.filtroPrioridad();
    const campId = this.filtroCampanaId();

    return this.oportunidades().filter((op) => {
      if (prio && op.prioridad !== prio) return false;
      if (campId && op.campana_id !== campId) return false;
      if (q) {
        const hay = `${op.titulo} ${op.nombre_cliente ?? ''} ${op.tercero_nombre ?? ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  });

  readonly columnas = computed<ColumnaKanban[]>(() => {
    const ops = this.oportunidadesFiltradas();
    return this.etapas().map((etapa) => {
      const list = ops.filter((o) => o.estado_oportunidad_id === etapa.id);
      const totalValor = list.reduce((s, o) => s + o.valor_estimado, 0);
      const totalPonderado = list.reduce((s, o) => s + (o.valor_estimado * o.probabilidad_pct) / 100, 0);
      return { etapa, oportunidades: list, totalValor, totalPonderado };
    });
  });

  readonly totalGlobal = computed(() =>
    this.oportunidadesFiltradas().reduce((s, o) => s + o.valor_estimado, 0),
  );

  readonly totalPonderadoGlobal = computed(() =>
    this.oportunidadesFiltradas().reduce((s, o) => s + (o.valor_estimado * o.probabilidad_pct) / 100, 0),
  );

  ngOnInit(): void {
    this.cargar();
  }

  cargar(): void {
    this.loading.set(true);
    this.errorMensaje.set(null);

    forkJoin({
      etapas: this.crm.listarEtapasOportunidad(this.empresaId, true).pipe(catchError(() => of([] as EtapaOportunidad[]))),
      ops: this.crm
        .listarOportunidades({ empresa_id: this.empresaId, page: 1, page_size: 100 })
        .pipe(catchError(() => of({ data: [] as Oportunidad[], page: 1, page_size: 100, total: 0 }))),
      campanas: this.crm.listarCampanas().pipe(catchError(() => of([] as Campana[]))),
      terceros: this.tercerosSvc
        .listar({ activo: true, page: 1, page_size: 100 })
        .pipe(catchError(() => of({ data: [] as Tercero[], page: 1, page_size: 100, total: 0 }))),
    }).subscribe(({ etapas, ops, campanas, terceros }) => {
      this.etapas.set([...etapas].sort((a, b) => a.orden - b.orden));
      this.oportunidades.set(ops.data ?? []);
      this.campanas.set(campanas);
      this.terceros.set(terceros.data ?? []);
      this.loading.set(false);
    });
  }

  onDragStart(op: Oportunidad): void {
    this.draggingOp.set(op);
  }

  onDragEnd(): void {
    this.draggingOp.set(null);
    this.dragOverEtapaId.set(null);
  }

  onDragOver(ev: DragEvent, etapaId: number): void {
    ev.preventDefault();
    this.dragOverEtapaId.set(etapaId);
  }

  onDragLeave(etapaId: number): void {
    if (this.dragOverEtapaId() === etapaId) {
      this.dragOverEtapaId.set(null);
    }
  }

  onDrop(ev: DragEvent, etapa: EtapaOportunidad): void {
    ev.preventDefault();
    this.dragOverEtapaId.set(null);
    const op = this.draggingOp();
    this.draggingOp.set(null);
    if (!op || op.estado_oportunidad_id === etapa.id) return;

    const prevEstado = op.estado_oportunidad_id;
    const prevProb = op.probabilidad_pct;
    // Actualización optimista
    this.oportunidades.update((list) =>
      list.map((item) =>
        item.id === op.id
          ? { ...item, estado_oportunidad_id: etapa.id, probabilidad_pct: etapa.probabilidad_pct }
          : item,
      ),
    );

    this.crm.cambiarEstadoOportunidad(op.id, { estado_oportunidad_id: etapa.id }).subscribe({
      next: (upd) => {
        this.oportunidades.update((list) => list.map((x) => (x.id === upd.id ? { ...x, ...upd } : x)));
        this.mostrarExito(`"${op.titulo}" movida a ${etapa.nombre}.`);
      },
      error: (err: HttpErrorResponse) => {
        // Revertir si falla
        this.oportunidades.update((list) =>
          list.map((item) =>
            item.id === op.id
              ? { ...item, estado_oportunidad_id: prevEstado, probabilidad_pct: prevProb }
              : item,
          ),
        );
        this.errorMensaje.set(err.error?.error?.message ?? 'No se pudo mover la oportunidad.');
      },
    });
  }

  estaVencida(op: Oportunidad, etapa: EtapaOportunidad): boolean {
    if (etapa.es_ganada || etapa.es_perdida || !op.fecha_cierre_estimada) return false;
    const hoy = new Date().toISOString().slice(0, 10);
    return op.fecha_cierre_estimada < hoy;
  }

  abrirErp(op: Oportunidad): void {
    this.oportunidadErpActiva.set(op);
  }

  private mostrarExito(msg: string): void {
    this.exitoMensaje.set(msg);
    setTimeout(() => {
      if (this.exitoMensaje() === msg) this.exitoMensaje.set(null);
    }, 3500);
  }
}
