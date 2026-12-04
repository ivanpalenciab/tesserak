from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from config.db import Base
from models.ventas import BIGINT_PK


class ListaPrecio(Base):
    __tablename__ = "listas_precios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    empresa_id: Mapped[int] = mapped_column(Integer, ForeignKey("empresas.id"), nullable=False)
    nombre: Mapped[str] = mapped_column(String(150), nullable=False)
    moneda_id: Mapped[int] = mapped_column(Integer, ForeignKey("monedas.id"), nullable=False)
    tipo_lista: Mapped[str] = mapped_column(String(30), nullable=False)
    vigencia_desde: Mapped[date] = mapped_column(Date, nullable=False)
    vigencia_hasta: Mapped[date | None] = mapped_column(Date, nullable=True)
    estado: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ListaPrecioDetalle(Base):
    __tablename__ = "lista_precios_detalle"

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True, autoincrement=True)
    lista_precio_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("listas_precios.id", ondelete="CASCADE"), nullable=False
    )
    articulo_id: Mapped[int] = mapped_column(Integer, ForeignKey("articulos.id"), nullable=False)
    precio: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    unidad_medida_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("unidades_medida.id"), nullable=False
    )
    cantidad_minima: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False, default=Decimal("1")
    )
    vigencia_desde: Mapped[date | None] = mapped_column(Date, nullable=True)
    vigencia_hasta: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
