export type TemperaturaLead = 'FRIO' | 'TIBIO' | 'CALIENTE';

export interface Moneda {
  id: number;
  codigo_iso: string;
  nombre_moneda: string;
  simbolo: string;
}

export type EstadoCampana = 'BORRADOR' | 'PROGRAMADA' | 'ACTIVA' | 'PAUSADA' | 'FINALIZADA';

export type TipoAtribucionCampana = 'first_touch' | 'last_touch' | 'influencia';

export interface TipoCampana {
  id: number;
  empresa_id: number;
  nombre: string;
  descripcion: string | null;
  activo: boolean;
  created_at: string;
  updated_at: string;
}

export interface CrearTipoCampanaRequest {
  nombre: string;
  descripcion?: string;
  activo?: boolean;
}

export interface ActualizarTipoCampanaRequest {
  nombre?: string;
  descripcion?: string;
  activo?: boolean;
}

export interface Campana {
  id: number;
  empresa_id: number;
  tipo_campana_id: number;
  origen_id: number | null;
  moneda_id: number | null;
  nombre: string;
  descripcion: string | null;
  objetivo: string | null;
  fecha_inicio: string;
  fecha_fin: string | null;
  presupuesto: number | null;
  estado: EstadoCampana;
  created_by: number;
  created_at: string;
  updated_at: string;
}

export interface ListaCampanasResponse {
  data: Campana[];
  page: number;
  page_size: number;
  total: number;
}

export interface ListarCampanasFiltros {
  tipo_campana_id?: number;
  origen_id?: number;
  estado?: EstadoCampana | '';
  fecha_desde?: string;
  fecha_hasta?: string;
  q?: string;
  page?: number;
  page_size?: number;
}

export interface CrearCampanaRequest {
  tipo_campana_id: number;
  origen_id?: number | null;
  moneda_id?: number | null;
  nombre: string;
  descripcion?: string;
  objetivo?: string;
  fecha_inicio: string;
  fecha_fin?: string;
  presupuesto?: number | null;
  estado?: EstadoCampana;
}

export interface ActualizarCampanaRequest {
  tipo_campana_id?: number;
  origen_id?: number | null;
  moneda_id?: number | null;
  nombre?: string;
  descripcion?: string;
  objetivo?: string;
  fecha_inicio?: string;
  fecha_fin?: string;
  presupuesto?: number | null;
}

export interface GastoPorMonedaResumen {
  moneda_id: number;
  total_gastado: number;
  cantidad_gastos: number;
}

export interface IndicadoresCampana {
  campana_id: number;
  empresa_id: number;
  nombre: string;
  estado: EstadoCampana;
  moneda_id: number | null;
  presupuesto: number | null;
  total_leads: number;
  gasto_acumulado: number | null;
  presupuesto_disponible: number | null;
  gastos_por_moneda: GastoPorMonedaResumen[];
}

export interface AsociarLeadCampanaRequest {
  lead_id: number;
  tipo_atribucion?: TipoAtribucionCampana;
  utm_source?: string;
  utm_medium?: string;
  utm_campaign?: string;
  utm_content?: string;
  utm_term?: string;
  landing_page?: string;
  referrer_url?: string;
  external_campaign_id?: string;
  external_ad_id?: string;
}

export interface LeadAsociadoCampana {
  id: number;
  empresa_id: number;
  campana_id: number;
  lead_id: number;
  fecha_asociacion: string;
  tipo_atribucion: TipoAtribucionCampana | null;
  utm_source: string | null;
  utm_medium: string | null;
  utm_campaign: string | null;
  utm_content: string | null;
  utm_term: string | null;
  landing_page: string | null;
  referrer_url: string | null;
  external_campaign_id: string | null;
  external_ad_id: string | null;
  lead_nombre: string;
  lead_apellido: string;
  lead_email: string | null;
  lead_telefono: string | null;
  lead_nombre_empresa: string | null;
  lead_estado_id: number;
  lead_convertido: boolean;
}

