import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { CurrencyPipe, DatePipe, DecimalPipe } from '@angular/common';
import { RouterLink } from '@angular/router';

import { AuthService } from '../../core/auth/auth.service';
import { DashboardAccessFlags, DashboardService, HomeDashboardData } from './dashboard.service';

interface ModuloShortcut {
  id: string;
  titulo: string;
  descripcion: string;
  route: string;
  categoria: 'Comercial' | 'Operación' | 'Administración';
  metrica?: string;
  accent: 'indigo' | 'emerald' | 'amber' | 'sky' | 'rose' | 'violet' | 'slate';
}

@Component({
  selector: 'app-dashboard',
  standalone: true,
  imports: [RouterLink, CurrencyPipe, DecimalPipe, DatePipe],
  templateUrl: './dashboard.html',
  styleUrl: './dashboard.scss',
})
export class DashboardComponent implements OnInit {
  readonly auth = inject(AuthService);
  private readonly dashboardSvc = inject(DashboardService);

  readonly usuario = this.auth.usuario;
  readonly loading = signal(true);
  readonly data = signal<HomeDashboardData | null>(null);
  readonly hoy = new Date();

  readonly access = computed<DashboardAccessFlags>(() => ({
    crm: this.auth.puedeAccederCRM() && this.auth.tieneModuloActivo('CRM'),
    ventas: this.auth.puedeAccederVentas() && this.auth.tieneModuloActivo('VENTAS'),
    compras: this.auth.puedeAccederCompras() && this.auth.tieneModuloActivo('COMPRAS'),
    inventario: this.auth.puedeAccederOperacion() && this.auth.tieneModuloActivo('INVENTARIO'),
    productos: this.auth.puedeAccederOperacion() && this.auth.tieneModuloActivo('PRODUCTOS'),
    terceros: this.auth.puedeAccederTerceros() && this.auth.tieneModuloActivo('TERCEROS'),
    lealtad: this.auth.puedeAccederOperacion() && this.auth.tieneModuloActivo('LEALTAD'),
    operacion: this.auth.puedeAccederOperacion(),
  }));

  readonly maxLeadsEtapa = computed(() => {
    const etapas = this.data()?.crm?.por_etapa ?? [];
    return Math.max(1, ...etapas.map((e) => e.cantidad));
  });

  readonly modulosDisponibles = computed<ModuloShortcut[]>(() => {
    const acc = this.access();
    const d = this.data();
    const list: ModuloShortcut[] = [];

    if (acc.ventas) {
      list.push({
        id: 'ventas',
        titulo: 'Ventas',
        descripcion: 'Facturación, acumulación y redención de puntos en punto de venta.',
        route: '/ventas',
        categoria: 'Comercial',
        metrica: d?.ventas ? `${d.ventas.totalRegistros} registradas` : undefined,
        accent: 'emerald',
      });
    }
    if (acc.crm) {
      list.push({
        id: 'crm',
        titulo: 'CRM y Leads',
        descripcion: 'Gestión de prospectos, oportunidades, campañas y seguimiento.',
        route: '/crm/leads',
        categoria: 'Comercial',
        metrica: d?.crm ? `${d.crm.total_leads} leads` : undefined,
        accent: 'indigo',
      });
    }
    if (acc.lealtad) {
      list.push({
        id: 'lealtad',
        titulo: 'Lealtad',
        descripcion: 'Miembros, cuentas de puntos, acumulación y redenciones.',
        route: '/lealtad',
        categoria: 'Comercial',
        metrica: d?.lealtad ? `${d.lealtad.cuentasActivas} cuentas activas` : undefined,
        accent: 'violet',
      });
    }
    if (acc.terceros) {
      list.push({
        id: 'terceros',
        titulo: 'Terceros',
        descripcion: 'Clientes, proveedores y contactos unificados con sus roles.',
        route: '/terceros',
        categoria: 'Operación',
        metrica: d?.totalTerceros !== null && d?.totalTerceros !== undefined ? `${d.totalTerceros} activos` : undefined,
        accent: 'sky',
      });
    }
    if (acc.productos) {
      list.push({
        id: 'productos',
        titulo: 'Productos y Precios',
        descripcion: 'Catálogo maestro, categorías, impuestos y listas de precios.',
        route: '/productos/catalogo',
        categoria: 'Operación',
        metrica: d?.totalProductos !== null && d?.totalProductos !== undefined ? `${d.totalProductos} artículos` : undefined,
        accent: 'amber',
      });
    }
    if (acc.compras) {
      list.push({
        id: 'compras',
        titulo: 'Compras',
        descripcion: 'Órdenes y facturas de compra con entrada automática al inventario.',
        route: '/compras',
        categoria: 'Operación',
        metrica: d?.compras ? `${d.compras.totalRegistros} órdenes` : undefined,
        accent: 'rose',
      });
    }
    if (acc.inventario) {
      list.push({
        id: 'inventario',
        titulo: 'Inventario',
        descripcion: 'Existencias por bodega, costo promedio, traslados y kardex.',
        route: '/inventario',
        categoria: 'Operación',
        metrica: d?.inventario ? `${d.inventario.totalReferenciasConStock} con stock` : undefined,
        accent: 'sky',
      });
    }
    if (this.auth.puedeAdministrarUsuarios()) {
      list.push({
        id: 'empresa',
        titulo: 'Gestión de empresa',
        descripcion: 'Datos fiscales, sucursales y consecutivos de documentos.',
        route: '/gestion-empresa',
        categoria: 'Administración',
        accent: 'slate',
      });
    }
    if (acc.operacion) {
      list.push({
        id: 'usuarios',
        titulo: 'Usuarios',
        descripcion: 'Cuentas del equipo, sucursales asignadas y roles de sistema.',
        route: '/usuarios',
        categoria: 'Administración',
        metrica: d?.totalUsuarios !== null && d?.totalUsuarios !== undefined ? `${d.totalUsuarios} activos` : undefined,
        accent: 'slate',
      });
    }

    return list;
  });

  ngOnInit(): void {
    this.recargar();
  }

  recargar(): void {
    const empresaId = this.usuario()?.empresa_id ?? 1;
    this.loading.set(true);
    this.dashboardSvc.cargarResumen(empresaId, this.access()).subscribe((res) => {
      this.data.set(res);
      this.loading.set(false);
    });
  }

  porcentajeEtapa(cantidad: number): number {
    return Math.round((cantidad / this.maxLeadsEtapa()) * 100);
  }

  estaVencida(fecha: string | null): boolean {
    if (!fecha) return false;
    return new Date(fecha).getTime() < Date.now();
  }

  badgeEstadoClass(estado: string): string {
    switch (estado) {
      case 'PAGADA':
        return 'status-paid';
      case 'REGISTRADA':
        return 'status-registered';
      case 'BORRADOR':
        return 'status-draft';
      case 'ANULADA':
        return 'status-void';
      default:
        return 'status-draft';
    }
  }
}
