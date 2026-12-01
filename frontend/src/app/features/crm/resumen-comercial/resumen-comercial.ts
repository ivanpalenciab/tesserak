import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { CurrencyPipe, DecimalPipe } from '@angular/common';
import { RouterLink } from '@angular/router';
import { HttpErrorResponse } from '@angular/common/http';

import { AuthService } from '../../../core/auth/auth.service';
import { CrmService } from '../crm.service';
import { ResumenCRM } from '../crm.models';

@Component({
  selector: 'app-resumen-comercial',
  standalone: true,
  imports: [CurrencyPipe, DecimalPipe, RouterLink],
  template: `
    <section class="resumen-page">
      <header class="page-header">
        <div>
          <h1>Resumen comercial</h1>
          <p class="subtitle">
            Panorama en tiempo real de leads, pipeline de oportunidades, cotizaciones, ventas ERP y
            actividades pendientes.
          </p>
        </div>
        <div class="header-actions">
          <button type="button" class="btn-secondary" (click)="cargar()" [disabled]="loading()">
            {{ loading() ? 'Actualizando...' : 'Actualizar' }}
          </button>
          <a class="btn-primary" routerLink="/crm/pipeline">Ver pipeline Kanban →</a>
        </div>
      </header>

      @if (errorMensaje(); as err) {
        <div class="alert error" role="alert">{{ err }}</div>
      }

      @if (loading() && !resumen()) {
        <div class="empty-box">Cargando métricas comerciales...</div>
      } @else if (resumen(); as r) {
        <!-- KPIs principales -->
        <section class="kpi-grid">
          <article class="kpi-card">
            <span class="kpi-label">Pipeline abierto</span>
            <strong class="kpi-value">{{ r.valor_pipeline_abierto | currency: 'USD' : 'symbol' : '1.0-0' }}</strong>
            <span class="kpi-sub">
              Forecast ponderado:
              <strong>{{ r.valor_pipeline_ponderado | currency: 'USD' : 'symbol' : '1.0-0' }}</strong>
              · {{ r.oportunidades_abiertas }} abiertas
            </span>
          </article>

          <article class="kpi-card accent-green">
            <span class="kpi-label">Negocios ganados</span>
            <strong class="kpi-value">{{ r.valor_ganado | currency: 'USD' : 'symbol' : '1.0-0' }}</strong>
            <span class="kpi-sub">
              {{ r.oportunidades_ganadas }} ganadas · {{ r.ventas_desde_crm }} ventas generadas en ERP
            </span>
          </article>

          <article class="kpi-card">
            <span class="kpi-label">Leads y conversión</span>
            <strong class="kpi-value">{{ r.total_leads | number }}</strong>
            <span class="kpi-sub">
              {{ r.leads_convertidos }} convertidos ({{ r.tasa_conversion_pct | number: '1.1-1' }}%)
            </span>
          </article>

          <article class="kpi-card">
            <span class="kpi-label">Cotizaciones ERP</span>
            <strong class="kpi-value">{{ r.total_cotizaciones | number }}</strong>
            <span class="kpi-sub">{{ r.cotizaciones_aprobadas }} aprobadas por clientes</span>
          </article>

          <article class="kpi-card" [class.accent-warn]="r.actividades_vencidas > 0">
            <span class="kpi-label">Actividades pendientes</span>
            <strong class="kpi-value">{{ r.actividades_pendientes | number }}</strong>
            <span class="kpi-sub">
              @if (r.actividades_vencidas > 0) {
                <strong class="text-danger">{{ r.actividades_vencidas }} vencidas</strong> ·
              } @else {
                Al día ·
              }
              <a routerLink="/crm/actividades">Ir a agenda</a>
            </span>
          </article>
        </section>

        <!-- Embudo de Oportunidades -->
        <div class="two-col">
          <section class="panel-card">
            <div class="panel-head">
              <div>
                <h2>Embudo de oportunidades por etapa</h2>
                <p class="panel-sub">{{ r.total_oportunidades }} oportunidades totales</p>
              </div>
              <a class="link-btn" routerLink="/crm/pipeline">Abrir tablero →</a>
            </div>

            @if (r.por_etapa_oportunidad.length === 0) {
              <p class="muted">Configura tus etapas de oportunidad en CRM → Configuración.</p>
            } @else {
              <div class="funnel-list">
                @for (et of r.por_etapa_oportunidad; track et.etapa_id) {
                  <div class="funnel-row">
                    <div class="funnel-meta">
                      <span class="funnel-name">
                        {{ et.nombre }}
                        <span class="pill" [class.win]="et.es_ganada" [class.lost]="et.es_perdida">
                          {{ et.probabilidad_pct }}%
                        </span>
                      </span>
                      <span class="funnel-nums">
                        <strong>{{ et.cantidad }}</strong> ·
                        {{ et.valor_estimado | currency: 'USD' : 'symbol' : '1.0-0' }}
                      </span>
                    </div>
                    <div class="bar-track">
                      <div
                        class="bar-fill"
                        [class.win]="et.es_ganada"
                        [class.lost]="et.es_perdida"
                        [style.width.%]="anchoBarraOportunidad(et.valor_estimado, et.cantidad)"
                      ></div>
                    </div>
                  </div>
                }
              </div>
            }
          </section>

          <section class="panel-card">
            <div class="panel-head">
              <div>
                <h2>Leads por etapa y temperatura</h2>
                <p class="panel-sub">
                  Valor estimado leads: {{ r.valor_estimado_total | currency: 'USD' : 'symbol' : '1.0-0' }}
                </p>
              </div>
              <a class="link-btn" routerLink="/crm/leads">Ver leads →</a>
            </div>

            @if (r.por_etapa.length === 0) {
              <p class="muted">No hay estados de lead configurados.</p>
            } @else {
              <div class="funnel-list">
                @for (st of r.por_etapa; track st.estado_id) {
                  <div class="funnel-row">
                    <div class="funnel-meta">
                      <span class="funnel-name">{{ st.nombre }}</span>
                      <span class="funnel-nums">
                        <strong>{{ st.cantidad }}</strong> ·
                        {{ st.valor_estimado | currency: 'USD' : 'symbol' : '1.0-0' }}
                      </span>
                    </div>
                    <div class="bar-track">
                      <div
                        class="bar-fill lead-fill"
                        [style.width.%]="anchoBarraLead(st.cantidad)"
                      ></div>
                    </div>
                  </div>
                }
              </div>
            }

            <div class="temp-section">
              <h3>Temperatura de leads</h3>
              <div class="temp-grid">
                @for (t of r.por_temperatura; track t.temperatura) {
                  <div class="temp-chip" [attr.data-temp]="t.temperatura">
                    <span class="temp-name">{{ t.temperatura }}</span>
                    <strong>{{ t.cantidad }}</strong>
                    <span class="temp-val">{{ t.valor_estimado | currency: 'USD' : 'symbol' : '1.0-0' }}</span>
                  </div>
                }
              </div>
            </div>
          </section>
        </div>

        <!-- Accesos rápidos -->
        <section class="quick-links">
          <a class="quick-card" routerLink="/crm/pipeline">
            <strong>Pipeline Kanban</strong>
            <span>Mueve negocios entre etapas con drag & drop</span>
          </a>
          <a class="quick-card" routerLink="/crm/actividades">
            <strong>Agenda de actividades</strong>
            <span>Controla llamadas, WhatsApp, reuniones y tareas vencidas</span>
          </a>
          <a class="quick-card" routerLink="/crm/empresas-contactos">
            <strong>Empresas y contactos</strong>
            <span>Directorio B2B con perfil 360° de ventas y lealtad</span>
          </a>
          <a class="quick-card" routerLink="/crm/campanas">
            <strong>Campañas</strong>
            <span>Presupuesto, gastos y atribución de leads</span>
          </a>
        </section>
      }
    </section>
  `,
  styles: `
    .resumen-page {
      display: flex;
      flex-direction: column;
      gap: 1.5rem;
    }
    .page-header {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 1rem;
      flex-wrap: wrap;
      h1 {
        margin: 0 0 0.25rem;
        font-size: 1.65rem;
        font-weight: 700;
        letter-spacing: -0.025em;
        color: var(--text-primary);
      }
    }
    .subtitle {
      margin: 0;
      font-size: 0.9rem;
      color: var(--text-secondary);
    }
    .header-actions { display: flex; gap: 0.65rem; flex-wrap: wrap; }
    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
      gap: 1rem;
    }
    .kpi-card {
      background: var(--bg-surface);
      border: 1px solid var(--border-color);
      border-radius: 14px;
      padding: 1.1rem 1.25rem;
      display: flex;
      flex-direction: column;
      gap: 0.35rem;
      &.accent-green { border-left: 4px solid #16a34a; }
      &.accent-warn { border-left: 4px solid #d97706; }
    }
    .kpi-label { font-size: 0.78rem; font-weight: 600; color: var(--text-secondary); text-transform: uppercase; letter-spacing: 0.04em; }
    .kpi-value { font-size: 1.55rem; font-weight: 700; color: var(--text-primary); }
    .kpi-sub { font-size: 0.8rem; color: var(--text-secondary); a { color: var(--accent, #2563eb); text-decoration: none; font-weight: 600; } }
    .text-danger { color: #dc2626; }
    .two-col {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
      gap: 1.25rem;
    }
    .panel-card {
      background: var(--bg-surface);
      border: 1px solid var(--border-color);
      border-radius: 14px;
      padding: 1.25rem 1.35rem;
      display: flex;
      flex-direction: column;
      gap: 1rem;
    }
    .panel-head {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 0.75rem;
      h2 { margin: 0; font-size: 1.05rem; }
    }
    .panel-sub { margin: 0.2rem 0 0; font-size: 0.82rem; color: var(--text-secondary); }
    .link-btn { font-size: 0.82rem; font-weight: 600; color: var(--accent, #2563eb); text-decoration: none; white-space: nowrap; }
    .funnel-list { display: flex; flex-direction: column; gap: 0.8rem; }
    .funnel-row { display: flex; flex-direction: column; gap: 0.3rem; }
    .funnel-meta { display: flex; justify-content: space-between; font-size: 0.85rem; gap: 0.5rem; }
    .funnel-name { display: inline-flex; align-items: center; gap: 0.4rem; font-weight: 600; }
    .funnel-nums { color: var(--text-secondary); font-size: 0.82rem; }
    .pill {
      font-size: 0.7rem;
      padding: 0.1rem 0.45rem;
      border-radius: 999px;
      background: var(--bg-canvas, #f1f5f9);
      color: var(--text-secondary);
      &.win { background: #dcfce7; color: #15803d; }
      &.lost { background: #fee2e2; color: #b91c1c; }
    }
    .bar-track {
      height: 8px;
      border-radius: 999px;
      background: var(--bg-canvas, #f1f5f9);
      overflow: hidden;
    }
    .bar-fill {
      height: 100%;
      border-radius: 999px;
      background: var(--accent, #2563eb);
      transition: width 0.3s ease;
      &.win { background: #16a34a; }
      &.lost { background: #ef4444; }
      &.lead-fill { background: #6366f1; }
    }
    .temp-section {
      border-top: 1px solid var(--border-color);
      padding-top: 0.9rem;
      h3 { margin: 0 0 0.6rem; font-size: 0.88rem; color: var(--text-secondary); }
    }
    .temp-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 0.65rem; }
    .temp-chip {
      border-radius: 10px;
      padding: 0.65rem 0.75rem;
      display: flex;
      flex-direction: column;
      gap: 0.15rem;
      background: var(--bg-canvas, #f8fafc);
      border: 1px solid var(--border-color);
      &[data-temp='CALIENTE'] { border-color: #fca5a5; background: rgba(239, 68, 68, 0.06); }
      &[data-temp='TIBIO'] { border-color: #fcd34d; background: rgba(245, 158, 11, 0.06); }
      &[data-temp='FRIO'] { border-color: #93c5fd; background: rgba(59, 130, 246, 0.06); }
    }
    .temp-name { font-size: 0.72rem; font-weight: 700; color: var(--text-secondary); }
    .temp-val { font-size: 0.76rem; color: var(--text-secondary); }
    .quick-links {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
      gap: 0.85rem;
    }
    .quick-card {
      background: var(--bg-surface);
      border: 1px solid var(--border-color);
      border-radius: 12px;
      padding: 0.95rem 1.1rem;
      text-decoration: none;
      color: var(--text-primary);
      display: flex;
      flex-direction: column;
      gap: 0.25rem;
      transition: border-color 0.15s ease, transform 0.15s ease;
      span { font-size: 0.8rem; color: var(--text-secondary); }
      &:hover { border-color: var(--accent, #2563eb); transform: translateY(-1px); }
    }
    .empty-box {
      padding: 2.5rem;
      text-align: center;
      border: 1px dashed var(--border-color);
      border-radius: 14px;
      color: var(--text-secondary);
    }
    .alert.error { padding: 0.75rem 1rem; border-radius: 10px; background: #fee2e2; color: #991b1b; font-size: 0.88rem; }
    .muted { color: var(--text-secondary); font-size: 0.86rem; margin: 0; }
    .btn-primary, .btn-secondary {
      padding: 0.55rem 1rem;
      border-radius: 9px;
      font-weight: 600;
      font-size: 0.86rem;
      text-decoration: none;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
    }
    .btn-primary { background: var(--accent, #2563eb); color: #fff; border: 1px solid transparent; }
    .btn-secondary { background: var(--bg-surface); color: var(--text-primary); border: 1px solid var(--border-color); }
  `,
})
export class ResumenComercialComponent implements OnInit {
  private readonly crm = inject(CrmService);
  private readonly auth = inject(AuthService);

