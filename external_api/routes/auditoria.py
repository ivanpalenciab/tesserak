from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from config.db import get_db
from schemas.auditoria import AccionAuditoria, ListaAuditoriaResponse, OrigenAuditoria
from schemas.auth import TokenClaimsResponse
from services.auditoria_service import list_auditoria_eventos
from services.authorization import require_admin

router = APIRouter(
    prefix="/api/v1/auditoria",
    tags=["Auditoría"],
)


@router.get(
    "",
    response_model=ListaAuditoriaResponse,
    status_code=status.HTTP_200_OK,
    summary="Consultar línea de tiempo unificada de auditoría",
    description=(
        "Consulta los eventos registrados en `auditoria_eventos` para la empresa autenticada "
        "(acceso exclusivo para rol `ADMINISTRADOR`).\n\n"
        "Permite diferenciar fácilmente los cambios realizados desde la plataforma interna "
        "(`origen=PLATAFORMA_WEB`) frente a los ejecutados por integraciones externas "
        "(`origen=API_EXTERNA`, `WEBHOOK_SHOPIFY`, `WEBHOOK_WOOCOMMERCE`)."
    ),
)
def listar_auditoria_endpoint(
    origen: OrigenAuditoria | None = Query(
        default=None,
        description="Filtra por origen (`PLATAFORMA_WEB`, `API_EXTERNA`, `WEBHOOK_SHOPIFY`, `WEBHOOK_WOOCOMMERCE`, `SISTEMA`).",
    ),
    entidad_tipo: str | None = Query(default=None, max_length=60),
    entidad_id: int | None = Query(default=None, gt=0),
    accion: AccionAuditoria | None = Query(default=None),
    usuario_id: int | None = Query(default=None, gt=0),
    exitoso: bool | None = Query(default=None),
    request_id: str | None = Query(default=None, max_length=64),
    referencia_externa: str | None = Query(default=None, max_length=120),
    fecha_desde: str | None = Query(default=None),
    fecha_hasta: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    claims: TokenClaimsResponse = Depends(require_admin()),
    db: Session = Depends(get_db),
) -> ListaAuditoriaResponse:
    return list_auditoria_eventos(
        db=db,
        claims=claims,
        origen=origen,
        entidad_tipo=entidad_tipo,
        entidad_id=entidad_id,
        accion=accion,
        usuario_id=usuario_id,
        exitoso=exitoso,
        request_id=request_id,
        referencia_externa=referencia_externa,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        q=q,
        page=page,
        page_size=page_size,
    )
