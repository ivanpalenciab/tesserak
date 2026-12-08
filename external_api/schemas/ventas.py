from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

EstadoVenta = Literal["BORRADOR", "REGISTRADA", "PAGADA", "ANULADA"]
TipoIdentificacion = Literal["NIT", "CC", "CE", "PASAPORTE", "RUT", "DNI", "OTRO"]
NaturalezaJuridica = Literal["NATURAL", "JURIDICA"]


# =====================================================================
# Esquemas Canónicos de Ventas (para integraciones propias y adaptadores)
# =====================================================================


class ClienteExternoInput(BaseModel):
    """Datos del cliente enviados por una integración externa para resolver o crear el tercero."""

    model_config = ConfigDict(str_strip_whitespace=True)

    tipo_identificacion: TipoIdentificacion = Field(
        default="OTRO",
        description="Tipo de documento del cliente (`NIT`, `CC`, `CE`, `PASAPORTE`, `RUT`, `DNI`, `OTRO`).",
        examples=["CC"],
    )
    numero_identificacion: str | None = Field(
        default=None,
        max_length=50,
        description=(
            "Número de identificación fiscal o personal. Si se omite y viene `email`, "
            "se busca/registra usando un identificador derivado para evitar duplicados."
        ),
        examples=["1020304050"],
    )
    razon_social: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="Nombre completo o razón social del cliente.",
        examples=["María Fernanda Rojas"],
    )
    naturaleza_juridica: NaturalezaJuridica = Field(
        default="NATURAL",
        description="Naturaleza jurídica (`NATURAL` o `JURIDICA`).",
    )
    email: str | None = Field(
        default=None,
        max_length=255,
        description="Correo electrónico del cliente.",
        examples=["maria.rojas@correo.com"],
    )
    telefono: str | None = Field(
        default=None,
        max_length=50,
        description="Teléfono de contacto.",
        examples=["+57 3001234567"],
    )
    direccion: str | None = Field(
        default=None,
        max_length=255,
        description="Dirección de facturación o envío.",
        examples=["Calle 100 # 15-20, Bogotá"],
    )


class VentaDetalleInput(BaseModel):
    """Línea de detalle de una venta. Permite referenciar el artículo por ID interno o por SKU (`articulo_codigo`)."""

    model_config = ConfigDict(str_strip_whitespace=True)

    articulo_id: int | None = Field(
        default=None,
        gt=0,
        description="ID interno del artículo en Tesserak. Opcional si se envía `articulo_codigo` (SKU).",
        examples=[15],
    )
    articulo_codigo: str | None = Field(
        default=None,
        min_length=1,
        max_length=80,
        description=(
            "Código / SKU del artículo (`articulos.codigo`, sin distinguir mayúsculas). "
            "Ideal para integraciones con tiendas como Shopify, WooCommerce o ERPs propios."
        ),
        examples=["SKU-CAMISA-AZUL-M"],
    )
    descripcion: str | None = Field(
        default=None,
        max_length=255,
        description="Descripción opcional de la línea.",
    )
    cantidad: float = Field(..., gt=0, description="Cantidad vendida (mayor a 0).", examples=[2])
    precio_unitario: float = Field(
        ..., ge=0, description="Precio unitario antes de impuestos.", examples=[85000.0]
    )
    impuesto: float | None = Field(
        default=None,
        ge=0,
        description=(
            "Valor monetario del impuesto para esta línea. Si se omite (`null`), "
            "Tesserak calcula el IVA automáticamente según `grupos_impuesto` del artículo."
        ),
        examples=[32300.0],
    )

    @model_validator(mode="after")
    def validate_articulo_identifier(self) -> "VentaDetalleInput":
        if self.articulo_id is None and not (self.articulo_codigo and self.articulo_codigo.strip()):
            raise ValueError("Debe proporcionar 'articulo_id' o 'articulo_codigo' (SKU) en cada línea.")
        return self