export interface ListaLeadsCampanaResponse {
  data: LeadAsociadoCampana[];
  page: number;
  page_size: number;
  total: number;
}

export interface CampanaAsociadaLead {
  id: number;
  campana_id: number;
  lead_id: number;
  fecha_asociacion: string;
  tipo_atribucion: TipoAtribucionCampana | null;
  campana_nombre: string;
  campana_estado: EstadoCampana;
}

export interface GastoCampana {
  id: number;
  empresa_id: number;
  campana_id: number;
  fecha: string;
  concepto: string;
  categoria_gasto: string | null;
  valor: number;
  moneda_id: number;
  proveedor_tercero_empresa_rol_id: number | null;
  created_by: number;
  created_at: string;
  updated_at: string;
}

export interface ListaGastosCampanaResponse {
  data: GastoCampana[];
  page: number;
  page_size: number;
  total: number;
}

export interface CrearGastoCampanaRequest {
  fecha: string;
  concepto: string;
  categoria_gasto?: string;
  valor: number;
  moneda_id: number;
  proveedor_tercero_empresa_rol_id?: number | null;
}

export interface ActualizarGastoCampanaRequest {
  fecha?: string;
  concepto?: string;
  categoria_gasto?: string;
  valor?: number;
  moneda_id?: number;
  proveedor_tercero_empresa_rol_id?: number | null;
}

export interface OrigenLead {
  id: number;
  empresa_id: number;
  nombre: string;
  activo: boolean;
  created_at: string;
  updated_at: string;
}

export interface CrearOrigenLeadRequest {
  empresa_id: number;
  nombre: string;
  activo?: boolean;
}

export interface ActualizarOrigenLeadRequest {
  nombre?: string;
  activo?: boolean;
}

export interface EstadoLead {
  id: number;
  empresa_id: number;
  nombre: string;
  orden: number;
  es_estado_final: boolean;
  created_at: string;
  updated_at: string;
}

export interface CrearEstadoLeadRequest {
  empresa_id: number;
  nombre: string;
  orden?: number;
  es_estado_final?: boolean;
}

export interface ActualizarEstadoLeadRequest {
  nombre?: string;
  orden?: number;
  es_estado_final?: boolean;
}

export interface EtapaOportunidad {
  id: number;
  empresa_id: number;
  nombre: string;
  orden: number;
  probabilidad_pct: number;
  es_ganada: boolean;
  es_perdida: boolean;
  activo: boolean;
  created_at: string;
  updated_at: string;
}

export interface CrearEtapaOportunidadRequest {
  empresa_id: number;
  nombre: string;
  orden?: number;
  probabilidad_pct?: number;
  es_ganada?: boolean;
  es_perdida?: boolean;
  activo?: boolean;
}

export interface ActualizarEtapaOportunidadRequest {
  nombre?: string;
  orden?: number;
  probabilidad_pct?: number;
  es_ganada?: boolean;
  es_perdida?: boolean;
  activo?: boolean;
}

export interface MotivoDescarteLead {
  id: number;
  empresa_id: number;
  descripcion: string;
  activo: boolean;
  created_at: string;
  updated_at: string;
}

export interface CrearMotivoDescarteRequest {
  empresa_id: number;
  descripcion: string;
  activo?: boolean;
}

export interface ActualizarMotivoDescarteRequest {
  descripcion?: string;
  activo?: boolean;
}

export interface Lead {
  id: number;
  empresa_id: number;
  sucursal_id: number | null;
  origen_id: number;
  estado_id: number;
  motivo_descarte_id: number | null;
  usuario_asignado_id: number | null;
  nombre: string;
  apellido: string;
  nombre_empresa: string | null;
  cargo: string | null;
  email: string | null;
  telefono: string | null;
  usuario_facebook: string | null;
  temperatura: TemperaturaLead;
  score: number;
  valor_estimado: number;
  moneda_id: number | null;
  convertido: boolean;
  convertido_tercero_empresa_rol_id: number | null;
  fecha_conversion: string | null;
  created_by: number;
  created_at: string;
  updated_at: string;
}

