from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

TipoArticuloCodigo = Literal["PRODUCTO", "SERVICIO"]


class ProductoDetalleInput(BaseModel):
    control_inventario: bool | None = None
    metodo_valoracion_id: int | None = Field(default=None, gt=0)
    permite_compra: bool | None = None
    permite_venta: bool | None = None


class ServicioDetalleInput(BaseModel):
    modalidad_id: int | None = Field(default=None, gt=0)
    duracion_estimada: float | None = Field(default=None, gt=0)
    requiere_programacion: bool | None = None
    control_consumos: bool | None = None


class CrearProductoRequest(BaseModel):
    """Solicitud para crear un producto o servicio en el catálogo de Tesserak."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={
            "examples": [
                {
                    "codigo": "SKU-CAMISA-AZUL-M",
                    "nombre": "Camisa Azul Talla M",
                    "descripcion": "Camisa de algodón 100%",
                    "tipo_articulo_codigo": "PRODUCTO",
                    "estado": True,
                    "producto": {
                        "control_inventario": True,
                        "permite_compra": True,
                        "permite_venta": True,
                    },
                }
            ]
        },
    )

    codigo: str = Field(..., min_length=1, max_length=80, description="SKU o código único del artículo en la empresa.")
    nombre: str = Field(..., min_length=1, max_length=150, description="Nombre comercial del artículo.")
    descripcion: str | None = Field(default=None, max_length=5000)
    tipo_articulo_id: int | None = Field(default=None, gt=0, description="ID en `tipos_articulo` (opcional si envía `tipo_articulo_codigo`).")
    tipo_articulo_codigo: TipoArticuloCodigo | None = Field(
        default="PRODUCTO",
        description="Código de tipo (`PRODUCTO` o `SERVICIO`). Por defecto `PRODUCTO`.",
    )
    unidad_medida_id: int | None = Field(
        default=None, gt=0, description="ID en `unidades_medida`. Si se omite, usa la primera unidad disponible (ej. `UND`)."
    )
    categoria_id: int | None = Field(
        default=None, gt=0, description="ID en `categorias_producto`. Si se omite, usa la primera categoría activa de la empresa."
    )
    marca_id: int | None = Field(default=None, gt=0, description="ID opcional en `marcas`.")
    grupo_impuesto_id: int | None = Field(
        default=None, gt=0, description="ID en `grupos_impuesto`. Si se omite, usa el primer grupo activo de la empresa."
    )
    estado: bool = Field(default=True, description="Indica si el artículo está activo.")
    producto: ProductoDetalleInput | None = None
    servicio: ServicioDetalleInput | None = None


class ActualizarProductoRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    codigo: str | None = Field(default=None, min_length=1, max_length=80)
    nombre: str | None = Field(default=None, min_length=1, max_length=150)
    descripcion: str | None = Field(default=None, max_length=5000)
    unidad_medida_id: int | None = Field(default=None, gt=0)
    categoria_id: int | None = Field(default=None, gt=0)
    marca_id: int | None = Field(default=None, gt=0)
    limpiar_marca: bool = Field(default=False)
    grupo_impuesto_id: int | None = Field(default=None, gt=0)
    estado: bool | None = None
    producto: ProductoDetalleInput | None = None
    servicio: ServicioDetalleInput | None = None


class ProductoDetalleResponse(BaseModel):
    control_inventario: bool
    metodo_valoracion_id: int | None = None
    permite_compra: bool
    permite_venta: bool


class ServicioDetalleResponse(BaseModel):
    modalidad_id: int
    duracion_estimada: float | None = None
    requiere_programacion: bool
    control_consumos: bool


class ProductoResponse(BaseModel):
    id: int
    empresa_id: int
    codigo: str
    nombre: str
    descripcion: str | None = None
    tipo_articulo_id: int
    tipo_articulo_codigo: str | None = None
    unidad_medida_id: int
    unidad_medida_nombre: str | None = None
    categoria_id: int
    categoria_nombre: str | None = None
    marca_id: int | None = None
    marca_nombre: str | None = None
    grupo_impuesto_id: int
    grupo_impuesto_nombre: str | None = None
    tarifa_impuesto: float = 0.0
    estado: bool
    stock_disponible: float | None = Field(
        default=None,
        description="Stock total disponible en las sucursales autorizadas del token (cuando `incluir_stock=true`).",
    )
    producto: ProductoDetalleResponse | None = None
    servicio: ServicioDetalleResponse | None = None
    created_at: datetime
    updated_at: datetime


class ListaProductosResponse(BaseModel):
    data: list[ProductoResponse]
    page: int
    page_size: int
    total: int


class CatalogoItemResponse(BaseModel):
    id: int
    codigo: str | None = None
    nombre: str


class GrupoImpuestoCatalogoResponse(BaseModel):
    id: int
    nombre: str
    tarifa: float


class CatalogosProductoResponse(BaseModel):
    tipos_articulo: list[CatalogoItemResponse]
    unidades_medida: list[CatalogoItemResponse]
    categorias: list[CatalogoItemResponse]
    marcas: list[CatalogoItemResponse]
    grupos_impuesto: list[GrupoImpuestoCatalogoResponse]
    metodos_valoracion: list[CatalogoItemResponse]
    modalidades_servicio: list[CatalogoItemResponse]
