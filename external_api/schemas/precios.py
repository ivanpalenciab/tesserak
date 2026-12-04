from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

TipoListaPrecio = Literal["GENERAL", "MAYORISTA", "MINORISTA", "ESPECIAL"]


# =====================================================================
# Cabecera: listas_precios
# =====================================================================


class CrearListaPrecioRequest(BaseModel):
    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={
            "examples": [
                {
                    "nombre": "Lista E-Commerce 2026",
                    "moneda_codigo": "COP",
                    "tipo_lista": "MINORISTA",
                    "vigencia_desde": "2026-01-01",
                    "vigencia_hasta": "2026-12-31",
                    "estado": True,
                }
            ]
        },
    )

    nombre: str = Field(..., min_length=1, max_length=150)
    moneda_id: int | None = Field(default=None, gt=0)
    moneda_codigo: str | None = Field(
        default=None,
        min_length=2,
        max_length=10,
        description="Código ISO de la moneda (ej. `COP`, `USD`). Opcional si se envía `moneda_id`.",
    )
    tipo_lista: TipoListaPrecio = Field(default="GENERAL")
    vigencia_desde: str = Field(..., description="Fecha inicial en formato `YYYY-MM-DD`.")
    vigencia_hasta: str | None = Field(default=None, description="Fecha final opcional (`YYYY-MM-DD`).")
    estado: bool = Field(default=True)

    @model_validator(mode="after")
    def validate_moneda(self) -> "CrearListaPrecioRequest":
        if self.moneda_id is None and not (self.moneda_codigo and self.moneda_codigo.strip()):
            raise ValueError("Debe proporcionar 'moneda_id' o 'moneda_codigo'.")
        return self


class ActualizarListaPrecioRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nombre: str | None = Field(default=None, min_length=1, max_length=150)
    moneda_id: int | None = Field(default=None, gt=0)
    moneda_codigo: str | None = Field(default=None, min_length=2, max_length=10)
    tipo_lista: TipoListaPrecio | None = None
    vigencia_desde: str | None = None
    vigencia_hasta: str | None = None
    limpiar_vigencia_hasta: bool = Field(default=False)
    estado: bool | None = None


class ListaPrecioResponse(BaseModel):
    id: int
    empresa_id: int
    nombre: str
    moneda_id: int
    moneda_codigo: str | None = None
    moneda_simbolo: str | None = None
    tipo_lista: str
    vigencia_desde: str
    vigencia_hasta: str | None = None
    estado: bool
    created_at: datetime
    updated_at: datetime


class ListasPreciosPaginadasResponse(BaseModel):
    data: list[ListaPrecioResponse]
    page: int
    page_size: int
    total: int


# =====================================================================
# Detalle: lista_precios_detalle
# =====================================================================


class CrearDetallePrecioRequest(BaseModel):
    """Agrega un precio a una lista. Acepta `articulo_id` o SKU (`articulo_codigo`)."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={
            "examples": [
                {
                    "articulo_codigo": "SKU-CAMISA-AZUL-M",
                    "precio": 85000.00,
                    "cantidad_minima": 1,
                }
            ]
        },
    )

    articulo_id: int | None = Field(default=None, gt=0)
    articulo_codigo: str | None = Field(
        default=None,
        min_length=1,
        max_length=80,
        description="SKU del artículo (`articulos.codigo`). Opcional si se envía `articulo_id`.",
    )
    precio: float = Field(..., ge=0, description="Precio unitario antes de impuestos.")
    unidad_medida_id: int | None = Field(
        default=None,
        gt=0,
        description="ID en `unidades_medida`. Si se omite, toma la unidad de medida del artículo.",
    )
    cantidad_minima: float = Field(default=1.0, gt=0, description="Cantidad mínima para aplicar este precio.")
    vigencia_desde: str | None = Field(default=None, description="Fecha inicial opcional (`YYYY-MM-DD`).")
    vigencia_hasta: str | None = Field(default=None, description="Fecha final opcional (`YYYY-MM-DD`).")

    @model_validator(mode="after")
    def validate_articulo(self) -> "CrearDetallePrecioRequest":
        if self.articulo_id is None and not (self.articulo_codigo and self.articulo_codigo.strip()):
            raise ValueError("Debe proporcionar 'articulo_id' o 'articulo_codigo' (SKU).")
        return self


class ActualizarDetallePrecioRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    articulo_id: int | None = Field(default=None, gt=0)
    articulo_codigo: str | None = Field(default=None, min_length=1, max_length=80)
    precio: float | None = Field(default=None, ge=0)
    unidad_medida_id: int | None = Field(default=None, gt=0)
    cantidad_minima: float | None = Field(default=None, gt=0)
    vigencia_desde: str | None = None
    vigencia_hasta: str | None = None
    limpiar_vigencia_desde: bool = Field(default=False)
    limpiar_vigencia_hasta: bool = Field(default=False)


class DetallePrecioResponse(BaseModel):
    id: int
    lista_precio_id: int
    articulo_id: int
    articulo_codigo: str | None = None
    articulo_nombre: str | None = None
    precio: float
    unidad_medida_id: int
    unidad_medida_nombre: str | None = None
    cantidad_minima: float
    vigencia_desde: str | None = None
    vigencia_hasta: str | None = None
    created_at: datetime
    updated_at: datetime


class DetallesPrecioPaginadosResponse(BaseModel):
    data: list[DetallePrecioResponse]
    page: int
    page_size: int
    total: int


# =====================================================================
# Consulta de Precio Vigente por SKU (para e-commerce / integraciones)
# =====================================================================


class PrecioVigenteItem(BaseModel):
    lista_precio_id: int
    lista_precio_nombre: str
    tipo_lista: str
    moneda_id: int
    moneda_codigo: str
    moneda_simbolo: str
    detalle_id: int
    unidad_medida_id: int
    unidad_medida_nombre: str | None = None
    cantidad_minima: float
    precio: float = Field(..., description="Precio unitario antes de impuestos.")
    tarifa_impuesto: float = Field(..., description="Tarifa de impuesto (%) del artículo.")
    precio_con_impuesto: float = Field(..., description="Precio unitario con impuesto incluido.")
    vigencia_desde: str | None = None
    vigencia_hasta: str | None = None


class PrecioVigenteSkuResponse(BaseModel):
    """Precios vigentes aplicables a un SKU según fecha y cantidad solicitada."""

    articulo_id: int
    articulo_codigo: str
    articulo_nombre: str
    tarifa_impuesto: float
    fecha_consulta: str
    cantidad_consulta: float
    precios: list[PrecioVigenteItem] = Field(default_factory=list)
