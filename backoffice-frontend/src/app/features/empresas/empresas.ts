import { CommonModule } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, OnInit, inject, signal } from '@angular/core';
import { FormBuilder, FormsModule, ReactiveFormsModule, Validators } from '@angular/forms';
import { forkJoin } from 'rxjs';

import { BackofficeApiService } from '../../core/backoffice-api.service';
import { EmpresaBO, ModuloCatalogo, ModuloEmpresaBO } from '../../core/platform-auth.models';

@Component({
  selector: 'bo-empresas',
  standalone: true,
  imports: [CommonModule, FormsModule, ReactiveFormsModule],
  template: `
    <header class="page-header">
      <div>
        <h1>Empresas y módulos</h1>
        <p class="subtitle">Crea empresas con onboarding completo y activa o desactiva módulos por tenant.</p>
      </div>
      <div class="header-actions">
        <button type="button" class="btn-secondary" (click)="cargar()" [disabled]="loading()">Actualizar</button>
        <button type="button" class="btn-primary" (click)="abrirCrear()">+ Nueva empresa</button>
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
        <div>
          <h2>Empresas registradas ({{ empresas().length }})</h2>
        </div>
        <div class="header-actions">
          <input
            type="search"
            placeholder="Buscar por nombre o NIT..."
            [ngModel]="filtro()"
            (ngModelChange)="filtro.set($event)"
            (keyup.enter)="cargar()"
            style="padding: 0.45rem 0.7rem; border-radius: 8px; border: 1px solid var(--bo-border);"
          />
          <button type="button" class="btn-secondary" (click)="cargar()">Buscar</button>
        </div>
      </div>

      @if (loading()) {
        <div class="empty-box">Cargando empresas...</div>
      } @else if (empresas().length === 0) {
        <div class="empty-box">No se encontraron empresas.</div>
      } @else {
        <div class="table-wrapper">
          <table class="data-table">
            <thead>
              <tr>
                <th>Empresa</th>
                <th>NIT / ID</th>
                <th>Sucursales</th>
                <th>Usuarios</th>
                <th>Módulos activos</th>
                <th>Estado</th>
                <th class="actions-col">Acciones</th>
              </tr>
            </thead>
            <tbody>
              @for (e of empresas(); track e.id) {
                <tr>
                  <td>
                    <strong>{{ e.razon_social }}</strong>
                    @if (e.email) {
                      <div><small class="subtitle">{{ e.email }}</small></div>
                    }
                  </td>
                  <td><span class="code-pill">{{ e.identificador_fiscal }}</span></td>
                  <td>{{ e.total_sucursales }}</td>
                  <td>{{ e.total_usuarios }}</td>
                  <td>
                    <div class="mod-pills-cell">
                      @if (e.modulos && e.modulos.length > 0) {
                        @for (m of e.modulos; track m.modulo_id) {
                          <span
                            class="mod-pill"
                            [class.mod-on]="m.activo"
                            [class.mod-off]="!m.activo"
                            [title]="m.nombre + ': ' + (m.activo ? 'Activo' : 'Inactivo')"
                          >
                            {{ m.nombre }}
                          </span>
                        }
                      } @else {
                        <span class="badge info">{{ e.modulos_activos_count }} activos</span>
                      }
                    </div>
                  </td>
                  <td>
                    <span class="badge" [class.active]="e.activo" [class.inactive]="!e.activo">
                      {{ e.activo ? 'Activa' : 'Suspendida' }}
                    </span>
                  </td>
                  <td class="actions-col">
                    <div class="row-actions">
                      <button type="button" class="btn-icon" (click)="abrirModulos(e)">Módulos</button>
                      <button type="button" class="btn-icon" (click)="toggleEstado(e)">
                        {{ e.activo ? 'Suspender' : 'Activar' }}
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

    <!-- Modal Crear Empresa (Onboarding) -->
    @if (modalCrear()) {
      <div class="modal-backdrop" (click)="modalCrear.set(false)">
        <div class="modal-card modal-lg" (click)="$event.stopPropagation()">
          <div class="modal-header">
            <div>
              <h3>Nueva empresa (Onboarding completo)</h3>
              <p class="subtitle">
                Crea la empresa, sucursal inicial, bodega por defecto, Consumidor Final, módulos y usuario administrador.
              </p>
            </div>
            <button type="button" class="close-btn" (click)="modalCrear.set(false)">×</button>
          </div>

          <form class="modal-form" [formGroup]="crearForm" (ngSubmit)="guardarEmpresa()" novalidate>
            @if (modalError(); as err) {
              <div class="alert error">{{ err }}</div>
            }

            <div class="form-grid">
              <label class="field">
                <span>Nombre legal *</span>
                <input type="text" formControlName="nombre_legal" />
              </label>
              <label class="field">
                <span>Razón social *</span>
                <input type="text" formControlName="razon_social" />
              </label>
              <label class="field">
                <span>NIT / Identificador fiscal *</span>
                <input type="text" formControlName="identificador_fiscal" />
              </label>
              <label class="field">
                <span>Sucursal principal</span>
                <input type="text" formControlName="nombre_sucursal" placeholder="Sede principal" />
              </label>
              <label class="field">
                <span>Correo de empresa</span>
                <input type="email" formControlName="email" />
              </label>
              <label class="field">
                <span>Dirección</span>
                <input type="text" formControlName="direccion" />
              </label>
            </div>

            <div class="section-box">
              <label style="display: flex; align-items: center; gap: 0.5rem; font-weight: 700; font-size: 0.86rem;">
                <input type="checkbox" formControlName="crear_admin" />
                <span>Crear usuario ADMINISTRADOR inicial para la empresa</span>
              </label>
              @if (crearForm.controls.crear_admin.value) {
                <div class="form-grid" style="margin-top: 0.75rem;">
                  <label class="field">
                    <span>Usuario *</span>
                    <input type="text" formControlName="admin_username" placeholder="Ej: admin_empresa" />
                  </label>
                  <label class="field">
                    <span>Correo *</span>
                    <input type="email" formControlName="admin_email" />
                  </label>
                  <label class="field">
                    <span>Nombres *</span>
                    <input type="text" formControlName="admin_nombres" />
                  </label>
                  <label class="field">
                    <span>Apellidos *</span>
                    <input type="text" formControlName="admin_apellidos" />
                  </label>
                  <label class="field full">
                    <span>Contraseña inicial (mín. 6 caracteres) *</span>
                    <input type="password" formControlName="admin_password" />
                  </label>
                </div>
              }
            </div>

            <div class="section-box">
              <strong style="font-size: 0.86rem;">Módulos activos iniciales</strong>
              <div class="mod-grid">
                @for (m of catalogoModulos(); track m.id) {
                  <label class="mod-chip">
                    <input
                      type="checkbox"
                      [checked]="modulosSeleccionados().has(m.id)"
                      (change)="toggleModuloInicial(m.id, $any($event.target).checked)"
                    />
                    <span>{{ m.nombre }}</span>
                  </label>
                }
              </div>
            </div>

            <div class="modal-footer">
              <button type="button" class="btn-secondary" (click)="modalCrear.set(false)">Cancelar</button>
              <button type="submit" class="btn-primary" [disabled]="saving()">
                {{ saving() ? 'Creando...' : 'Crear empresa' }}
              </button>
            </div>
          </form>
        </div>
      </div>
    }

    <!-- Modal Módulos de Empresa -->
    @if (empresaModulos(); as emp) {
      <div class="modal-backdrop" (click)="empresaModulos.set(null)">
        <div class="modal-card" (click)="$event.stopPropagation()">
          <div class="modal-header">
            <div>
              <h3>Módulos — {{ emp.razon_social }}</h3>
              <p class="subtitle">Activa o desactiva los módulos disponibles para esta empresa en tesserak.com.</p>
            </div>
            <button type="button" class="close-btn" (click)="empresaModulos.set(null)">×</button>
          </div>

          <div class="modal-body">
            @if (modalError(); as err) {
              <div class="alert error">{{ err }}</div>
            }
            @if (loadingModulos()) {
              <div class="empty-box">Cargando módulos...</div>
            } @else {
              <div class="mod-list">
                @for (m of modulosDeEmpresa(); track m.modulo_id) {
                  <label class="mod-row">
                    <div>
                      <strong>{{ m.nombre }}</strong> <span class="code-pill">{{ m.codigo }}</span>
                      @if (m.descripcion) {
                        <div class="subtitle">{{ m.descripcion }}</div>
                      }
                    </div>
                    <input
                      type="checkbox"
                      [checked]="m.activo"
                      (change)="m.activo = $any($event.target).checked"
                    />
                  </label>
                }
              </div>
            }
          </div>

          <div class="modal-footer">
            <button type="button" class="btn-secondary" (click)="empresaModulos.set(null)">Cancelar</button>
            <button type="button" class="btn-primary" (click)="guardarModulos()" [disabled]="saving()">
              {{ saving() ? 'Guardando...' : 'Guardar módulos' }}
            </button>
          </div>
        </div>
      </div>
    }
  `,
  styles: [
    `
      .mod-pills-cell {
        display: flex;
        flex-wrap: wrap;
        gap: 0.3rem;
        max-width: 320px;
      }
      .mod-pill {
        display: inline-flex;
        align-items: center;
        padding: 0.16rem 0.5rem;
        border-radius: 999px;
        font-size: 0.72rem;
        font-weight: 600;
        white-space: nowrap;
      }
      .mod-pill.mod-on {
        background: #dcfce7;
        color: #166534;
        border: 1px solid #bbf7d0;
      }
      .mod-pill.mod-off {
        background: #f1f5f9;
        color: #94a3b8;
        border: 1px solid #e2e8f0;
        text-decoration: line-through;
      }
      .section-box {
        background: #f8fafc;
        border: 1px solid var(--bo-border);
        border-radius: 10px;
        padding: 0.9rem 1rem;
      }
      .mod-grid {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
        gap: 0.5rem;
        margin-top: 0.65rem;
      }
      .mod-chip {
        display: flex;
        align-items: center;
        gap: 0.45rem;
        font-size: 0.83rem;
        padding: 0.4rem 0.6rem;
        border-radius: 8px;
        background: #fff;
        border: 1px solid var(--bo-border);
        cursor: pointer;
      }
      .mod-list {
        display: flex;
        flex-direction: column;
        gap: 0.55rem;
      }
      .mod-row {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 1rem;
        padding: 0.75rem 0.9rem;
        border-radius: 10px;
        border: 1px solid var(--bo-border);
        cursor: pointer;
        input {
          width: 18px;
          height: 18px;
        }
      }
    `,
  ],
})
export class BackofficeEmpresasComponent implements OnInit {
  private readonly api = inject(BackofficeApiService);
  private readonly fb = inject(FormBuilder);

