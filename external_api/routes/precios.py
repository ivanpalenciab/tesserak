from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from config.db import get_db
from schemas.auth import TokenClaimsResponse
from schemas.precios import (
    ActualizarDetallePrecioRequest,
    ActualizarListaPrecioRequest,
    CrearDetallePrecioRequest,
    CrearListaPrecioRequest,
    DetallePrecioResponse,
    DetallesPrecioPaginadosResponse,
    ListaPrecioResponse,
    ListasPreciosPaginadasResponse,
    PrecioVigenteSkuResponse,
    TipoListaPrecio,
)
from services.authorization import get_current_user, require_operacion_write
from services.precios_service import (
    create_detalle_precio,
    create_lista_precio,
    delete_detalle_precio,
    delete_lista_precio,
    get_detalle_precio,
    get_lista_precio,
    get_precios_vigentes_by_sku,
    list_detalles_precio,
    list_listas_precios,
    update_detalle_precio,
    update_lista_precio,
)

router = APIRouter(
    prefix="/api/v1/listas-precios",
    tags=["Listas de Precios"],
)


# =====================================================================
# Consulta rápida de precios vigentes por SKU (e-commerce / integraciones)
# =====================================================================


@router.get(
    "/vigentes/sku/{codigo}",
    response_model=PrecioVigenteSkuResponse,
    status_code=status.HTTP_200_OK,
    summary="Consultar precios vigentes por SKU",
    description=(
        "Resuelve los precios vigentes de un artículo por su **SKU** (`codigo`) según fecha y "
        "cantidad solicitada (aplicando escalas de `cantidad_minima`), devolviendo tanto el precio "
        "antes de impuestos como el `precio_con_impuesto` calculado con `grupos_impuesto`.\n\n"
        "Ideal para sincronizar precios hacia Shopify, WooCommerce o aplicaciones propias."
    ),
)
def obtener_precios_vigentes_por_sku_endpoint(
    codigo: str,
    lista_precio_id: int | None = Query(default=None, gt=0, description="Filtra por una lista específica."),
    tipo_lista: TipoListaPrecio | None = Query(default=None, description="Filtra por tipo (`GENERAL`, `MAYORISTA`, `MINORISTA`, `ESPECIAL`)."),
    moneda_codigo: str | None = Query(default=None, max_length=10, description="Filtra por código ISO de moneda (ej. `COP`, `USD`)."),
    cantidad: float = Query(default=1.0, gt=0, description="Cantidad a cotizar para aplicar escalas de `cantidad_minima`."),
    fecha: str | None = Query(default=None, description="Fecha de evaluación (`YYYY-MM-DD`, por defecto hoy UTC)."),
    claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PrecioVigenteSkuResponse:
    return get_precios_vigentes_by_sku(
        db=db,
        claims=claims,
        codigo=codigo,
        lista_precio_id=lista_precio_id,
        tipo_lista=tipo_lista,
        moneda_codigo=moneda_codigo,
        cantidad=cantidad,
        fecha=fecha,
    )


# =====================================================================
# Cabecera: listas_precios
# =====================================================================


@router.get(
    "",
    response_model=ListasPreciosPaginadasResponse,
    status_code=status.HTTP_200_OK,
    summary="Listar listas de precios",
)
def listar_listas_precios_endpoint(
    tipo_lista: TipoListaPrecio | None = Query(default=None),
    moneda_id: int | None = Query(default=None, gt=0),
    moneda_codigo: str | None = Query(default=None, max_length=10),
    estado: bool | None = Query(default=None),
    vigentes_hoy: bool | None = Query(default=None, description="Si es `true`, devuelve solo listas activas y vigentes hoy."),
    q: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ListasPreciosPaginadasResponse:
    return list_listas_precios(
        db=db,
        claims=claims,
        tipo_lista=tipo_lista,
        moneda_id=moneda_id,
        moneda_codigo=moneda_codigo,
        estado=estado,
        vigentes_hoy=vigentes_hoy,
        q=q,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/{lista_id}",
    response_model=ListaPrecioResponse,
    status_code=status.HTTP_200_OK,
    summary="Obtener detalle de una lista de precios",
)
def obtener_lista_precio_endpoint(
    lista_id: int,
    claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ListaPrecioResponse:
    return get_lista_precio(db=db, claims=claims, lista_id=lista_id)


@router.post(
    "",
    response_model=ListaPrecioResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear lista de precios",
)
def crear_lista_precio_endpoint(
    payload: CrearListaPrecioRequest,
    claims: TokenClaimsResponse = Depends(require_operacion_write),
    db: Session = Depends(get_db),
) -> ListaPrecioResponse:
    return create_lista_precio(db=db, claims=claims, payload=payload)


@router.patch(
    "/{lista_id}",
    response_model=ListaPrecioResponse,
    status_code=status.HTTP_200_OK,
    summary="Actualizar lista de precios",
)
def actualizar_lista_precio_endpoint(
    lista_id: int,
    payload: ActualizarListaPrecioRequest,
    claims: TokenClaimsResponse = Depends(require_operacion_write),
    db: Session = Depends(get_db),
) -> ListaPrecioResponse:
    return update_lista_precio(db=db, claims=claims, lista_id=lista_id, payload=payload)


@router.delete(
    "/{lista_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar (soft-delete) lista de precios",
)
def eliminar_lista_precio_endpoint(
    lista_id: int,
    claims: TokenClaimsResponse = Depends(require_operacion_write),
    db: Session = Depends(get_db),
) -> Response:
    delete_lista_precio(db=db, claims=claims, lista_id=lista_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# =====================================================================
# Detalle: lista_precios_detalle
# =====================================================================


@router.get(
    "/{lista_id}/detalles",
    response_model=DetallesPrecioPaginadosResponse,
    status_code=status.HTTP_200_OK,
    summary="Listar precios de artículos en una lista",
    description="Soporta filtro por `articulo_codigo` (SKU) y sincronización incremental con `updated_since`.",
)
def listar_detalles_precio_endpoint(
    lista_id: int,
    articulo_id: int | None = Query(default=None, gt=0),
    articulo_codigo: str | None = Query(default=None, max_length=80, description="Filtra por SKU exacto."),
    unidad_medida_id: int | None = Query(default=None, gt=0),
    updated_since: str | None = Query(default=None, description="Retorna detalles modificados desde esta fecha."),
    q: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DetallesPrecioPaginadosResponse:
    return list_detalles_precio(
        db=db,
        claims=claims,
        lista_id=lista_id,
        articulo_id=articulo_id,
        articulo_codigo=articulo_codigo,
        unidad_medida_id=unidad_medida_id,
        updated_since=updated_since,
        q=q,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/{lista_id}/detalles/{detalle_id}",
    response_model=DetallePrecioResponse,
    status_code=status.HTTP_200_OK,
    summary="Obtener detalle de precio",
)
def obtener_detalle_precio_endpoint(
    lista_id: int,
    detalle_id: int,
    claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DetallePrecioResponse:
    return get_detalle_precio(db=db, claims=claims, lista_id=lista_id, detalle_id=detalle_id)


@router.post(
    "/{lista_id}/detalles",
    response_model=DetallePrecioResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Agregar precio de artículo a una lista",
)
def crear_detalle_precio_endpoint(
    lista_id: int,
    payload: CrearDetallePrecioRequest,
    claims: TokenClaimsResponse = Depends(require_operacion_write),
    db: Session = Depends(get_db),
) -> DetallePrecioResponse:
    return create_detalle_precio(db=db, claims=claims, lista_id=lista_id, payload=payload)


@router.patch(
    "/{lista_id}/detalles/{detalle_id}",
    response_model=DetallePrecioResponse,
    status_code=status.HTTP_200_OK,
    summary="Actualizar precio de artículo en una lista",
)
def actualizar_detalle_precio_endpoint(
    lista_id: int,
    detalle_id: int,
    payload: ActualizarDetallePrecioRequest,
    claims: TokenClaimsResponse = Depends(require_operacion_write),
    db: Session = Depends(get_db),
) -> DetallePrecioResponse:
    return update_detalle_precio(
        db=db, claims=claims, lista_id=lista_id, detalle_id=detalle_id, payload=payload
    )


@router.delete(
    "/{lista_id}/detalles/{detalle_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar detalle de precio",
)
def eliminar_detalle_precio_endpoint(
    lista_id: int,
    detalle_id: int,
    claims: TokenClaimsResponse = Depends(require_operacion_write),
    db: Session = Depends(get_db),
) -> Response:
    delete_detalle_precio(db=db, claims=claims, lista_id=lista_id, detalle_id=detalle_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
