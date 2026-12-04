from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from config.db import get_db
from schemas.auth import TokenClaimsResponse
from schemas.inventario import (
    ActualizarUbicacionRequest,
    CrearMovimientoRequest,
    CrearUbicacionRequest,
    DocumentoInventarioResponse,
    ListaMovimientosResponse,
    ListaStockResponse,
    StockPorSkuResponse,
    TipoMovimientoResponse,
    UbicacionResponse,
)
from services.authorization import get_current_user, require_operacion_write
from services.inventario_service import (
    create_movimiento,
    create_ubicacion,
    delete_ubicacion,
    get_movimiento,
    get_stock_by_sku,
    list_movimientos,
    list_stock,
    list_tipos_movimiento,
    list_ubicaciones,
    update_ubicacion,
)

router = APIRouter(
    prefix="/api/v1/inventario",
    tags=["Inventario"],
)


# =====================================================================
# Catálogos y Ubicaciones
# =====================================================================


@router.get(
    "/tipos-movimiento",
    response_model=list[TipoMovimientoResponse],
    status_code=status.HTTP_200_OK,
    summary="Listar tipos de movimiento de inventario",
)
def listar_tipos_movimiento_endpoint(
    _claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TipoMovimientoResponse]:
    return list_tipos_movimiento(db=db)


@router.get(
    "/ubicaciones",
    response_model=list[UbicacionResponse],
    status_code=status.HTTP_200_OK,
    summary="Listar bodegas / ubicaciones de inventario",
)
def listar_ubicaciones_endpoint(
    sucursal_id: int | None = Query(default=None, gt=0),
    activo: bool | None = Query(default=None),
    q: str | None = Query(default=None, max_length=100),
    claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[UbicacionResponse]:
    return list_ubicaciones(db=db, claims=claims, sucursal_id=sucursal_id, activo=activo, q=q)


@router.post(
    "/ubicaciones",
    response_model=UbicacionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear ubicación / bodega",
)
def crear_ubicacion_endpoint(
    payload: CrearUbicacionRequest,
    claims: TokenClaimsResponse = Depends(require_operacion_write),
    db: Session = Depends(get_db),
) -> UbicacionResponse:
    return create_ubicacion(db=db, claims=claims, payload=payload)


@router.patch(
    "/ubicaciones/{ubicacion_id}",
    response_model=UbicacionResponse,
    status_code=status.HTTP_200_OK,
    summary="Actualizar ubicación / bodega",
)
def actualizar_ubicacion_endpoint(
    ubicacion_id: int,
    payload: ActualizarUbicacionRequest,
    claims: TokenClaimsResponse = Depends(require_operacion_write),
    db: Session = Depends(get_db),
) -> UbicacionResponse:
    return update_ubicacion(db=db, claims=claims, ubicacion_id=ubicacion_id, payload=payload)


@router.delete(
    "/ubicaciones/{ubicacion_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar (soft-delete) ubicación / bodega",
)
def eliminar_ubicacion_endpoint(
    ubicacion_id: int,
    claims: TokenClaimsResponse = Depends(require_operacion_write),
    db: Session = Depends(get_db),
) -> Response:
    delete_ubicacion(db=db, claims=claims, ubicacion_id=ubicacion_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# =====================================================================
# Stock (incluye consulta rápida por SKU y sincronización incremental)
# =====================================================================


@router.get(
    "/stock/sku/{codigo}",
    response_model=StockPorSkuResponse,
    status_code=status.HTTP_200_OK,
    summary="Consultar stock disponible por SKU",
    description=(
        "Devuelve el `stock_total` y el desglose por bodega/ubicación de un SKU en las sucursales "
        "autorizadas del token. Ideal para sincronizar inventario hacia Shopify, WooCommerce o tiendas propias."
    ),
)
def obtener_stock_por_sku_endpoint(
    codigo: str,
    claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StockPorSkuResponse:
    return get_stock_by_sku(db=db, claims=claims, codigo=codigo)


@router.get(
    "/stock",
    response_model=ListaStockResponse,
    status_code=status.HTTP_200_OK,
    summary="Listar saldos de stock por ubicación",
    description=(
        "Consulta paginada de existencias acotada por empresa y sucursales autorizadas. "
        "Soporta filtro por `articulo_codigo` (SKU) y sincronización incremental con `updated_since`."
    ),
)
def listar_stock_endpoint(
    ubicacion_id: int | None = Query(default=None, gt=0),
    articulo_id: int | None = Query(default=None, gt=0),
    articulo_codigo: str | None = Query(default=None, max_length=80, description="Filtra por SKU exacto."),
    solo_con_stock: bool | None = Query(default=None),
    updated_since: str | None = Query(
        default=None,
        description="Retorna solo saldos actualizados desde esta fecha (`YYYY-MM-DD` o ISO-8601).",
    ),
    q: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ListaStockResponse:
    return list_stock(
        db=db,
        claims=claims,
        ubicacion_id=ubicacion_id,
        articulo_id=articulo_id,
        articulo_codigo=articulo_codigo,
        solo_con_stock=solo_con_stock,
        updated_since=updated_since,
        q=q,
        page=page,
        page_size=page_size,
    )


# =====================================================================
# Movimientos de Inventario
# =====================================================================


@router.post(
    "/movimientos",
    response_model=DocumentoInventarioResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Registrar movimiento de inventario (entrada, salida o traslado)",
    description=(
        "Crea un documento de inventario (`ENTRADA`, `SALIDA` o `TRASLADO`) de forma transaccional, "
        "actualizando `inv_stock` y costo promedio ponderado. Acepta `tipo_movimiento_codigo` "
        "(ej. `AJUSTE_POSITIVO`, `AJUSTE_NEGATIVO`, `TRASLADO`) y líneas por `articulo_id` o SKU (`articulo_codigo`)."
    ),
)
def crear_movimiento_endpoint(
    payload: CrearMovimientoRequest,
    claims: TokenClaimsResponse = Depends(require_operacion_write),
    db: Session = Depends(get_db),
) -> DocumentoInventarioResponse:
    return create_movimiento(db=db, claims=claims, payload=payload)


@router.get(
    "/movimientos",
    response_model=ListaMovimientosResponse,
    status_code=status.HTTP_200_OK,
    summary="Listar documentos de movimiento de inventario",
)
def listar_movimientos_endpoint(
    tipo_movimiento_id: int | None = Query(default=None, gt=0),
    ubicacion_id: int | None = Query(default=None, gt=0),
    articulo_id: int | None = Query(default=None, gt=0),
    fecha_desde: str | None = Query(default=None),
    fecha_hasta: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ListaMovimientosResponse:
    return list_movimientos(
        db=db,
        claims=claims,
        tipo_movimiento_id=tipo_movimiento_id,
        ubicacion_id=ubicacion_id,
        articulo_id=articulo_id,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        q=q,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/movimientos/{documento_id}",
    response_model=DocumentoInventarioResponse,
    status_code=status.HTTP_200_OK,
    summary="Obtener detalle de un movimiento de inventario",
)
def obtener_movimiento_endpoint(
    documento_id: int,
    claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentoInventarioResponse:
    return get_movimiento(db=db, claims=claims, documento_id=documento_id)