  readonly loading = signal(true);
  readonly saving = signal(false);
  readonly error = signal<string | null>(null);
  readonly exito = signal<string | null>(null);
  readonly modalError = signal<string | null>(null);

  readonly filtro = signal('');
  readonly empresas = signal<EmpresaBO[]>([]);
  readonly catalogoModulos = signal<ModuloCatalogo[]>([]);
  readonly modulosSeleccionados = signal<Set<number>>(new Set());

  readonly modalCrear = signal(false);
  readonly crearForm = this.fb.nonNullable.group({
    nombre_legal: ['', [Validators.required, Validators.minLength(2)]],
    razon_social: ['', [Validators.required, Validators.minLength(2)]],
    identificador_fiscal: ['', [Validators.required, Validators.minLength(3)]],
    nombre_sucursal: ['Sede principal'],
    email: [''],
    direccion: [''],
    crear_admin: [true],
    admin_username: [''],
    admin_email: [''],
    admin_nombres: [''],
    admin_apellidos: [''],
    admin_password: [''],
  });

  readonly empresaModulos = signal<EmpresaBO | null>(null);
  readonly modulosDeEmpresa = signal<ModuloEmpresaBO[]>([]);
  readonly loadingModulos = signal(false);

  ngOnInit(): void {
    forkJoin({
      empresas: this.api.listarEmpresas(),
      modulos: this.api.listarModulos(),
    }).subscribe({
      next: ({ empresas, modulos }) => {
        this.empresas.set(empresas);
        this.catalogoModulos.set(modulos);
        this.loading.set(false);
      },
      error: (e: HttpErrorResponse) => {
        this.loading.set(false);
        this.error.set(this.msg(e, 'No se pudieron cargar las empresas.'));
      },
    });
  }

