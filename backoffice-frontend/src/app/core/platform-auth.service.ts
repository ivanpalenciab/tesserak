import { Injectable, computed, inject, signal } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Router } from '@angular/router';
import { Observable, tap } from 'rxjs';

import { environment } from '../../environments/environment';
import {
  PlatformLoginRequest,
  PlatformLoginResponse,
  PlatformOperador,
} from './platform-auth.models';

const BO_TOKEN_KEY = 'tesserak_bo_token';
const BO_USER_KEY = 'tesserak_bo_user';

@Injectable({ providedIn: 'root' })
export class PlatformAuthService {
  private readonly http = inject(HttpClient);
  private readonly router = inject(Router);

  private readonly _token = signal<string | null>(localStorage.getItem(BO_TOKEN_KEY));
  private readonly _operador = signal<PlatformOperador | null>(this.readStored());

  readonly token = this._token.asReadonly();
  readonly operador = this._operador.asReadonly();
  readonly isAuthenticated = computed(() => Boolean(this._token() && this._operador()));

  hasPermiso(codigo: string): boolean {
    const op = this._operador();
    if (!op) return false;
    if (op.rol_codigo?.toUpperCase() === 'SUPER_ADMIN') return true;
    return (op.permisos ?? []).some((p) => p.toLowerCase() === codigo.toLowerCase());
  }

  login(payload: PlatformLoginRequest): Observable<PlatformLoginResponse> {
    return this.http.post<PlatformLoginResponse>(`${environment.apiUrl}/auth/login`, payload).pipe(
      tap((res) => {
        localStorage.setItem(BO_TOKEN_KEY, res.access_token);
        localStorage.setItem(BO_USER_KEY, JSON.stringify(res.operador));
        this._token.set(res.access_token);
        this._operador.set(res.operador);
      }),
    );
  }

  logout(): void {
    localStorage.removeItem(BO_TOKEN_KEY);
    localStorage.removeItem(BO_USER_KEY);
    this._token.set(null);
    this._operador.set(null);
    void this.router.navigate(['/login']);
  }

  private readStored(): PlatformOperador | null {
    const raw = localStorage.getItem(BO_USER_KEY);
    if (!raw) return null;
    try {
      return JSON.parse(raw) as PlatformOperador;
    } catch {
      return null;
    }
  }
}
