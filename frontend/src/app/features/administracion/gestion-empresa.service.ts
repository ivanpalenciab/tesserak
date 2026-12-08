import { Injectable, inject } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Observable, map } from 'rxjs';

import { environment } from '../../../environments/environment';
import {
  ActualizarMetodoPagoRequest,
  ActualizarSecuenciaRequest,
  ActualizarSucursalRequest,
  CrearMetodoPagoRequest,
  CrearSecuenciaRequest,
  CrearSucursalRequest,
  EmpresaDetalle,
  MetodoPago,
  SecuenciaDocumento,
  SucursalDetalle,
  TipoDocumentoConsecutivo,
  UsuarioKeyDetalle,
} from './gestion-empresa.models';

interface DataListResponse<T> {
  data: T[];
}

@Injectable({ providedIn: 'root' })
export class GestionEmpresaService {
  private readonly http = inject(HttpClient);
  private readonly api = environment.apiUrl;

  obtenerEmpresa(empresaId: number): Observable<EmpresaDetalle> {
    return this.http.get<EmpresaDetalle>(`${this.api}/empresas/${empresaId}`);
  }

  listarTiposDocumento(): Observable<TipoDocumentoConsecutivo[]> {
    return this.http
      .get<DataListResponse<TipoDocumentoConsecutivo>>(`${this.api}/consecutivos/tipos-documento`)
      .pipe(map((r) => r.data ?? []));
  }

  listarSecuencias(): Observable<SecuenciaDocumento[]> {
    return this.http
      .get<DataListResponse<SecuenciaDocumento>>(`${this.api}/consecutivos/secuencias`)
      .pipe(map((r) => r.data ?? []));
  }

  crearSecuencia(payload: CrearSecuenciaRequest): Observable<SecuenciaDocumento> {
    return this.http.post<SecuenciaDocumento>(`${this.api}/consecutivos/secuencias`, payload);
  }

  actualizarSecuencia(
    id: number,
    payload: ActualizarSecuenciaRequest,
  ): Observable<SecuenciaDocumento> {
    return this.http.patch<SecuenciaDocumento>(`${this.api}/consecutivos/secuencias/${id}`, payload);
  }

  obtenerUsuario(usuarioId: number): Observable<UsuarioKeyDetalle> {
    return this.http.get<UsuarioKeyDetalle>(`${this.api}/usuarios/${usuarioId}`);
  }

  regenerarKeyUsuario(usuarioId: number): Observable<UsuarioKeyDetalle> {
    return this.http.post<UsuarioKeyDetalle>(
      `${this.api}/usuarios/${usuarioId}/regenerar-key`,
      {},
    );
  }

  listarSucursales(): Observable<SucursalDetalle[]> {
    return this.http
      .get<DataListResponse<SucursalDetalle>>(`${this.api}/empresas/sucursales`)
      .pipe(map((r) => r.data ?? []));
  }

  crearSucursal(payload: CrearSucursalRequest): Observable<SucursalDetalle> {
    return this.http.post<SucursalDetalle>(`${this.api}/empresas/sucursales`, payload);
  }

  actualizarSucursal(id: number, payload: ActualizarSucursalRequest): Observable<SucursalDetalle> {
    return this.http.patch<SucursalDetalle>(`${this.api}/empresas/sucursales/${id}`, payload);
  }

  eliminarSucursal(id: number): Observable<void> {
    return this.http.delete<void>(`${this.api}/empresas/sucursales/${id}`);
  }

  listarMetodosPago(soloActivos?: boolean): Observable<MetodoPago[]> {
    let params = new HttpParams();
    if (soloActivos !== undefined) {
      params = params.set('activo', String(soloActivos));
    }
    return this.http
      .get<DataListResponse<MetodoPago>>(`${this.api}/empresas/metodos-pago`, { params })
      .pipe(map((r) => r.data ?? []));
  }

  crearMetodoPago(payload: CrearMetodoPagoRequest): Observable<MetodoPago> {
    return this.http.post<MetodoPago>(`${this.api}/empresas/metodos-pago`, payload);
  }

  actualizarMetodoPago(id: number, payload: ActualizarMetodoPagoRequest): Observable<MetodoPago> {
    return this.http.patch<MetodoPago>(`${this.api}/empresas/metodos-pago/${id}`, payload);
  }

  eliminarMetodoPago(id: number): Observable<void> {
    return this.http.delete<void>(`${this.api}/empresas/metodos-pago/${id}`);
  }
}
