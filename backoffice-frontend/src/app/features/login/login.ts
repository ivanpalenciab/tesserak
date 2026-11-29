import { HttpErrorResponse } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { Router } from '@angular/router';

import { PlatformAuthService } from '../../core/platform-auth.service';

@Component({
  selector: 'bo-login',
  standalone: true,
  imports: [ReactiveFormsModule],
  template: `
    <div class="login-shell">
      <div class="login-card">
        <div class="brand">
          <span class="brand-badge">CONTROL PLANE</span>
          <h1>Tesserak Admin</h1>
          <p>Acceso exclusivo para operadores internos de plataforma (admin.tesserak.com)</p>
        </div>

        @if (error(); as err) {
          <div class="alert error" role="alert">{{ err }}</div>
        }

        <form [formGroup]="form" (ngSubmit)="submit()" novalidate>
          <label class="field">
            <span>Usuario o correo corporativo</span>
            <input
              type="text"
              formControlName="identificador"
              placeholder="ivanpalencia o correo@tesserak.com"
              autocomplete="username"
            />
          </label>

          <label class="field">
            <span>Contraseña</span>
            <input
              type="password"
              formControlName="password"
              placeholder="••••••••"
              autocomplete="current-password"
            />
          </label>

          <button type="submit" class="btn-primary submit-btn" [disabled]="loading()">
            {{ loading() ? 'Verificando acceso...' : 'Ingresar al Backoffice' }}
          </button>
        </form>
      </div>
    </div>
  `,
  styles: [
    `
      .login-shell {
        min-height: 100vh;
        display: flex;
        align-items: center;
        justify-content: center;
        padding: 1.5rem;
        background: radial-gradient(circle at top right, #1e1b4b 0%, #0f172a 55%, #020617 100%);
      }
      .login-card {
        width: 100%;
        max-width: 420px;
        background: #fff;
        border-radius: 16px;
        padding: 2rem;
        box-shadow: 0 25px 60px rgba(0, 0, 0, 0.45);
      }
      .brand {
        margin-bottom: 1.5rem;
        h1 {
          margin: 0.45rem 0 0.25rem;
          font-size: 1.5rem;
        }
        p {
          margin: 0;
          font-size: 0.84rem;
          color: var(--bo-muted);
        }
      }
      .brand-badge {
        display: inline-block;
        padding: 0.2rem 0.55rem;
        border-radius: 999px;
        font-size: 0.68rem;
        font-weight: 700;
        letter-spacing: 0.06em;
        background: #ede9fe;
        color: #5b21b6;
      }
      form {
        display: flex;
        flex-direction: column;
        gap: 1rem;
      }
      .submit-btn {
        width: 100%;
        padding: 0.72rem 1rem;
        margin-top: 0.35rem;
      }
    `,
  ],
})
export class BackofficeLoginComponent {
  private readonly fb = inject(FormBuilder);
  private readonly auth = inject(PlatformAuthService);
  private readonly router = inject(Router);

  readonly loading = signal(false);
  readonly error = signal<string | null>(null);

  readonly form = this.fb.nonNullable.group({
    identificador: ['', [Validators.required]],
    password: ['', [Validators.required]],
  });

  submit(): void {
    if (this.form.invalid) {
      this.error.set('Ingresa tu usuario/correo y contraseña.');
      return;
    }
    this.loading.set(true);
    this.error.set(null);

    this.auth.login(this.form.getRawValue()).subscribe({
      next: () => {
        this.loading.set(false);
        void this.router.navigate(['/dashboard']);
      },
      error: (err: HttpErrorResponse) => {
        this.loading.set(false);
        const body = err.error as { error?: { message?: string } } | null;
        this.error.set(body?.error?.message ?? 'No se pudo iniciar sesión en el backoffice.');
      },
    });
  }
}
