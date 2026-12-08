from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from config.db import Base
from models.ventas import BIGINT_PK


class Pais(Base):
    __tablename__ = "paises"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nombre: Mapped[str] = mapped_column(String(100), nullable=False)
    iso_alpha_2: Mapped[str] = mapped_column(String(2), nullable=False)


class LealtadPrograma(Base):
    __tablename__ = "lealtad_programas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    codigo: Mapped[str] = mapped_column(String(40), nullable=False)
    nombre: Mapped[str] = mapped_column(String(150), nullable=False)
    alcance: Mapped[str] = mapped_column(String(20), nullable=False, default="LOCAL")
    empresa_propietaria_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    es_sistema: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    moneda_referencia_id: Mapped[int] = mapped_column(Integer, ForeignKey("monedas.id"), nullable=False)
    valor_punto_redencion: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False, default=Decimal("1.0000")
    )
    dias_vencimiento: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estado: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVO")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LealtadProgramaEmpresa(Base):
    __tablename__ = "lealtad_programa_empresas"

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True, autoincrement=True)
    programa_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("lealtad_programas.id"), nullable=False
    )
    empresa_id: Mapped[int] = mapped_column(Integer, ForeignKey("empresas.id"), nullable=False)
    permite_acumular: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    permite_redimir: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    es_programa_principal: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class LealtadRegla(Base):
    __tablename__ = "lealtad_reglas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    programa_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("lealtad_programas.id"), nullable=False
    )
    empresa_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tipo_regla: Mapped[str] = mapped_column(String(30), nullable=False)
    puntos_por_monto: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("0"))
    monto_base: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("0"))
    compra_minima: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("0"))
    prioridad: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    fecha_inicio: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fecha_fin: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LealtadMiembro(Base):
    __tablename__ = "lealtad_miembros"

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True, autoincrement=True)
    pais_id: Mapped[int] = mapped_column(Integer, ForeignKey("paises.id"), nullable=False)
    tipo_identificacion: Mapped[str] = mapped_column(String(30), nullable=False)
    numero_identificacion: Mapped[str] = mapped_column(String(50), nullable=False)
    nombres: Mapped[str] = mapped_column(String(150), nullable=False)
    apellidos: Mapped[str | None] = mapped_column(String(150), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)


class LealtadCuenta(Base):
    __tablename__ = "lealtad_cuentas"

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True, autoincrement=True)
    programa_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("lealtad_programas.id"), nullable=False
    )
    miembro_id: Mapped[int] = mapped_column(
        BIGINT_PK, ForeignKey("lealtad_miembros.id"), nullable=False
    )
    saldo_puntos: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    estado: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVA")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LealtadTransaccion(Base):
    __tablename__ = "lealtad_transacciones"

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True, autoincrement=True)
    cuenta_id: Mapped[int] = mapped_column(
        BIGINT_PK, ForeignKey("lealtad_cuentas.id"), nullable=False
    )
    programa_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("lealtad_programas.id"), nullable=False
    )
    empresa_id: Mapped[int] = mapped_column(Integer, ForeignKey("empresas.id"), nullable=False)
    sucursal_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    venta_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    regla_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tipo_transaccion: Mapped[str] = mapped_column(String(30), nullable=False)
    puntos: Mapped[int] = mapped_column(BigInteger, nullable=False)
    saldo_posterior: Mapped[int] = mapped_column(BigInteger, nullable=False)
    fecha_vencimiento: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    vencimiento_procesado: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    observaciones: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LealtadRedencion(Base):
    __tablename__ = "lealtad_redenciones"

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True, autoincrement=True)
    cuenta_id: Mapped[int] = mapped_column(
        BIGINT_PK, ForeignKey("lealtad_cuentas.id"), nullable=False
    )
    transaccion_id: Mapped[int] = mapped_column(
        BIGINT_PK, ForeignKey("lealtad_transacciones.id"), nullable=False
    )
    empresa_id: Mapped[int] = mapped_column(Integer, ForeignKey("empresas.id"), nullable=False)
    sucursal_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    venta_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    puntos_redimidos: Mapped[int] = mapped_column(BigInteger, nullable=False)
    monto_descontado: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    moneda_id: Mapped[int] = mapped_column(Integer, ForeignKey("monedas.id"), nullable=False)
    estado: Mapped[str] = mapped_column(String(20), nullable=False, default="APLICADA")
    observaciones: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
