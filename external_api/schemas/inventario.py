from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator


# =====================================================================
# Ubicaciones y Tipos de Movimiento
# =====================================================================


class CrearUbicacionRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    sucursal_id: int | None = Field(default=None, gt=0)
    codigo: str = Field(..., min_length=1, max_length=40)
    nombre: str = Field(..., min_length=1, max_length=120)
    descripcion: str | None = Field(default=None, max_length=255)
    activo: bool = Field(default=True)


class ActualizarUbicacionRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    sucursal_id: int | None = Field(default=None, gt=0)
    codigo: str | None = Field(default=None, min_length=1, max_length=40)
    nombre: str | None = Field(default=None, min_length=1, max_length=120)
    descripcion: str | None = Field(default=None, max_length=255)
    activo: bool | None = None


class UbicacionResponse(BaseModel):
    id: int
    empresa_id: int
    sucursal_id: int
    sucursal_nombre: str | None = None
    codigo: str
    nombre: str
    descripcion: str | None = None
    activo: bool
    created_at: datetime
    updated_at: datetime


class TipoMovimientoResponse(BaseModel):
    id: int
    codigo: str
    nombre: str
    naturaleza: str
    descripcion: str | None = None
    activo: bool


# =====================================================================
# Stock (incluye consulta directa por SKU para tiendas e-commerce)
# =====================================================================


class StockItemResponse(BaseModel):
    id: int
    empresa_id: int
    articulo_id: int
    articulo_codigo: str | None = None
    articulo_nombre: str | None = None
    ubicacion_id: int
    ubicacion_codigo: str | None = None
    ubicacion_nombre: str | None = None
    sucursal_id: int | None = None
    cantidad: float
    costo_promedio: float
    valor_total: float
    updated_at: datetime


class ListaStockResponse(BaseModel):
    data: list[StockItemResponse]
    page: int
    page_size: int
    total: int


class StockPorUbicacionItem(BaseModel):
    ubicacion_id: int
    ubicacion_codigo: str
    ubicacion_nombre: str
    sucursal_id: int
    cantidad: float
    costo_promedio: float
    updated_at: datetime


class StockPorSkuResponse(BaseModel):
    """Resumen de existencias de un SKU en todas las ubicaciones autorizadas."""

    articulo_id: int
    articulo_codigo: str
    articulo_nombre: str
    control_inventario: bool
    stock_total: float
    ubicaciones: list[StockPorUbicacionItem] = Field(default_factory=list)


# =====================================================================
# Movimientos de Inventario (ENTRADA, SALIDA, TRASLADO)
# =====================================================================


class MovimientoLineaInput(BaseModel):
    """Línea de movimiento de inventario. Acepta `articulo_id` o `articulo_codigo` (SKU)."""

    model_config = ConfigDict(str_strip_whitespace=True)

    articulo_id: int | None = Field(default=None, gt=0)
    articulo_codigo: str | None = Field(default=None, min_length=1, max_length=80)
    ubicacion_origen_id: int | None = Field(default=None, gt=0)
    ubicacion_destino_id: int | None = Field(default=None, gt=0)
    cantidad: float = Field(..., gt=0)
    costo_unitario: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_articulo_ref(self) -> "MovimientoLineaInput":
        if self.articulo_id is None and not (self.articulo_codigo and self.articulo_codigo.strip()):
            raise ValueError("Debe proporcionar 'articulo_id' o 'articulo_codigo' (SKU) en cada línea.")
        return self


class CrearMovimientoRequest(BaseModel):
    """Registra una entrada, salida o traslado de inventario de forma transaccional."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={
            "examples": [
                {
                    "tipo_movimiento_codigo": "AJUSTE_POSITIVO",
                    "motivo": "Carga inicial de inventario para tienda online",
                    "detalles": [
                        {
                            "articulo_codigo": "SKU-CAMISA-AZUL-M",
                            "ubicacion_destino_id": 1,
                            "cantidad": 25,
                            "costo_unitario": 42000,
                        }
                    ],
                }
            ]
        },
    )

    sucursal_id: int | None = Field(default=None, gt=0)
    tipo_movimiento_id: int | None = Field(default=None, gt=0)
    tipo_movimiento_codigo: str | None = Field(
        default=None,
        min_length=2,
        max_length=40,
        description="Código del tipo de movimiento (ej. `AJUSTE_POSITIVO`, `AJUSTE_NEGATIVO`, `TRASLADO`, `DEVOLUCION_CLIENTE`).",
    )
    fecha: str | None = Field(default=None, description="Fecha `YYYY-MM-DD` o ISO-8601 (por defecto ahora UTC).")
    tercero_id: int | None = Field(default=None, gt=0)
    motivo: str = Field(..., min_length=2, max_length=255)
    observaciones: str | None = Field(default=None, max_length=5000)
    documento_origen_tipo: str | None = Field(default=None, max_length=40)
    documento_origen_id: int | None = Field(default=None, gt=0)
    detalles: list[MovimientoLineaInput] = Field(..., min_length=1)

    @model_validator(mode="after")
    def validate_tipo_movimiento(self) -> "CrearMovimientoRequest":
        if self.tipo_movimiento_id is None and not (
            self.tipo_movimiento_codigo and self.tipo_movimiento_codigo.strip()
        ):
            raise ValueError("Debe indicar 'tipo_movimiento_id' o 'tipo_movimiento_codigo'.")
        return self


class MovimientoDetalleResponse(BaseModel):
    id: int
    articulo_id: int
    articulo_codigo: str | None = None
    articulo_nombre: str | None = None
    ubicacion_origen_id: int | None = None
    ubicacion_origen_nombre: str | None = None
    ubicacion_destino_id: int | None = None
    ubicacion_destino_nombre: str | None = None
    cantidad: float
    costo_unitario: float


class DocumentoInventarioResponse(BaseModel):
    id: int
    empresa_id: int
    sucursal_id: int
    sucursal_nombre: str | None = None
    tipo_movimiento_id: int
    tipo_movimiento_codigo: str | None = None
    tipo_movimiento_nombre: str | None = None
    tipo_movimiento_naturaleza: str | None = None
    consecutivo: str
    fecha: datetime
    tercero_id: int | None = None
    tercero_nombre: str | None = None
    motivo: str
    observaciones: str | None = None
    documento_origen_tipo: str | None = None
    documento_origen_id: int | None = None
    usuario_id: int
    usuario_nombre: str | None = None
    estado: str
    detalles: list[MovimientoDetalleResponse] | None = None
    created_at: datetime


class ListaMovimientosResponse(BaseModel):
    data: list[DocumentoInventarioResponse]
    page: int
    page_size: int
    total: int
