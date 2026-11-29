import { CommonModule } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, OnInit, inject, signal } from '@angular/core';
import { FormBuilder, FormsModule, ReactiveFormsModule, Validators } from '@angular/forms';
import { forkJoin } from 'rxjs';

import { BackofficeApiService } from '../../core/backoffice-api.service';
import { ConciliacionBO, MonedaBO, PlanSistemaBO, ReglaPlanBO } from '../../core/platform-auth.models';

@Component({
  selector: 'bo-planes',
  standalone: true,
  imports: [CommonModule, FormsModule, ReactiveFormsModule],
  template: `
    <header class="page-header">
      <div>
        <h1>Planes del sistema</h1>
        <p class="subtitle">
          Administra el plan global <strong>Lealtad Tesserak</strong> y todos los planes del sistema, sus reglas y conciliación.
        </p>
      </div>
      <div class="header-actions">
        <button type="button" class="btn-secondary" (click)="cargar()">Actualizar</button>
        <button type="button" class="btn-primary" (click)="abrirCrearPlan()">+ Nuevo plan global</button>
      </div>
    </header>

    @if (exito(); as msg) {
      <div class="alert success">{{ msg }}</div>
    }
    @if (error(); as err) {
      <div class="alert error">{{ err }}</div>
    }

    <section class="panel">
      <div class="panel-header">
        <h2>Planes de lealtad ({{ planes().length }})</h2>
      </div>
      @if (loading()) {
        <div class="empty-box">Cargando planes...</div>
      } @else {
        <div class="table-wrapper">
          <table class="data-table">
            <thead>
              <tr>
                <th>Plan</th>
                <th>Alcance</th>
                <th>Valor punto</th>
                <th>Vencimiento</th>
                <th>Empresas</th>
                <th>Estado</th>
                <th class="actions-col">Acciones</th>
              </tr>
            </thead>
            <tbody>
              @for (p of planes(); track p.id) {
                <tr>
                  <td>
                    <strong>{{ p.nombre }}</strong>
                    <div>
                      <span class="code-pill">{{ p.codigo }}</span>
                      @if (p.es_sistema) {
                        <span class="badge info">Sistema</span>
                      }
                    </div>
                  </td>
                  <td><span class="badge global">{{ p.alcance }}</span></td>
                  <td class="nowrap">
                    {{ p.moneda_simbolo || '$' }} {{ p.valor_punto_redencion | number: '1.2-4' }} {{ p.moneda_codigo }}
                  </td>
                  <td>{{ p.dias_vencimiento ? p.dias_vencimiento + ' días' : 'Sin vencimiento' }}</td>
                  <td>{{ p.empresas_adheridas_count }}</td>
                  <td>
                    <span class="badge" [class.active]="p.estado === 'ACTIVO'" [class.inactive]="p.estado !== 'ACTIVO'">
                      {{ p.estado }}
                    </span>
                  </td>
                  <td class="actions-col">
                    <div class="row-actions">
                      <button type="button" class="btn-icon" (click)="abrirReglas(p)">Reglas</button>
                      <button type="button" class="btn-icon" (click)="abrirConciliacion(p)">Conciliación</button>
                      <button type="button" class="btn-icon" (click)="abrirEditarPlan(p)">Editar</button>
                      @if (p.puede_eliminar) {
                        <button type="button" class="btn-icon danger" (click)="eliminarPlan(p)">Eliminar</button>
                      }
                    </div>
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      }
    </section>

    <!-- Modal Plan -->
    @if (modalPlan()) {
      <div class="modal-backdrop" (click)="modalPlan.set(false)">
        <div class="modal-card" (click)="$event.stopPropagation()">
          <div class="modal-header">
            <h3>{{ planEditando() ? 'Editar plan del sistema' : 'Nuevo plan global' }}</h3>
            <button type="button" class="close-btn" (click)="modalPlan.set(false)">×</button>
          </div>
          <form class="modal-form" [formGroup]="planForm" (ngSubmit)="guardarPlan()" novalidate>
            @if (modalError(); as err) {
              <div class="alert error">{{ err }}</div>
            }
            <div class="form-grid">
              <label class="field">
                <span>Código *</span>
                <input type="text" formControlName="codigo" />
              </label>
              <label class="field">
                <span>Nombre *</span>
                <input type="text" formControlName="nombre" />
              </label>
              <label class="field">
                <span>Moneda *</span>
                <select formControlName="moneda_referencia_id">
                  @for (m of monedas(); track m.id) {
                    <option [ngValue]="m.id">{{ m.codigo_iso }} ({{ m.simbolo }})</option>
                  }
                </select>
              </label>
              <label class="field">
                <span>Valor por punto *</span>
                <input type="number" step="any" formControlName="valor_punto_redencion" />
              </label>
              <label class="field">
                <span>Días de vencimiento</span>
                <input type="number" formControlName="dias_vencimiento" />
              </label>
              <label class="field">
                <span>Estado *</span>
                <select formControlName="estado">
                  <option value="ACTIVO">ACTIVO</option>
                  <option value="PAUSADO">PAUSADO</option>
                  <option value="INACTIVO">INACTIVO</option>
                </select>
              </label>
              <label class="field full">
                <span>Descripción</span>
                <textarea rows="2" formControlName="descripcion"></textarea>
              </label>
            </div>
            <div class="modal-footer">
              <button type="button" class="btn-secondary" (click)="modalPlan.set(false)">Cancelar</button>
              <button type="submit" class="btn-primary" [disabled]="saving()">Guardar</button>
            </div>
          </form>
        </div>
      </div>
    }

    <!-- Modal Reglas -->
    @if (planReglas(); as p) {
      <div class="modal-backdrop" (click)="planReglas.set(null)">
        <div class="modal-card modal-lg" (click)="$event.stopPropagation()">
          <div class="modal-header">
            <h3>Reglas de acumulación — {{ p.nombre }}</h3>
            <button type="button" class="close-btn" (click)="planReglas.set(null)">×</button>
          </div>
          <div class="modal-body">
            <form class="form-grid" [formGroup]="reglaForm" (ngSubmit)="crearRegla()" style="margin-bottom: 1rem;">
              <label class="field">
                <span>Nombre de regla global *</span>
                <input type="text" formControlName="nombre" placeholder="Ej: 1 pt por cada $1.000" />
              </label>
              <label class="field">
                <span>Tipo</span>
                <select formControlName="tipo_regla">
                  <option value="POR_MONTO">Por monto</option>
                  <option value="BONO_FIJO">Bono fijo</option>
                  <option value="MULTIPLICADOR">Multiplicador</option>
                </select>
              </label>
              <label class="field">
                <span>Puntos / Factor *</span>
                <input type="number" step="any" formControlName="puntos_por_monto" />
              </label>
              <label class="field">
                <span>Monto base *</span>
                <input type="number" step="any" formControlName="monto_base" />
              </label>
              <div class="field full" style="align-items: flex-end;">
                <button type="submit" class="btn-primary" [disabled]="saving()">+ Agregar regla global</button>
              </div>
            </form>

            <div class="table-wrapper">
              <table class="data-table">
                <thead>
                  <tr>
                    <th>Nombre</th>
                    <th>Ámbito</th>
                    <th>Tipo</th>
                    <th>Fórmula</th>
                    <th>Prioridad</th>
                    <th class="actions-col">Acción</th>
                  </tr>
                </thead>
                <tbody>
                  @for (r of reglas(); track r.id) {
                    <tr>
                      <td><strong>{{ r.nombre }}</strong></td>
                      <td>{{ r.es_global ? 'Global del plan' : r.empresa_nombre }}</td>
                      <td>{{ r.tipo_regla }}</td>
                      <td>{{ r.puntos_por_monto }} / {{ r.monto_base }}</td>
                      <td>{{ r.prioridad }}</td>
                      <td class="actions-col">
                        <button type="button" class="btn-icon danger" (click)="eliminarRegla(p.id, r.id)">Eliminar</button>
                      </td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
          </div>
          <div class="modal-footer">
            <button type="button" class="btn-secondary" (click)="planReglas.set(null)">Cerrar</button>
          </div>
        </div>
      </div>
    }

    <!-- Modal Conciliación -->
    @if (conciliacion(); as rep) {
      <div class="modal-backdrop" (click)="conciliacion.set(null)">
        <div class="modal-card modal-lg" (click)="$event.stopPropagation()">
          <div class="modal-header">
            <h3>Conciliación — {{ rep.programa_nombre }}</h3>
            <button type="button" class="close-btn" (click)="conciliacion.set(null)">×</button>
          </div>
          <div class="modal-body">
            <p class="subtitle" style="margin-bottom: 1rem;">
              Emitidos: <strong>{{ rep.total_emitidos | number }} pts</strong> ·
              Redimidos: <strong>{{ rep.total_redimidos | number }} pts</strong> ·
              Vencidos: <strong>{{ rep.total_vencidos | number }} pts</strong>
            </p>
            @if (rep.empresas.length === 0) {
              <div class="empty-box">Sin movimientos registrados aún.</div>
            } @else {
              <div class="table-wrapper">
                <table class="data-table">
                  <thead>
                    <tr>
                      <th>Empresa</th>
                      <th>Emitidos</th>
                      <th>Redimidos</th>
                      <th>Balance neto</th>
                      <th>Valor neto</th>
                    </tr>
                  </thead>
                  <tbody>
                    @for (e of rep.empresas; track e.empresa_id) {
                      <tr>
                        <td><strong>{{ e.empresa_nombre }}</strong></td>
                        <td>+{{ e.puntos_emitidos | number }} pts</td>
                        <td>-{{ e.puntos_redimidos | number }} pts</td>
                        <td><strong>{{ e.balance_neto_puntos | number }} pts</strong></td>
                        <td>{{ rep.moneda_simbolo || '$' }} {{ e.valor_neto | number: '1.0-2' }} {{ rep.moneda_codigo }}</td>
                      </tr>
                    }
                  </tbody>
                </table>
              </div>
            }
          </div>
          <div class="modal-footer">
            <button type="button" class="btn-secondary" (click)="conciliacion.set(null)">Cerrar</button>
          </div>
        </div>
      </div>
    }
  `,
})
export class BackofficePlanesComponent implements OnInit {
  private readonly api = inject(BackofficeApiService);
  private readonly fb = inject(FormBuilder);

