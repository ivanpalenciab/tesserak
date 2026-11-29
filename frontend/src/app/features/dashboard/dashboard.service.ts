import { Injectable, inject } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Observable, catchError, forkJoin, map, of } from 'rxjs';

import { environment } from '../../../environments/environment';
import { Venta } from '../ventas/ventas.models';
import { Compra } from '../compras/compras.models';
import { StockItem } from '../inventario/inventario.models';
import { CuentaLealtad, ProgramaOperacionLealtad } from '../lealtad/lealtad.models';

export interface EtapaPipelineResumen {
  estado_id: number;
  nombre: string;
  orden: number;
  es_estado_final: boolean;
  cantidad: number;
  valor_estimado: number;
}

export interface TemperaturaResumen {
  temperatura: string;
  cantidad: number;
  valor_estimado: number;
}

export interface ResumenCRM {
  empresa_id: number;
  total_leads: number;
  leads_convertidos: number;
  tasa_conversion_pct: number;
  valor_estimado_total: number;
  actividades_pendientes: number;
  actividades_vencidas: number;
  por_etapa: EtapaPipelineResumen[];
  por_temperatura: TemperaturaResumen[];
}

export interface ActividadResumen {
  id: number;
  lead_id: number;
  tipo_actividad: string;
  fecha_actividad: string;
  fecha_vencimiento: string | null;
  estado: string;
  asunto: string;
}

interface PaginatedResponse<T> {
  data: T[];
  total: number;
}

interface EmpresaBasica {
  id: number;
  razon_social: string;
  identificador_fiscal: string;
}

export interface DashboardAccessFlags {
  crm: boolean;
  ventas: boolean;
  compras: boolean;
  inventario: boolean;
  productos: boolean;
  terceros: boolean;
  lealtad: boolean;
  operacion: boolean;
}

export interface VentasResumenHome {
  totalRegistros: number;
  totalFacturado: number;
  ventasPagadas: number;
  puntosRedimidosTotal: number;
  recientes: Venta[];
}

export interface ComprasResumenHome {
  totalRegistros: number;
  totalComprado: number;
  recientes: Compra[];
}

export interface InventarioResumenHome {
  totalReferenciasConStock: number;
  valorTotalStock: number;
  unidadesTotales: number;
  bajoStock: StockItem[];
}

export interface LealtadResumenHome {
  programas: ProgramaOperacionLealtad[];
  totalCuentas: number;
  cuentasActivas: number;
  saldoPuntosTotal: number;
  valorEstimadoTotal: number;
  topCuentas: CuentaLealtad[];
}

export interface HomeDashboardData {
  empresaNombre: string | null;
  empresaNit: string | null;
  crm: ResumenCRM | null;
  actividades: ActividadResumen[];
  ventas: VentasResumenHome | null;
  compras: ComprasResumenHome | null;
  inventario: InventarioResumenHome | null;
  lealtad: LealtadResumenHome | null;
  totalProductos: number | null;
  totalTerceros: number | null;
  totalUsuarios: number | null;
  backendDisponible: boolean;
}

@Injectable({ providedIn: 'root' })
export class DashboardService {
  private readonly http = inject(HttpClient);
  private readonly api = environment.apiUrl;

