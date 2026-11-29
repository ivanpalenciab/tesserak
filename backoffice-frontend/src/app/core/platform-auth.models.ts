export interface PlatformLoginRequest {
  identificador: string;
  password: string;
}

export interface PlatformOperador {
  id: number;
  uuid: string;
  rol_id: number;
  rol_codigo: string;
  rol_nombre: string;
  permisos?: string[];
  nombre_usuario: string;
  nombres: string;
  apellidos: string;
  email: string;
  mfa_habilitado: boolean;
  activo: boolean;
  ultimo_login_at?: string | null;
  created_at: string;
}

export interface PlatformLoginResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  operador: PlatformOperador;
}

export interface ResumenPlataforma {
  total_empresas: number;
  empresas_activas: number;
  total_usuarios_cliente: number;
  total_planes_lealtad: number;
  operadores_activos: number;
}

export interface ModuloCatalogo {
  id: number;
  codigo: string;
  nombre: string;
  descripcion?: string | null;
  orden: number;
  activo: boolean;
}

export interface MonedaBO {
  id: number;
  codigo_iso: string;
  nombre_moneda: string;
  simbolo: string;
}

export interface ModuloEmpresaResumenBO {
  modulo_id: number;
  codigo: string;
  nombre: string;
  activo: boolean;
}

export interface EmpresaBO {
  id: number;
  nombre_legal: string;
  razon_social: string;
  identificador_fiscal: string;
  email?: string | null;
  direccion?: string | null;
  activo: boolean;
  total_sucursales: number;
  total_usuarios: number;
  modulos_activos_count: number;
  modulos?: ModuloEmpresaResumenBO[];
  created_at: string;
}

export interface ModuloEmpresaBO {
  modulo_id: number;
  codigo: string;
  nombre: string;
  descripcion?: string | null;
  activo: boolean;
  fecha_activacion?: string | null;
  fecha_desactivacion?: string | null;
}

export interface PlanSistemaBO {
  id: number;
  codigo: string;
  nombre: string;
  descripcion?: string | null;
  alcance: 'LOCAL' | 'COALICION' | 'GLOBAL';
  empresa_propietaria_nombre?: string;
  es_sistema: boolean;
  moneda_referencia_id: number;
  moneda_codigo?: string;
  moneda_simbolo?: string;
  valor_punto_redencion: number;
  dias_vencimiento?: number | null;
  estado: 'ACTIVO' | 'PAUSADO' | 'INACTIVO';
  empresas_adheridas_count: number;
  puede_eliminar: boolean;
}

export interface ReglaPlanBO {
  id: number;
  programa_id: number;
  empresa_nombre?: string;
  es_global: boolean;
  nombre: string;
  tipo_regla: 'POR_MONTO' | 'BONO_FIJO' | 'MULTIPLICADOR';
  puntos_por_monto: number;
  monto_base: number;
  compra_minima: number;
  moneda_codigo?: string;
  moneda_simbolo?: string;
  prioridad: number;
  activo: boolean;
}

export interface ConciliacionBO {
  programa_id: number;
  programa_codigo: string;
  programa_nombre: string;
  valor_punto_redencion: number;
  moneda_codigo?: string;
  moneda_simbolo?: string;
  total_emitidos: number;
  total_redimidos: number;
  total_vencidos: number;
  empresas: {
    empresa_id: number;
    empresa_nombre: string;
    empresa_nit: string;
    puntos_emitidos: number;
    puntos_redimidos: number;
    puntos_reversados: number;
    puntos_vencidos: number;
    balance_neto_puntos: number;
    valor_neto: number;
  }[];
}

export interface PlataformaRolBO {
  id: number;
  codigo: string;
  nombre: string;
  descripcion?: string | null;
}

export interface AuditoriaBO {
  id: number;
  operador_username: string;
  operador_nombre: string;
  empresa_objetivo_id?: number | null;
  empresa_objetivo_nombre?: string;
  accion: string;
  entidad_tipo: string;
  entidad_id?: number | null;
  detalle_json: string;
  ip_origen?: string | null;
  created_at: string;
}