  readonly loading = signal(true);
  readonly saving = signal(false);
  readonly error = signal<string | null>(null);
  readonly exito = signal<string | null>(null);
  readonly modalError = signal<string | null>(null);

  readonly planes = signal<PlanSistemaBO[]>([]);
  readonly monedas = signal<MonedaBO[]>([]);
  readonly modalPlan = signal(false);
  readonly planEditando = signal<PlanSistemaBO | null>(null);

  readonly planForm = this.fb.nonNullable.group({
    codigo: ['', [Validators.required]],
    nombre: ['', [Validators.required]],
    descripcion: [''],
    moneda_referencia_id: [1, [Validators.required, Validators.min(1)]],
    valor_punto_redencion: [1, [Validators.required, Validators.min(0.0001)]],
    dias_vencimiento: [365 as number | null],
    estado: ['ACTIVO'],
  });

  readonly planReglas = signal<PlanSistemaBO | null>(null);
  readonly reglas = signal<ReglaPlanBO[]>([]);
  readonly reglaForm = this.fb.nonNullable.group({
    nombre: ['', [Validators.required]],
    tipo_regla: ['POR_MONTO'],
    puntos_por_monto: [1, [Validators.required, Validators.min(0.0001)]],
    monto_base: [1000, [Validators.required, Validators.min(0.0001)]],
  });

