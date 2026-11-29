import { HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { inject } from '@angular/core';
import { catchError, throwError } from 'rxjs';

import { ApiErrorBody } from './auth.models';
import { AuthService } from './auth.service';

export const authInterceptor: HttpInterceptorFn = (req, next) => {
  const auth = inject(AuthService);
  const token = auth.token();
  const isLoginReq = req.url.includes('/auth/login');

  const reqToSend = token
    ? req.clone({
        setHeaders: { Authorization: `Bearer ${token}` },
      })
    : req;

  return next(reqToSend).pipe(
    catchError((err: unknown) => {
      if (!isLoginReq && auth.isAuthenticated() && err instanceof HttpErrorResponse) {
        const body = err.error as ApiErrorBody | null;
        const code = body?.error?.code;
        if (code === 'empresa_inactiva' || code === 'usuario_inactivo') {
          auth.logout(
            body?.error?.message ??
              'Tu sesión fue cerrada porque la empresa o el usuario se encuentran inactivos.',
          );
        } else if (err.status === 401) {
          auth.logout('Tu sesión ha expirado. Inicia sesión nuevamente.');
        }
      }
      return throwError(() => err);
    }),
  );
};
