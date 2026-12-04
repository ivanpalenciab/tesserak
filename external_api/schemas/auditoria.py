from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

OrigenAuditoria = Literal[
    "PLATAFORMA_WEB",
    "API_EXTERNA",
    "WEBHOOK_SHOPIFY",
    "WEBHOOK_WOOCOMMERCE",
    "SISTEMA",
]
AccionAuditoria = Literal["CREATE", "UPDATE", "DELETE", "AUTH", "REQUEST_ERROR"]


class AuditoriaEventoResponse(BaseModel):
    id: int
    empresa_id: int | None = None
    sucursal_id: int | None = None
    usuario_id: int | None = None
    origen: str = Field(
        ...,
        description="Origen del cambio (`PLATAFORMA_WEB`, `API_EXTERNA`, `WEBHOOK_SHOPIFY`, `WEBHOOK_WOOCOMMERCE`, `SISTEMA`).",
    )
    canal_detalle: str | None = None
    accion: str
    entidad_tipo: str
    entidad_id: int | None = None
    referencia_externa: str | None = None
    idempotency_key: str | None = None
    request_id: str
    metodo_http: str
    ruta: str
    status_code: int
    exitoso: bool
    error_code: str | None = None
    duracion_ms: int
    ip_origen: str | None = None
    user_agent: str | None = None
    detalle_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ListaAuditoriaResponse(BaseModel):
    data: list[AuditoriaEventoResponse]
    page: int
    page_size: int
    total: int