  readonly conciliacion = signal<ConciliacionBO | null>(null);

  ngOnInit(): void {
    forkJoin({
      planes: this.api.listarPlanes(),
      monedas: this.api.listarMonedas(),
    }).subscribe({
      next: ({ planes, monedas }) => {
        this.planes.set(planes);
        this.monedas.set(monedas);
        this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
  }

  cargar(): void {
    this.loading.set(true);
    this.api.listarPlanes().subscribe({
      next: (rows) => {
        this.planes.set(rows);
        this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
  }

  abrirCrearPlan(): void {
    this.planEditando.set(null);
    this.modalError.set(null);
    this.planForm.reset({
      codigo: '',
      nombre: '',
      descripcion: '',
      moneda_referencia_id: this.monedas()[0]?.id ?? 1,
      valor_punto_redencion: 1,
      dias_vencimiento: 365,
      estado: 'ACTIVO',
    });
    this.planForm.controls.codigo.enable();
    this.modalPlan.set(true);
  }

  abrirEditarPlan(p: PlanSistemaBO): void {
    this.planEditando.set(p);
    this.modalError.set(null);
    this.planForm.reset({
      codigo: p.codigo,
      nombre: p.nombre,
      descripcion: p.descripcion ?? '',
      moneda_referencia_id: p.moneda_referencia_id,
      valor_punto_redencion: p.valor_punto_redencion,
      dias_vencimiento: p.dias_vencimiento ?? null,
      estado: p.estado,
    });
    if (p.es_sistema) this.planForm.controls.codigo.disable();
    else this.planForm.controls.codigo.enable();
    this.modalPlan.set(true);
  }

  guardarPlan(): void {
    if (this.planForm.invalid) return;
    const raw = this.planForm.getRawValue();
    const edit = this.planEditando();
    this.saving.set(true);
    this.modalError.set(null);

    const req$ = edit
      ? this.api.actualizarPlan(edit.id, {
          nombre: raw.nombre.trim(),
          descripcion: raw.descripcion.trim(),
          moneda_referencia_id: Number(raw.moneda_referencia_id),
          valor_punto_redencion: Number(raw.valor_punto_redencion),
          dias_vencimiento: raw.dias_vencimiento ? Number(raw.dias_vencimiento) : null,
          limpiar_dias_vencimiento: !raw.dias_vencimiento,
          estado: raw.estado,
        })
      : this.api.crearPlan({
          codigo: raw.codigo.trim().toUpperCase(),
          nombre: raw.nombre.trim(),
          descripcion: raw.descripcion.trim() || null,
          alcance: 'GLOBAL',
          moneda_referencia_id: Number(raw.moneda_referencia_id),
          valor_punto_redencion: Number(raw.valor_punto_redencion),
          dias_vencimiento: raw.dias_vencimiento ? Number(raw.dias_vencimiento) : null,
          estado: raw.estado,
        });

    req$.subscribe({
      next: () => {
        this.saving.set(false);
        this.modalPlan.set(false);
        this.exito.set(edit ? 'Plan actualizado correctamente.' : 'Plan global creado correctamente.');
        this.cargar();
      },
      error: (e: HttpErrorResponse) => {
        this.saving.set(false);
        const body = e.error as { error?: { message?: string } } | null;
        this.modalError.set(body?.error?.message ?? 'No se pudo guardar el plan.');
      },
    });
  }

  eliminarPlan(p: PlanSistemaBO): void {
    if (!window.confirm(`¿Eliminar el plan "${p.nombre}"?`)) return;
    this.api.eliminarPlan(p.id).subscribe({
      next: () => {
        this.exito.set(`Plan "${p.nombre}" eliminado.`);
        this.cargar();
      },
    });
  }

  abrirReglas(p: PlanSistemaBO): void {
    this.planReglas.set(p);
    this.api.listarReglasPlan(p.id).subscribe((rows) => this.reglas.set(rows));
  }

  crearRegla(): void {
    const p = this.planReglas();
    if (!p || this.reglaForm.invalid) return;
    const raw = this.reglaForm.getRawValue();
    this.saving.set(true);
    this.api
      .crearReglaPlan(p.id, {
        nombre: raw.nombre.trim(),
        es_global: true,
        tipo_regla: raw.tipo_regla,
        puntos_por_monto: Number(raw.puntos_por_monto),
        monto_base: Number(raw.monto_base),
      })
      .subscribe({
        next: () => {
          this.saving.set(false);
          this.reglaForm.reset({ nombre: '', tipo_regla: 'POR_MONTO', puntos_por_monto: 1, monto_base: 1000 });
          this.api.listarReglasPlan(p.id).subscribe((rows) => this.reglas.set(rows));
        },
        error: () => this.saving.set(false),
      });
  }

  eliminarRegla(planId: number, reglaId: number): void {
    this.api.eliminarReglaPlan(planId, reglaId).subscribe(() => {
      this.api.listarReglasPlan(planId).subscribe((rows) => this.reglas.set(rows));
    });
  }

  abrirConciliacion(p: PlanSistemaBO): void {
    this.api.obtenerConciliacion(p.id).subscribe((rep) => this.conciliacion.set(rep));
  }
}
