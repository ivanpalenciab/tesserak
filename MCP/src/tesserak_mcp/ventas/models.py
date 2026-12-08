"""Modelos, constantes, DTOs y utilidades del módulo de Ventas y Entregas."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from tesserak_mcp.errors import ERR_FECHA_INVALIDA, err_validacion

# Estados de venta (ck_ven_ventas_estado)
ESTADO_BORRADOR = "BORRADOR"
ESTADO_REGISTRADA = "REGISTRADA"
ESTADO_PAGADA = "PAGADA"
ESTADO_ANULADA = "ANULADA"
ESTADOS_VENTA = frozenset({ESTADO_BORRADOR, ESTADO_REGISTRADA, ESTADO_PAGADA, ESTADO_ANULADA})

# Estados de entrega (ck_ven_entregas_estado)
ENTREGA_PENDIENTE = "PENDIENTE"
ENTREGA_CONFIRMADO = "CONFIRMADO"
ENTREGA_EMPACANDO = "EMPACANDO"
ENTREGA_LISTO_PARA_ENVIO = "LISTO_PARA_ENVIO"
ENTREGA_EN_CAMINO = "EN_CAMINO"
ENTREGA_ENTREGADO = "ENTREGADO"
ENTREGA_PARCIAL = "ENTREGA_PARCIAL"
ENTREGA_DEVUELTO = "DEVUELTO"
ENTREGA_CANCELADO = "CANCELADO"
ESTADOS_ENTREGA = frozenset(
    {
        ENTREGA_PENDIENTE,
        ENTREGA_CONFIRMADO,
        ENTREGA_EMPACANDO,
        ENTREGA_LISTO_PARA_ENVIO,
        ENTREGA_EN_CAMINO,
        ENTREGA_ENTREGADO,
        ENTREGA_PARCIAL,
        ENTREGA_DEVUELTO,
        ENTREGA_CANCELADO,
    }
)

# Tipos de entrega (ck_ven_entregas_tipo)
TIPO_ENTREGA_RETIRO_TIENDA = "RETIRO_TIENDA"
TIPO_ENTREGA_DOMICILIO = "DOMICILIO"
TIPO_ENTREGA_TRANSPORTADORA = "TRANSPORTADORA"
TIPOS_ENTREGA = frozenset(
    {
        TIPO_ENTREGA_RETIRO_TIENDA,
        TIPO_ENTREGA_DOMICILIO,
        TIPO_ENTREGA_TRANSPORTADORA,
    }
)

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100


@dataclass
class VentaDetalleInput:
    articulo_id: int
    cantidad: float
    precio_unitario: float
    descripcion: str | None = None
    impuesto: float | None = None


@dataclass
class CrearVentaRequest:
    fecha_venta: str
    detalles: list[VentaDetalleInput]
    sucursal_id: int | None = None
    ubicacion_id: int | None = None
    cliente_id: int | None = None
    consecutivo: str = ""
    moneda_id: int | None = None
    metodo_pago_id: int | None = None
    estado: str | None = None
    fecha_vencimiento: str | None = None
    observaciones: str | None = None
    puntos_redimir: int | None = None


@dataclass
class ActualizarVentaRequest:
    sucursal_id: int | None = None
    ubicacion_id: int | None = None
    cliente_id: int | None = None
    consecutivo: str | None = None
    moneda_id: int | None = None
    metodo_pago_id: int | None = None
    estado: str | None = None
    fecha_venta: str | None = None
    fecha_vencimiento: str | None = None
    limpiar_fecha_vencimiento: bool = False
    observaciones: str | None = None
    detalles: list[VentaDetalleInput] | None = None


@dataclass
class ListarVentasQuery:
    sucursal_id: int = 0
    sucursal_ids_scope: list[int] | None = None
    ubicacion_id: int = 0
    cliente_id: int = 0
    estado: str = ""
    fecha_desde: str = ""
    fecha_hasta: str = ""
    q: str = ""
    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE


@dataclass
class ListarEntregasQuery:
    estado_entrega: str = ""
    tipo_entrega: str = ""
    venta_id: int = 0
    sucursal_id: int = 0
    sucursal_ids_scope: list[int] | None = None
    q: str = ""
    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE


@dataclass
class CrearEntregaRequest:
    venta_id: int
    tipo_entrega: str | None = None
    direccion_entrega: str | None = None
    receptor_nombre: str | None = None
    receptor_telefono: str | None = None
    transportadora: str | None = None
    numero_guia: str | None = None
    fecha_estimada_entrega: str | None = None
    observaciones: str | None = None


@dataclass
class ActualizarEntregaRequest:
    tipo_entrega: str | None = None
    direccion_entrega: str | None = None
    receptor_nombre: str | None = None
    receptor_telefono: str | None = None
    transportadora: str | None = None
    numero_guia: str | None = None
    fecha_estimada_entrega: str | None = None
    observaciones: str | None = None


@dataclass
class CambiarEstadoEntregaRequest:
    estado_entrega: str
    observaciones: str | None = None


def round4(value: float) -> float:
    """Redondeo estándar a 4 decimales compatible con NUMERIC(14,4) y Go round4."""
    return round(float(value) + 1e-12 if value >= 0 else float(value) - 1e-12, 4)


def to_float(value: Any) -> float:
    if value is None:
        return 0.0
    if isinstance(value, Decimal):
        return float(value)
    return float(value)


def trim_opt(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned if cleaned else None


def escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def format_iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")


def parse_timestamp(raw: str) -> datetime:
    """Parsea fecha en formato YYYY-MM-DD o RFC3339/ISO-8601 a datetime UTC."""
    text = (raw or "").strip()
    if not text:
        raise ERR_FECHA_INVALIDA
    if len(text) == 10:
        try:
            dt = datetime.strptime(text, "%Y-%m-%d")
            return dt.replace(tzinfo=timezone.utc)
        except ValueError as exc:
            raise ERR_FECHA_INVALIDA from exc
    normalized = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ERR_FECHA_INVALIDA from exc
    if dt.tzinfo is None:
        raise ERR_FECHA_INVALIDA
    return dt.astimezone(timezone.utc)


def parse_timestamp_opt(raw: str | None) -> datetime | None:
    if raw is None or not raw.strip():
        return None
    return parse_timestamp(raw)


def validate_detalles_input(detalles: list[VentaDetalleInput]) -> None:
    """Valida los ítems de detalle de una venta (paridad con binding Gin)."""
    if not detalles:
        raise err_validacion("debe incluir al menos un artículo en detalles")
    for idx, item in enumerate(detalles, start=1):
        if item.articulo_id <= 0:
            raise err_validacion(f"detalles[{idx}].articulo_id debe ser un entero positivo")
        if item.cantidad <= 0:
            raise err_validacion(f"detalles[{idx}].cantidad debe ser mayor a 0")
        if item.precio_unitario < 0:
            raise err_validacion(f"detalles[{idx}].precio_unitario debe ser mayor o igual a 0")
        if item.descripcion is not None and len(item.descripcion) > 255:
            raise err_validacion(f"detalles[{idx}].descripcion no puede superar 255 caracteres")


def build_detalles_calculados(
    inputs: list[VentaDetalleInput],
    tarifas: dict[int, float],
) -> tuple[list[dict[str, Any]], float, float, float]:
    """Calcula subtotal, IVA automático por tarifa de artículo y total (paridad con Go buildDetalles)."""
    detalles: list[dict[str, Any]] = []
    subtotal = 0.0
    total_iva = 0.0
    total = 0.0

    for item in inputs:
        precio = float(item.precio_unitario)
        sub = round4(item.cantidad * precio)
        tarifa = float(tarifas.get(item.articulo_id, 0.0))
        imp = round4(sub * tarifa / 100.0)
        tot = round4(sub + imp)

        detalles.append(
            {
                "articulo_id": item.articulo_id,
                "descripcion": trim_opt(item.descripcion),
                "cantidad": float(item.cantidad),
                "precio_unitario": precio,
                "subtotal": sub,
                "impuesto": imp,
                "total": tot,
            }
        )
        subtotal = round4(subtotal + sub)
        total_iva = round4(total_iva + imp)
        total = round4(total + tot)

    return detalles, subtotal, total_iva, total
