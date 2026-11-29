import { Injectable, inject } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Observable, map } from 'rxjs';

import { environment } from '../../environments/environment';
import {
  AuditoriaBO,
  ConciliacionBO,
  EmpresaBO,
  ModuloCatalogo,
  ModuloEmpresaBO,
  MonedaBO,
  PlanSistemaBO,
  PlataformaRolBO,
  PlatformOperador,
  ReglaPlanBO,
  ResumenPlataforma,
} from './platform-auth.models';

@Injectable({ providedIn: 'root' })
export class BackofficeApiService {
  private readonly http = inject(HttpClient);
  private readonly base = environment.apiUrl;

  obtenerResumen(): Observable<ResumenPlataforma> {
    return this.http.get<ResumenPlataforma>(`${this.base}/resumen`);
  }

  listarMonedas(): Observable<MonedaBO[]> {
    return this.http.get<{ data: MonedaBO[] }>(`${this.base}/monedas`).pipe(map((r) => r.data ?? []));
  }

  listarModulos(): Observable<ModuloCatalogo[]> {
    return this.http.get<{ data: ModuloCatalogo[] }>(`${this.base}/modulos`).pipe(map((r) => r.data ?? []));
  }

  listarEmpresas(q = ''): Observable<EmpresaBO[]> {
    let params = new HttpParams();
    if (q.trim()) params = params.set('q', q.trim());
    return this.http.get<{ data: EmpresaBO[] }>(`${this.base}/empresas`, { params }).pipe(map((r) => r.data ?? []));
  }

  crearEmpresa(payload: unknown): Observable<EmpresaBO> {
    return this.http.post<EmpresaBO>(`${this.base}/empresas`, payload);
  }

  actualizarEmpresa(id: number, payload: unknown): Observable<EmpresaBO> {
    return this.http.patch<EmpresaBO>(`${this.base}/empresas/${id}`, payload);
  }

  listarModulosEmpresa(empresaId: number): Observable<ModuloEmpresaBO[]> {
    return this.http
      .get<{ data: ModuloEmpresaBO[] }>(`${this.base}/empresas/${empresaId}/modulos`)
      .pipe(map((r) => r.data ?? []));
  }

  actualizarModulosEmpresa(
    empresaId: number,
    modulos: { modulo_id: number; activo: boolean }[],
  ): Observable<ModuloEmpresaBO[]> {
    return this.http
      .put<{ data: ModuloEmpresaBO[] }>(`${this.base}/empresas/${empresaId}/modulos`, { modulos })
      .pipe(map((r) => r.data ?? []));
  }

  listarPlanes(q = ''): Observable<PlanSistemaBO[]> {
    let params = new HttpParams();
    if (q.trim()) params = params.set('q', q.trim());
    return this.http.get<{ data: PlanSistemaBO[] }>(`${this.base}/planes`, { params }).pipe(map((r) => r.data ?? []));
  }

  crearPlan(payload: unknown): Observable<unknown> {
    return this.http.post(`${this.base}/planes`, payload);
  }

  actualizarPlan(id: number, payload: unknown): Observable<unknown> {
    return this.http.patch(`${this.base}/planes/${id}`, payload);
  }

  eliminarPlan(id: number): Observable<void> {
    return this.http.delete<void>(`${this.base}/planes/${id}`);
  }

  listarReglasPlan(planId: number): Observable<ReglaPlanBO[]> {
    return this.http
      .get<{ data: ReglaPlanBO[] }>(`${this.base}/planes/${planId}/reglas`)
      .pipe(map((r) => r.data ?? []));
  }

  crearReglaPlan(planId: number, payload: unknown): Observable<unknown> {
    return this.http.post(`${this.base}/planes/${planId}/reglas`, payload);
  }

  eliminarReglaPlan(planId: number, reglaId: number): Observable<void> {
    return this.http.delete<void>(`${this.base}/planes/${planId}/reglas/${reglaId}`);
  }

  obtenerConciliacion(planId: number): Observable<ConciliacionBO> {
    return this.http.get<ConciliacionBO>(`${this.base}/planes/${planId}/conciliacion`);
  }

  listarRoles(): Observable<PlataformaRolBO[]> {
    return this.http.get<{ data: PlataformaRolBO[] }>(`${this.base}/roles`).pipe(map((r) => r.data ?? []));
  }

  listarOperadores(): Observable<PlatformOperador[]> {
    return this.http
      .get<{ data: PlatformOperador[] }>(`${this.base}/operadores`)
      .pipe(map((r) => r.data ?? []));
  }

  crearOperador(payload: unknown): Observable<PlatformOperador> {
    return this.http.post<PlatformOperador>(`${this.base}/operadores`, payload);
  }

  actualizarOperador(id: number, payload: unknown): Observable<PlatformOperador> {
    return this.http.patch<PlatformOperador>(`${this.base}/operadores/${id}`, payload);
  }

  eliminarOperador(id: number): Observable<void> {
    return this.http.delete<void>(`${this.base}/operadores/${id}`);
  }

  listarAuditoria(accion = ''): Observable<AuditoriaBO[]> {
    let params = new HttpParams();
    if (accion.trim()) params = params.set('accion', accion.trim());
    return this.http.get<{ data: AuditoriaBO[] }>(`${this.base}/auditoria`, { params }).pipe(map((r) => r.data ?? []));
  }
}
