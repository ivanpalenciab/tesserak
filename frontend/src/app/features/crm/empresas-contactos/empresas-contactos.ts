import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { CurrencyPipe, DatePipe, DecimalPipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { catchError, forkJoin, of } from 'rxjs';

import { AuthService } from '../../../core/auth/auth.service';
import { TercerosService } from '../../terceros/terceros.service';
import { Tercero } from '../../terceros/terceros.models';
import { CrmService } from '../crm.service';
import { Lead, Oportunidad, ResumenERPTercero } from '../crm.models';

@Component({
  selector: 'app-crm-empresas-contactos',
  standalone: true,
  imports: [CurrencyPipe, DatePipe, DecimalPipe, FormsModule, RouterLink],
  template: `
    <section class="ec-page">
      <header class="page-header">
        <div>
          <h1>Empresas y contactos</h1>
          <p class="subtitle">
            Directorio comercial unificado: clientes ERP (Terceros) con vista 360° de ventas y
            lealtad, junto a tus contactos de leads.
          </p>
        </div>
        <div class="header-actions">
          <button type="button" class="btn-secondary" (click)="cargar()" [disabled]="loading()">
            {{ loading() ? 'Actualizando...' : 'Actualizar' }}
          </button>
          <a class="btn-primary" routerLink="/terceros">Gestionar terceros →</a>
        </div>
      </header>

      <div class="tabs-bar">
        <button type="button" [class.active]="tab() === 'empresas'" (click)="tab.set('empresas')">
          Empresas / Clientes ERP ({{ tercerosFiltrados().length }})
        </button>
        <button type="button" [class.active]="tab() === 'contactos'" (click)="tab.set('contactos')">
          Contactos comerciales / Leads ({{ contactosFiltrados().length }})
        </button>
        <div class="search-box">
          <input
            type="search"
            [ngModel]="busqueda()"
            (ngModelChange)="busqueda.set($event)"
            placeholder="Buscar por nombre, identificación, empresa, email..."
          />
        </div>
      </div>

      @if (loading()) {
        <div class="empty-box">Cargando directorio comercial...</div>
      } @else if (tab() === 'empresas') {
        <div class="split-view">
          <section class="list-panel">
            @if (tercerosFiltrados().length === 0) {
              <div class="empty-box">No se encontraron clientes ERP con ese criterio.</div>
            } @else {
              @for (t of tercerosFiltrados(); track t.id) {
                <button
                  type="button"
                  class="account-row"
                  [class.selected]="terceroSeleccionado()?.id === t.id"
                  (click)="seleccionarTercero(t)"
                >
                  <div class="acc-main">
                    <strong>{{ t.razon_social }}</strong>
                    <span class="sub">{{ t.tipo_identificacion }} {{ t.numero_identificacion }} · {{ t.naturaleza_juridica }}</span>
                  </div>
                  <div class="acc-meta">
                    @if (oportunidadesDeTercero(t.id).length > 0) {
                      <span class="chip chip-info">{{ oportunidadesDeTercero(t.id).length }} op.</span>
                    }
                    @if (t.email) {
                      <span class="sub">{{ t.email }}</span>
                    }
                  </div>
                </button>
              }
            }
          </section>

          <aside class="detail-panel">
            @if (!terceroSeleccionado()) {
              <div class="empty-detail">
                Selecciona una empresa o cliente de la lista para ver su perfil 360° (ventas,
                puntos de lealtad y oportunidades CRM).
              </div>
            } @else if (terceroSeleccionado(); as t) {
              <div class="detail-head">
                <div>
                  <h2>{{ t.razon_social }}</h2>
                  <p class="sub">{{ t.tipo_identificacion }} {{ t.numero_identificacion }} · {{ t.email || 'Sin email' }} · {{ t.telefono || 'Sin teléfono' }}</p>
                </div>
                <a class="btn-secondary small" routerLink="/crm/oportunidades">Ver oportunidades</a>
              </div>

              @if (cargandoResumen()) {
                <p class="sub">Cargando perfil ERP y lealtad...</p>
              } @else if (resumenSeleccionado(); as r) {
                <div class="kpi-grid">
                  <div class="kpi-card">
                    <span>Puntos de lealtad</span>
                    <strong>{{ r.total_puntos_disponibles | number }}</strong>
                    <small>Equiv. {{ r.valor_puntos_estimado | currency: 'USD' : 'symbol' : '1.2-2' }}</small>
                  </div>
                  <div class="kpi-card">
                    <span>Compras ERP</span>
                    <strong>{{ r.total_ventas }}</strong>
                    <small>{{ r.monto_acumulado_ventas | currency: 'USD' : 'symbol' : '1.0-0' }}</small>
                  </div>
                  <div class="kpi-card">
                    <span>Oportunidades CRM</span>
                    <strong>{{ oportunidadesDeTercero(t.id).length }}</strong>
                    <small>Vinculadas al cliente</small>
                  </div>
                </div>

                @if (oportunidadesDeTercero(t.id).length > 0) {
                  <section class="sub-box">
                    <h3>Oportunidades asociadas</h3>
                    @for (op of oportunidadesDeTercero(t.id); track op.id) {
                      <div class="line-item">
                        <div>
                          <strong>{{ op.titulo }}</strong>
                          <span class="sub">Prob. {{ op.probabilidad_pct }}% · {{ op.prioridad }}</span>
                        </div>
                        <strong>{{ op.valor_estimado | currency: 'USD' : 'symbol' : '1.0-0' }}</strong>
                      </div>
                    }
                  </section>
                }

                <section class="sub-box">
                  <h3>Últimas ventas ERP</h3>
                  @if (r.ventas_recientes.length === 0) {
                    <p class="sub">Sin ventas registradas todavía.</p>
                  } @else {
                    @for (v of r.ventas_recientes; track v.id) {
                      <div class="line-item">
                        <div>
                          <strong>{{ v.consecutivo }}</strong>
                          <span class="sub">{{ v.fecha_venta | date: 'shortDate' }} · {{ v.estado }}</span>
                        </div>
                        <strong>{{ v.total | currency: 'USD' : 'symbol' : '1.2-2' }}</strong>
                      </div>
                    }
                  }
                </section>
              }
            }
          </aside>
        </div>
      } @else {
        <!-- TAB CONTACTOS (LEADS) -->
        <section class="table-panel">
          @if (contactosFiltrados().length === 0) {
            <div class="empty-box">No se encontraron contactos comerciales.</div>
          } @else {
            <div class="table-wrap">
              <table class="data-table">
                <thead>
                  <tr>
                    <th>Contacto</th>
                    <th>Empresa / Cargo</th>
                    <th>Canales</th>
                    <th>Temperatura</th>
                    <th>Estado</th>
                  </tr>
                </thead>
                <tbody>
                  @for (l of contactosFiltrados(); track l.id) {
                    <tr>
                      <td><strong>{{ l.nombre }} {{ l.apellido }}</strong></td>
                      <td>
                        <div>{{ l.nombre_empresa || '—' }}</div>
                        @if (l.cargo) {
                          <div class="sub">{{ l.cargo }}</div>
                        }
                      </td>
                      <td>
                        @if (l.email) { <div class="sub">{{ l.email }}</div> }
                        @if (l.telefono) { <div class="sub">{{ l.telefono }}</div> }
                        @if (l.usuario_facebook) { <div class="sub">FB: {{ l.usuario_facebook }}</div> }
                      </td>
                      <td><span class="temp-pill" [attr.data-temp]="l.temperatura">{{ l.temperatura }}</span></td>
                      <td>
                        @if (l.convertido) {
                          <span class="chip chip-ok">Convertido</span>
                        } @else {
                          <span class="chip">En seguimiento</span>
                        }
                      </td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
          }
        </section>
      }
    </section>
  `,
  styles: `
    .ec-page { display: flex; flex-direction: column; gap: 1.25rem; }
    .page-header {
      display: flex; justify-content: space-between; align-items: flex-start; gap: 1rem; flex-wrap: wrap;
      h1 { margin: 0 0 0.25rem; font-size: 1.65rem; font-weight: 700; letter-spacing: -0.025em; }
    }
    .subtitle { margin: 0; font-size: 0.9rem; color: var(--text-secondary); }
    .header-actions { display: flex; gap: 0.65rem; flex-wrap: wrap; }
    .tabs-bar {
      display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap;
      background: var(--bg-surface); border: 1px solid var(--border-color); border-radius: 12px; padding: 0.55rem 0.85rem;
      button {
        padding: 0.5rem 0.9rem; border-radius: 8px; border: none; background: transparent;
        color: var(--text-secondary); font-weight: 600; font-size: 0.85rem; cursor: pointer;
        &.active { background: var(--accent, #2563eb); color: #fff; }
      }
    }
    .search-box {
      margin-left: auto;
      input {
        min-width: 260px; padding: 0.45rem 0.75rem; border-radius: 8px;
        border: 1px solid var(--border-color); background: var(--bg-canvas, #fff); color: var(--text-primary); font-size: 0.85rem;
      }
    }
    .split-view { display: grid; grid-template-columns: minmax(280px, 420px) minmax(0, 1fr); gap: 1rem; align-items: start; }
    @media (max-width: 900px) { .split-view { grid-template-columns: 1fr; } }
    .list-panel {
      background: var(--bg-surface); border: 1px solid var(--border-color); border-radius: 14px;
      max-height: calc(100vh - 260px); overflow-y: auto; display: flex; flex-direction: column;
    }
    .account-row {
      text-align: left; background: transparent; border: none; border-bottom: 1px solid var(--border-color);
      padding: 0.85rem 1rem; cursor: pointer; display: flex; justify-content: space-between; gap: 0.65rem; color: var(--text-primary);
      &:hover { background: var(--bg-canvas, #f8fafc); }
      &.selected { background: rgba(37, 99, 235, 0.08); border-left: 3px solid var(--accent, #2563eb); }
    }
    .acc-main, .acc-meta { display: flex; flex-direction: column; gap: 0.2rem; }
    .acc-meta { align-items: flex-end; }
    .detail-panel {
      background: var(--bg-surface); border: 1px solid var(--border-color); border-radius: 14px;
      padding: 1.25rem; display: flex; flex-direction: column; gap: 1rem;
    }
    .detail-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 0.75rem; h2 { margin: 0 0 0.2rem; font-size: 1.2rem; } }
    .empty-detail { padding: 3rem 1.5rem; text-align: center; color: var(--text-secondary); font-size: 0.9rem; }
    .kpi-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 0.75rem; }
    .kpi-card {
      border: 1px solid var(--border-color); border-radius: 10px; padding: 0.8rem;
      display: flex; flex-direction: column; gap: 0.2rem;
      span { font-size: 0.74rem; color: var(--text-secondary); font-weight: 600; }
      strong { font-size: 1.25rem; }
      small { font-size: 0.74rem; color: var(--text-secondary); }
    }
    .sub-box {
      border-top: 1px solid var(--border-color); padding-top: 0.9rem; display: flex; flex-direction: column; gap: 0.5rem;
      h3 { margin: 0 0 0.25rem; font-size: 0.92rem; }
    }
    .line-item {
      display: flex; justify-content: space-between; align-items: center; gap: 0.75rem;
      padding: 0.55rem 0.7rem; border-radius: 8px; background: var(--bg-canvas, #f8fafc);
      > div { display: flex; flex-direction: column; gap: 0.1rem; }
    }
    .table-panel { background: var(--bg-surface); border: 1px solid var(--border-color); border-radius: 14px; overflow: hidden; }
    .table-wrap { overflow-x: auto; }
    .data-table {
      width: 100%; border-collapse: collapse; font-size: 0.86rem;
      th, td { padding: 0.75rem 0.9rem; border-bottom: 1px solid var(--border-color); text-align: left; }
      th { font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.04em; color: var(--text-secondary); background: var(--bg-canvas, #f8fafc); }
    }
    .sub { font-size: 0.78rem; color: var(--text-secondary); }
    .chip {
      display: inline-flex; padding: 0.16rem 0.55rem; border-radius: 999px; font-size: 0.72rem; font-weight: 700;
      background: #e2e8f0; color: #334155;
      &.chip-info { background: #dbeafe; color: #1d4ed8; }
      &.chip-ok { background: #dcfce7; color: #15803d; }
    }
    .temp-pill {
      padding: 0.16rem 0.55rem; border-radius: 999px; font-size: 0.72rem; font-weight: 700;
      &[data-temp='CALIENTE'] { background: #fee2e2; color: #b91c1c; }
      &[data-temp='TIBIO'] { background: #fef3c7; color: #b45309; }
      &[data-temp='FRIO'] { background: #dbeafe; color: #1d4ed8; }
    }
    .empty-box { padding: 2.5rem; text-align: center; color: var(--text-secondary); }
    .btn-primary, .btn-secondary {
      padding: 0.55rem 1rem; border-radius: 9px; font-weight: 600; font-size: 0.85rem;
      text-decoration: none; cursor: pointer; display: inline-flex; align-items: center;
      &.small { padding: 0.38rem 0.75rem; font-size: 0.78rem; }
    }
    .btn-primary { background: var(--accent, #2563eb); color: #fff; border: 1px solid transparent; }
    .btn-secondary { background: var(--bg-surface); color: var(--text-primary); border: 1px solid var(--border-color); }
  `,
})
export class CrmEmpresasContactosComponent implements OnInit {
  private readonly crm = inject(CrmService);
  private readonly tercerosSvc = inject(TercerosService);
  private readonly auth = inject(AuthService);

  readonly loading = signal(true);
  readonly tab = signal<'empresas' | 'contactos'>('empresas');
  readonly busqueda = signal('');

  readonly terceros = signal<Tercero[]>([]);
  readonly leads = signal<Lead[]>([]);
  readonly oportunidades = signal<Oportunidad[]>([]);

  readonly terceroSeleccionado = signal<Tercero | null>(null);
  readonly cargandoResumen = signal(false);
  readonly resumenSeleccionado = signal<ResumenERPTercero | null>(null);

  private get empresaId(): number {
    return this.auth.usuario()?.empresa_id ?? 1;
  }

  readonly tercerosFiltrados = computed(() => {
    const q = this.busqueda().trim().toLowerCase();
    if (!q) return this.terceros();
    return this.terceros().filter((t) =>
      `${t.razon_social} ${t.numero_identificacion} ${t.email ?? ''} ${t.telefono ?? ''}`
        .toLowerCase()
        .includes(q),
    );
  });

  readonly contactosFiltrados = computed(() => {
    const q = this.busqueda().trim().toLowerCase();
    if (!q) return this.leads();
    return this.leads().filter((l) =>
      `${l.nombre} ${l.apellido} ${l.nombre_empresa ?? ''} ${l.cargo ?? ''} ${l.email ?? ''} ${l.telefono ?? ''}`
        .toLowerCase()
        .includes(q),
    );
  });

  ngOnInit(): void {
    this.cargar();
  }

  cargar(): void {
    this.loading.set(true);
    forkJoin({
      terceros: this.tercerosSvc
        .listar({ activo: true, page: 1, page_size: 100 })
        .pipe(catchError(() => of({ data: [] as Tercero[], page: 1, page_size: 100, total: 0 }))),
      leads: this.crm
        .listarLeads({ empresa_id: this.empresaId, page: 1, page_size: 100 })
        .pipe(catchError(() => of({ data: [] as Lead[], page: 1, page_size: 100, total: 0 }))),
      ops: this.crm
        .listarOportunidades({ empresa_id: this.empresaId, page: 1, page_size: 100 })
        .pipe(catchError(() => of({ data: [] as Oportunidad[], page: 1, page_size: 100, total: 0 }))),
    }).subscribe(({ terceros, leads, ops }) => {
      this.terceros.set(terceros.data ?? []);
      this.leads.set(leads.data ?? []);
      this.oportunidades.set(ops.data ?? []);
      this.loading.set(false);
    });
  }

  seleccionarTercero(t: Tercero): void {
    this.terceroSeleccionado.set(t);
    this.cargandoResumen.set(true);
    this.resumenSeleccionado.set(null);

    this.crm.obtenerResumenERPTercero(this.empresaId, t.id).subscribe({
      next: (r) => {
        this.resumenSeleccionado.set(r);
        this.cargandoResumen.set(false);
      },
      error: () => {
        this.cargandoResumen.set(false);
      },
    });
  }

  oportunidadesDeTercero(terceroId: number): Oportunidad[] {
    return this.oportunidades().filter((o) => o.tercero_id === terceroId);
  }
}
