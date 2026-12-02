import { Component, EventEmitter, Input, OnChanges, Output, SimpleChanges, computed, inject, signal } from '@angular/core';
import { CurrencyPipe, DatePipe, DecimalPipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { HttpErrorResponse } from '@angular/common/http';
import { catchError, forkJoin, of } from 'rxjs';

import { ApiErrorBody } from '../../../core/auth/auth.models';
import { InventarioService } from '../../inventario/inventario.service';
import { SucursalOption, Ubicacion } from '../../inventario/inventario.models';
import { Tercero } from '../../terceros/terceros.models';
import { TerceroAutocompleteComponent } from '../../../shared/components/tercero-autocomplete/tercero-autocomplete';
import { CrmService } from '../crm.service';
import {
  CatalogoArticuloERPItem,
  Cotizacion,
  EstadoCotizacion,
  Oportunidad,
  OportunidadItem,
  ResumenERPTercero,
} from '../crm.models';

type ErpTab = 'items' | 'cotizaciones' | 'venta' | 'perfil';

@Component({
  selector: 'app-oportunidad-erp-drawer',
  standalone: true,
  imports: [CurrencyPipe, DatePipe, DecimalPipe, FormsModule, RouterLink, TerceroAutocompleteComponent],
  template: `
    @if (oportunidad) {
      <div class="erp-backdrop" (click)="cerrar.emit()">
        <aside class="erp-drawer" role="dialog" aria-modal="true" (click)="$event.stopPropagation()">
          <header class="drawer-header">
            <div>
              <div class="drawer-kicker">Conexión ERP · Oportunidad #{{ oportunidad.id }}</div>
              <h2>{{ oportunidad.titulo }}</h2>
              <div class="drawer-meta">
                @if (oportunidad.tercero_nombre) {
                  <span class="chip chip-info">Cliente ERP: {{ oportunidad.tercero_nombre }}</span>
                } @else if (oportunidad.nombre_cliente) {
                  <span class="chip">{{ oportunidad.nombre_cliente }}</span>
                }
                @if (oportunidad.venta_consecutivo) {
                  <span class="chip chip-success">Venta: {{ oportunidad.venta_consecutivo }}</span>
                }
                <span class="chip">Valor est.: {{ oportunidad.valor_estimado | currency: 'USD' : 'symbol' : '1.0-2' }}</span>
              </div>
            </div>
            <button type="button" class="btn-close" (click)="cerrar.emit()" aria-label="Cerrar">×</button>
          </header>

          <nav class="drawer-tabs" role="tablist">
            <button type="button" [class.active]="tab() === 'items'" (click)="tab.set('items')">
              Productos ({{ items().length }})
            </button>
            <button type="button" [class.active]="tab() === 'cotizaciones'" (click)="tab.set('cotizaciones')">
              Cotizaciones ({{ cotizaciones().length }})
            </button>
            <button type="button" [class.active]="tab() === 'venta'" (click)="tab.set('venta')">
              @if (oportunidad.venta_id) {
                Venta generada
              } @else {
                Convertir a venta
              }
            </button>
            <button type="button" [class.active]="tab() === 'perfil'" (click)="seleccionarPerfil()">
              Perfil 360° & Lealtad
            </button>
          </nav>

          @if (mensajeExito(); as ok) {
            <div class="alert success">{{ ok }}</div>
          }
          @if (mensajeError(); as err) {
            <div class="alert error">{{ err }}</div>
          }

          <div class="drawer-body">
            <!-- TAB 1: PRODUCTOS / ÍTEMS -->
            @if (tab() === 'items') {
              <section class="panel-box">
                <h3>Agregar producto / servicio desde el catálogo ERP</h3>
                <div class="item-form-grid">
                  <label class="field span-2">
                    <span>Artículo (precio sugerido + stock en vivo)</span>
                    <select [(ngModel)]="nuevoItemArticuloId" (ngModelChange)="onSeleccionarArticulo($event)">
                      <option [ngValue]="null">Selecciona un artículo...</option>
                      @for (art of catalogoArticulos(); track art.id) {
                        <option [ngValue]="art.id">
                          {{ art.codigo }} · {{ art.nombre }} — {{ art.precio_sugerido | currency: 'USD' : 'symbol' : '1.0-2' }} (Stock: {{ art.stock_disponible | number: '1.0-2' }})
                        </option>
                      }
                    </select>
                  </label>

                  <label class="field">
                    <span>Cantidad</span>
                    <input type="number" min="0.01" step="1" [(ngModel)]="nuevoItemCantidad" />
                  </label>

                  <label class="field">
                    <span>Precio unitario</span>
                    <input type="number" min="0" step="0.01" [(ngModel)]="nuevoItemPrecio" />
                  </label>

                  <label class="field">
                    <span>Descuento (%)</span>
                    <input type="number" min="0" max="100" step="0.5" [(ngModel)]="nuevoItemDescuento" />
                  </label>

                  <label class="field">
                    <span>Impuesto (%)</span>
                    <input type="number" min="0" max="100" step="0.5" [(ngModel)]="nuevoItemImpuesto" />
                  </label>
                </div>

                @if (articuloSeleccionado(); as sel) {
                  <div class="stock-hint" [class.low]="sel.stock_disponible < nuevoItemCantidad">
                    Stock disponible en inventario: <strong>{{ sel.stock_disponible | number: '1.0-2' }}</strong>
                    @if (sel.stock_disponible < nuevoItemCantidad) {
                      · <span>Supera el stock actual</span>
                    }
                  </div>
                }

                <div class="panel-actions">
                  <button
                    type="button"
                    class="btn-primary"
                    [disabled]="guardando() || !nuevoItemArticuloId || nuevoItemCantidad <= 0"
                    (click)="agregarItem()"
                  >
                    {{ guardando() ? 'Agregando...' : '+ Agregar a oportunidad' }}
                  </button>
                </div>
              </section>

              <section class="panel-box">
                <div class="panel-title-row">
                  <h3>Líneas de la oportunidad</h3>
                  <strong>Total: {{ totalItems() | currency: 'USD' : 'symbol' : '1.2-2' }}</strong>
                </div>

                @if (cargandoItems()) {
                  <p class="muted">Cargando ítems...</p>
                } @else if (items().length === 0) {
                  <p class="muted">Aún no hay productos agregados. Al agregar líneas se actualizará automáticamente el valor estimado.</p>
                } @else {
                  <div class="mini-table-wrap">
                    <table class="mini-table">
                      <thead>
                        <tr>
                          <th>Artículo</th>
                          <th class="num">Cant.</th>
                          <th class="num">Precio</th>
                          <th class="num">Desc.</th>
                          <th class="num">IVA</th>
                          <th class="num">Stock</th>
                          <th class="num">Total</th>
                          <th></th>
                        </tr>
                      </thead>
                      <tbody>
                        @for (it of items(); track it.id) {
                          <tr>
                            <td>
                              <strong>{{ it.articulo_nombre || ('#' + it.articulo_id) }}</strong>
                              <div class="sub">{{ it.articulo_codigo }}</div>
                            </td>
                            <td class="num">{{ it.cantidad | number: '1.0-2' }}</td>
                            <td class="num">{{ it.precio_unitario | currency: 'USD' : 'symbol' : '1.2-2' }}</td>
                            <td class="num">{{ it.descuento_pct }}%</td>
                            <td class="num">{{ it.impuesto_pct }}%</td>
                            <td class="num">
                              <span [class.text-warn]="it.stock_disponible < it.cantidad">
                                {{ it.stock_disponible | number: '1.0-2' }}
                              </span>
                            </td>
                            <td class="num"><strong>{{ it.total | currency: 'USD' : 'symbol' : '1.2-2' }}</strong></td>
                            <td class="num">
                              <button type="button" class="btn-icon danger" (click)="eliminarItem(it.id)">×</button>
                            </td>
                          </tr>
                        }
                      </tbody>
                    </table>
                  </div>
                }
              </section>
            }

            <!-- TAB 2: COTIZACIONES -->
            @if (tab() === 'cotizaciones') {
              <section class="panel-box">
                <h3>Generar cotización formal desde los ítems</h3>
                <div class="item-form-grid">
                  <label class="field">
                    <span>Válida hasta</span>
                    <input type="date" [(ngModel)]="cotFechaValidez" />
                  </label>
                  <label class="field">
                    <span>Condiciones comerciales</span>
                    <input type="text" [(ngModel)]="cotCondiciones" placeholder="Ej. Pago 30 días, entrega en 48h" />
                  </label>
                  <label class="field span-2">
                    <span>Notas para el cliente</span>
                    <input type="text" [(ngModel)]="cotNotas" placeholder="Observaciones visibles en la propuesta..." />
                  </label>
                </div>
                <div class="panel-actions">
                  <button
                    type="button"
                    class="btn-primary"
                    [disabled]="guardando() || items().length === 0"
                    (click)="generarCotizacion()"
                  >
                    {{ guardando() ? 'Generando...' : 'Generar cotización (v' + (cotizaciones().length + 1) + ')' }}
                  </button>
                  @if (items().length === 0) {
                    <span class="muted">Agrega al menos un producto en la pestaña Productos primero.</span>
                  }
                </div>
              </section>

              <section class="panel-box">
                <h3>Historial de cotizaciones</h3>
                @if (cotizaciones().length === 0) {
                  <p class="muted">Todavía no se han generado cotizaciones para esta oportunidad.</p>
                } @else {
                  <div class="quotes-list">
                    @for (cot of cotizaciones(); track cot.id) {
                      <article class="quote-card">
                        <div class="quote-head">
                          <div>
                            <strong>{{ cot.consecutivo }}</strong>
                            <span class="chip">v{{ cot.version }}</span>
                            <span class="status-pill" [attr.data-estado]="cot.estado">{{ cot.estado }}</span>
                          </div>
                          <strong>{{ cot.total | currency: 'USD' : 'symbol' : '1.2-2' }}</strong>
                        </div>
                        <div class="quote-meta">
                          <span>Emisión: {{ cot.fecha_emision }}</span>
                          @if (cot.fecha_validez) {
                            <span>Validez: {{ cot.fecha_validez }}</span>
                          }
                          <span>{{ cot.detalles?.length || 0 }} ítems</span>
                        </div>
                        <div class="quote-actions">
                          <select
                            class="mini-select"
                            [ngModel]="cot.estado"
                            (ngModelChange)="cambiarEstadoCotizacion(cot, $event)"
                            [disabled]="!!cot.venta_id"
                          >
                            <option value="BORRADOR">Borrador</option>
                            <option value="ENVIADA">Enviada</option>
                            <option value="APROBADA">Aprobada</option>
                            <option value="RECHAZADA">Rechazada</option>
                            <option value="VENCIDA">Vencida</option>
                          </select>
                          <button type="button" class="btn-secondary small" (click)="nuevaVersionCotizacion(cot)">
                            Clonar v{{ cot.version + 1 }}
                          </button>
                          <button type="button" class="btn-secondary small" (click)="imprimirCotizacion(cot)">
                            Imprimir / PDF
                          </button>
                          @if (!oportunidad.venta_id) {
                            <button type="button" class="btn-primary small" (click)="prepararVentaDesdeCotizacion(cot)">
                              Convertir a venta →
                            </button>
                          }
                        </div>
                      </article>
                    }
                  </div>
                }
              </section>
            }

            <!-- TAB 3: CONVERTIR A VENTA -->
            @if (tab() === 'venta') {
              @if (oportunidad.venta_id) {
                <section class="panel-box success-box">
                  <h3>¡Oportunidad convertida en venta!</h3>
                  <p>
                    Esta negociación ya generó la venta
                    <strong>{{ oportunidad.venta_consecutivo || ('#' + oportunidad.venta_id) }}</strong>
                    en el módulo de Ventas (con descuento de inventario y acumulación de lealtad).
                  </p>
                  <a class="btn-primary" routerLink="/ventas" (click)="cerrar.emit()">Ir al módulo de Ventas →</a>
                </section>
              } @else {
                <section class="panel-box">
                  <h3>Generar venta real en el ERP</h3>
                  <p class="muted">
                    Se registrará la venta en el módulo de Ventas, se descontará el inventario automáticamente y se
                    aplicarán las reglas del programa de Lealtad.
                  </p>

                  <div class="item-form-grid">
                    <label class="field span-2">
                      <span>Origen de líneas</span>
                      <select [(ngModel)]="ventaCotizacionId">
                        <option [ngValue]="null">Usar ítems actuales de la oportunidad ({{ items().length }} ítems)</option>
                        @for (cot of cotizaciones(); track cot.id) {
                          <option [ngValue]="cot.id">
                            Cotización {{ cot.consecutivo }} v{{ cot.version }} ({{ cot.estado }}) — {{ cot.total | currency: 'USD' : 'symbol' : '1.2-2' }}
                          </option>
                        }
                      </select>
                    </label>

                    <div class="field span-2">
                      <span>Cliente ERP (Tercero)</span>
                      <app-tercero-autocomplete
                        [(ngModel)]="ventaClienteId"
                        rolCodigo="CLIENTE"
                        [preloaded]="terceros"
                        emptyOptionLabel="Consumidor Final (automático)"
                        placeholder="Buscar cliente por cédula, NIT o nombre..."
                      />
                    </div>

                    <label class="field">
                      <span>Sucursal</span>
                      <select [(ngModel)]="ventaSucursalId">
                        <option [ngValue]="null">Sucursal por defecto</option>
                        @for (s of sucursales(); track s.id) {
                          <option [ngValue]="s.id">{{ s.nombre }}</option>
                        }
                      </select>
                    </label>

                    <label class="field">
                      <span>Ubicación / Bodega inventario</span>
                      <select [(ngModel)]="ventaUbicacionId">
                        <option [ngValue]="null">Ubicación principal automática</option>
                        @for (u of ubicaciones(); track u.id) {
                          <option [ngValue]="u.id">{{ u.codigo }} · {{ u.nombre }}</option>
                        }
                      </select>
                    </label>

                    <label class="field">
                      <span>Estado inicial de la venta</span>
                      <select [(ngModel)]="ventaEstado">
                        <option value="REGISTRADA">Registrada (descuenta stock)</option>
                        <option value="BORRADOR">Borrador</option>
                        <option value="PAGADA">Pagada</option>
                      </select>
                    </label>

                    <label class="field">
                      <span>Fecha de venta</span>
                      <input type="date" [(ngModel)]="ventaFecha" />
                    </label>

                    @if (resumenErp(); as r) {
                      @if (r.total_puntos_disponibles > 0) {
                        <label class="field span-2">
                          <span>Redimir puntos de lealtad (disponibles: {{ r.total_puntos_disponibles | number }})</span>
                          <input
                            type="number"
                            min="0"
                            [max]="r.total_puntos_disponibles"
                            [(ngModel)]="ventaPuntosRedimir"
                            placeholder="0"
                          />
                        </label>
                      }
                    }

                    <label class="field span-2">
                      <span>Observaciones adicionales</span>
                      <input type="text" [(ngModel)]="ventaObservaciones" placeholder="Opcional..." />
                    </label>
                  </div>

                  <div class="panel-actions">
                    <button
                      type="button"
                      class="btn-primary"
                      [disabled]="guardando() || (ventaCotizacionId === null && items().length === 0)"
                      (click)="convertirAVenta()"
                    >
                      {{ guardando() ? 'Generando venta...' : 'Confirmar y crear venta' }}
                    </button>
                  </div>
                </section>
              }
            }

            <!-- TAB 4: PERFIL 360° ERP & LEALTAD -->
            @if (tab() === 'perfil') {
              @if (!oportunidad.tercero_id) {
                <section class="panel-box">
                  <h3>Sin cliente ERP vinculado</h3>
                  <p class="muted">
                    Edita esta oportunidad y vincula un <strong>Cliente ERP (Tercero)</strong> para consultar aquí sus
                    puntos de lealtad, valor redimible e historial real de compras.
                  </p>
                </section>
              } @else if (cargandoPerfil()) {
                <p class="muted">Consultando perfil ERP y lealtad...</p>
              } @else if (resumenErp(); as r) {
                <div class="kpi-grid">
                  <div class="kpi-card">
                    <span class="kpi-label">Puntos de lealtad</span>
                    <strong class="kpi-value">{{ r.total_puntos_disponibles | number }}</strong>
                    <span class="kpi-sub">Equiv. {{ r.valor_puntos_estimado | currency: 'USD' : 'symbol' : '1.2-2' }}</span>
                  </div>
                  <div class="kpi-card">
                    <span class="kpi-label">Compras registradas</span>
                    <strong class="kpi-value">{{ r.total_ventas }}</strong>
                    <span class="kpi-sub">
                      @if (r.ultima_venta_fecha) {
                        Última: {{ r.ultima_venta_fecha | date: 'shortDate' }}
                      } @else {
                        Sin compras previas
                      }
                    </span>
                  </div>
                  <div class="kpi-card">
                    <span class="kpi-label">Total histórico</span>
                    <strong class="kpi-value">{{ r.monto_acumulado_ventas | currency: 'USD' : 'symbol' : '1.0-0' }}</strong>
                    <span class="kpi-sub">{{ r.tipo_identificacion }} {{ r.numero_identificacion }}</span>
                  </div>
                </div>

                <section class="panel-box">
                  <h3>Cuentas de Lealtad</h3>
                  @if (r.cuentas_lealtad.length === 0) {
                    <p class="muted">Este cliente aún no tiene cuentas activas en los programas de lealtad adheridos.</p>
                  } @else {
                    <div class="quotes-list">
                      @for (c of r.cuentas_lealtad; track c.cuenta_id) {
                        <div class="quote-card">
                          <div class="quote-head">
                            <strong>{{ c.programa_nombre }} ({{ c.programa_codigo }})</strong>
                            <span class="chip chip-success">{{ c.saldo_puntos | number }} pts</span>
                          </div>
                          <div class="quote-meta">
                            <span>Estado: {{ c.estado }}</span>
                            <span>Valor equivalente: {{ c.valor_equivalente | currency: 'USD' : 'symbol' : '1.2-2' }}</span>
                            <span>{{ c.permite_redimir ? 'Permite redención' : 'Solo acumulación' }}</span>
                          </div>
                        </div>
                      }
                    </div>
                  }
                </section>

                <section class="panel-box">
                  <h3>Últimas ventas en el ERP</h3>
                  @if (r.ventas_recientes.length === 0) {
                    <p class="muted">No hay ventas registradas para este cliente.</p>
                  } @else {
                    <table class="mini-table">
                      <thead>
                        <tr>
                          <th>Consecutivo</th>
                          <th>Fecha</th>
                          <th>Estado</th>
                          <th class="num">Total</th>
                        </tr>
                      </thead>
                      <tbody>
                        @for (v of r.ventas_recientes; track v.id) {
                          <tr>
                            <td><strong>{{ v.consecutivo }}</strong></td>
                            <td>{{ v.fecha_venta | date: 'shortDate' }}</td>
                            <td><span class="chip">{{ v.estado }}</span></td>
                            <td class="num"><strong>{{ v.total | currency: 'USD' : 'symbol' : '1.2-2' }}</strong></td>
                          </tr>
                        }
                      </tbody>
                    </table>
                  }
                </section>
              }
            }
          </div>
        </aside>
      </div>
    }
  `,
  styles: `
    .erp-backdrop {
      position: fixed;
      inset: 0;
      background: rgba(15, 23, 42, 0.55);
      display: flex;
      justify-content: flex-end;
      z-index: 1200;
    }
    .erp-drawer {
      width: min(820px, 100vw);
      height: 100vh;
      background: var(--bg-surface, #fff);
      color: var(--text-primary, #0f172a);
      display: flex;
      flex-direction: column;
      box-shadow: -12px 0 40px rgba(0, 0, 0, 0.2);
    }
    .drawer-header {
      padding: 1.25rem 1.5rem;
      border-bottom: 1px solid var(--border-color, #e2e8f0);
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 1rem;
      h2 { margin: 0.2rem 0 0.5rem; font-size: 1.25rem; }
    }
    .drawer-kicker {
      font-size: 0.75rem;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--text-secondary, #64748b);
    }
    .drawer-meta { display: flex; flex-wrap: wrap; gap: 0.45rem; }
    .drawer-tabs {
      display: flex;
      gap: 0.25rem;
      padding: 0.5rem 1.5rem 0;
      border-bottom: 1px solid var(--border-color, #e2e8f0);
      overflow-x: auto;
      button {
        padding: 0.65rem 1rem;
        border: none;
        background: transparent;
        color: var(--text-secondary, #64748b);
        font-weight: 600;
        font-size: 0.875rem;
        cursor: pointer;
        border-bottom: 2px solid transparent;
        white-space: nowrap;
        &.active {
          color: var(--accent, #2563eb);
          border-bottom-color: var(--accent, #2563eb);
        }
      }
    }
    .drawer-body {
      flex: 1;
      overflow-y: auto;
      padding: 1.25rem 1.5rem 2rem;
      display: flex;
      flex-direction: column;
      gap: 1rem;
    }
    .panel-box {
      border: 1px solid var(--border-color, #e2e8f0);
      border-radius: 12px;
      padding: 1rem 1.15rem;
      background: var(--bg-surface, #fff);
      h3 { margin: 0 0 0.75rem; font-size: 0.98rem; }
    }
    .success-box {
      border-color: #86efac;
      background: rgba(34, 197, 94, 0.07);
    }
    .panel-title-row {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 0.75rem;
      h3 { margin: 0; }
    }
    .item-form-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 0.75rem;
    }
    .span-2 { grid-column: 1 / -1; }
    .field {
      display: flex;
      flex-direction: column;
      gap: 0.3rem;
      span { font-size: 0.78rem; font-weight: 600; color: var(--text-secondary, #475569); }
      input, select {
        padding: 0.5rem 0.65rem;
        border: 1px solid var(--border-color, #cbd5e1);
        border-radius: 8px;
        background: var(--bg-canvas, #fff);
        color: var(--text-primary, #0f172a);
        font-size: 0.875rem;
      }
    }
    .stock-hint {
      margin-top: 0.6rem;
      font-size: 0.82rem;
      color: var(--text-secondary, #475569);
      &.low { color: #b45309; font-weight: 600; }
    }
    .panel-actions {
      margin-top: 0.85rem;
      display: flex;
      align-items: center;
      gap: 0.75rem;
      flex-wrap: wrap;
    }
    .mini-table-wrap { overflow-x: auto; }
    .mini-table {
      width: 100%;
      border-collapse: collapse;
      font-size: 0.84rem;
      th, td {
        padding: 0.55rem 0.45rem;
        border-bottom: 1px solid var(--border-color, #e2e8f0);
        text-align: left;
      }
      th { color: var(--text-secondary, #64748b); font-weight: 600; font-size: 0.76rem; }
      .num { text-align: right; white-space: nowrap; }
      .sub { font-size: 0.75rem; color: var(--text-secondary, #64748b); }
    }
    .text-warn { color: #b45309; font-weight: 700; }
    .quotes-list { display: flex; flex-direction: column; gap: 0.7rem; }
    .quote-card {
      border: 1px solid var(--border-color, #e2e8f0);
      border-radius: 10px;
      padding: 0.8rem 0.95rem;
      display: flex;
      flex-direction: column;
      gap: 0.5rem;
    }
    .quote-head {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 0.5rem;
      > div { display: flex; align-items: center; gap: 0.45rem; flex-wrap: wrap; }
    }
    .quote-meta {
      display: flex;
      gap: 1rem;
      flex-wrap: wrap;
      font-size: 0.8rem;
      color: var(--text-secondary, #64748b);
    }
    .quote-actions {
      display: flex;
      gap: 0.5rem;
      flex-wrap: wrap;
      align-items: center;
    }
    .mini-select {
      padding: 0.35rem 0.5rem;
      border-radius: 6px;
      border: 1px solid var(--border-color, #cbd5e1);
      font-size: 0.8rem;
      background: var(--bg-canvas, #fff);
      color: var(--text-primary, #0f172a);
    }
    .chip {
      display: inline-flex;
      align-items: center;
      padding: 0.2rem 0.55rem;
      border-radius: 999px;
      font-size: 0.74rem;
      font-weight: 600;
      background: var(--bg-canvas, #f1f5f9);
      color: var(--text-secondary, #334155);
    }
    .chip-info { background: rgba(37, 99, 235, 0.12); color: #1d4ed8; }
    .chip-success { background: rgba(22, 163, 74, 0.14); color: #15803d; }
    .status-pill {
      padding: 0.18rem 0.55rem;
      border-radius: 999px;
      font-size: 0.72rem;
      font-weight: 700;
      background: #e2e8f0;
      color: #334155;
      &[data-estado='ENVIADA'] { background: #dbeafe; color: #1d4ed8; }
      &[data-estado='APROBADA'] { background: #dcfce7; color: #15803d; }
      &[data-estado='RECHAZADA'] { background: #fee2e2; color: #b91c1c; }
      &[data-estado='VENCIDA'] { background: #fef3c7; color: #b45309; }
    }
    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 0.75rem;
    }
    .kpi-card {
      border: 1px solid var(--border-color, #e2e8f0);
      border-radius: 10px;
      padding: 0.85rem;
      display: flex;
      flex-direction: column;
      gap: 0.25rem;
    }
    .kpi-label { font-size: 0.75rem; color: var(--text-secondary, #64748b); font-weight: 600; }
    .kpi-value { font-size: 1.35rem; }
    .kpi-sub { font-size: 0.75rem; color: var(--text-secondary, #64748b); }
    .alert {
      margin: 0.75rem 1.5rem 0;
      padding: 0.65rem 0.9rem;
      border-radius: 8px;
      font-size: 0.85rem;
      &.success { background: #dcfce7; color: #166534; }
      &.error { background: #fee2e2; color: #991b1b; }
    }
    .muted { color: var(--text-secondary, #64748b); font-size: 0.85rem; margin: 0; }
    .btn-primary, .btn-secondary, .btn-icon, .btn-close {
      cursor: pointer;
      border-radius: 8px;
      font-weight: 600;
      font-size: 0.85rem;
      border: 1px solid transparent;
      text-decoration: none;
      display: inline-flex;
      align-items: center;
      justify-content: center;
    }
    .btn-primary {
      background: var(--accent, #2563eb);
      color: #fff;
      padding: 0.5rem 0.95rem;
      &:disabled { opacity: 0.55; cursor: not-allowed; }
      &.small { padding: 0.35rem 0.7rem; font-size: 0.78rem; }
    }
    .btn-secondary {
      background: var(--bg-canvas, #f8fafc);
      color: var(--text-primary, #0f172a);
      border-color: var(--border-color, #cbd5e1);
      padding: 0.5rem 0.9rem;
      &.small { padding: 0.35rem 0.7rem; font-size: 0.78rem; }
    }
    .btn-icon.danger {
      background: transparent;
      color: #dc2626;
      padding: 0.2rem 0.45rem;
      font-size: 1rem;
    }
    .btn-close {
      background: transparent;
      color: var(--text-secondary, #64748b);
      font-size: 1.5rem;
      line-height: 1;
      padding: 0.2rem 0.5rem;
    }
  `,
})
export class OportunidadErpDrawerComponent implements OnChanges {
  private readonly crm = inject(CrmService);
  private readonly inv = inject(InventarioService);

  @Input() oportunidad: Oportunidad | null = null;
  @Input() empresaId = 1;
  @Input() terceros: Tercero[] = [];

  @Output() cerrar = new EventEmitter<void>();
  @Output() oportunidadActualizada = new EventEmitter<void>();

  readonly tab = signal<ErpTab>('items');
  readonly cargandoItems = signal(false);
  readonly cargandoPerfil = signal(false);
  readonly guardando = signal(false);
  readonly mensajeExito = signal<string | null>(null);
  readonly mensajeError = signal<string | null>(null);

  readonly items = signal<OportunidadItem[]>([]);
  readonly catalogoArticulos = signal<CatalogoArticuloERPItem[]>([]);
  readonly cotizaciones = signal<Cotizacion[]>([]);
  readonly sucursales = signal<SucursalOption[]>([]);
  readonly ubicaciones = signal<Ubicacion[]>([]);
  readonly resumenErp = signal<ResumenERPTercero | null>(null);

  // Formulario nuevo ítem
  nuevoItemArticuloId: number | null = null;
  nuevoItemCantidad = 1;
  nuevoItemPrecio = 0;
  nuevoItemDescuento = 0;
  nuevoItemImpuesto = 0;

  // Formulario cotización
  cotFechaValidez = '';
  cotCondiciones = '';
  cotNotas = '';

  // Formulario conversión a venta
  ventaCotizacionId: number | null = null;
  ventaClienteId: number | null = null;
  ventaSucursalId: number | null = null;
  ventaUbicacionId: number | null = null;
  ventaEstado: 'BORRADOR' | 'REGISTRADA' | 'PAGADA' = 'REGISTRADA';
  ventaFecha = new Date().toISOString().slice(0, 10);
  ventaPuntosRedimir = 0;
  ventaObservaciones = '';

  readonly totalItems = computed(() => this.items().reduce((acc, it) => acc + it.total, 0));
  readonly articuloSeleccionado = computed(() =>
    this.catalogoArticulos().find((a) => a.id === Number(this.nuevoItemArticuloId)) ?? null,
  );

  ngOnChanges(changes: SimpleChanges): void {
    if (changes['oportunidad'] && this.oportunidad) {
      this.tab.set('items');
      this.mensajeError.set(null);
      this.mensajeExito.set(null);
      this.ventaCotizacionId = null;
      this.ventaClienteId = this.oportunidad.tercero_id;
      this.ventaSucursalId = this.oportunidad.sucursal_id;
      this.ventaPuntosRedimir = 0;
      this.ventaObservaciones = '';
      this.cargarTodo();
    }
  }

  private cargarTodo(): void {
    if (!this.oportunidad) return;
    const op = this.oportunidad;
    this.cargandoItems.set(true);

    forkJoin({
      items: this.crm.listarOportunidadItems(op.id).pipe(catchError(() => of([] as OportunidadItem[]))),
      catalogo: this.crm
        .listarCatalogoArticulosERP(this.empresaId, {
          lista_precio_id: op.lista_precio_id,
          sucursal_id: op.sucursal_id,
          limit: 100,
        })
        .pipe(catchError(() => of([] as CatalogoArticuloERPItem[]))),
      cotizaciones: this.crm
        .listarCotizacionesOportunidad(op.id)
        .pipe(catchError(() => of([] as Cotizacion[]))),
      sucursales: this.inv.listarSucursales().pipe(catchError(() => of([] as SucursalOption[]))),
      ubicaciones: this.inv.listarUbicaciones(true).pipe(catchError(() => of([] as Ubicacion[]))),
    }).subscribe(({ items, catalogo, cotizaciones, sucursales, ubicaciones }) => {
      this.items.set(items);
      this.catalogoArticulos.set(catalogo);
      this.cotizaciones.set(cotizaciones);
      this.sucursales.set(sucursales);
      this.ubicaciones.set(ubicaciones);
      this.cargandoItems.set(false);
    });

    if (op.tercero_id) {
      this.cargarPerfil360(op.tercero_id);
    } else {
      this.resumenErp.set(null);
    }
  }

  seleccionarPerfil(): void {
    this.tab.set('perfil');
    if (this.oportunidad?.tercero_id && !this.resumenErp()) {
      this.cargarPerfil360(this.oportunidad.tercero_id);
    }
  }

  private cargarPerfil360(terceroId: number): void {
    this.cargandoPerfil.set(true);
    this.crm.obtenerResumenERPTercero(this.empresaId, terceroId).subscribe({
      next: (r) => {
        this.resumenErp.set(r);
        this.cargandoPerfil.set(false);
      },
      error: () => {
        this.resumenErp.set(null);
        this.cargandoPerfil.set(false);
      },
    });
  }

  onSeleccionarArticulo(artId: number | null): void {
    const art = this.catalogoArticulos().find((a) => a.id === Number(artId));
    if (art) {
      this.nuevoItemPrecio = art.precio_sugerido;
      this.nuevoItemImpuesto = art.impuesto_pct;
    }
  }

  agregarItem(): void {
    if (!this.oportunidad || !this.nuevoItemArticuloId) return;
    this.guardando.set(true);
    this.mensajeError.set(null);

    this.crm
      .agregarOportunidadItem(this.oportunidad.id, {
        articulo_id: Number(this.nuevoItemArticuloId),
        lista_precio_id: this.oportunidad.lista_precio_id,
        cantidad: Number(this.nuevoItemCantidad),
        precio_unitario: Number(this.nuevoItemPrecio),
        descuento_pct: Number(this.nuevoItemDescuento),
        impuesto_pct: Number(this.nuevoItemImpuesto),
      })
      .subscribe({
        next: (item) => {
          this.items.update((list) => [...list, item]);
          this.nuevoItemArticuloId = null;
          this.nuevoItemCantidad = 1;
          this.nuevoItemPrecio = 0;
          this.nuevoItemDescuento = 0;
          this.nuevoItemImpuesto = 0;
          this.guardando.set(false);
          this.mostrarExito('Producto agregado y valor estimado actualizado.');
          this.oportunidadActualizada.emit();
        },
        error: (err: HttpErrorResponse) => {
          this.guardando.set(false);
          this.mensajeError.set(this.extraerError(err, 'No se pudo agregar el producto.'));
        },
      });
  }

  eliminarItem(itemId: number): void {
    if (!this.oportunidad) return;
    this.crm.eliminarOportunidadItem(this.oportunidad.id, itemId).subscribe({
      next: () => {
        this.items.update((list) => list.filter((x) => x.id !== itemId));
        this.mostrarExito('Producto eliminado.');
        this.oportunidadActualizada.emit();
      },
      error: (err: HttpErrorResponse) => {
        this.mensajeError.set(this.extraerError(err, 'No se pudo eliminar el producto.'));
      },
    });
  }

  generarCotizacion(): void {
    if (!this.oportunidad) return;
    this.guardando.set(true);
    this.mensajeError.set(null);

    this.crm
      .crearCotizacion(this.oportunidad.id, {
        fecha_validez: this.cotFechaValidez || undefined,
        condiciones_comerciales: this.cotCondiciones || undefined,
        notas: this.cotNotas || undefined,
      })
      .subscribe({
        next: (cot) => {
          this.cotizaciones.update((list) => [cot, ...list]);
          this.cotCondiciones = '';
          this.cotNotas = '';
          this.guardando.set(false);
          this.mostrarExito(`Cotización ${cot.consecutivo} (v${cot.version}) generada.`);
        },
        error: (err: HttpErrorResponse) => {
          this.guardando.set(false);
          this.mensajeError.set(this.extraerError(err, 'No se pudo generar la cotización.'));
        },
      });
  }

  cambiarEstadoCotizacion(cot: Cotizacion, estado: EstadoCotizacion): void {
    this.crm.cambiarEstadoCotizacion(cot.id, estado).subscribe({
      next: (upd) => {
        this.cotizaciones.update((list) => list.map((c) => (c.id === upd.id ? upd : c)));
        this.mostrarExito(`Cotización ${upd.consecutivo} marcada como ${upd.estado}.`);
      },
      error: (err: HttpErrorResponse) => {
        this.mensajeError.set(this.extraerError(err, 'No se pudo actualizar el estado.'));
      },
    });
  }

  nuevaVersionCotizacion(cot: Cotizacion): void {
    this.guardando.set(true);
    this.crm.nuevaVersionCotizacion(cot.id).subscribe({
      next: (nueva) => {
        this.cotizaciones.update((list) => [nueva, ...list]);
        this.guardando.set(false);
        this.mostrarExito(`Nueva versión ${nueva.consecutivo} (v${nueva.version}) creada.`);
      },
      error: (err: HttpErrorResponse) => {
        this.guardando.set(false);
        this.mensajeError.set(this.extraerError(err, 'No se pudo clonar la cotización.'));
      },
    });
  }

  prepararVentaDesdeCotizacion(cot: Cotizacion): void {
    this.ventaCotizacionId = cot.id;
    this.tab.set('venta');
  }

  convertirAVenta(): void {
    if (!this.oportunidad) return;
    this.guardando.set(true);
    this.mensajeError.set(null);

    this.crm
      .convertirOportunidadAVenta(this.oportunidad.id, {
        cotizacion_id: this.ventaCotizacionId,
        cliente_id: this.ventaClienteId,
        sucursal_id: this.ventaSucursalId,
        ubicacion_id: this.ventaUbicacionId,
        estado: this.ventaEstado,
        fecha_venta: this.ventaFecha,
        puntos_redimir: this.ventaPuntosRedimir > 0 ? Number(this.ventaPuntosRedimir) : undefined,
        observaciones: this.ventaObservaciones || undefined,
      })
      .subscribe({
        next: (res) => {
          this.oportunidad = res.oportunidad;
          this.guardando.set(false);
          this.mostrarExito(`Venta ${res.venta.consecutivo} creada correctamente.`);
          this.oportunidadActualizada.emit();
        },
        error: (err: HttpErrorResponse) => {
          this.guardando.set(false);
          this.mensajeError.set(this.extraerError(err, 'No se pudo convertir la oportunidad en venta.'));
        },
      });
  }

  imprimirCotizacion(cot: Cotizacion): void {
    const win = window.open('', '_blank', 'width=900,height=700');
    if (!win) return;
    const filas = (cot.detalles ?? [])
      .map(
        (d) => `
        <tr>
          <td>${d.articulo_codigo ?? ''}</td>
          <td>${d.articulo_nombre ?? ''}</td>
          <td style="text-align:right">${d.cantidad}</td>
          <td style="text-align:right">$${d.precio_unitario.toFixed(2)}</td>
          <td style="text-align:right">${d.descuento_pct}%</td>
          <td style="text-align:right">${d.impuesto_pct}%</td>
          <td style="text-align:right"><strong>$${d.total.toFixed(2)}</strong></td>
        </tr>`,
      )
      .join('');
    win.document.write(`
      <!doctype html>
      <html>
      <head>
        <meta charset="utf-8" />
        <title>Cotización ${cot.consecutivo} v${cot.version}</title>
        <style>
          body { font-family: system-ui, -apple-system, sans-serif; color: #0f172a; padding: 32px; }
          h1 { margin: 0 0 4px; font-size: 22px; }
          .meta { color: #475569; font-size: 13px; margin-bottom: 20px; }
          table { width: 100%; border-collapse: collapse; margin-top: 16px; font-size: 13px; }
          th, td { border-bottom: 1px solid #e2e8f0; padding: 8px 6px; text-align: left; }
          th { background: #f8fafc; font-weight: 600; }
          .totals { margin-top: 20px; margin-left: auto; width: 280px; font-size: 14px; }
          .totals div { display: flex; justify-content: space-between; padding: 4px 0; }
          .totals .grand { font-size: 16px; font-weight: 700; border-top: 2px solid #0f172a; padding-top: 8px; }
          .notes { margin-top: 24px; font-size: 13px; color: #334155; }
        </style>
      </head>
      <body>
        <h1>Cotización ${cot.consecutivo} (v${cot.version})</h1>
        <div class="meta">
          Oportunidad: <strong>${this.oportunidad?.titulo ?? ''}</strong> ·
          Cliente: <strong>${cot.tercero_nombre || this.oportunidad?.nombre_cliente || '—'}</strong><br/>
          Emisión: ${cot.fecha_emision} · Validez: ${cot.fecha_validez ?? '—'} · Estado: ${cot.estado}
        </div>
        <table>
          <thead>
            <tr>
              <th>Código</th><th>Artículo</th><th style="text-align:right">Cant.</th>
              <th style="text-align:right">Precio</th><th style="text-align:right">Desc.</th>
              <th style="text-align:right">IVA</th><th style="text-align:right">Total</th>
            </tr>
          </thead>
          <tbody>${filas}</tbody>
        </table>
        <div class="totals">
          <div><span>Subtotal:</span><span>$${cot.subtotal.toFixed(2)}</span></div>
          <div><span>Descuento:</span><span>-$${cot.total_descuento.toFixed(2)}</span></div>
          <div><span>Impuestos:</span><span>$${cot.total_impuesto.toFixed(2)}</span></div>
          <div class="grand"><span>Total:</span><span>$${cot.total.toFixed(2)}</span></div>
        </div>
        ${cot.condiciones_comerciales ? `<div class="notes"><strong>Condiciones comerciales:</strong><br/>${cot.condiciones_comerciales}</div>` : ''}
        ${cot.notas ? `<div class="notes"><strong>Notas:</strong><br/>${cot.notas}</div>` : ''}
        <script>window.onload = () => window.print();</script>
      </body>
      </html>
    `);
    win.document.close();
  }

  private mostrarExito(msg: string): void {
    this.mensajeExito.set(msg);
    setTimeout(() => {
      if (this.mensajeExito() === msg) this.mensajeExito.set(null);
    }, 4500);
  }

  private extraerError(err: HttpErrorResponse, fallback: string): string {
    const body = err.error as ApiErrorBody | null;
    if (body?.error?.message) return body.error.message;
    return fallback;
  }
}
