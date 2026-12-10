"""Constantes, helpers de fechas/cálculo y mapeo de errores del módulo CRM."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from psycopg import errors as pg_errors

from tesserak_mcp.errors import (
    ERR_CRM_ASOCIACION_DUPLICADA,
    ERR_CRM_FIRST_TOUCH_DUPLICADO,
    ERR_CRM_NOMBRE_DUPLICADO,
    ERR_FECHA_INVALIDA,
    ERR_REFERENCIA_INVALIDA,
    AppError,
)
from tesserak_mcp.ventas.models import escape_like, format_iso, parse_timestamp, to_float, trim_opt

# Constantes de dominio CRM (paridad con backend/internal/crm)
TEMPERATURAS = frozenset({"FRIO", "TIBIO", "CALIENTE"})
TIPOS_ACTIVIDAD = frozenset({"LLAMADA", "CORREO", "REUNION", "WHATSAPP", "TAREA", "NOTA"})
ESTADOS_ACTIVIDAD = frozenset({"PENDIENTE", "COMPLETADA", "CANCELADA"})
PRIORIDADES = frozenset({"BAJA", "MEDIA", "ALTA"})
ESTADOS_COTIZACION = frozenset({"BORRADOR", "ENVIADA", "APROBADA", "RECHAZADA", "VENCIDA"})
ESTADOS_CAMPANA = frozenset({"BORRADOR", "PROGRAMADA", "ACTIVA", "PAUSADA", "FINALIZADA"})
TIPOS_ATRIBUCION = frozenset({"first_touch", "last_touch", "influencia"})

TIPO_DOC_COTIZACION = "COTIZACION"

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100

_CAMPANA_TRANSITIONS: dict[str, frozenset[str]] = {
    "BORRADOR": frozenset({"PROGRAMADA", "ACTIVA", "PAUSADA", "FINALIZADA"}),
    "PROGRAMADA": frozenset({"BORRADOR", "ACTIVA", "PAUSADA", "FINALIZADA"}),
    "ACTIVA": frozenset({"PAUSADA", "FINALIZADA"}),
    "PAUSADA": frozenset({"ACTIVA", "FINALIZADA"}),
    "FINALIZADA": frozenset(),
}


def round2(value: float) -> float:
    return round(float(value) + 1e-12 if value >= 0 else float(value) - 1e-12, 2)


def normalizar_paginacion(page: int, page_size: int) -> tuple[int, int]:
    p = max(1, int(page or 1))
    ps = DEFAULT_PAGE_SIZE if page_size < 1 else min(MAX_PAGE_SIZE, int(page_size))
    return p, ps


def normalizar_email_opt(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip().lower()
    return cleaned if cleaned else None


def parse_date(raw: str) -> date:
    """Parsea una fecha YYYY-MM-DD (o prefijo ISO) a objeto date."""
    text = (raw or "").strip()
    if not text:
        raise ERR_FECHA_INVALIDA
    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").date()
    except ValueError as exc:
        raise ERR_FECHA_INVALIDA from exc


def parse_date_opt(raw: str | None) -> date | None:
    if raw is None or not raw.strip():
        return None
    return parse_date(raw)


def format_date(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date().isoformat()
    if isinstance(val, date):
        return val.isoformat()
    return str(val)[:10]


def calcular_totales_linea(
    cantidad: float,
    precio_unitario: float,
    descuento_pct: float,
    impuesto_pct: float,
) -> tuple[float, float, float, float]:
    """Calcula (subtotal, descuento, impuesto, total) a 2 decimales (paridad con Go)."""
    bruto = float(cantidad) * float(precio_unitario)
    descuento = round2(bruto * (float(descuento_pct) / 100.0))
    subtotal = max(0.0, round2(bruto - descuento))
    impuesto = round2(subtotal * (float(impuesto_pct) / 100.0))
    total = round2(subtotal + impuesto)
    return subtotal, descuento, impuesto, total


def es_transicion_campana_valida(actual: str, nuevo: str) -> bool:
    return nuevo in _CAMPANA_TRANSITIONS.get(actual, frozenset())


def campana_habilitada_para_leads(estado: str) -> bool:
    return estado in {"PROGRAMADA", "ACTIVA", "PAUSADA"}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def map_crm_db_error(exc: Exception) -> Exception:
    if isinstance(exc, AppError):
        return exc
    if isinstance(exc, pg_errors.UniqueViolation):
        constraint = getattr(getattr(exc, "diag", None), "constraint_name", "") or ""
        if constraint == "uq_crm_campana_leads_campana_lead":
            return ERR_CRM_ASOCIACION_DUPLICADA
        if constraint == "ux_crm_campana_leads_first_touch":
            return ERR_CRM_FIRST_TOUCH_DUPLICADO
        return ERR_CRM_NOMBRE_DUPLICADO
    if isinstance(exc, pg_errors.ForeignKeyViolation):
        return ERR_REFERENCIA_INVALIDA
    return exc


__all__ = [
    "DEFAULT_PAGE_SIZE",
    "ESTADOS_ACTIVIDAD",
    "ESTADOS_CAMPANA",
    "ESTADOS_COTIZACION",
    "MAX_PAGE_SIZE",
    "PRIORIDADES",
    "TEMPERATURAS",
    "TIPOS_ACTIVIDAD",
    "TIPOS_ATRIBUCION",
    "TIPO_DOC_COTIZACION",
    "calcular_totales_linea",
    "campana_habilitada_para_leads",
    "es_transicion_campana_valida",
    "escape_like",
    "format_date",
    "format_iso",
    "map_crm_db_error",
    "normalizar_email_opt",
    "normalizar_paginacion",
    "parse_date",
    "parse_date_opt",
    "parse_timestamp",
    "round2",
    "to_float",
    "trim_opt",
    "utc_now",
]
