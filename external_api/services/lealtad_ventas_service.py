"""Hooks transaccionales de Lealtad para Ventas en la API Externa.

Replica exactamente las reglas de `backend/internal/lealtad`:
- `redimir_por_venta_tx`: valida saldo y tope contra total, descuenta puntos y crea `REDENCION`.
- `acumular_por_venta_tx`: evalúa reglas activas (`POR_MONTO`, `BONO_FIJO`, `MULTIPLICADOR`) y acredita puntos.
- `revertir_por_venta_tx`: revierte de forma idempotente cualquier acumulación/redención al anular o eliminar una venta.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP

from fastapi import status
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from models.lealtad import (
    LealtadCuenta,
    LealtadMiembro,
    LealtadPrograma,
    LealtadProgramaEmpresa,
    LealtadRedencion,
    LealtadRegla,
    LealtadTransaccion,
    Pais,
)
from models.ventas import TerceroMaestro
from services.exceptions import APIError

CONSUMIDOR_FINAL_NUM = "222222222222"


def _round4(value: Decimal | float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _resolve_miembro(
    db: Session,
    empresa_id: int,
    cliente_id: int,
    *,
    strict: bool,
) -> LealtadMiembro | None:
    tercero = db.scalar(
        select(TerceroMaestro).where(
            TerceroMaestro.id == cliente_id,
            TerceroMaestro.empresa_id == empresa_id,
            TerceroMaestro.deleted_at.is_(None),
        )
    )
    if tercero is None:
        if strict:
            raise APIError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="tercero_no_encontrado",
                message="El cliente indicado no existe en la empresa.",
            )
        return None

    if tercero.numero_identificacion.strip() == CONSUMIDOR_FINAL_NUM:
        if strict:
            raise APIError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="consumidor_final_sin_lealtad",
                message="Consumidor Final no puede redimir puntos de lealtad.",
            )
        return None

    pais_id = tercero.pais_id
    if not pais_id or pais_id <= 0:
        co_first = case((func.upper(Pais.iso_alpha_2) == "CO", 0), else_=1)
        pais_id = db.scalar(select(Pais.id).order_by(co_first.asc(), Pais.id.asc()).limit(1))
        if not pais_id:
            if strict:
                raise APIError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="miembro_no_encontrado",
                    message="El cliente no está inscrito como miembro de lealtad.",
                )
            return None

    miembro = db.scalar(
        select(LealtadMiembro).where(
            LealtadMiembro.pais_id == pais_id,
            func.upper(LealtadMiembro.tipo_identificacion) == tercero.tipo_identificacion.strip().upper(),
            func.lower(func.trim(LealtadMiembro.numero_identificacion))
            == tercero.numero_identificacion.strip().lower(),
        )
    )
    if miembro is None and strict:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="miembro_no_encontrado",
            message="El cliente no está inscrito como miembro de lealtad.",
        )
    return miembro


def _find_active_cuenta(
    db: Session,
    empresa_id: int,
    miembro_id: int,
    *,
    require_acumular: bool = False,
    require_redimir: bool = False,
) -> tuple[LealtadCuenta, LealtadPrograma] | None:
    stmt = (
        select(LealtadCuenta, LealtadPrograma)
        .join(LealtadPrograma, LealtadPrograma.id == LealtadCuenta.programa_id)
        .join(
            LealtadProgramaEmpresa,
            LealtadProgramaEmpresa.programa_id == LealtadCuenta.programa_id,
        )
        .where(
            LealtadProgramaEmpresa.empresa_id == empresa_id,
            LealtadProgramaEmpresa.activo.is_(True),
            LealtadPrograma.estado == "ACTIVO",
            LealtadPrograma.deleted_at.is_(None),
            LealtadCuenta.miembro_id == miembro_id,
            LealtadCuenta.estado == "ACTIVA",
        )
        .order_by(
            LealtadProgramaEmpresa.es_programa_principal.desc(),
            LealtadPrograma.es_sistema.desc(),
            LealtadCuenta.id.asc(),
        )
        .limit(1)
    )
    if require_acumular:
        stmt = stmt.where(LealtadProgramaEmpresa.permite_acumular.is_(True))
    if require_redimir:
        stmt = stmt.where(LealtadProgramaEmpresa.permite_redimir.is_(True))
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update(of=LealtadCuenta)

    row = db.execute(stmt).first()
    if row is None:
        return None
    return row[0], row[1]


def _calcular_puntos_por_reglas(
    monto: float,
    reglas: list[LealtadRegla],
    ahora: datetime,
) -> tuple[int, int | None]:
    if monto <= 0 or not reglas:
        return 0, None

    dia_ahora = ahora.astimezone(UTC).date()
    emp_reglas: list[LealtadRegla] = []
    global_reglas: list[LealtadRegla] = []

    for r in reglas:
        if not r.activo or r.deleted_at is not None:
            continue
        f_ini = r.fecha_inicio.astimezone(UTC).date() if r.fecha_inicio.tzinfo else r.fecha_inicio.date()
        if f_ini > dia_ahora:
            continue
        if r.fecha_fin is not None:
            f_fin = r.fecha_fin.astimezone(UTC).date() if r.fecha_fin.tzinfo else r.fecha_fin.date()
            if f_fin < dia_ahora:
                continue
        if monto < float(r.compra_minima):
            continue
        if r.empresa_id is not None:
            emp_reglas.append(r)
        else:
            global_reglas.append(r)

    candidatas = emp_reglas if emp_reglas else global_reglas
    if not candidatas:
        return 0, None

    base_puntos = 0.0
    regla_usada_id: int | None = None
    for r in candidatas:
        tipo = r.tipo_regla.upper()
        if tipo == "POR_MONTO":
            monto_base = float(r.monto_base)
            if monto_base > 0:
                unidades = math.floor(monto / monto_base)
                pts = unidades * float(r.puntos_por_monto)
                if pts > 0:
                    base_puntos = pts
                    regla_usada_id = r.id
        elif tipo == "BONO_FIJO":
            if float(r.puntos_por_monto) > 0:
                base_puntos = float(r.puntos_por_monto)
                regla_usada_id = r.id
        if regla_usada_id is not None:
            break

    if base_puntos <= 0:
        return 0, None

    for r in candidatas:
        if r.tipo_regla.upper() == "MULTIPLICADOR" and float(r.puntos_por_monto) > 0:
            base_puntos *= float(r.puntos_por_monto)

    return int(math.floor(base_puntos)), regla_usada_id


def redimir_por_venta_tx(
    db: Session,
    *,
    empresa_id: int,
    sucursal_id: int,
    cliente_id: int,
    usuario_id: int,
    venta_id: int,
    consecutivo: str,
    puntos_redimir: int,
    total_antes_desc: Decimal,
) -> Decimal:
    if puntos_redimir <= 0:
        return Decimal("0")

    miembro = _resolve_miembro(db, empresa_id, cliente_id, strict=True)
    assert miembro is not None

    found = _find_active_cuenta(db, empresa_id, miembro.id, require_redimir=True)
    if found is None:
        raise APIError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="redencion_no_permitida",
            message="El cliente no tiene una cuenta activa habilitada para redimir puntos en esta empresa.",
        )
    cuenta, programa = found

    if cuenta.saldo_puntos < puntos_redimir:
        raise APIError(
            status_code=status.HTTP_409_CONFLICT,
            code="saldo_insuficiente",
            message=f"Saldo de puntos insuficiente (disponible: {cuenta.saldo_puntos}, solicitado: {puntos_redimir}).",
        )

    monto_descontado = _round4(Decimal(puntos_redimir) * Decimal(str(programa.valor_punto_redencion)))
    if monto_descontado > total_antes_desc:
        raise APIError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="descuento_excede_total",
            message="El descuento por puntos no puede superar el total de la venta.",
        )

    now = datetime.now(UTC)
    saldo_posterior = cuenta.saldo_puntos - puntos_redimir
    cuenta.saldo_puntos = saldo_posterior
    cuenta.updated_at = now
    db.flush()

    obs = f"Redención aplicada a venta {consecutivo}"
    mov = LealtadTransaccion(
        cuenta_id=cuenta.id,
        programa_id=programa.id,
        empresa_id=empresa_id,
        sucursal_id=sucursal_id if sucursal_id > 0 else None,
        venta_id=venta_id,
        regla_id=None,
        tipo_transaccion="REDENCION",
        puntos=-puntos_redimir,
        saldo_posterior=saldo_posterior,
        fecha_vencimiento=None,
        vencimiento_procesado=False,
        observaciones=obs,
        created_by=usuario_id,
        created_at=now,
    )
    db.add(mov)
    db.flush()

    db.add(
        LealtadRedencion(
            cuenta_id=cuenta.id,
            transaccion_id=mov.id,
            empresa_id=empresa_id,
            sucursal_id=sucursal_id if sucursal_id > 0 else None,
            venta_id=venta_id,
            puntos_redimidos=puntos_redimir,
            monto_descontado=monto_descontado,
            moneda_id=programa.moneda_referencia_id,
            estado="APLICADA",
            observaciones=obs,
            created_by=usuario_id,
            created_at=now,
        )
    )
    db.flush()
    return monto_descontado


def acumular_por_venta_tx(
    db: Session,
    *,
    empresa_id: int,
    sucursal_id: int,
    cliente_id: int,
    usuario_id: int,
    venta_id: int,
    consecutivo: str,
    total_venta: Decimal,
    fecha: datetime,
) -> int:
    if total_venta <= 0 or cliente_id <= 0 or empresa_id <= 0:
        return 0

    # Idempotencia: no acumular dos veces para la misma venta
    ya_acumulada = db.scalar(
        select(func.count(LealtadTransaccion.id)).where(
            LealtadTransaccion.venta_id == venta_id,
            LealtadTransaccion.tipo_transaccion == "ACUMULACION",
        )
    )
    if ya_acumulada and ya_acumulada > 0:
        return 0

    miembro = _resolve_miembro(db, empresa_id, cliente_id, strict=False)
    if miembro is None:
        return 0

    found = _find_active_cuenta(db, empresa_id, miembro.id, require_acumular=True)
    if found is None:
        return 0
    cuenta, programa = found

    reglas = list(
        db.scalars(
            select(LealtadRegla)
            .where(
                LealtadRegla.programa_id == programa.id,
                LealtadRegla.activo.is_(True),
                LealtadRegla.deleted_at.is_(None),
                or_(LealtadRegla.empresa_id.is_(None), LealtadRegla.empresa_id == empresa_id),
            )
            .order_by(LealtadRegla.prioridad.asc(), LealtadRegla.id.asc())
        ).all()
    )

    ahora = fecha.astimezone(UTC) if fecha.tzinfo else fecha.replace(tzinfo=UTC)
    puntos, regla_id = _calcular_puntos_por_reglas(float(total_venta), reglas, ahora)
    if puntos <= 0:
        return 0

    now = datetime.now(UTC)
    nuevo_saldo = cuenta.saldo_puntos + puntos
    cuenta.saldo_puntos = nuevo_saldo
    cuenta.updated_at = now

    fecha_venc = (
        ahora + timedelta(days=int(programa.dias_vencimiento))
        if programa.dias_vencimiento and programa.dias_vencimiento > 0
        else None
    )

    db.add(
        LealtadTransaccion(
            cuenta_id=cuenta.id,
            programa_id=programa.id,
            empresa_id=empresa_id,
            sucursal_id=sucursal_id if sucursal_id > 0 else None,
            venta_id=venta_id,
            regla_id=regla_id,
            tipo_transaccion="ACUMULACION",
            puntos=puntos,
            saldo_posterior=nuevo_saldo,
            fecha_vencimiento=fecha_venc,
            vencimiento_procesado=False,
            observaciones=f"Acumulación automática por venta {consecutivo}",
            created_by=usuario_id,
            created_at=now,
        )
    )
    db.flush()
    return puntos


def revertir_por_venta_tx(
    db: Session,
    *,
    empresa_id: int,
    sucursal_id: int,
    usuario_id: int,
    venta_id: int,
    consecutivo: str,
    motivo: str,
) -> None:
    if venta_id <= 0:
        return

    reversos = db.scalar(
        select(func.count(LealtadTransaccion.id)).where(
            LealtadTransaccion.venta_id == venta_id,
            LealtadTransaccion.tipo_transaccion == "REVERSO",
        )
    )
    if reversos and reversos > 0:
        return

    origs = list(
        db.scalars(
            select(LealtadTransaccion)
            .where(
                LealtadTransaccion.venta_id == venta_id,
                LealtadTransaccion.tipo_transaccion.in_(["ACUMULACION", "REDENCION"]),
            )
            .order_by(LealtadTransaccion.id.asc())
        ).all()
    )
    if not origs:
        return

    now = datetime.now(UTC)
    delta_por_cuenta: dict[int, int] = {}
    prog_por_cuenta: dict[int, int] = {}
    for tx in origs:
        delta_por_cuenta[tx.cuenta_id] = delta_por_cuenta.get(tx.cuenta_id, 0) - tx.puntos
        prog_por_cuenta[tx.cuenta_id] = tx.programa_id

    redenciones = db.scalars(
        select(LealtadRedencion).where(
            LealtadRedencion.venta_id == venta_id,
            LealtadRedencion.estado == "APLICADA",
        )
    ).all()
    for red in redenciones:
        red.estado = "ANULADA"

    for cuenta_id, delta in delta_por_cuenta.items():
        if delta == 0:
            continue
        cuenta = db.get(LealtadCuenta, cuenta_id)
        if cuenta is None:
            continue
        nuevo_saldo = cuenta.saldo_puntos + delta
        puntos_reverso = delta
        if nuevo_saldo < 0:
            puntos_reverso = -cuenta.saldo_puntos
            nuevo_saldo = 0
        cuenta.saldo_puntos = nuevo_saldo
        cuenta.updated_at = now
        db.add(
            LealtadTransaccion(
                cuenta_id=cuenta.id,
                programa_id=prog_por_cuenta[cuenta_id],
                empresa_id=empresa_id,
                sucursal_id=sucursal_id if sucursal_id > 0 else None,
                venta_id=venta_id,
                regla_id=None,
                tipo_transaccion="REVERSO",
                puntos=puntos_reverso,
                saldo_posterior=nuevo_saldo,
                fecha_vencimiento=None,
                vencimiento_procesado=False,
                observaciones=f"Reverso automático por {motivo} de venta {consecutivo}",
                created_by=usuario_id,
                created_at=now,
            )
        )
    db.flush()