  cargar(): void {
    this.loading.set(true);
    this.api.listarEmpresas(this.filtro()).subscribe({
      next: (rows) => {
        this.empresas.set(rows);
        this.loading.set(false);
      },
      error: (e: HttpErrorResponse) => {
        this.loading.set(false);
        this.error.set(this.msg(e, 'Error consultando empresas.'));
      },
    });
  }

  abrirCrear(): void {
    this.modalError.set(null);
    this.crearForm.reset({
      nombre_legal: '',
      razon_social: '',
      identificador_fiscal: '',
      nombre_sucursal: 'Sede principal',
      email: '',
      direccion: '',
      crear_admin: true,
      admin_username: '',
      admin_email: '',
      admin_nombres: '',
      admin_apellidos: '',
      admin_password: '',
    });
    this.modulosSeleccionados.set(new Set(this.catalogoModulos().map((m) => m.id)));
    this.modalCrear.set(true);
  }

  toggleModuloInicial(id: number, checked: boolean): void {
    const next = new Set(this.modulosSeleccionados());
    if (checked) next.add(id);
    else next.delete(id);
    this.modulosSeleccionados.set(next);
  }

  guardarEmpresa(): void {
    if (this.crearForm.invalid) {
      this.modalError.set('Completa los datos obligatorios de la empresa.');
      return;
    }
    const v = this.crearForm.getRawValue();
    const payload: Record<string, unknown> = {
      nombre_legal: v.nombre_legal.trim(),
      razon_social: v.razon_social.trim(),
      identificador_fiscal: v.identificador_fiscal.trim(),
      nombre_sucursal: v.nombre_sucursal.trim() || 'Sede principal',
      email: v.email.trim() || null,
      direccion: v.direccion.trim() || null,
      modulo_ids: Array.from(this.modulosSeleccionados()),
    };
    if (v.crear_admin) {
      if (!v.admin_username.trim() || !v.admin_email.trim() || !v.admin_nombres.trim() || !v.admin_apellidos.trim() || v.admin_password.length < 6) {
        this.modalError.set('Completa todos los campos del usuario administrador inicial (contraseña mín. 6 caracteres).');
        return;
      }
      payload['admin_inicial'] = {
        nombre_usuario: v.admin_username.trim(),
        email: v.admin_email.trim(),
        nombres: v.admin_nombres.trim(),
        apellidos: v.admin_apellidos.trim(),
        password: v.admin_password,
      };
    }

    this.saving.set(true);
    this.modalError.set(null);
    this.api.crearEmpresa(payload).subscribe({
      next: (creada) => {
        this.saving.set(false);
        this.modalCrear.set(false);
        this.exito.set(`Empresa "${creada.razon_social}" creada con onboarding completo.`);
        this.cargar();
      },
      error: (e: HttpErrorResponse) => {
        this.saving.set(false);
        this.modalError.set(this.msg(e, 'No se pudo crear la empresa.'));
      },
    });
  }

