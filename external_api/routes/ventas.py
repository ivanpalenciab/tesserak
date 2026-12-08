from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from sqlalchemy.orm import Session

from config.db import get_db
from config.settings import Settings, get_settings
from schemas.auth import TokenClaimsResponse
from schemas.errors import ErrorResponse
from schemas.ventas import (
    ActualizarVentaRequest,
    CrearVentaRequest,
    EstadoVenta,
    ListaVentasResponse,
    ShopifyOrderWebhookRequest,
    VentaResponse,
    WooCommerceOrderWebhookRequest,
)
from services.authorization import require_ventas_access, require_ventas_delete
from services.ventas_service import (
    create_venta,
    delete_venta,
    get_venta,
    list_ventas,
    map_shopify_order_to_venta_request,
    map_woocommerce_order_to_venta_request,
    update_venta,
)
from services.webhook_security import verify_shopify_hmac, verify_woocommerce_hmac

router = APIRouter(
    prefix="/ventas",
)


@router.post(
    "",
    response_model=VentaResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Ventas"],
    summary="Registrar una venta (API canónica)",
    description=(
        "Registra una nueva venta de forma transaccional en Tesserak.\n\n"
        "### Diseñado para integraciones externas\n"
        "- **Artículos por ID o SKU:** cada línea acepta `articulo_id` o `articulo_codigo` (SKU).\n"
        "- **Cliente flexible:** envía `cliente_id`, un objeto `cliente` (búsqueda/creación automática con rol `CLIENTE`) "
        "o omítelos para usar **Consumidor Final** (`222222222222`).\n"
        "- **Idempotencia:** envía `referencia_externa` o la cabecera HTTP `Idempotency-Key`. Si la orden ya fue registrada, "
        "devuelve `200 OK` con `X-Idempotent-Replay: true` sin duplicar la venta ni descontar stock dos veces.\n"
        "- **Inventario automático:** si `estado` es `REGISTRADA` o `PAGADA`, genera `SALIDA_VENTA` y descuenta `inv_stock` "
        "dentro de la misma transacción (rollback total si hay stock insuficiente)."
    ),
    responses={
        status.HTTP_201_CREATED: {"description": "Venta creada exitosamente.", "model": VentaResponse},
        status.HTTP_200_OK: {
            "description": "Reintento idempotente: retorna la venta previamente registrada (`X-Idempotent-Replay: true`).",
            "model": VentaResponse,
        },
        status.HTTP_401_UNAUTHORIZED: {"description": "Token faltante, inválido o expirado.", "model": ErrorResponse},
        status.HTTP_403_FORBIDDEN: {
            "description": "Sin permisos de ventas o sucursal no autorizada.",
            "model": ErrorResponse,
        },
        status.HTTP_409_CONFLICT: {
            "description": "Stock insuficiente o consecutivo duplicado.",
            "model": ErrorResponse,
        },
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "description": "Error de validación o referencia inválida (SKU, cliente, moneda o ubicación).",
            "model": ErrorResponse,
        },
    },
)
def crear_venta_endpoint(
    payload: CrearVentaRequest,
    response: Response,
    idempotency_key: str | None = Header(
        default=None,
        alias="Idempotency-Key",
        description="Clave de idempotencia opcional para evitar ventas duplicadas ante reintentos.",
    ),
    claims: TokenClaimsResponse = Depends(require_ventas_access),
    db: Session = Depends(get_db),
) -> VentaResponse:
    venta, is_replay = create_venta(
        db=db,
        claims=claims,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    if is_replay:
        response.status_code = status.HTTP_200_OK
        response.headers["X-Idempotent-Replay"] = "true"
    return venta


@router.get(
    "",
    response_model=ListaVentasResponse,
    status_code=status.HTTP_200_OK,
    tags=["Ventas"],
    summary="Listar ventas",
    description=(
        "Lista las ventas activas de la empresa autenticada aplicando automáticamente "
        "el aislamiento multi-empresa y el alcance de sucursales del token."
    ),
)
def listar_ventas_endpoint(
    sucursal_id: int | None = Query(default=None, gt=0),
    ubicacion_id: int | None = Query(default=None, gt=0),
    cliente_id: int | None = Query(default=None, gt=0),
    estado: EstadoVenta | None = Query(default=None),
    fecha_desde: str | None = Query(default=None, description="Fecha inicial (`YYYY-MM-DD` o ISO-8601)."),
    fecha_hasta: str | None = Query(default=None, description="Fecha final (`YYYY-MM-DD` o ISO-8601)."),
    canal_origen: str | None = Query(
        default=None, description="Filtra por canal origen (ej. `SHOPIFY`, `WOOCOMMERCE`, `API_EXTERNA`)."
    ),
    referencia_externa: str | None = Query(
        default=None, description="Filtra por ID de orden o referencia externa."
    ),
    q: str | None = Query(
        default=None, max_length=100, description="Búsqueda por consecutivo, observaciones o cliente."
    ),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    claims: TokenClaimsResponse = Depends(require_ventas_access),
    db: Session = Depends(get_db),
) -> ListaVentasResponse:
    return list_ventas(
        db=db,
        claims=claims,
        sucursal_id=sucursal_id,
        ubicacion_id=ubicacion_id,
        cliente_id=cliente_id,
        estado=estado,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        canal_origen=canal_origen,
        referencia_externa=referencia_externa,
        q=q,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/{venta_id}",
    response_model=VentaResponse,
    status_code=status.HTTP_200_OK,
    tags=["Ventas"],
    summary="Obtener detalle de una venta",
)
def obtener_venta_endpoint(
    venta_id: int,
    claims: TokenClaimsResponse = Depends(require_ventas_access),
    db: Session = Depends(get_db),
) -> VentaResponse:
    return get_venta(db=db, claims=claims, venta_id=venta_id)


@router.patch(
    "/{venta_id}",
    response_model=VentaResponse,
    status_code=status.HTTP_200_OK,
    tags=["Ventas"],
    summary="Actualizar una venta o su estado",
    description=(
        "Actualiza campos de una venta existente. Si cambia de `BORRADOR` a `REGISTRADA` o `PAGADA`, "
        "dispara automáticamente la salida de inventario `SALIDA_VENTA` de forma idempotente."
    ),
)
def actualizar_venta_endpoint(
    venta_id: int,
    payload: ActualizarVentaRequest,
    claims: TokenClaimsResponse = Depends(require_ventas_access),
    db: Session = Depends(get_db),
) -> VentaResponse:
    return update_venta(db=db, claims=claims, venta_id=venta_id, payload=payload)


@router.delete(
    "/{venta_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Ventas"],
    summary="Eliminar (soft-delete) una venta",
    description=(
        "Elimina lógicamente una venta. Requiere acceso operativo completo "
        "(bloqueado para usuarios restringidos al rol `GESTOR_VENTAS`)."
    ),
)
def eliminar_venta_endpoint(
    venta_id: int,
    claims: TokenClaimsResponse = Depends(require_ventas_delete),
    db: Session = Depends(get_db),
) -> Response:
    delete_venta(db=db, claims=claims, venta_id=venta_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# =====================================================================
# Adaptadores Nativos para Tiendas E-Commerce (Shopify y WooCommerce)
# =====================================================================


@router.post(
    "/integraciones/shopify",
    response_model=VentaResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Integraciones E-Commerce"],
    summary="Importar orden desde Shopify",
    description=(
        "Adaptador nativo que acepta directamente el JSON de una orden o webhook de **Shopify** "
        "(`orders/create`, `orders/paid`), resuelve productos por `line_items[].sku`, crea o asocia "
        "el cliente automáticamente, descuenta inventario y garantiza idempotencia mediante `shopify:{id}`."
    ),
)
async def importar_orden_shopify_endpoint(
    request: Request,
    order: ShopifyOrderWebhookRequest,
    response: Response,
    x_shopify_hmac_sha256: str | None = Header(
        default=None,
        alias="X-Shopify-Hmac-Sha256",
        description="Firma HMAC-SHA256 Base64 enviada por Shopify (obligatoria si `SHOPIFY_WEBHOOK_SECRET` está configurado).",
    ),
    sucursal_id: int | None = Query(
        default=None, gt=0, description="Sucursal destino (si se omite, usa la sucursal principal del token)."
    ),
    ubicacion_id: int | None = Query(
        default=None, gt=0, description="Ubicación/bodega desde donde descontar inventario."
    ),
    crear_cliente_si_no_existe: bool = Query(
        default=True, description="Crea automáticamente el cliente en `tercero_maestro` si no existe."
    ),
    claims: TokenClaimsResponse = Depends(require_ventas_access),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> VentaResponse:
    raw_body = await request.body()
    verify_shopify_hmac(raw_body, x_shopify_hmac_sha256, settings.shopify_webhook_secret)
    canonical = map_shopify_order_to_venta_request(
        order,
        sucursal_id=sucursal_id,
        ubicacion_id=ubicacion_id,
        crear_cliente_si_no_existe=crear_cliente_si_no_existe,
    )
    venta, is_replay = create_venta(db=db, claims=claims, payload=canonical)
    if is_replay:
        response.status_code = status.HTTP_200_OK
        response.headers["X-Idempotent-Replay"] = "true"
    return venta


@router.post(
    "/integraciones/woocommerce",
    response_model=VentaResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Integraciones E-Commerce"],
    summary="Importar orden desde WooCommerce",
    description=(
        "Adaptador nativo que acepta directamente el JSON de una orden o webhook de **WooCommerce** "
        "(`order.created`, `order.updated`), resuelve productos por `line_items[].sku`, crea o asocia "
        "el cliente desde `billing`, descuenta inventario y garantiza idempotencia mediante `woocommerce:{id}`."
    ),
)
async def importar_orden_woocommerce_endpoint(
    request: Request,
    order: WooCommerceOrderWebhookRequest,
    response: Response,
    x_wc_webhook_signature: str | None = Header(
        default=None,
        alias="X-WC-Webhook-Signature",
        description="Firma HMAC-SHA256 Base64 enviada por WooCommerce (obligatoria si `WOOCOMMERCE_WEBHOOK_SECRET` está configurado).",
    ),
    sucursal_id: int | None = Query(
        default=None, gt=0, description="Sucursal destino (si se omite, usa la sucursal principal del token)."
    ),
    ubicacion_id: int | None = Query(
        default=None, gt=0, description="Ubicación/bodega desde donde descontar inventario."
    ),
    crear_cliente_si_no_existe: bool = Query(
        default=True, description="Crea automáticamente el cliente en `tercero_maestro` si no existe."
    ),
    claims: TokenClaimsResponse = Depends(require_ventas_access),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> VentaResponse:
    raw_body = await request.body()
    verify_woocommerce_hmac(raw_body, x_wc_webhook_signature, settings.woocommerce_webhook_secret)
    canonical = map_woocommerce_order_to_venta_request(
        order,
        sucursal_id=sucursal_id,
        ubicacion_id=ubicacion_id,
        crear_cliente_si_no_existe=crear_cliente_si_no_existe,
    )
    venta, is_replay = create_venta(db=db, claims=claims, payload=canonical)
    if is_replay:
        response.status_code = status.HTTP_200_OK
        response.headers["X-Idempotent-Replay"] = "true"
    return venta
