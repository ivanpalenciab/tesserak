import { CommonModule } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, OnInit, inject, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { forkJoin } from 'rxjs';

import { BackofficeApiService } from '../../core/backoffice-api.service';
import { PlataformaRolBO, PlatformOperador } from '../../core/platform-auth.models';

@Component({
  selector: 'bo-operadores',
  standalone: true,
  imports: [CommonModule, ReactiveFormsModule],
  template: `
    <header class="page-header">
      <div>
        <h1>Operadores Backoffice</h1>
        <p class="subtitle">Cuentas internas del equipo Tesserak en <code>plataforma_usuarios</code>.</p>
      </div>
      <div class="header-actions">
        <button type="button" class="btn-primary" (click)="abrirCrear()">+ Nuevo operador</button>
      </div>
    </header>

    @if (exito(); as msg) {
      <div class="alert success">{{ msg }}</div>
    }
    @if (error(); as err) {
      <div class="alert error">{{ err }}</div>
    }

    <section class="panel">
      <div class="table-wrapper">
        <table class="data-table">
          <thead>
            <tr>
              <th>Operador</th>
              <th>Usuario</th>
              <th>Rol</th>
              <th>Último acceso</th>
              <th>Estado</th>
              <th class="actions-col">Acciones</th>
            </tr>
          </thead>
          <tbody>
            @for (op of operadores(); track op.id) {
              <tr>
                <td>
                  <strong>{{ op.nombres }} {{ op.apellidos }}</strong>
                  <div><small class="subtitle">{{ op.email }}</small></div>
                </td>
                <td><span class="code-pill">{{ op.nombre_usuario }}</span></td>
                <td><span class="badge global">{{ op.rol_codigo }}</span></td>
                <td class="nowrap">{{ op.ultimo_login_at ? (op.ultimo_login_at | date: 'yyyy-MM-dd HH:mm') : 'Nunca' }}</td>
                <td>
                  <span class="badge" [class.active]="op.activo" [class.inactive]="!op.activo">
                    {{ op.activo ? 'Activo' : 'Suspendido' }}
                  </span>
                </td>
                <td class="actions-col">
                  <div class="row-actions">
                    <button type="button" class="btn-icon" (click)="toggleActivo(op)">
                      {{ op.activo ? 'Suspender' : 'Activar' }}
                    </button>
                    <button type="button" class="btn-icon danger" (click)="eliminar(op)">Eliminar</button>
                  </div>
                </td>
              </tr>
            }
          </tbody>
        </table>
      </div>
    </section>

    @if (modal()) {
      <div class="modal-backdrop" (click)="modal.set(false)">
        <div class="modal-card" (click)="$event.stopPropagation()">
          <div class="modal-header">
            <h3>Nuevo operador de plataforma</h3>
            <button type="button" class="close-btn" (click)="modal.set(false)">×</button>
          </div>
          <form class="modal-form" [formGroup]="form" (ngSubmit)="guardar()" novalidate>
            @if (modalError(); as err) {
              <div class="alert error">{{ err }}</div>
            }
            <div class="form-grid">
              <label class="field">
                <span>Rol *</span>
                <select formControlName="rol_id">
                  @for (r of roles(); track r.id) {
                    <option [ngValue]="r.id">{{ r.nombre }} ({{ r.codigo }})</option>
                  }
                </select>
              </label>
              <label class="field">
                <span>Nombre de usuario *</span>
                <input type="text" formControlName="nombre_usuario" />
              </label>
              <label class="field">
                <span>Nombres *</span>
                <input type="text" formControlName="nombres" />
              </label>
              <label class="field">
                <span>Apellidos *</span>
                <input type="text" formControlName="apellidos" />
              </label>
              <label class="field">
                <span>Correo *</span>
                <input type="email" formControlName="email" />
              </label>
              <label class="field">
                <span>Contraseña (mín. 6) *</span>
                <input type="password" formControlName="password" />
              </label>
            </div>
            <div class="modal-footer">
              <button type="button" class="btn-secondary" (click)="modal.set(false)">Cancelar</button>
              <button type="submit" class="btn-primary" [disabled]="saving()">Crear operador</button>
            </div>
          </form>
        </div>
      </div>
    }
  `,
})
export class BackofficeOperadoresComponent implements OnInit {
  private readonly api = inject(BackofficeApiService);
  private readonly fb = inject(FormBuilder);

  readonly operadores = signal<PlatformOperador[]>([]);
  readonly roles = signal<PlataformaRolBO[]>([]);
  readonly modal = signal(false);
  readonly saving = signal(false);
  readonly error = signal<string | null>(null);
  readonly exito = signal<string | null>(null);
  readonly modalError = signal<string | null>(null);

  readonly form = this.fb.nonNullable.group({
    rol_id: [1, [Validators.required]],
    nombre_usuario: ['', [Validators.required, Validators.minLength(3)]],
    nombres: ['', [Validators.required]],
    apellidos: ['', [Validators.required]],
    email: ['', [Validators.required, Validators.email]],
    password: ['', [Validators.required, Validators.minLength(6)]],
  });

  ngOnInit(): void {
    forkJoin({
      operadores: this.api.listarOperadores(),
      roles: this.api.listarRoles(),
    }).subscribe(({ operadores, roles }) => {
      this.operadores.set(operadores);
      this.roles.set(roles);
    });
  }

  abrirCrear(): void {
    this.modalError.set(null);
    this.form.reset({
      rol_id: this.roles()[0]?.id ?? 1,
      nombre_usuario: '',
      nombres: '',
      apellidos: '',
      email: '',
      password: '',
    });
    this.modal.set(true);
  }

  guardar(): void {
    if (this.form.invalid) {
      this.modalError.set('Completa todos los campos obligatorios.');
      return;
    }
    this.saving.set(true);
    this.api.crearOperador(this.form.getRawValue()).subscribe({
      next: () => {
        this.saving.set(false);
        this.modal.set(false);
        this.exito.set('Operador creado correctamente.');
        this.api.listarOperadores().subscribe((rows) => this.operadores.set(rows));
      },
      error: (e: HttpErrorResponse) => {
        this.saving.set(false);
        const body = e.error as { error?: { message?: string } } | null;
        this.modalError.set(body?.error?.message ?? 'No se pudo crear el operador.');
      },
    });
  }

  toggleActivo(op: PlatformOperador): void {
    this.api.actualizarOperador(op.id, { activo: !op.activo }).subscribe({
      next: () => this.api.listarOperadores().subscribe((rows) => this.operadores.set(rows)),
      error: (e: HttpErrorResponse) => {
        const body = e.error as { error?: { message?: string } } | null;
        this.error.set(body?.error?.message ?? 'No se pudo actualizar el operador.');
      },
    });
  }

  eliminar(op: PlatformOperador): void {
    if (!window.confirm(`¿Eliminar al operador ${op.nombre_usuario}?`)) return;
    this.api.eliminarOperador(op.id).subscribe({
      next: () => this.api.listarOperadores().subscribe((rows) => this.operadores.set(rows)),
      error: (e: HttpErrorResponse) => {
        const body = e.error as { error?: { message?: string } } | null;
        this.error.set(body?.error?.message ?? 'No se pudo eliminar el operador.');
      },
    });
  }
}
