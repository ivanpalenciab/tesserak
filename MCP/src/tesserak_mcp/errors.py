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
