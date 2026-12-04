from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from config.db import get_db
from schemas.auth import TokenClaimsResponse
from schemas.terceros import (
    ActualizarRolTerceroRequest,
    ActualizarTerceroRequest,
    CrearRolTerceroRequest,
    CrearTerceroRequest,
    ListaTercerosResponse,
    RolTerceroResponse,
    TerceroResponse,
)
from schemas.ventas import NaturalezaJuridica, TipoIdentificacion
from services.authorization import (
    get_current_user,
    require_terceros_cliente,
    require_terceros_full,
)
from services.terceros_service import (
    create_rol_tercero,
    create_tercero,
    delete_rol_tercero,
    delete_tercero,
    get_rol_tercero,
    get_tercero,
    get_tercero_by_identificacion,
    list_roles_tercero,
    list_terceros,
    update_rol_tercero,
    update_tercero,
)

router = APIRouter(
    prefix="/api/v1/terceros",
    tags=["Terceros"],
)


# =====================================================================
# Roles de Tercero (/api/v1/terceros/roles)
# =====================================================================


@router.get(
    "/roles",
    response_model=list[RolTerceroResponse],
    status_code=status.HTTP_200_OK,
    summary="Listar roles de tercero",
)
def listar_roles_tercero_endpoint(
    activo: bool | None = Query(default=None),
    q: str | None = Query(default=None, max_length=100),
    _claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RolTerceroResponse]:
    return list_roles_tercero(db=db, activo=activo, q=q)


@router.get(
    "/roles/{rol_id}",
    response_model=RolTerceroResponse,
    status_code=status.HTTP_200_OK,
    summary="Obtener rol de tercero por ID",
)
def obtener_rol_tercero_endpoint(
    rol_id: int,
    _claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RolTerceroResponse:
    return get_rol_tercero(db=db, rol_id=rol_id)


@router.post(
    "/roles",
    response_model=RolTerceroResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear rol de tercero",
)
def crear_rol_tercero_endpoint(
    payload: CrearRolTerceroRequest,
    _claims: TokenClaimsResponse = Depends(require_terceros_full),
    db: Session = Depends(get_db),
) -> RolTerceroResponse:
    return create_rol_tercero(db=db, payload=payload)


@router.patch(
    "/roles/{rol_id}",
    response_model=RolTerceroResponse,
    status_code=status.HTTP_200_OK,
    summary="Actualizar rol de tercero",
)
def actualizar_rol_tercero_endpoint(
    rol_id: int,
    payload: ActualizarRolTerceroRequest,
    _claims: TokenClaimsResponse = Depends(require_terceros_full),
    db: Session = Depends(get_db),
) -> RolTerceroResponse:
    return update_rol_tercero(db=db, rol_id=rol_id, payload=payload)


@router.delete(
    "/roles/{rol_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar (soft-delete) rol de tercero",
)
def eliminar_rol_tercero_endpoint(
    rol_id: int,
    _claims: TokenClaimsResponse = Depends(require_terceros_full),
    db: Session = Depends(get_db),
) -> Response:
    delete_rol_tercero(db=db, rol_id=rol_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# =====================================================================
# Terceros (/api/v1/terceros)
# =====================================================================


@router.get(
    "/identificacion/{numero}",
    response_model=TerceroResponse,
    status_code=status.HTTP_200_OK,
    summary="Buscar tercero por número de identificación",
    description=(
        "Consulta directa de un tercero (cliente, proveedor, etc.) por su `numero_identificacion` "
        "dentro de la empresa autenticada."
    ),
)
def obtener_tercero_por_identificacion_endpoint(
    numero: str,
    tipo_identificacion: TipoIdentificacion | None = Query(default=None),
    claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TerceroResponse:
    return get_tercero_by_identificacion(
        db=db,
        claims=claims,
        numero_identificacion=numero,
        tipo_identificacion=tipo_identificacion,
    )


@router.get(
    "",
    response_model=ListaTercerosResponse,
    status_code=status.HTTP_200_OK,
    summary="Listar terceros (clientes, proveedores, empleados)",
    description=(
        "Listado paginado de terceros de la empresa con soporte para filtro por `rol_codigo` "
        "(ej. `CLIENTE`, `PROVEEDOR`), `email` y sincronización incremental con `updated_since`."
    ),
)
def listar_terceros_endpoint(
    tipo_identificacion: TipoIdentificacion | None = Query(default=None),
    naturaleza_juridica: NaturalezaJuridica | None = Query(default=None),
    pais_id: int | None = Query(default=None, gt=0),
    rol_id: int | None = Query(default=None, gt=0),
    rol_codigo: str | None = Query(default=None, max_length=30, description="Filtra por código de rol (ej. `CLIENTE`)."),
    email: str | None = Query(default=None, max_length=255),
    activo: bool | None = Query(default=None),
    updated_since: str | None = Query(default=None, description="Retorna terceros modificados desde esta fecha."),
    q: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ListaTercerosResponse:
    return list_terceros(
        db=db,
        claims=claims,
        tipo_identificacion=tipo_identificacion,
        naturaleza_juridica=naturaleza_juridica,
        pais_id=pais_id,
        rol_id=rol_id,
        rol_codigo=rol_codigo,
        email=email,
        activo=activo,
        updated_since=updated_since,
        q=q,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/{tercero_id}",
    response_model=TerceroResponse,
    status_code=status.HTTP_200_OK,
    summary="Obtener detalle de tercero por ID",
)
def obtener_tercero_endpoint(
    tercero_id: int,
    claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TerceroResponse:
    return get_tercero(db=db, claims=claims, tercero_id=tercero_id)


@router.post(
    "",
    response_model=TerceroResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear tercero",
    description=(
        "Crea un tercero asignando roles por `rol_ids` o `rol_codigos` (por defecto `['CLIENTE']`).\n\n"
        "Si el usuario está restringido al rol `GESTOR_VENTAS`, únicamente puede crear terceros con rol `CLIENTE`."
    ),
)
def crear_tercero_endpoint(
    payload: CrearTerceroRequest,
    claims: TokenClaimsResponse = Depends(require_terceros_cliente),
    db: Session = Depends(get_db),
) -> TerceroResponse:
    return create_tercero(db=db, claims=claims, payload=payload)


@router.patch(
    "/{tercero_id}",
    response_model=TerceroResponse,
    status_code=status.HTTP_200_OK,
    summary="Actualizar tercero",
)
def actualizar_tercero_endpoint(
    tercero_id: int,
    payload: ActualizarTerceroRequest,
    claims: TokenClaimsResponse = Depends(require_terceros_cliente),
    db: Session = Depends(get_db),
) -> TerceroResponse:
    return update_tercero(db=db, claims=claims, tercero_id=tercero_id, payload=payload)


@router.delete(
    "/{tercero_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar (soft-delete) tercero",
)
def eliminar_tercero_endpoint(
    tercero_id: int,
    claims: TokenClaimsResponse = Depends(require_terceros_full),
    db: Session = Depends(get_db),
) -> Response:
    delete_tercero(db=db, claims=claims, tercero_id=tercero_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
