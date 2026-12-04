from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from config.db import Base

# Permite usar BIGINT en PostgreSQL y mantener autoincrement en SQLite (pruebas)
BIGINT_PK = BigInteger().with_variant(Integer, "sqlite")


class Moneda(Base):
    __tablename__ = "monedas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    codigo_iso: Mapped[str] = mapped_column(String(10), nullable=False)
    nombre_moneda: Mapped[str] = mapped_column(String(80), nullable=False)
    simbolo: Mapped[str] = mapped_column(String(10), nullable=False, default="$")

    @property
    def codigo(self) -> str:
        return self.codigo_iso.strip()


class GrupoImpuesto(Base):
    __tablename__ = "grupos_impuesto"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    empresa_id: Mapped[int] = mapped_column(Integer, ForeignKey("empresas.id"), nullable=False)
    nombre: Mapped[str] = mapped_column(String(100), nullable=False)
    tarifa: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False, default=Decimal("0"))
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Articulo(Base):
    __tablename__ = "articulos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    empresa_id: Mapped[int] = mapped_column(Integer, ForeignKey("empresas.id"), nullable=False)
    codigo: Mapped[str] = mapped_column(String(80), nullable=False)
    nombre: Mapped[str] = mapped_column(String(150), nullable=False)
    descripcion: Mapped[str | None] = mapped_column(Text, nullable=True)
    tipo_articulo_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    unidad_medida_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    categoria_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    marca_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    grupo_impuesto_id: Mapped[int] = mapped_column(Integer, nullable=False)
    estado: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Producto(Base):
    __tablename__ = "productos"

    articulo_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("articulos.id", ondelete="CASCADE"), primary_key=True
    )
    control_inventario: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    metodo_valoracion_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    permite_compra: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    permite_venta: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class RolTercero(Base):
    __tablename__ = "roles_tercero"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    codigo: Mapped[str] = mapped_column(String(30), nullable=False)
    nombre_rol: Mapped[str] = mapped_column(String(80), nullable=False)
    descripcion: Mapped[str | None] = mapped_column(String(255), nullable=True)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    es_sistema: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TerceroMaestro(Base):
    __tablename__ = "tercero_maestro"

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True, autoincrement=True)
    empresa_id: Mapped[int] = mapped_column(Integer, ForeignKey("empresas.id"), nullable=False)
    tipo_identificacion: Mapped[str] = mapped_column(String(30), nullable=False)
    numero_identificacion: Mapped[str] = mapped_column(String(50), nullable=False)
    razon_social: Mapped[str] = mapped_column(String(200), nullable=False)
    pais_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    naturaleza_juridica: Mapped[str] = mapped_column(String(30), nullable=False, default="NATURAL")
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    telefono: Mapped[str | None] = mapped_column(String(50), nullable=True)
    direccion: Mapped[str | None] = mapped_column(String(255), nullable=True)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TerceroEmpresaRol(Base):
    __tablename__ = "tercero_empresa_roles"

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True, autoincrement=True)
    tercero_id: Mapped[int] = mapped_column(
        BIGINT_PK, ForeignKey("tercero_maestro.id", ondelete="CASCADE"), nullable=False
    )
    rol_id: Mapped[int] = mapped_column(Integer, ForeignKey("roles_tercero.id"), nullable=False)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TipoDocumento(Base):
    __tablename__ = "tipos_documento"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    codigo: Mapped[str] = mapped_column(String(20), nullable=False)
    nombre: Mapped[str] = mapped_column(String(100), nullable=False)
    prefijo_defecto: Mapped[str] = mapped_column(String(10), nullable=False)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class SecuenciaDocumento(Base):
    __tablename__ = "secuencias_documento"

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True, autoincrement=True)
    empresa_id: Mapped[int] = mapped_column(Integer, ForeignKey("empresas.id"), nullable=False)
    tipo_documento_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tipos_documento.id"), nullable=False
    )
    prefijo: Mapped[str] = mapped_column(String(10), nullable=False)
    siguiente_numero: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    longitud_relleno: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=6)
    frecuencia_reinicio: Mapped[str] = mapped_column(String(20), nullable=False, default="NUNCA")
    clave_periodo: Mapped[str | None] = mapped_column(String(20), nullable=True)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class InvUbicacion(Base):
    __tablename__ = "inv_ubicaciones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    empresa_id: Mapped[int] = mapped_column(Integer, ForeignKey("empresas.id"), nullable=False)
    sucursal_id: Mapped[int] = mapped_column(Integer, ForeignKey("sucursales.id"), nullable=False)
    codigo: Mapped[str] = mapped_column(String(40), nullable=False)
    nombre: Mapped[str] = mapped_column(String(120), nullable=False)
    descripcion: Mapped[str | None] = mapped_column(String(255), nullable=True)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class InvTipoMovimiento(Base):
    __tablename__ = "inv_tipos_movimiento"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    codigo: Mapped[str] = mapped_column(String(40), nullable=False)
    nombre: Mapped[str] = mapped_column(String(100), nullable=False)
    naturaleza: Mapped[str] = mapped_column(String(20), nullable=False)
    descripcion: Mapped[str | None] = mapped_column(String(255), nullable=True)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class InvDocumento(Base):
    __tablename__ = "inv_documentos"

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True, autoincrement=True)
    empresa_id: Mapped[int] = mapped_column(Integer, ForeignKey("empresas.id"), nullable=False)
    sucursal_id: Mapped[int] = mapped_column(Integer, ForeignKey("sucursales.id"), nullable=False)
    tipo_movimiento_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("inv_tipos_movimiento.id"), nullable=False
    )
    consecutivo: Mapped[str] = mapped_column(String(50), nullable=False)
    fecha: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    tercero_id: Mapped[int | None] = mapped_column(
        BIGINT_PK, ForeignKey("tercero_maestro.id"), nullable=True
    )
    motivo: Mapped[str] = mapped_column(String(255), nullable=False)
    observaciones: Mapped[str | None] = mapped_column(Text, nullable=True)
    documento_origen_tipo: Mapped[str | None] = mapped_column(String(40), nullable=True)
    documento_origen_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    usuario_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("usuarios.id"), nullable=False)
    estado: Mapped[str] = mapped_column(String(20), nullable=False, default="APLICADO")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class InvMovimientoDetalle(Base):
    __tablename__ = "inv_movimientos_detalle"

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True, autoincrement=True)
    documento_id: Mapped[int] = mapped_column(
        BIGINT_PK, ForeignKey("inv_documentos.id", ondelete="CASCADE"), nullable=False
    )
    articulo_id: Mapped[int] = mapped_column(Integer, ForeignKey("articulos.id"), nullable=False)
    ubicacion_origen_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("inv_ubicaciones.id"), nullable=True
    )
    ubicacion_destino_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("inv_ubicaciones.id"), nullable=True
    )
    cantidad: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    costo_unitario: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("0"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class InvStock(Base):
    __tablename__ = "inv_stock"

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True, autoincrement=True)
    empresa_id: Mapped[int] = mapped_column(Integer, ForeignKey("empresas.id"), nullable=False)
    articulo_id: Mapped[int] = mapped_column(Integer, ForeignKey("articulos.id"), nullable=False)
    ubicacion_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("inv_ubicaciones.id"), nullable=False
    )
    cantidad: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("0"))
    costo_promedio: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False, default=Decimal("0")
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Venta(Base):
    __tablename__ = "ven_ventas"

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True, autoincrement=True)
    empresa_id: Mapped[int] = mapped_column(Integer, ForeignKey("empresas.id"), nullable=False)
    sucursal_id: Mapped[int] = mapped_column(Integer, ForeignKey("sucursales.id"), nullable=False)
    ubicacion_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("inv_ubicaciones.id"), nullable=False
    )
    cliente_id: Mapped[int] = mapped_column(
        BIGINT_PK, ForeignKey("tercero_maestro.id"), nullable=False
    )
    consecutivo: Mapped[str] = mapped_column(String(50), nullable=False)
    moneda_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("monedas.id"), nullable=True)
    estado: Mapped[str] = mapped_column(String(30), nullable=False, default="REGISTRADA")
    fecha_venta: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fecha_vencimiento: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    subtotal: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("0"))
    total_iva: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("0"))
    puntos_redimidos: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    descuento_lealtad: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False, default=Decimal("0")
    )
    total: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("0"))
    observaciones: Mapped[str | None] = mapped_column(Text, nullable=True)
    usuario_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("usuarios.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    detalles: Mapped[list["VentaDetalle"]] = relationship(
        "VentaDetalle",
        back_populates="venta",
        cascade="all, delete-orphan",
        order_by="VentaDetalle.id",
    )


class VentaDetalle(Base):
    __tablename__ = "ven_ventas_detalle"

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True, autoincrement=True)
    venta_id: Mapped[int] = mapped_column(
        BIGINT_PK, ForeignKey("ven_ventas.id", ondelete="CASCADE"), nullable=False
    )
    articulo_id: Mapped[int] = mapped_column(Integer, ForeignKey("articulos.id"), nullable=False)
    descripcion: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cantidad: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    precio_unitario: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False, default=Decimal("0")
    )
    subtotal: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("0"))
    impuesto: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("0"))
    total: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("0"))

    venta: Mapped[Venta] = relationship("Venta", back_populates="detalles")