export interface ListaLeadsResponse {
  data: Lead[];
  page: number;
  page_size: number;
  total: number;
}

export interface ListarLeadsFiltros {
  empresa_id: number;
  sucursal_id?: number;
  origen_id?: number;
  estado_id?: number;
  temperatura?: TemperaturaLead | '';
  convertido?: boolean | null;
  q?: string;
  page?: number;
  page_size?: number;
}

export interface CrearLeadRequest {
  empresa_id: number;
  sucursal_id?: number | null;
  origen_id: number;
  estado_id: number;
  motivo_descarte_id?: number | null;
  usuario_asignado_id?: number | null;
  nombre: string;
  apellido: string;
  nombre_empresa?: string | null;
  cargo?: string | null;
  email?: string | null;
  telefono?: string | null;
  usuario_facebook?: string | null;
  temperatura?: TemperaturaLead;
  score?: number;
  valor_estimado?: number;
  created_by: number;
}

export interface ActualizarLeadRequest {
  sucursal_id?: number | null;
  origen_id?: number;
  estado_id?: number;
  motivo_descarte_id?: number | null;
  usuario_asignado_id?: number | null;
  nombre?: string;
  apellido?: string;
  nombre_empresa?: string | null;
  cargo?: string | null;
  email?: string | null;
  telefono?: string | null;
  usuario_facebook?: string | null;
  temperatura?: TemperaturaLead;
  score?: number;
  valor_estimado?: number;
}

export interface CambiarEstadoLeadRequest {
  estado_id: number;
  motivo_descarte_id?: number | null;
}

export interface ConvertirLeadRequest {
  estado_id?: number;
}

export type PrioridadOportunidad = 'BAJA' | 'MEDIA' | 'ALTA';

export interface Oportunidad {
  id: number;
  empresa_id: number;
  sucursal_id: number | null;
  lead_id: number | null;
  campana_id: number | null;
  tercero_id: number | null;
  tercero_nombre?: string;
  lista_precio_id: number | null;
  venta_id: number | null;
  venta_consecutivo?: string;
  estado_oportunidad_id: number;
  motivo_descarte_id: number | null;
  usuario_asignado_id: number | null;
  titulo: string;
  descripcion: string | null;
  nombre_cliente: string | null;
  valor_estimado: number;
  moneda_id: number | null;
  probabilidad_pct: number;
  fecha_cierre_estimada: string | null;
  fecha_cierre_real: string | null;
  prioridad: PrioridadOportunidad;
  created_by: number;
  created_at: string;
  updated_at: string;
}

export interface ListaOportunidadesResponse {
  data: Oportunidad[];
  page: number;
  page_size: number;
  total: number;
}

export interface ListarOportunidadesFiltros {
  empresa_id: number;
  estado_oportunidad_id?: number;
  lead_id?: number;
  campana_id?: number;
  prioridad?: PrioridadOportunidad | '';
  q?: string;
  page?: number;
  page_size?: number;
}

export interface CrearOportunidadRequest {
  empresa_id: number;
  sucursal_id?: number | null;
  lead_id?: number | null;
  campana_id?: number | null;
  tercero_id?: number | null;
  lista_precio_id?: number | null;
  estado_oportunidad_id: number;
  motivo_descarte_id?: number | null;
  titulo: string;
  descripcion?: string;
  nombre_cliente?: string;
  valor_estimado?: number;
  moneda_id?: number | null;
  probabilidad_pct?: number;
  fecha_cierre_estimada?: string;
  prioridad?: PrioridadOportunidad;
  created_by: number;
}