  readonly loading = signal(true);
  readonly errorMensaje = signal<string | null>(null);
  readonly resumen = signal<ResumenCRM | null>(null);

  private readonly maxValorOp = computed(() => {
    const list = this.resumen()?.por_etapa_oportunidad ?? [];
    return Math.max(1, ...list.map((e) => e.valor_estimado));
  });

  private readonly maxCantOp = computed(() => {
    const list = this.resumen()?.por_etapa_oportunidad ?? [];
    return Math.max(1, ...list.map((e) => e.cantidad));
  });

  private readonly maxCantLead = computed(() => {
    const list = this.resumen()?.por_etapa ?? [];
    return Math.max(1, ...list.map((e) => e.cantidad));
  });

  ngOnInit(): void {
    this.cargar();
  }

  cargar(): void {
    const empresaId = this.auth.usuario()?.empresa_id ?? 1;
    this.loading.set(true);
    this.errorMensaje.set(null);

    this.crm.obtenerResumen(empresaId).subscribe({
      next: (r) => {
        this.resumen.set(r);
        this.loading.set(false);
      },
      error: (err: HttpErrorResponse) => {
        this.loading.set(false);
        this.errorMensaje.set(
          err.error?.error?.message ?? 'No se pudo cargar el resumen comercial del CRM.',
        );
      },
    });
  }

  anchoBarraOportunidad(valor: number, cantidad: number): number {
    if (valor > 0) return Math.max(6, Math.round((valor / this.maxValorOp()) * 100));
    if (cantidad > 0) return Math.max(6, Math.round((cantidad / this.maxCantOp()) * 100));
    return 0;
  }

  anchoBarraLead(cantidad: number): number {
    if (cantidad <= 0) return 0;
    return Math.max(6, Math.round((cantidad / this.maxCantLead()) * 100));
  }
}