class CrearVentaRequest(BaseModel):
    """Solicitud canónica para registrar una venta desde cualquier integración externa."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={
            "examples": [
                {
                    "sucursal_id": 1,
                    "cliente": {
                        "tipo_identificacion": "CC",
                        "numero_identificacion": "1020304050",
                        "razon_social": "María Fernanda Rojas",
                        "email": "maria.rojas@correo.com",
                        "telefono": "+57 3001234567",
                    },
                    "moneda_codigo": "COP",
                    "estado": "PAGADA",
                    "fecha_venta": "2026-12-04T15:30:00Z",
                    "canal_origen": "API_EXTERNA",
                    "referencia_externa": "ORD-2026-00045",
                    "observaciones": "Pedido web #45",
                    "detalles": [
                        {
                            "articulo_codigo": "SKU-CAMISA-AZUL-M",
                            "cantidad": 2,
                            "precio_unitario": 85000,
                        }
                    ],
                }
            ]
        },
    )

    sucursal_id: int | None = Field(
        default=None,
        gt=0,
        description="ID de la sucursal. Si se omite, usa la sucursal principal del token.",
    )
    ubicacion_id: int | None = Field(
        default=None,
        gt=0,
        description="ID de la bodega/ubicación (`inv_ubicaciones`) desde donde se descuenta stock. Opcional.",
    )
    cliente_id: int | None = Field(
        default=None,
        gt=0,
        description="ID interno del cliente en `tercero_maestro`. Si se omiten `cliente_id` y `cliente`, usa Consumidor Final.",
    )
    cliente: ClienteExternoInput | None = Field(
        default=None,
        description=(
            "Datos del cliente para búsqueda/creación automática en `tercero_maestro` con rol `CLIENTE`. "
            "Se ignora si se proporciona `cliente_id`."
        ),
    )
    crear_cliente_si_no_existe: bool = Field(
        default=True,
        description="Si es `true` y se envía `cliente`, crea el tercero automáticamente cuando no existe en la empresa.",
    )
    consecutivo: str | None = Field(
        default=None,
        max_length=50,
        description="Consecutivo manual opcional. Si se omite, Tesserak genera el consecutivo automático de ventas.",
    )
    moneda_id: int | None = Field(
        default=None,
        gt=0,
        description="ID interno de la moneda en `monedas`.",
    )
    moneda_codigo: str | None = Field(
        default=None,
        min_length=2,
        max_length=10,
        description="Código ISO de la moneda (ej. `COP`, `USD`, `MXN`). Se resuelve contra `monedas.codigo`.",
        examples=["COP"],
    )
    estado: EstadoVenta = Field(
        default="REGISTRADA",
        description="Estado de la venta (`BORRADOR`, `REGISTRADA`, `PAGADA`, `ANULADA`). `REGISTRADA` y `PAGADA` descuentan inventario.",
    )
    fecha_venta: str | None = Field(
        default=None,
        description="Fecha de la venta en formato `YYYY-MM-DD` o ISO-8601/RFC3339. Si se omite, usa la fecha/hora actual UTC.",
        examples=["2026-12-04T15:30:00Z"],
    )
    fecha_vencimiento: str | None = Field(
        default=None,
        description="Fecha de vencimiento opcional (`YYYY-MM-DD` o ISO-8601). Debe ser >= `fecha_venta`.",
    )
    canal_origen: str | None = Field(
        default=None,
        max_length=40,
        description="Identificador del canal o plataforma origen (ej. `API_EXTERNA`, `SHOPIFY`, `WOOCOMMERCE`, `APP_MOVIL`).",
        examples=["API_EXTERNA"],
    )
    referencia_externa: str | None = Field(
        default=None,
        max_length=100,
        description=(
            "ID de orden o pedido en el sistema externo. Garantiza **idempotencia**: si ya existe una venta activa "
            "con la misma `referencia_externa` en la empresa, retorna la venta existente sin duplicarla."
        ),
        examples=["ORD-2026-00045"],
    )
    observaciones: str | None = Field(
        default=None,
        max_length=4500,
        description="Notas u observaciones adicionales de la venta.",
    )
    puntos_redimir: int | None = Field(
        default=None,
        ge=0,
        description=(
            "Cantidad opcional de puntos de lealtad a redimir como descuento en esta venta "
            "(requiere que el cliente sea miembro activo de un programa adherido)."
        ),
    )
    detalles: list[VentaDetalleInput] = Field(
        ...,
        min_length=1,
        description="Líneas de artículos de la venta (al menos una línea).",
    )

    @field_validator("canal_origen")
    @classmethod
    def normalize_canal(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip().upper().replace("|", "_").replace("]", "_")
        return cleaned or None

    @field_validator("referencia_externa")
    @classmethod
    def normalize_ref(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip().replace("|", "_").replace("]", "_")
        return cleaned or None


class ActualizarVentaRequest(BaseModel):
    """Actualización parcial de una venta existente."""

    model_config = ConfigDict(str_strip_whitespace=True)

    sucursal_id: int | None = Field(default=None, gt=0)
    ubicacion_id: int | None = Field(default=None, gt=0)
    cliente_id: int | None = Field(default=None, gt=0)
    consecutivo: str | None = Field(default=None, min_length=1, max_length=50)
    moneda_id: int | None = Field(default=None, gt=0)
    moneda_codigo: str | None = Field(default=None, min_length=2, max_length=10)
    estado: EstadoVenta | None = Field(default=None)
    fecha_venta: str | None = Field(default=None)
    fecha_vencimiento: str | None = Field(default=None)
    limpiar_fecha_vencimiento: bool = Field(default=False)
    observaciones: str | None = Field(default=None, max_length=4500)
    detalles: list[VentaDetalleInput] | None = Field(default=None, min_length=1)


class VentaDetalleResponse(BaseModel):
    id: int
    articulo_id: int
    articulo_codigo: str | None = None
    articulo_nombre: str | None = None
    descripcion: str | None = None
    cantidad: float
    precio_unitario: float
    subtotal: float
    impuesto: float
    total: float


class VentaResponse(BaseModel):
    id: int
    empresa_id: int
    sucursal_id: int
    sucursal_nombre: str | None = None
    ubicacion_id: int
    ubicacion_nombre: str | None = None
    cliente_id: int
    cliente_nombre: str | None = None
    cliente_identificacion: str | None = None
    consecutivo: str
    moneda_id: int | None = None
    moneda_codigo: str | None = None
    estado: str
    fecha_venta: datetime
    fecha_vencimiento: datetime | None = None
    subtotal: float
    total_iva: float
    puntos_redimidos: int = 0
    descuento_lealtad: float = 0.0
    total: float
    canal_origen: str | None = None
    referencia_externa: str | None = None
    observaciones: str | None = None
    usuario_id: int
    usuario_nombre: str | None = None
    detalles: list[VentaDetalleResponse] | None = None
    created_at: datetime
    updated_at: datetime


class ListaVentasResponse(BaseModel):
    data: list[VentaResponse]
    page: int
    page_size: int
    total: int


# =====================================================================
# Adaptadores Nativos E-Commerce (Shopify y WooCommerce)
# =====================================================================


class ShopifyTaxLine(BaseModel):
    model_config = ConfigDict(extra="ignore")

    price: float | str = 0
    title: str | None = None


class ShopifyLineItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sku: str | None = None
    title: str | None = None
    name: str | None = None
    quantity: float = Field(..., gt=0)
    price: float | str = Field(..., description="Precio unitario de la línea en Shopify.")
    tax_lines: list[ShopifyTaxLine] = Field(default_factory=list)


class ShopifyAddress(BaseModel):
    model_config = ConfigDict(extra="ignore")

    first_name: str | None = None
    last_name: str | None = None
    company: str | None = None
    address1: str | None = None
    address2: str | None = None
    city: str | None = None
    phone: str | None = None


class ShopifyCustomer(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int | str | None = None
    email: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    phone: str | None = None
    default_address: ShopifyAddress | None = None


class ShopifyOrderWebhookRequest(BaseModel):
    """Payload compatible con las órdenes y webhooks (`orders/create`, `orders/paid`) de **Shopify**."""

    model_config = ConfigDict(
        extra="ignore",
        json_schema_extra={
            "examples": [
                {
                    "id": 5678901234,
                    "name": "#1045",
                    "currency": "COP",
                    "financial_status": "paid",
                    "created_at": "2026-12-04T15:30:00Z",
                    "email": "cliente@tienda.com",
                    "note": "Entregar en horario de oficina",
                    "customer": {
                        "id": 998877,
                        "email": "cliente@tienda.com",
                        "first_name": "Andrés",
                        "last_name": "Castro",
                        "phone": "+57 3105551234",
                    },
                    "line_items": [
                        {
                            "sku": "SKU-CAMISA-AZUL-M",
                            "title": "Camisa Azul Talla M",
                            "quantity": 2,
                            "price": "85000.00",
                            "tax_lines": [{"title": "IVA", "price": "32300.00"}],
                        }
                    ],
                }
            ]
        },
    )

    id: int | str = Field(..., description="ID único de la orden en Shopify.")
    name: str | None = Field(default=None, description="Número visible de la orden (ej. `#1045`).")
    currency: str | None = Field(default=None, description="Código ISO de moneda (ej. `COP`, `USD`).")
    financial_status: str | None = Field(
        default="paid",
        description="Estado financiero en Shopify (`paid`, `pending`, `authorized`, `voided`, `refunded`, etc.).",
    )
    created_at: str | None = Field(default=None, description="Fecha de creación ISO-8601 en Shopify.")
    email: str | None = Field(default=None)
    note: str | None = Field(default=None)
    customer: ShopifyCustomer | None = None
    billing_address: ShopifyAddress | None = None
    line_items: list[ShopifyLineItem] = Field(..., min_length=1)


class WooCommerceBilling(BaseModel):
    model_config = ConfigDict(extra="ignore")

    first_name: str | None = None
    last_name: str | None = None
    company: str | None = None
    address_1: str | None = None
    address_2: str | None = None
    city: str | None = None
    email: str | None = None
    phone: str | None = None


class WooCommerceLineItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sku: str | None = None
    name: str | None = None
    quantity: float = Field(..., gt=0)
    price: float | str | None = None
    subtotal: float | str | None = None
    total: float | str | None = None
    total_tax: float | str | None = None


class WooCommerceOrderWebhookRequest(BaseModel):
    """Payload compatible con las órdenes y webhooks (`order.created`, `order.updated`) de **WooCommerce**."""

    model_config = ConfigDict(
        extra="ignore",
        json_schema_extra={
            "examples": [
                {
                    "id": 1045,
                    "number": "1045",
                    "status": "completed",
                    "currency": "COP",
                    "date_created_gmt": "2026-12-04T15:30:00",
                    "customer_note": "Llamar antes de entregar",
                    "billing": {
                        "first_name": "Sofía",
                        "last_name": "Méndez",
                        "address_1": "Carrera 7 # 45-10",
                        "city": "Bogotá",
                        "email": "sofia.mendez@correo.com",
                        "phone": "+57 3150009988",
                    },
                    "line_items": [
                        {
                            "sku": "SKU-CAMISA-AZUL-M",
                            "name": "Camisa Azul Talla M",
                            "quantity": 1,
                            "price": 85000,
                            "subtotal": "85000.00",
                            "total_tax": "16150.00",
                        }
                    ],
                }
            ]
        },
    )

    id: int | str = Field(..., description="ID único de la orden en WooCommerce.")
    number: str | None = Field(default=None, description="Número de orden visible en WooCommerce.")
    status: str | None = Field(
        default="processing",
        description="Estado de la orden en WooCommerce (`completed`, `processing`, `on-hold`, `pending`, `cancelled`, `refunded`, `failed`).",
    )
    currency: str | None = Field(default=None, description="Código ISO de moneda.")
    date_created_gmt: str | None = Field(default=None)
    date_created: str | None = Field(default=None)
    customer_note: str | None = Field(default=None)
    billing: WooCommerceBilling | None = None
    meta_data: list[dict[str, Any]] = Field(default_factory=list)
    line_items: list[WooCommerceLineItem] = Field(..., min_length=1)