  cargarResumen(empresaId: number, access: DashboardAccessFlags): Observable<HomeDashboardData> {
    const paramsEmpresa = new HttpParams().set('empresa_id', String(empresaId));

    const empresa$ = this.http
      .get<EmpresaBasica>(`${this.api}/empresas/${empresaId}`)
      .pipe(catchError(() => of(null)));

    const crm$ = access.crm
      ? this.http
          .get<ResumenCRM>(`${this.api}/crm/resumen`, { params: paramsEmpresa })
          .pipe(catchError(() => of(null)))
      : of(null);

    const actividades$ = access.crm
      ? this.http
          .get<PaginatedResponse<ActividadResumen>>(`${this.api}/crm/actividades`, {
            params: paramsEmpresa.set('estado', 'PENDIENTE').set('page_size', '5'),
          })
          .pipe(
            map((r) => r.data ?? []),
            catchError(() => of([] as ActividadResumen[])),
          )
      : of([] as ActividadResumen[]);

    const ventas$ = access.ventas
      ? this.http
          .get<PaginatedResponse<Venta>>(`${this.api}/ventas`, {
            params: new HttpParams().set('page', '1').set('page_size', '50'),
          })
          .pipe(
            map((r): VentasResumenHome => {
              const lista = r.data ?? [];
              const vigentes = lista.filter((v) => v.estado !== 'ANULADA');
              return {
                totalRegistros: r.total ?? lista.length,
                totalFacturado: vigentes.reduce((acc, v) => acc + Number(v.total || 0), 0),
                ventasPagadas: vigentes.filter((v) => v.estado === 'PAGADA').length,
                puntosRedimidosTotal: vigentes.reduce(
                  (acc, v) => acc + Number(v.puntos_redimidos || 0),
                  0,
                ),
                recientes: lista.slice(0, 6),
              };
            }),
            catchError(() => of(null)),
          )
      : of(null);

    const compras$ = access.compras
      ? this.http
          .get<PaginatedResponse<Compra>>(`${this.api}/compras`, {
            params: new HttpParams().set('page', '1').set('page_size', '50'),
          })
          .pipe(
            map((r): ComprasResumenHome => {
              const lista = r.data ?? [];
              const vigentes = lista.filter((c) => c.estado !== 'ANULADA');
              return {
                totalRegistros: r.total ?? lista.length,
                totalComprado: vigentes.reduce((acc, c) => acc + Number(c.total || 0), 0),
                recientes: lista.slice(0, 5),
              };
            }),
            catchError(() => of(null)),
          )
      : of(null);

    const inventario$ = access.inventario
      ? this.http
          .get<PaginatedResponse<StockItem>>(`${this.api}/inventario/stock`, {
            params: new HttpParams().set('page', '1').set('page_size', '100'),
          })
          .pipe(
            map((r): InventarioResumenHome => {
              const items = r.data ?? [];
              const conStock = items.filter((i) => Number(i.cantidad) > 0);
              const bajoStock = [...items]
                .filter((i) => Number(i.cantidad) <= 5)
                .sort((a, b) => Number(a.cantidad) - Number(b.cantidad))
                .slice(0, 5);
              return {
                totalReferenciasConStock: conStock.length,
                valorTotalStock: items.reduce((acc, i) => acc + Number(i.valor_total || 0), 0),
                unidadesTotales: items.reduce((acc, i) => acc + Number(i.cantidad || 0), 0),
                bajoStock,
              };
            }),
            catchError(() => of(null)),
          )
      : of(null);

    const lealtad$ = access.lealtad
      ? forkJoin({
          programas: this.http
            .get<{ data: ProgramaOperacionLealtad[] }>(`${this.api}/lealtad/operacion/programas`)
            .pipe(
              map((r) => r.data ?? []),
              catchError(() => of([] as ProgramaOperacionLealtad[])),
            ),
          cuentas: this.http
            .get<{ data: CuentaLealtad[] }>(`${this.api}/lealtad/cuentas`)
            .pipe(
              map((r) => r.data ?? []),
              catchError(() => of([] as CuentaLealtad[])),
            ),
        }).pipe(
          map(({ programas, cuentas }): LealtadResumenHome => {
            const activas = cuentas.filter((c) => c.estado === 'ACTIVA');
            const topCuentas = [...activas]
              .sort((a, b) => Number(b.saldo_puntos) - Number(a.saldo_puntos))
              .slice(0, 4);
            return {
              programas,
              totalCuentas: cuentas.length,
              cuentasActivas: activas.length,
              saldoPuntosTotal: activas.reduce((acc, c) => acc + Number(c.saldo_puntos || 0), 0),
              valorEstimadoTotal: activas.reduce(
                (acc, c) => acc + Number(c.valor_estimado_saldo || 0),
                0,
              ),
              topCuentas,
            };
          }),
          catchError(() => of(null)),
        )
      : of(null);

    const productos$ = access.productos
      ? this.http
          .get<PaginatedResponse<unknown>>(`${this.api}/productos`, {
            params: new HttpParams().set('activo', 'true').set('page', '1').set('page_size', '1'),
          })
          .pipe(
            map((r) => r.total ?? 0),
            catchError(() => of(null)),
          )
      : of(null);

    const terceros$ = access.terceros
      ? this.http
          .get<PaginatedResponse<unknown>>(`${this.api}/terceros`, {
            params: new HttpParams().set('activo', 'true').set('page', '1').set('page_size', '1'),
          })
          .pipe(
            map((r) => r.total ?? 0),
            catchError(() => of(null)),
          )
      : of(null);

    const usuarios$ = access.operacion
      ? this.http
          .get<PaginatedResponse<unknown>>(`${this.api}/usuarios`, {
            params: paramsEmpresa.set('activo', 'true').set('page_size', '1'),
          })
          .pipe(
            map((r) => r.total ?? 0),
            catchError(() => of(null)),
          )
      : of(null);

    return forkJoin({
      empresa: empresa$,
      crm: crm$,
      actividades: actividades$,
      ventas: ventas$,
      compras: compras$,
      inventario: inventario$,
      lealtad: lealtad$,
      totalProductos: productos$,
      totalTerceros: terceros$,
      totalUsuarios: usuarios$,
    }).pipe(
      map((res) => ({
        empresaNombre: res.empresa?.razon_social ?? null,
        empresaNit: res.empresa?.identificador_fiscal ?? null,
        crm: res.crm,
        actividades: res.actividades,
        ventas: res.ventas,
        compras: res.compras,
        inventario: res.inventario,
        lealtad: res.lealtad,
        totalProductos: res.totalProductos,
        totalTerceros: res.totalTerceros,
        totalUsuarios: res.totalUsuarios,
        backendDisponible:
          res.empresa !== null ||
          res.crm !== null ||
          res.ventas !== null ||
          res.compras !== null ||
          res.inventario !== null ||
          res.totalProductos !== null ||
          res.totalTerceros !== null ||
          res.totalUsuarios !== null,
      })),
    );
  }
}