export interface ActualizarOportunidadRequest {
  lead_id?: number | null;
  campana_id?: number | null;
  tercero_id?: number | null;
  lista_precio_id?: number | null;
  estado_oportunidad_id?: number;
  motivo_descarte_id?: number | null;
  titulo?: string;
  descripcion?: string;
  nombre_cliente?: string;
  valor_estimado?: number;
  moneda_id?: number | null;
  probabilidad_pct?: number;
  fecha_cierre_estimada?: string;
  prioridad?: PrioridadOportunidad;
}

export interface CambiarEstadoOportunidadRequest {
  estado_oportunidad_id: number;
  motivo_descarte_id?: number | null;
}

// =====================================================================
// Integración CRM <-> ERP: Ítems, Cotizaciones, Ventas y Perfil 360°
// =====================================================================

export interface OportunidadItem {
  id: number;
  empresa_id: number;
  oportunidad_id: number;
  articulo_id: number;
  articulo_codigo?: string;
  articulo_nombre?: string;
  lista_precio_id: number | null;
  descripcion: string | null;
  cantidad: number;
  precio_unitario: number;
  descuento_pct: number;
  impuesto_pct: number;
  subtotal: number;
  impuesto: number;
  total: number;
  stock_disponible: number;
  notas: string | null;
  created_at: string;
  updated_at: string;
}

export interface CrearOportunidadItemRequest {
  articulo_id: number;
  lista_precio_id?: number | null;
  descripcion?: string;
  cantidad: number;
  precio_unitario?: number;
  descuento_pct?: number;
  impuesto_pct?: number;
  notas?: string;
}

export interface ActualizarOportunidadItemRequest {
  lista_precio_id?: number | null;
  descripcion?: string;
  cantidad?: number;
  precio_unitario?: number;
  descuento_pct?: number;
  impuesto_pct?: number;
  notas?: string;
}

export interface CatalogoArticuloERPItem {
  id: number;
  codigo: string;
  nombre: string;
  tipo_articulo: string;
  precio_sugerido: number;
  impuesto_pct: number;
  stock_disponible: number;
}

export type EstadoCotizacion = 'BORRADOR' | 'ENVIADA' | 'APROBADA' | 'RECHAZADA' | 'VENCIDA';

export interface CotizacionDetalle {
  id: number;
  articulo_id: number;
  articulo_codigo?: string;
  articulo_nombre?: string;
  descripcion: string | null;
  cantidad: number;
  precio_unitario: number;
  descuento_pct: number;
  impuesto_pct: number;
  subtotal: number;
  impuesto: number;
  total: number;
}

export interface Cotizacion {
  id: number;
  empresa_id: number;
  sucursal_id: number | null;
  oportunidad_id: number;
  tercero_id: number | null;
  tercero_nombre?: string;
  lista_precio_id: number | null;
  moneda_id: number | null;
  consecutivo: string;
  version: number;
  estado: EstadoCotizacion;
  fecha_emision: string;
  fecha_validez: string | null;
  subtotal: number;
  total_descuento: number;
  total_impuesto: number;
  total: number;
  condiciones_comerciales: string | null;
  notas: string | null;
  venta_id: number | null;
  created_by: number;
  created_at: string;
  updated_at: string;
  detalles?: CotizacionDetalle[];
}

export interface CrearCotizacionRequest {
  fecha_emision?: string;
  fecha_validez?: string;
  tercero_id?: number | null;
  lista_precio_id?: number | null;
  moneda_id?: number | null;
  condiciones_comerciales?: string;
  notas?: string;
}

export interface ConvertirOportunidadAVentaRequest {
  cotizacion_id?: number | null;
  sucursal_id?: number | null;
  ubicacion_id?: number | null;
  cliente_id?: number | null;
  estado?: 'BORRADOR' | 'REGISTRADA' | 'PAGADA';
  fecha_venta?: string;
  fecha_vencimiento?: string;
  observaciones?: string;
  puntos_redimir?: number | null;
}