  toggleEstado(emp: EmpresaBO): void {
    const accion = emp.activo ? 'suspender' : 'activar';
    if (!window.confirm(`¿Deseas ${accion} la empresa "${emp.razon_social}"?`)) return;
    this.api.actualizarEmpresa(emp.id, { activo: !emp.activo }).subscribe({
      next: () => {
        this.exito.set(`Empresa "${emp.razon_social}" ${emp.activo ? 'suspendida' : 'activada'}.`);
        this.cargar();
      },
      error: (e: HttpErrorResponse) => this.error.set(this.msg(e, 'No se pudo actualizar el estado.')),
    });
  }

  abrirModulos(emp: EmpresaBO): void {
    this.empresaModulos.set(emp);
    this.modulosDeEmpresa.set([]);
    this.modalError.set(null);
    this.loadingModulos.set(true);

    this.api.listarModulosEmpresa(emp.id).subscribe({
      next: (rows) => {
        this.modulosDeEmpresa.set(rows.map((r) => ({ ...r })));
        this.loadingModulos.set(false);
      },
      error: (e: HttpErrorResponse) => {
        this.loadingModulos.set(false);
        this.modalError.set(this.msg(e, 'No se pudieron cargar los módulos.'));
      },
    });
  }

  guardarModulos(): void {
    const emp = this.empresaModulos();
    if (!emp) return;
    this.saving.set(true);
    this.modalError.set(null);

    const payload = this.modulosDeEmpresa().map((m) => ({
      modulo_id: m.modulo_id,
      activo: m.activo,
    }));
    this.api.actualizarModulosEmpresa(emp.id, payload).subscribe({
      next: () => {
        this.saving.set(false);
        this.empresaModulos.set(null);
        this.exito.set(`Módulos de "${emp.razon_social}" actualizados correctamente.`);
        this.cargar();
      },
      error: (e: HttpErrorResponse) => {
        this.saving.set(false);
        this.modalError.set(this.msg(e, 'No se pudieron guardar los módulos.'));
      },
    });
  }

  private msg(e: HttpErrorResponse, fallback: string): string {
    const body = e.error as { error?: { message?: string } } | null;
    return body?.error?.message ?? fallback;
  }
}
