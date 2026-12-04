from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from config.db import get_db
from schemas.auth import TokenClaimsResponse
from schemas.productos import (
    ActualizarProductoRequest,
    CatalogosProductoResponse,
    CrearProductoRequest,
    ListaProductosResponse,
    ProductoResponse,
    TipoArticuloCodigo,
)
from services.authorization import get_current_user, require_operacion_write
from services.productos_service import (
    create_producto,
    delete_producto,
    get_producto,
    get_producto_by_sku,
    list_catalogos,
    list_productos,
    update_producto,
)

router = APIRouter(
    prefix="/api/v1/productos",
    tags=["Productos"],
)


@router.get(
    "/catalogos",
    response_model=CatalogosProductoResponse,
    status_code=status.HTTP_200_OK,
    summary="Consultar catálogos auxiliares de productos",
    description=(
        "Devuelve en una sola llamada los catálogos necesarios para crear o sincronizar artículos: "
        "`tipos_articulo`, `unidades_medida`, `categorias`, `marcas`, `grupos_impuesto`, "
        "`metodos_valoracion` y `modalidades_servicio`."
    ),
)
def listar_catalogos_endpoint(
    claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CatalogosProductoResponse:
    return list_catalogos(db=db, claims=claims)


@router.get(
    "/sku/{codigo}",
    response_model=ProductoResponse,
    status_code=status.HTTP_200_OK,
    summary="Consultar artículo por SKU (código)",
    description=(
        "Busca un producto o servicio activo por su `codigo` (SKU, sin distinguir mayúsculas) "
        "dentro de la empresa autenticada, incluyendo opcionalmente su `stock_disponible`."
    ),
)
def obtener_producto_por_sku_endpoint(
    codigo: str,
    incluir_stock: bool = Query(default=True, description="Incluye el stock total en sucursales autorizadas."),
    claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProductoResponse:
    return get_producto_by_sku(db=db, claims=claims, codigo=codigo, incluir_stock=incluir_stock)


@router.get(
    "",
    response_model=ListaProductosResponse,
    status_code=status.HTTP_200_OK,
    summary="Listar productos y servicios",
    description=(
        "Lista artículos de la empresa con soporte para sincronización incremental (`updated_since`) "
        "y cálculo opcional de stock disponible (`incluir_stock=true`) ideal para Shopify, WooCommerce o ERPs."
    ),
)
def listar_productos_endpoint(
    tipo_articulo_id: int | None = Query(default=None, gt=0),
    tipo_articulo_codigo: TipoArticuloCodigo | None = Query(default=None),
    estado: bool | None = Query(default=None),
    categoria_id: int | None = Query(default=None, gt=0),
    marca_id: int | None = Query(default=None, gt=0),
    unidad_medida_id: int | None = Query(default=None, gt=0),
    updated_since: str | None = Query(
        default=None,
        description="Retorna solo artículos modificados desde esta fecha (`YYYY-MM-DD` o ISO-8601).",
    ),
    incluir_stock: bool = Query(
        default=False,
        description="Si es `true`, incluye `stock_disponible` sumado en las sucursales autorizadas.",
    ),
    q: str | None = Query(default=None, max_length=100, description="Búsqueda por SKU, nombre o descripción."),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ListaProductosResponse:
    return list_productos(
        db=db,
        claims=claims,
        tipo_articulo_id=tipo_articulo_id,
        tipo_articulo_codigo=tipo_articulo_codigo,
        estado=estado,
        categoria_id=categoria_id,
        marca_id=marca_id,
        unidad_medida_id=unidad_medida_id,
        q=q,
        updated_since=updated_since,
        incluir_stock=incluir_stock,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/{articulo_id}",
    response_model=ProductoResponse,
    status_code=status.HTTP_200_OK,
    summary="Obtener detalle de artículo por ID",
)
def obtener_producto_endpoint(
    articulo_id: int,
    incluir_stock: bool = Query(default=True),
    claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProductoResponse:
    return get_producto(db=db, claims=claims, articulo_id=articulo_id, incluir_stock=incluir_stock)


@router.post(
    "",
    response_model=ProductoResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear producto o servicio",
    description=(
        "Crea un artículo en el catálogo de la empresa. Requiere acceso operativo completo "
        "(`can_manage_operacion`). Si se omiten catálogos opcionales (`unidad_medida_id`, `categoria_id`, "
        "`grupo_impuesto_id`), Tesserak resuelve los valores por defecto activos de la empresa."
    ),
)
def crear_producto_endpoint(
    payload: CrearProductoRequest,
    claims: TokenClaimsResponse = Depends(require_operacion_write),
    db: Session = Depends(get_db),
) -> ProductoResponse:
    return create_producto(db=db, claims=claims, payload=payload)


@router.patch(
    "/{articulo_id}",
    response_model=ProductoResponse,
    status_code=status.HTTP_200_OK,
    summary="Actualizar producto o servicio",
)
def actualizar_producto_endpoint(
    articulo_id: int,
    payload: ActualizarProductoRequest,
    claims: TokenClaimsResponse = Depends(require_operacion_write),
    db: Session = Depends(get_db),
) -> ProductoResponse:
    return update_producto(db=db, claims=claims, articulo_id=articulo_id, payload=payload)


@router.delete(
    "/{articulo_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar (soft-delete) producto o servicio",
)
def eliminar_producto_endpoint(
    articulo_id: int,
    claims: TokenClaimsResponse = Depends(require_operacion_write),
    db: Session = Depends(get_db),
) -> Response:
    delete_producto(db=db, claims=claims, articulo_id=articulo_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
