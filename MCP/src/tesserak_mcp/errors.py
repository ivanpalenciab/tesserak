"""Errores de dominio con códigos HTTP y mensajes equivalentes a backend/internal/httpx y auth."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(eq=False)
class AppError(Exception):
    """Error de dominio con código HTTP, código estable y mensaje orientado al cliente."""

    status: int
    code: str
    message: str
    details: Any = None

    def __post_init__(self) -> None:
        super().__init__(self.message)

    def to_payload(self) -> dict[str, Any]:
        """Formato JSON idéntico a httpx.RespondError en el backend Go."""
        err: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
        }
        if self.details is not None:
            err["details"] = self.details
        return {"error": err}


# Errores de autenticación (paridad con backend/internal/auth/service.go)
ERR_CREDENCIALES_INVALIDAS = AppError(
    status=401,
    code="credenciales_invalidas",
    message="usuario/correo o contraseña incorrectos",
)
ERR_USUARIO_INACTIVO = AppError(
    status=403,
    code="usuario_inactivo",
    message="Tu usuario se encuentra inactivo. Comunícate con el administrador de tu empresa.",
)
ERR_EMPRESA_INACTIVA = AppError(
    status=403,
    code="empresa_inactiva",
    message=(
        "La empresa a la que pertenece tu cuenta se encuentra suspendida o inactiva. "
        "Comunícate con el administrador de la plataforma."
    ),
)
ERR_EMPRESA_REQUERIDA = AppError(
    status=409,
    code="empresa_requerida",
    message="el usuario o correo existe en varias empresas; indique el identificador fiscal de su empresa",
)
ERR_IDENTIFICADOR_VACIO = AppError(
    status=400,
    code="validacion",
    message="debe indicar un correo electrónico o nombre de usuario",
)
ERR_PASSWORD_INVALIDA = AppError(
    status=400,
    code="validacion",
    message="la contraseña es obligatoria y debe tener entre 1 y 72 caracteres",
)
ERR_IDENTIFICADOR_LARGO = AppError(
    status=400,
    code="validacion",
    message="el identificador no puede superar 255 caracteres",
)
ERR_IDENTIFICADOR_FISCAL_LARGO = AppError(
    status=400,
    code="validacion",
    message="el identificador fiscal no puede superar 50 caracteres",
)

# Errores de autorización / middlewares (paridad con backend/internal/auth/middleware.go)
ERR_NO_AUTENTICADO = AppError(
    status=401,
    code="no_autenticado",
    message="token de autenticación requerido o inválido",
)
ERR_SOLO_ADMINISTRADOR = AppError(
    status=403,
    code="solo_administrador",
    message="esta acción requiere el rol de sistema ADMINISTRADOR",
)
ERR_SOLO_ADMIN_O_SUCURSAL = AppError(
    status=403,
    code="permiso_denegado",
    message="esta acción requiere rol ADMINISTRADOR o ADMINISTRADOR_SUCURSAL",
)
ERR_SUCURSAL_NO_AUTORIZADA = AppError(
    status=403,
    code="sucursal_no_autorizada",
    message="no tiene permisos para operar sobre una o más de las sucursales indicadas",
)
ERR_PERMISO_DENEGADO = AppError(
    status=403,
    code="permiso_denegado",
    message="no tiene permisos para realizar esta acción con sus roles actuales",
)
ERR_PERMISO_GESTOR_VENTAS = AppError(
    status=403,
    code="permiso_denegado",
    message="el rol Gestor de ventas no tiene permisos para realizar esta acción",
)
ERR_PERMISO_ASESOR_COMERCIAL = AppError(
    status=403,
    code="permiso_denegado",
    message="el rol Asesor comercial no tiene permisos para realizar esta acción",
)
ERR_MODULO_INACTIVO = AppError(
    status=403,
    code="modulo_inactivo",
    message="el módulo solicitado no se encuentra activo para tu empresa",
)

# Errores del módulo de Ventas y Entregas (paridad con backend/internal/ventas)
ERR_VENTA_NO_ENCONTRADA = AppError(
    status=404,
    code="venta_no_encontrada",
    message="la venta no existe",
)
ERR_CONSECUTIVO_DUPLICADO = AppError(
    status=409,
    code="consecutivo_duplicado",
    message="ya existe una venta activa con ese consecutivo en la empresa",
)
ERR_REFERENCIA_INVALIDA = AppError(
    status=422,
    code="referencia_invalida",
    message=(
        "alguna de las referencias indicadas (sucursal, ubicación, cliente, moneda o artículo) "
        "no es válida"
    ),
)
ERR_CLIENTE_INVALIDO = AppError(
    status=422,
    code="cliente_invalido",
    message="el cliente indicado no existe, está inactivo o no tiene el rol CLIENTE",
)
ERR_METODO_PAGO_INVALIDO = AppError(
    status=422,
    code="metodo_pago_invalido",
    message="el método de pago indicado no existe, está inactivo o no pertenece a la empresa",
)
ERR_UBICACION_REQUERIDA = AppError(
    status=422,
    code="ubicacion_requerida",
    message="no existe una ubicación activa configurada para descontar el inventario",
)
ERR_ARTICULOS_INVALIDOS = AppError(
    status=422,
    code="articulo_invalido",
    message="uno o más artículos indicados no existen o no pertenecen a la empresa",
)
ERR_FECHA_INVALIDA = AppError(
    status=400,
    code="fecha_invalida",
    message="el formato de fecha debe ser YYYY-MM-DD o RFC3339",
)
ERR_FECHAS_INVALIDAS = AppError(
    status=400,
    code="fechas_invalidas",
    message="fecha_vencimiento debe ser mayor o igual a fecha_venta",
)
ERR_ENTREGA_NO_ENCONTRADA = AppError(
    status=404,
    code="entrega_no_encontrada",
    message="el registro de entrega no existe",
)
ERR_TIPO_DOCUMENTO_NO_ENCONTRADO = AppError(
    status=404,
    code="tipo_documento_no_encontrado",
    message="el tipo de documento no existe o está inactivo",
)
ERR_SECUENCIA_NO_ENCONTRADA = AppError(
    status=404,
    code="secuencia_no_encontrada",
    message="la secuencia de documento no existe",
)
ERR_SECUENCIA_INACTIVA = AppError(
    status=422,
    code="secuencia_inactiva",
    message="la secuencia de consecutivos para este tipo de documento está inactiva",
)
ERR_CONSUMIDOR_FINAL_SIN_LEALTAD = AppError(
    status=400,
    code="consumidor_final_sin_lealtad",
    message="Consumidor Final no puede redimir puntos de lealtad",
)
ERR_MIEMBRO_LEALTAD_NO_ENCONTRADO = AppError(
    status=404,
    code="miembro_no_encontrado",
    message="el cliente no tiene una cuenta de lealtad registrada",
)
ERR_REDENCION_NO_PERMITIDA = AppError(
    status=422,
    code="redencion_no_permitida",
    message="el cliente no tiene una cuenta de lealtad activa habilitada para redimir en esta empresa",
)
ERR_SALDO_PUNTOS_INSUFICIENTE = AppError(
    status=409,
    code="saldo_insuficiente",
    message="el cliente no tiene saldo de puntos suficiente para realizar la redención",
)
ERR_DESCUENTO_EXCEDE_TOTAL = AppError(
    status=400,
    code="descuento_excede_total",
    message="el descuento por puntos no puede superar el total de la venta",
)


def err_validacion(message: str) -> AppError:
    """Crea un error de validación 400 consistente con httpx.BindError."""
    return AppError(status=400, code="validacion", message=message)


def err_stock_insuficiente(
    articulo_id: int,
    ubicacion_id: int,
    disponible: float,
    requerido: float,
) -> AppError:
    """Error 409 idéntico a inventario.aplicarSalida cuando falta stock."""
    return AppError(
        status=409,
        code="stock_insuficiente",
        message=(
            f"stock insuficiente para el artículo #{articulo_id} en la ubicación #{ubicacion_id} "
            f"(disponible: {disponible:.2f}, requerido: {requerido:.2f})"
        ),
    )


# Errores del módulo CRM (paridad con backend/internal/crm)
ERR_CRM_ORIGEN_NO_ENCONTRADO = AppError(
    status=404,
    code="origen_no_encontrado",
    message="el origen de lead no existe",
)
ERR_CRM_ESTADO_NO_ENCONTRADO = AppError(
    status=404,
    code="estado_no_encontrado",
    message="el estado de lead no existe",
)
ERR_CRM_MOTIVO_NO_ENCONTRADO = AppError(
    status=404,
    code="motivo_descarte_no_encontrado",
    message="el motivo de descarte no existe",
)
ERR_CRM_ETAPA_NO_ENCONTRADA = AppError(
    status=404,
    code="etapa_oportunidad_no_encontrada",
    message="la etapa de oportunidad no existe",
)
ERR_CRM_ETAPA_CIERRE_INVALIDO = AppError(
    status=400,
    code="etapa_cierre_invalido",
    message="una etapa de oportunidad no puede ser ganada y perdida al mismo tiempo",
)
ERR_CRM_LEAD_NO_ENCONTRADO = AppError(
    status=404,
    code="lead_no_encontrado",
    message="el lead no existe",
)
ERR_CRM_ACTIVIDAD_NO_ENCONTRADA = AppError(
    status=404,
    code="actividad_no_encontrada",
    message="la actividad no existe",
)
ERR_CRM_INTERES_NO_ENCONTRADO = AppError(
    status=404,
    code="interes_no_encontrado",
    message="el interés de producto no existe",
)
ERR_CRM_LEAD_YA_CONVERTIDO = AppError(
    status=409,
    code="lead_ya_convertido",
    message="el lead ya fue convertido previamente",
)
ERR_CRM_USUARIO_OTRA_EMPRESA = AppError(
    status=422,
    code="usuario_invalido",
    message="el usuario no existe o no pertenece a la empresa",
)
ERR_CRM_ESTADO_OTRA_EMPRESA = AppError(
    status=422,
    code="estado_invalido",
    message="el estado o etapa no pertenece a la empresa",
)
ERR_CRM_INTERES_SIN_REFERENCIA = AppError(
    status=400,
    code="interes_sin_referencia",
    message="debe indicar empresa_producto_id, categoria_id o notas",
)
ERR_CRM_NOMBRE_DUPLICADO = AppError(
    status=409,
    code="duplicado",
    message="ya existe un registro con ese nombre en la empresa",
)
ERR_CRM_OPORTUNIDAD_NO_ENCONTRADA = AppError(
    status=404,
    code="oportunidad_no_encontrada",
    message="la oportunidad no existe",
)
ERR_CRM_ITEM_NO_ENCONTRADO = AppError(
    status=404,
    code="item_no_encontrado",
    message="el ítem de oportunidad no existe",
)
ERR_CRM_COTIZACION_NO_ENCONTRADA = AppError(
    status=404,
    code="cotizacion_no_encontrada",
    message="la cotización no existe",
)
ERR_CRM_COTIZACION_SIN_DETALLES = AppError(
    status=422,
    code="cotizacion_sin_detalles",
    message="la oportunidad no tiene ítems ni se enviaron detalles para cotizar",
)
ERR_CRM_COTIZACION_FECHA_VALIDEZ = AppError(
    status=400,
    code="fecha_validez_invalida",
    message="fecha_validez debe ser mayor o igual a fecha_emision",
)
ERR_CRM_COTIZACION_YA_CONVERTIDA = AppError(
    status=409,
    code="cotizacion_ya_convertida",
    message="la cotización ya fue convertida en una venta",
)
ERR_CRM_OPORTUNIDAD_YA_CONVERTIDA_VENTA = AppError(
    status=409,
    code="oportunidad_ya_convertida_venta",
    message="esta oportunidad ya fue convertida en una venta",
)
ERR_CRM_OPORTUNIDAD_SIN_ITEMS_VENTA = AppError(
    status=422,
    code="oportunidad_sin_items",
    message="agrega al menos un producto/servicio o selecciona una cotización antes de generar la venta",
)
ERR_CRM_VENTAS_NO_CONFIGURADO = AppError(
    status=500,
    code="ventas_no_configurado",
    message="el servicio de ventas no está disponible para conversión",
)
ERR_CRM_SUCURSAL_REQUERIDA_VENTA = AppError(
    status=400,
    code="sucursal_requerida",
    message="indica la sucursal para registrar la venta",
)
ERR_CRM_TIPO_CAMPANA_NO_ENCONTRADO = AppError(
    status=404,
    code="tipo_campana_no_encontrado",
    message="el tipo de campaña no existe",
)
ERR_CRM_TIPO_CAMPANA_INACTIVO = AppError(
    status=422,
    code="tipo_campana_inactivo",
    message="el tipo de campaña seleccionado no está activo",
)
ERR_CRM_CAMPANA_NO_ENCONTRADA = AppError(
    status=404,
    code="campana_no_encontrada",
    message="la campaña no existe",
)
ERR_CRM_CAMPANA_LEAD_NO_ENCONTRADO = AppError(
    status=404,
    code="asociacion_no_encontrada",
    message="la asociación entre campaña y lead no existe",
)
ERR_CRM_CAMPANA_GASTO_NO_ENCONTRADO = AppError(
    status=404,
    code="gasto_no_encontrado",
    message="el gasto de campaña no existe",
)
ERR_CRM_RANGO_FECHAS_INVALIDO = AppError(
    status=400,
    code="rango_fechas_invalido",
    message="la fecha de finalización no puede ser anterior a la fecha de inicio",
)
ERR_CRM_MONEDA_REQUERIDA_PRESUPUESTO = AppError(
    status=400,
    code="moneda_requerida",
    message="cuando se define un presupuesto debe indicarse moneda_id",
)
ERR_CRM_TRANSICION_ESTADO_INVALIDA = AppError(
    status=409,
    code="transicion_estado_invalida",
    message="la transición de estado solicitada no está permitida",
)
ERR_CRM_CAMPANA_NO_HABILITADA = AppError(
    status=409,
    code="campana_no_habilitada",
    message="la campaña no está habilitada para asociar leads (debe estar PROGRAMADA, ACTIVA o PAUSADA)",
)
ERR_CRM_CAMPANA_FINALIZADA = AppError(
    status=409,
    code="campana_finalizada",
    message="no se permiten modificaciones en una campaña finalizada",
)
ERR_CRM_ASOCIACION_DUPLICADA = AppError(
    status=409,
    code="asociacion_duplicada",
    message="el lead ya se encuentra asociado a esta campaña",
)
ERR_CRM_FIRST_TOUCH_DUPLICADO = AppError(
    status=409,
    code="first_touch_duplicado",
    message="el lead ya tiene una campaña registrada con atribución first_touch",
)
ERR_CRM_MONEDA_INCOMPATIBLE = AppError(
    status=422,
    code="moneda_incompatible",
    message="la moneda del gasto debe coincidir con la moneda configurada en la campaña",
)

# Errores de Terceros (paridad con backend/internal/terceros)
ERR_TERCERO_NO_ENCONTRADO = AppError(
    status=404,
    code="tercero_no_encontrado",
    message="el tercero no existe",
)
ERR_ROL_TERCERO_NO_ENCONTRADO = AppError(
    status=404,
    code="rol_tercero_no_encontrado",
    message="el rol de tercero no existe",
)
ERR_ROL_TERCERO_SISTEMA = AppError(
    status=409,
    code="rol_sistema_protegido",
    message="no se puede eliminar un rol base del sistema",
)
ERR_IDENTIFICACION_DUPLICADA = AppError(
    status=409,
    code="identificacion_duplicada",
    message="ya existe un tercero activo con ese tipo y número de identificación en la empresa",
)
ERR_ROLES_TERCERO_INVALIDOS = AppError(
    status=422,
    code="roles_invalidos",
    message="uno o más roles seleccionados no existen o están inactivos",
)
ERR_SOLO_ROL_CLIENTE = AppError(
    status=403,
    code="solo_rol_cliente",
    message="el rol Gestor de ventas únicamente puede crear clientes o asignar el rol CLIENTE a terceros existentes",
)

# Errores de Productos (paridad con backend/internal/productos)
ERR_ARTICULO_NO_ENCONTRADO = AppError(
    status=404,
    code="articulo_no_encontrado",
    message="el artículo no existe",
)
ERR_TIPO_ARTICULO_INVALIDO = AppError(
    status=422,
    code="tipo_articulo_invalido",
    message="el tipo de artículo indicado no existe",
)
ERR_CODIGO_ARTICULO_DUPLICADO = AppError(
    status=409,
    code="codigo_duplicado",
    message="ya existe un artículo activo con ese código en la empresa",
)
ERR_METODO_VALORACION_REQUERIDO = AppError(
    status=400,
    code="metodo_valoracion_requerido",
    message="cuando control_inventario está activo debes seleccionar metodo_valoracion_id",
)
ERR_MODALIDAD_SERVICIO_REQUERIDA = AppError(
    status=400,
    code="modalidad_requerida",
    message="para un servicio debes seleccionar modalidad_id",
)
ERR_CATALOGO_PRODUCTO_NO_ENCONTRADO = AppError(
    status=404,
    code="catalogo_no_encontrado",
    message="el registro de catálogo no existe",
)

# Errores de Precios (paridad con backend/internal/precios)
ERR_LISTA_PRECIO_NO_ENCONTRADA = AppError(
    status=404,
    code="lista_precio_no_encontrada",
    message="la lista de precios no existe",
)
ERR_DETALLE_PRECIO_NO_ENCONTRADO = AppError(
    status=404,
    code="detalle_precio_no_encontrado",
    message="el detalle de precio no existe",
)
ERR_LISTA_PRECIO_DUPLICADA = AppError(
    status=409,
    code="nombre_duplicado",
    message="ya existe una lista de precios activa con ese nombre en la empresa",
)
ERR_VIGENCIA_INVALIDA = AppError(
    status=400,
    code="vigencia_invalida",
    message="vigencia_hasta debe ser mayor o igual a vigencia_desde",
)

# Errores de Inventario (paridad con backend/internal/inventario)
ERR_UBICACION_NO_ENCONTRADA = AppError(
    status=404,
    code="ubicacion_no_encontrada",
    message="la ubicación no existe",
)
ERR_DOCUMENTO_INV_NO_ENCONTRADO = AppError(
    status=404,
    code="documento_no_encontrado",
    message="el movimiento de inventario no existe",
)
ERR_CODIGO_UBICACION_DUPLICADO = AppError(
    status=409,
    code="codigo_duplicado",
    message="ya existe una ubicación activa con ese código en la empresa",
)
ERR_TIPO_MOV_INVALIDO = AppError(
    status=422,
    code="tipo_movimiento_invalido",
    message="el tipo de movimiento indicado no existe o está inactivo",
)
ERR_TRASLADO_MISMA_UBICACION = AppError(
    status=400,
    code="ubicaciones_iguales",
    message="en un traslado la ubicación de origen y destino deben ser diferentes",
)

# Errores de Compras (paridad con backend/internal/compras)
ERR_COMPRA_NO_ENCONTRADA = AppError(
    status=404,
    code="compra_no_encontrada",
    message="la compra no existe",
)
ERR_COMPRA_CONSECUTIVO_DUPLICADO = AppError(
    status=409,
    code="consecutivo_duplicado",
    message="ya existe una compra activa con ese consecutivo en la empresa",
)
ERR_COMPRA_FECHAS_INVALIDAS = AppError(
    status=400,
    code="fechas_invalidas",
    message="fecha_vencimiento debe ser mayor o igual a fecha_compra",
)

# Errores de Lealtad (paridad con backend/internal/lealtad)
ERR_LEALTAD_PROGRAMA_NO_ENCONTRADO = AppError(
    status=404,
    code="programa_no_encontrado",
    message="el plan de lealtad no existe",
)
ERR_LEALTAD_ADHESION_NO_ENCONTRADA = AppError(
    status=404,
    code="adhesion_no_encontrada",
    message="la empresa no se encuentra adherida a este plan de lealtad",
)
ERR_LEALTAD_CODIGO_DUPLICADO = AppError(
    status=409,
    code="codigo_duplicado",
    message="ya existe un plan de lealtad activo con ese código",
)
ERR_LEALTAD_PLAN_SISTEMA_PROTEGIDO = AppError(
    status=409,
    code="plan_sistema_protegido",
    message="el plan de lealtad por defecto del sistema no puede eliminarse ni cambiar de código",
)
ERR_LEALTAD_SIN_PERMISO_GLOBAL = AppError(
    status=403,
    code="solo_admin_plan_global",
    message="solo el administrador designado del plan global (ipalenciab) puede administrar este plan",
)
ERR_LEALTAD_SIN_PERMISO_EMPRESA = AppError(
    status=403,
    code="sin_permiso_plan",
    message="solo un administrador de la empresa propietaria puede modificar o eliminar este plan",
)
ERR_LEALTAD_MONEDA_INVALIDA = AppError(
    status=400,
    code="moneda_invalida",
    message="la moneda de referencia indicada no existe",
)
ERR_LEALTAD_VIGENCIA_INVALIDA = AppError(
    status=400,
    code="vigencia_invalida",
    message="la fecha de fin debe ser igual o posterior a la fecha de inicio",
)
ERR_LEALTAD_PLAN_NO_DISPONIBLE = AppError(
    status=409,
    code="plan_no_disponible",
    message="solo es posible adherirse u operar en planes de lealtad en estado ACTIVO",
)
ERR_LEALTAD_ADHESION_NO_PERMITIDA = AppError(
    status=403,
    code="adhesion_no_permitida",
    message="este plan es de alcance LOCAL y solo permite la adhesión de su empresa propietaria",
)
ERR_LEALTAD_REGLA_NO_ENCONTRADA = AppError(
    status=404,
    code="regla_no_encontrada",
    message="la regla de lealtad no existe",
)
ERR_LEALTAD_SIN_PERMISO_REGLA = AppError(
    status=403,
    code="sin_permiso_regla",
    message="no tiene permisos para administrar esta regla de lealtad",
)
ERR_LEALTAD_REQUIERE_ADHESION = AppError(
    status=403,
    code="requiere_adhesion",
    message="tu empresa debe estar adherida activamente a este plan para crear reglas propias",
)
ERR_LEALTAD_CUENTA_NO_ENCONTRADA = AppError(
    status=404,
    code="cuenta_no_encontrada",
    message="la cuenta de lealtad no existe o no pertenece a un plan adherido",
)
ERR_LEALTAD_CUENTA_DUPLICADA = AppError(
    status=409,
    code="cuenta_duplicada",
    message="el miembro ya tiene una cuenta registrada en este plan de lealtad",
)
ERR_LEALTAD_PAIS_INVALIDO = AppError(
    status=400,
    code="pais_invalido",
    message="el país indicado no existe",
)
ERR_LEALTAD_EMPRESA_NO_ADHERIDA = AppError(
    status=403,
    code="empresa_no_adherida",
    message="tu empresa no está adherida activamente a este plan de lealtad",
)
ERR_LEALTAD_CUENTA_INACTIVA = AppError(
    status=409,
    code="cuenta_inactiva",
    message="la cuenta de lealtad no está en estado ACTIVA",
)
ERR_LEALTAD_ACUMULACION_NO_PERMITIDA = AppError(
    status=403,
    code="acumulacion_no_permitida",
    message="la adhesión de tu empresa en este plan no permite acumular puntos",
)
ERR_LEALTAD_SIN_REGLA_APLICABLE = AppError(
    status=422,
    code="sin_regla_aplicable",
    message="ninguna regla de acumulación activa otorga puntos para el monto indicado",
)

# Errores de Empresas, Sucursales y Métodos de Pago (paridad con backend/internal/empresas)
ERR_EMPRESA_NO_ENCONTRADA = AppError(
    status=404,
    code="empresa_no_encontrada",
    message="la empresa no existe",
)
ERR_IDENTIFICADOR_FISCAL_DUPLICADO = AppError(
    status=409,
    code="identificador_fiscal_duplicado",
    message="ya existe una empresa con ese identificador fiscal",
)
ERR_SUCURSAL_NO_ENCONTRADA = AppError(
    status=404,
    code="sucursal_no_encontrada",
    message="la sucursal no existe",
)
ERR_ULTIMA_SUCURSAL = AppError(
    status=422,
    code="ultima_sucursal",
    message="no se puede eliminar la única sucursal de la empresa",
)
ERR_CIUDAD_INVALIDA = AppError(
    status=422,
    code="ciudad_invalida",
    message="la ciudad indicada no existe",
)
ERR_METODO_PAGO_NO_ENCONTRADO = AppError(
    status=404,
    code="metodo_pago_no_encontrado",
    message="el método de pago no existe en la empresa",
)
ERR_METODO_PAGO_DUPLICADO = AppError(
    status=409,
    code="metodo_pago_duplicado",
    message="ya existe un método de pago activo con ese nombre en la empresa",
)
ERR_METODO_PAGO_DEFECTO = AppError(
    status=409,
    code="metodo_pago_defecto",
    message="no se puede eliminar el método de pago por defecto (Efectivo)",
)

# Errores de Usuarios (paridad con backend/internal/usuarios)
ERR_USUARIO_NO_ENCONTRADO = AppError(
    status=404,
    code="usuario_no_encontrado",
    message="el usuario no existe",
)
ERR_SUCURSAL_REQUERIDA = AppError(
    status=400,
    code="sucursal_requerida",
    message="los usuarios no administradores deben tener al menos una sucursal asignada",
)
ERR_ROL_SISTEMA_NO_ENCONTRADO = AppError(
    status=422,
    code="rol_no_encontrado",
    message="el rol de sistema indicado no existe o está inactivo",
)
ERR_SUCURSAL_OTRA_EMPRESA = AppError(
    status=422,
    code="sucursal_otra_empresa",
    message="todas las sucursales deben pertenecer a la misma empresa",
)
ERR_EMAIL_DUPLICADO = AppError(
    status=409,
    code="email_duplicado",
    message="ya existe un usuario con ese email en la empresa",
)
ERR_USERNAME_DUPLICADO = AppError(
    status=409,
    code="nombre_usuario_duplicado",
    message="ya existe un usuario con ese nombre de usuario en la empresa",
)
ERR_PASSWORD_ACTUAL_REQUERIDA = AppError(
    status=400,
    code="password_actual_requerida",
    message="debe ingresar su contraseña actual para establecer una nueva",
)
ERR_PASSWORD_ACTUAL_INCORRECTA = AppError(
    status=422,
    code="password_actual_incorrecta",
    message="la contraseña actual es incorrecta",
)

# Errores de Consecutivos (paridad con backend/internal/consecutivos)
ERR_TIPO_DOCUMENTO_DUPLICADO = AppError(
    status=409,
    code="tipo_documento_duplicado",
    message="ya existe un tipo de documento con ese código",
)
ERR_SECUENCIA_DUPLICADA = AppError(
    status=409,
    code="secuencia_duplicada",
    message="la empresa ya tiene una secuencia configurada para ese tipo de documento",
)
