export type EstadoVenta = 'BORRADOR' | 'REGISTRADA' | 'PAGADA' | 'ANULADA';

export interface VentaDetalle {
  id: number;
  articulo_id: number;
  articulo_codigo?: string;
  articulo_nombre?: string;
  descripcion: string | null;
  cantidad: number;
  precio_unitario: number;
  subtotal: number;
  impuesto: number;
  total: number;
}

export interface Venta {
  id: number;
  empresa_id: number;
  sucursal_id: number;
  sucursal_nombre?: string;
  ubicacion_id: number;
  ubicacion_nombre?: string;
  cliente_id: number;
  cliente_nombre?: string;
  cliente_identificacion?: string;
  consecutivo: string;
  moneda_id: number | null;
  moneda_codigo?: string;
  metodo_pago_id: number | null;
  metodo_pago_nombre?: string;
  estado: EstadoVenta;
  fecha_venta: string;
  fecha_vencimiento: string | null;
  subtotal: number;
  total_iva: number;
  puntos_redimidos?: number;
  descuento_lealtad?: number;
  total: number;
  observaciones: string | null;
  usuario_id: number;
  usuario_nombre?: string;
  detalles?: VentaDetalle[];
  created_at: string;
  updated_at: string;
}

export interface ListaVentasResponse {
  data: Venta[];
  page: number;
  page_size: number;
  total: number;
}

export interface VentaDetalleInput {
  articulo_id: number;
  descripcion?: string | null;
  cantidad: number;
  precio_unitario: number;
  impuesto?: number;
}

export interface CrearVentaRequest {
  ubicacion_id?: number | null;
  cliente_id?: number | null;
  metodo_pago_id?: number | null;
  estado?: EstadoVenta;
  fecha_venta: string;
  fecha_vencimiento?: string | null;
  observaciones?: string | null;
  puntos_redimir?: number | null;
  detalles: VentaDetalleInput[];
}

export interface ActualizarVentaRequest {
  ubicacion_id?: number | null;
  cliente_id?: number | null;
  metodo_pago_id?: number | null;
  estado?: EstadoVenta;
  fecha_venta?: string;
  fecha_vencimiento?: string | null;
  limpiar_fecha_vencimiento?: boolean;
  observaciones?: string | null;
  detalles?: VentaDetalleInput[];
}

export interface ListarVentasFiltros {
  estado?: EstadoVenta | '';
  cliente_id?: number;
  ubicacion_id?: number;
  fecha_desde?: string;
  fecha_hasta?: string;
  q?: string;
  page?: number;
  page_size?: number;
}

// =====================================================================
// Control de entregas y despacho de ventas
// =====================================================================

export type EstadoEntrega =
  | 'PENDIENTE'
  | 'CONFIRMADO'
  | 'EMPACANDO'
  | 'LISTO_PARA_ENVIO'
  | 'EN_CAMINO'
  | 'ENTREGADO'
  | 'ENTREGA_PARCIAL'
  | 'DEVUELTO'
  | 'CANCELADO';

export type TipoEntrega = 'RETIRO_TIENDA' | 'DOMICILIO' | 'TRANSPORTADORA';

export interface EntregaHistorial {
  id: number;
  estado_anterior: EstadoEntrega | null;
  estado_nuevo: EstadoEntrega;
  observaciones: string | null;
  usuario_id: number;
  usuario_nombre?: string;
  created_at: string;
}

export interface EntregaVenta {
  id: number;
  empresa_id: number;
  venta_id: number;
  venta_consecutivo?: string;
  venta_fecha?: string;
  venta_total?: number;
  venta_estado?: EstadoVenta;
  cliente_id?: number;
  cliente_nombre?: string;
  cliente_identificacion?: string;
  sucursal_id: number;
  sucursal_nombre?: string;
  estado_entrega: EstadoEntrega;
  tipo_entrega: TipoEntrega;
  direccion_entrega: string | null;
  receptor_nombre: string | null;
  receptor_telefono: string | null;
  transportadora: string | null;
  numero_guia: string | null;
  fecha_estimada_entrega: string | null;
  fecha_entrega_real: string | null;
  usuario_responsable_id: number | null;
  usuario_responsable_nombre?: string;
  observaciones: string | null;
  detalles_venta?: VentaDetalle[];
  historial?: EntregaHistorial[];
  created_at: string;
  updated_at: string;
}

export interface ListaEntregasResponse {
  data: EntregaVenta[];
  page: number;
  page_size: number;
  total: number;
  resumen_estados: Record<string, number>;
}

export interface ListarEntregasFiltros {
  estado_entrega?: EstadoEntrega | '';
  tipo_entrega?: TipoEntrega | '';
  venta_id?: number;
  q?: string;
  page?: number;
  page_size?: number;
}

export interface ActualizarEntregaRequest {
  tipo_entrega?: TipoEntrega;
  direccion_entrega?: string | null;
  receptor_nombre?: string | null;
  receptor_telefono?: string | null;
  transportadora?: string | null;
  numero_guia?: string | null;
  fecha_estimada_entrega?: string | null;
  observaciones?: string | null;
}

export interface CambiarEstadoEntregaRequest {
  estado_entrega: EstadoEntrega;
  observaciones?: string | null;
}