export interface ConvertirOportunidadAVentaResponse {
  oportunidad: Oportunidad;
  venta: {
    id: number;
    consecutivo: string;
    estado: string;
    total: number;
    puntos_redimidos: number;
    descuento_lealtad: number;
  };
}

export interface ResumenERPLealtadCuenta {
  cuenta_id: number;
  programa_id: number;
  programa_codigo: string;
  programa_nombre: string;
  estado: string;
  saldo_puntos: number;
  valor_punto_redencion: number;
  valor_equivalente: number;
  permite_redimir: boolean;
}

export interface ResumenERPVentaItem {
  id: number;
  consecutivo: string;
  fecha_venta: string;
  estado: string;
  total: number;
}

export interface ResumenERPTercero {
  tercero_id: number;
  tipo_identificacion: string;
  numero_identificacion: string;
  razon_social: string;
  email: string | null;
  telefono: string | null;
  total_ventas: number;
  monto_acumulado_ventas: number;
  ultima_venta_fecha: string | null;
  ventas_recientes: ResumenERPVentaItem[];
  total_puntos_disponibles: number;
  valor_puntos_estimado: number;
  cuentas_lealtad: ResumenERPLealtadCuenta[];
}

// =====================================================================
// Resumen CRM (Dashboard comercial) & Actividades
// =====================================================================

export interface EtapaPipelineResumen {
  estado_id: number;
  nombre: string;
  orden: number;
  es_estado_final: boolean;
  cantidad: number;
  valor_estimado: number;
}

export interface TemperaturaResumen {
  temperatura: TemperaturaLead;
  cantidad: number;
  valor_estimado: number;
}

export interface EtapaOportunidadResumen {
  etapa_id: number;
  nombre: string;
  orden: number;
  probabilidad_pct: number;
  es_ganada: boolean;
  es_perdida: boolean;
  cantidad: number;
  valor_estimado: number;
  valor_ponderado: number;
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
  total_oportunidades: number;
  oportunidades_abiertas: number;
  oportunidades_ganadas: number;
  oportunidades_perdidas: number;
  valor_pipeline_abierto: number;
  valor_pipeline_ponderado: number;
  valor_ganado: number;
  total_cotizaciones: number;
  cotizaciones_aprobadas: number;
  ventas_desde_crm: number;
  por_etapa_oportunidad: EtapaOportunidadResumen[];
}

export type TipoActividadCRM = 'LLAMADA' | 'CORREO' | 'REUNION' | 'WHATSAPP' | 'TAREA' | 'NOTA';
export type EstadoActividadCRM = 'PENDIENTE' | 'COMPLETADA' | 'CANCELADA';

export interface ActividadCRM {
  id: number;
  lead_id: number;
  usuario_id: number;
  tipo_actividad: TipoActividadCRM;
  fecha_actividad: string;
  fecha_vencimiento: string | null;
  estado: EstadoActividadCRM;
  asunto: string;
  observaciones: string | null;
  created_at: string;
  updated_at: string;
}

export interface ListaActividadesResponse {
  data: ActividadCRM[];
  page: number;
  page_size: number;
  total: number;
}

export interface ListarActividadesFiltros {
  empresa_id?: number;
  usuario_id?: number;
  tipo_actividad?: TipoActividadCRM | '';
  estado?: EstadoActividadCRM | '';
  solo_vencidas?: boolean;
  page?: number;
  page_size?: number;
}

export interface CrearActividadRequest {
  usuario_id: number;
  tipo_actividad: TipoActividadCRM;
  fecha_actividad?: string;
  fecha_vencimiento?: string | null;
  estado?: EstadoActividadCRM;
  asunto: string;
  observaciones?: string;
}

export interface ActualizarActividadRequest {
  tipo_actividad?: TipoActividadCRM;
  fecha_actividad?: string;
  fecha_vencimiento?: string | null;
  estado?: EstadoActividadCRM;
  asunto?: string;
  observaciones?: string;
}
