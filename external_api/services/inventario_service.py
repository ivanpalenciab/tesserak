"""Servicio transaccional del módulo de Inventario para la API Externa de Tesserak."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi import status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from models.auth import Sucursal, Usuario
from models.ventas import (
    Articulo,
    InvDocumento,
    InvMovimientoDetalle,
    InvStock,
    InvTipoMovimiento,
    InvUbicacion,
    Producto,
    TerceroMaestro,
)
from schemas.auth import TokenClaimsResponse
from schemas.inventario import (
    ActualizarUbicacionRequest,
    CrearMovimientoRequest,
    CrearUbicacionRequest,
    DocumentoInventarioResponse,
    ListaMovimientosResponse,
    ListaStockResponse,
    MovimientoDetalleResponse,
    StockItemResponse,
    StockPorSkuResponse,
    StockPorUbicacionItem,
    TipoMovimientoResponse,
    UbicacionResponse,
)
from services.authorization import assert_sucursal_access, resolve_target_sucursal
from services.exceptions import APIError
from services.ventas_service import _generar_consecutivo_tx, _parse_timestamp, _round4


# =====================================================================
# Tipos de movimiento y Ubicaciones
# =====================================================================


def list_tipos_movimiento(db: Session) -> list[TipoMovimientoResponse]:
    rows = db.scalars(
        select(InvTipoMovimiento)
        .where(InvTipoMovimiento.activo.is_(True))
        .order_by(InvTipoMovimiento.id.asc())
    ).all()
    return [
        TipoMovimientoResponse(
            id=r.id,
            codigo=r.codigo,
            nombre=r.nombre,
            naturaleza=r.naturaleza,
            descripcion=r.descripcion,
            activo=r.activo,
        )
        for r in rows
    ]


def _hydrate_ubicacion(db: Session, u: InvUbicacion) -> UbicacionResponse:
    suc = db.get(Sucursal, u.sucursal_id)
    return UbicacionResponse(
        id=u.id,
        empresa_id=u.empresa_id,
        sucursal_id=u.sucursal_id,
        sucursal_nombre=suc.nombre if suc else None,
        codigo=u.codigo,
        nombre=u.nombre,
        descripcion=u.descripcion,
        activo=u.activo,
        created_at=u.created_at,
        updated_at=u.updated_at,
    )


def list_ubicaciones(
    db: Session,
    claims: TokenClaimsResponse,
    *,
    sucursal_id: int | None = None,
    activo: bool | None = None,
    q: str | None = None,
) -> list[UbicacionResponse]:
    stmt = select(InvUbicacion).where(
        InvUbicacion.empresa_id == claims.empresa_id,
        InvUbicacion.deleted_at.is_(None),
    )
    allowed = claims.allowed_sucursal_ids()
    if allowed is not None:
        stmt = stmt.where(InvUbicacion.sucursal_id.in_(allowed))
    if sucursal_id is not None:
        assert_sucursal_access(claims, sucursal_id)
        stmt = stmt.where(InvUbicacion.sucursal_id == sucursal_id)
    if activo is not None:
        stmt = stmt.where(InvUbicacion.activo.is_(activo))
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(InvUbicacion.codigo.ilike(like), InvUbicacion.nombre.ilike(like)))

    rows = db.scalars(stmt.order_by(InvUbicacion.id.asc())).all()
    return [_hydrate_ubicacion(db, u) for u in rows]


def create_ubicacion(
    db: Session,
    claims: TokenClaimsResponse,
    payload: CrearUbicacionRequest,
) -> UbicacionResponse:
    target_suc = resolve_target_sucursal(claims, payload.sucursal_id)

    dup = db.scalar(
        select(InvUbicacion.id).where(
            InvUbicacion.empresa_id == claims.empresa_id,
            func.lower(InvUbicacion.codigo) == payload.codigo.strip().lower(),
            InvUbicacion.deleted_at.is_(None),
        )
    )
    if dup is not None:
        raise APIError(
            status_code=status.HTTP_409_CONFLICT,
            code="codigo_duplicado",
            message=f"Ya existe una ubicación activa con el código '{payload.codigo}'.",
        )

    now = datetime.now(UTC)
    u = InvUbicacion(
        empresa_id=claims.empresa_id,
        sucursal_id=target_suc,
        codigo=payload.codigo.strip(),
        nombre=payload.nombre.strip(),
        descripcion=(payload.descripcion or "").strip() or None,
        activo=payload.activo,
        created_at=now,
        updated_at=now,
    )
    db.add(u)
    db.commit()
    return _hydrate_ubicacion(db, u)


def update_ubicacion(
    db: Session,
    claims: TokenClaimsResponse,
    ubicacion_id: int,
    payload: ActualizarUbicacionRequest,
) -> UbicacionResponse:
    u = db.scalar(
        select(InvUbicacion).where(
            InvUbicacion.empresa_id == claims.empresa_id,
            InvUbicacion.id == ubicacion_id,
            InvUbicacion.deleted_at.is_(None),
        )
    )
    if u is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="ubicacion_no_encontrada",
            message="La ubicación de inventario no existe.",
        )

    assert_sucursal_access(claims, u.sucursal_id)
    if payload.sucursal_id is not None:
        assert_sucursal_access(claims, payload.sucursal_id)
        u.sucursal_id = payload.sucursal_id

    if payload.codigo is not None:
        new_code = payload.codigo.strip()
        dup = db.scalar(
            select(InvUbicacion.id).where(
                InvUbicacion.empresa_id == claims.empresa_id,
                func.lower(InvUbicacion.codigo) == new_code.lower(),
                InvUbicacion.id != u.id,
                InvUbicacion.deleted_at.is_(None),
            )
        )
        if dup is not None:
            raise APIError(
                status_code=status.HTTP_409_CONFLICT,
                code="codigo_duplicado",
                message=f"Ya existe otra ubicación activa con el código '{new_code}'.",
            )
        u.codigo = new_code

    if payload.nombre is not None:
        u.nombre = payload.nombre.strip()
    if payload.descripcion is not None:
        u.descripcion = payload.descripcion.strip() or None
    if payload.activo is not None:
        u.activo = payload.activo

    u.updated_at = datetime.now(UTC)
    db.commit()
    return _hydrate_ubicacion(db, u)


def delete_ubicacion(db: Session, claims: TokenClaimsResponse, ubicacion_id: int) -> None:
    u = db.scalar(
        select(InvUbicacion).where(
            InvUbicacion.empresa_id == claims.empresa_id,
            InvUbicacion.id == ubicacion_id,
            InvUbicacion.deleted_at.is_(None),
        )
    )
    if u is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="ubicacion_no_encontrada",
            message="La ubicación de inventario no existe.",
        )
    assert_sucursal_access(claims, u.sucursal_id)
    now = datetime.now(UTC)
    u.deleted_at = now
    u.updated_at = now
    db.commit()


# =====================================================================
# Consultas de Stock (paginada y directa por SKU)
# =====================================================================


def list_stock(
    db: Session,
    claims: TokenClaimsResponse,
    *,
    ubicacion_id: int | None = None,
    articulo_id: int | None = None,
    articulo_codigo: str | None = None,
    solo_con_stock: bool | None = None,
    updated_since: str | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> ListaStockResponse:
    stmt = (
        select(InvStock, Articulo, InvUbicacion)
        .join(Articulo, Articulo.id == InvStock.articulo_id)
        .join(InvUbicacion, InvUbicacion.id == InvStock.ubicacion_id)
        .where(
            InvStock.empresa_id == claims.empresa_id,
            Articulo.deleted_at.is_(None),
            InvUbicacion.deleted_at.is_(None),
        )
    )

    allowed = claims.allowed_sucursal_ids()
    if allowed is not None:
        stmt = stmt.where(InvUbicacion.sucursal_id.in_(allowed))

    if ubicacion_id is not None:
        stmt = stmt.where(InvStock.ubicacion_id == ubicacion_id)
    if articulo_id is not None:
        stmt = stmt.where(InvStock.articulo_id == articulo_id)
    if articulo_codigo and articulo_codigo.strip():
        stmt = stmt.where(func.lower(Articulo.codigo) == articulo_codigo.strip().lower())
    if solo_con_stock is True:
        stmt = stmt.where(InvStock.cantidad > 0)
    if updated_since:
        dt_since = _parse_timestamp(updated_since)
        stmt = stmt.where(InvStock.updated_at >= dt_since)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Articulo.codigo.ilike(like),
                Articulo.nombre.ilike(like),
                InvUbicacion.codigo.ilike(like),
                InvUbicacion.nombre.ilike(like),
            )
        )

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(
        stmt.order_by(InvStock.updated_at.desc(), InvStock.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    data = [
        StockItemResponse(
            id=st.id,
            empresa_id=st.empresa_id,
            articulo_id=st.articulo_id,
            articulo_codigo=art.codigo,
            articulo_nombre=art.nombre,
            ubicacion_id=st.ubicacion_id,
            ubicacion_codigo=ub.codigo,
            ubicacion_nombre=ub.nombre,
            sucursal_id=ub.sucursal_id,
            cantidad=float(st.cantidad),
            costo_promedio=float(st.costo_promedio),
            valor_total=float(_round4(Decimal(str(st.cantidad)) * Decimal(str(st.costo_promedio)))),
            updated_at=st.updated_at,
        )
        for st, art, ub in rows
    ]
    return ListaStockResponse(data=data, page=page, page_size=page_size, total=total)


def get_stock_by_sku(
    db: Session,
    claims: TokenClaimsResponse,
    codigo: str,
) -> StockPorSkuResponse:
    art = db.scalar(
        select(Articulo).where(
            Articulo.empresa_id == claims.empresa_id,
            func.lower(Articulo.codigo) == codigo.strip().lower(),
            Articulo.deleted_at.is_(None),
        )
    )
    if art is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="producto_no_encontrado",
            message=f"No existe un artículo activo con SKU '{codigo}'.",
        )

    prod = db.get(Producto, art.id)
    control_inv = bool(prod.control_inventario) if prod is not None else False

    stmt = (
        select(InvStock, InvUbicacion)
        .join(InvUbicacion, InvUbicacion.id == InvStock.ubicacion_id)
        .where(
            InvStock.empresa_id == claims.empresa_id,
            InvStock.articulo_id == art.id,
            InvUbicacion.activo.is_(True),
            InvUbicacion.deleted_at.is_(None),
        )
        .order_by(InvUbicacion.id.asc())
    )
    allowed = claims.allowed_sucursal_ids()
    if allowed is not None:
        stmt = stmt.where(InvUbicacion.sucursal_id.in_(allowed))

    rows = db.execute(stmt).all()
    ubicaciones = [
        StockPorUbicacionItem(
            ubicacion_id=ub.id,
            ubicacion_codigo=ub.codigo,
            ubicacion_nombre=ub.nombre,
            sucursal_id=ub.sucursal_id,
            cantidad=float(st.cantidad),
            costo_promedio=float(st.costo_promedio),
            updated_at=st.updated_at,
        )
        for st, ub in rows
    ]
    stock_total = float(_round4(sum((Decimal(str(u.cantidad)) for u in ubicaciones), Decimal("0"))))

    return StockPorSkuResponse(
        articulo_id=art.id,
        articulo_codigo=art.codigo,
        articulo_nombre=art.nombre,
        control_inventario=control_inv,
        stock_total=stock_total,
        ubicaciones=ubicaciones,
    )


# =====================================================================
# Movimientos de Inventario (ENTRADA, SALIDA, TRASLADO)
# =====================================================================


def _get_or_create_stock(
    db: Session,
    empresa_id: int,
    articulo_id: int,
    ubicacion_id: int,
    now: datetime,
) -> InvStock:
    stmt = select(InvStock).where(
        InvStock.empresa_id == empresa_id,
        InvStock.articulo_id == articulo_id,
        InvStock.ubicacion_id == ubicacion_id,
    )
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()

    st = db.scalar(stmt)
    if st is None:
        st = InvStock(
            empresa_id=empresa_id,
            articulo_id=articulo_id,
            ubicacion_id=ubicacion_id,
            cantidad=Decimal("0"),
            costo_promedio=Decimal("0"),
            updated_at=now,
        )
        db.add(st)
        db.flush()
    return st


def _aplicar_entrada(
    db: Session,
    empresa_id: int,
    articulo_id: int,
    ubicacion_id: int,
    cantidad: Decimal,
    costo_unitario: Decimal | None,
    now: datetime,
) -> Decimal:
    st = _get_or_create_stock(db, empresa_id, articulo_id, ubicacion_id, now)
    prev_qty = Decimal(str(st.cantidad))
    prev_cost = Decimal(str(st.costo_promedio))
    unit_cost = costo_unitario if costo_unitario is not None else prev_cost
    new_qty = _round4(prev_qty + cantidad)

    if new_qty > 0:
        new_avg = _round4(((prev_qty * prev_cost) + (cantidad * unit_cost)) / new_qty)
    else:
        new_avg = unit_cost

    st.cantidad = new_qty
    st.costo_promedio = new_avg
    st.updated_at = now
    db.flush()
    return unit_cost


def _aplicar_salida(
    db: Session,
    empresa_id: int,
    articulo_id: int,
    ubicacion_id: int,
    cantidad: Decimal,
    costo_unitario: Decimal | None,
    now: datetime,
) -> Decimal:
    stmt = select(InvStock).where(
        InvStock.empresa_id == empresa_id,
        InvStock.articulo_id == articulo_id,
        InvStock.ubicacion_id == ubicacion_id,
    )
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()

    st = db.scalar(stmt)
    disponible = Decimal(str(st.cantidad)) if st is not None else Decimal("0")
    if st is None or disponible < cantidad:
        raise APIError(
            status_code=status.HTTP_409_CONFLICT,
            code="stock_insuficiente",
            message=(
                f"Stock insuficiente para el artículo {articulo_id} en la ubicación {ubicacion_id} "
                f"(disponible: {disponible}, requerido: {cantidad})."
            ),
        )

    applied_cost = costo_unitario if costo_unitario is not None else Decimal(str(st.costo_promedio))
    st.cantidad = _round4(disponible - cantidad)
    st.updated_at = now
    db.flush()
    return applied_cost


def _hydrate_documento(
    db: Session,
    doc: InvDocumento,
    *,
    include_detalles: bool,
) -> DocumentoInventarioResponse:
    suc = db.get(Sucursal, doc.sucursal_id)
    tipo = db.get(InvTipoMovimiento, doc.tipo_movimiento_id)
    tercero = db.get(TerceroMaestro, doc.tercero_id) if doc.tercero_id is not None else None
    usuario = db.get(Usuario, doc.usuario_id)

    detalles_resp: list[MovimientoDetalleResponse] | None = None
    if include_detalles:
        det_rows = db.scalars(
            select(InvMovimientoDetalle)
            .where(InvMovimientoDetalle.documento_id == doc.id)
            .order_by(InvMovimientoDetalle.id.asc())
        ).all()
        detalles_resp = []
        for d in det_rows:
            art = db.get(Articulo, d.articulo_id)
            ub_o = db.get(InvUbicacion, d.ubicacion_origen_id) if d.ubicacion_origen_id else None
            ub_d = db.get(InvUbicacion, d.ubicacion_destino_id) if d.ubicacion_destino_id else None
            detalles_resp.append(
                MovimientoDetalleResponse(
                    id=d.id,
                    articulo_id=d.articulo_id,
                    articulo_codigo=art.codigo if art else None,
                    articulo_nombre=art.nombre if art else None,
                    ubicacion_origen_id=d.ubicacion_origen_id,
                    ubicacion_origen_nombre=ub_o.nombre if ub_o else None,
                    ubicacion_destino_id=d.ubicacion_destino_id,
                    ubicacion_destino_nombre=ub_d.nombre if ub_d else None,
                    cantidad=float(d.cantidad),
                    costo_unitario=float(d.costo_unitario),
                )
            )

    return DocumentoInventarioResponse(
        id=doc.id,
        empresa_id=doc.empresa_id,
        sucursal_id=doc.sucursal_id,
        sucursal_nombre=suc.nombre if suc else None,
        tipo_movimiento_id=doc.tipo_movimiento_id,
        tipo_movimiento_codigo=tipo.codigo if tipo else None,
        tipo_movimiento_nombre=tipo.nombre if tipo else None,
        tipo_movimiento_naturaleza=tipo.naturaleza if tipo else None,
        consecutivo=doc.consecutivo,
        fecha=doc.fecha,
        tercero_id=doc.tercero_id,
        tercero_nombre=tercero.razon_social if tercero else None,
        motivo=doc.motivo,
        observaciones=doc.observaciones,
        documento_origen_tipo=doc.documento_origen_tipo,
        documento_origen_id=doc.documento_origen_id,
        usuario_id=doc.usuario_id,
        usuario_nombre=f"{usuario.nombres} {usuario.apellidos}".strip() if usuario else None,
        estado=doc.estado,
        detalles=detalles_resp,
        created_at=doc.created_at,
    )


def create_movimiento(
    db: Session,
    claims: TokenClaimsResponse,
    payload: CrearMovimientoRequest,
) -> DocumentoInventarioResponse:
    target_suc = resolve_target_sucursal(claims, payload.sucursal_id)
    fecha = _parse_timestamp(payload.fecha) if payload.fecha else datetime.now(UTC)

    tipo: InvTipoMovimiento | None = None
    if payload.tipo_movimiento_id is not None:
        tipo = db.scalar(
            select(InvTipoMovimiento).where(
                InvTipoMovimiento.id == payload.tipo_movimiento_id,
                InvTipoMovimiento.activo.is_(True),
            )
        )
    elif payload.tipo_movimiento_codigo:
        tipo = db.scalar(
            select(InvTipoMovimiento).where(
                func.upper(InvTipoMovimiento.codigo) == payload.tipo_movimiento_codigo.strip().upper(),
                InvTipoMovimiento.activo.is_(True),
            )
        )
    if tipo is None:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="tipo_movimiento_invalido",
            message="El tipo de movimiento indicado no existe o está inactivo.",
        )

    now = datetime.now(UTC)
    try:
        # Resolver artículos por ID o SKU y validar que controlan inventario
        resolved_lines: list[tuple[Articulo, int | None, int | None, Decimal, Decimal | None]] = []
        ub_ids: set[int] = set()

        for line in payload.detalles:
            art: Articulo | None = None
            if line.articulo_id is not None:
                art = db.scalar(
                    select(Articulo).where(
                        Articulo.empresa_id == claims.empresa_id,
                        Articulo.id == line.articulo_id,
                        Articulo.deleted_at.is_(None),
                    )
                )
            elif line.articulo_codigo:
                art = db.scalar(
                    select(Articulo).where(
                        Articulo.empresa_id == claims.empresa_id,
                        func.lower(Articulo.codigo) == line.articulo_codigo.strip().lower(),
                        Articulo.deleted_at.is_(None),
                    )
                )
            if art is None:
                raise APIError(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    code="articulo_invalido",
                    message="Uno o más artículos indicados no existen o no pertenecen a la empresa.",
                )

            prod = db.get(Producto, art.id)
            if prod is None or not prod.control_inventario:
                raise APIError(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    code="articulo_no_inventariable",
                    message=f"El artículo '{art.codigo}' no tiene control de inventario habilitado.",
                )

            nat = tipo.naturaleza.upper()
            if nat == "ENTRADA" and line.ubicacion_destino_id is None:
                raise APIError(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    code="ubicacion_requerida",
                    message="Los movimientos de tipo ENTRADA requieren 'ubicacion_destino_id'.",
                )
            if nat == "SALIDA" and line.ubicacion_origen_id is None:
                raise APIError(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    code="ubicacion_requerida",
                    message="Los movimientos de tipo SALIDA requieren 'ubicacion_origen_id'.",
                )
            if nat == "TRASLADO":
                if line.ubicacion_origen_id is None or line.ubicacion_destino_id is None:
                    raise APIError(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        code="ubicacion_requerida",
                        message="Los movimientos de tipo TRASLADO requieren 'ubicacion_origen_id' y 'ubicacion_destino_id'.",
                    )
                if line.ubicacion_origen_id == line.ubicacion_destino_id:
                    raise APIError(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        code="ubicaciones_iguales",
                        message="En un TRASLADO la ubicación origen y destino deben ser distintas.",
                    )

            if line.ubicacion_origen_id is not None:
                ub_ids.add(line.ubicacion_origen_id)
            if line.ubicacion_destino_id is not None:
                ub_ids.add(line.ubicacion_destino_id)

            resolved_lines.append(
                (
                    art,
                    line.ubicacion_origen_id,
                    line.ubicacion_destino_id,
                    _round4(line.cantidad),
                    _round4(line.costo_unitario) if line.costo_unitario is not None else None,
                )
            )

        # Validar ubicaciones contra empresa y sucursales autorizadas
        if ub_ids:
            ubs = db.scalars(
                select(InvUbicacion).where(
                    InvUbicacion.empresa_id == claims.empresa_id,
                    InvUbicacion.id.in_(ub_ids),
                    InvUbicacion.activo.is_(True),
                    InvUbicacion.deleted_at.is_(None),
                )
            ).all()
            if len(ubs) != len(ub_ids):
                raise APIError(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    code="referencia_invalida",
                    message="Una o más ubicaciones indicadas no existen o están inactivas.",
                )
            for ub in ubs:
                assert_sucursal_access(claims, ub.sucursal_id)

        consecutivo = _generar_consecutivo_tx(db, claims.empresa_id, "INVENTARIO", fecha)
        doc = InvDocumento(
            empresa_id=claims.empresa_id,
            sucursal_id=target_suc,
            tipo_movimiento_id=tipo.id,
            consecutivo=consecutivo,
            fecha=fecha,
            tercero_id=payload.tercero_id,
            motivo=payload.motivo.strip(),
            observaciones=(payload.observaciones or "").strip() or None,
            documento_origen_tipo=(payload.documento_origen_tipo or "").strip() or None,
            documento_origen_id=payload.documento_origen_id,
            usuario_id=claims.usuario_id,
            estado="APLICADO",
            created_at=now,
            updated_at=now,
        )
        db.add(doc)
        db.flush()

        nat = tipo.naturaleza.upper()
        for art, ub_orig, ub_dest, qty, cost in resolved_lines:
            if nat == "ENTRADA":
                assert ub_dest is not None
                applied_cost = _aplicar_entrada(db, claims.empresa_id, art.id, ub_dest, qty, cost, now)
                orig_id, dest_id = None, ub_dest
            elif nat == "SALIDA":
                assert ub_orig is not None
                applied_cost = _aplicar_salida(db, claims.empresa_id, art.id, ub_orig, qty, cost, now)
                orig_id, dest_id = ub_orig, None
            else:  # TRASLADO
                assert ub_orig is not None and ub_dest is not None
                applied_cost = _aplicar_salida(db, claims.empresa_id, art.id, ub_orig, qty, cost, now)
                _aplicar_entrada(db, claims.empresa_id, art.id, ub_dest, qty, applied_cost, now)
                orig_id, dest_id = ub_orig, ub_dest

            db.add(
                InvMovimientoDetalle(
                    documento_id=doc.id,
                    articulo_id=art.id,
                    ubicacion_origen_id=orig_id,
                    ubicacion_destino_id=dest_id,
                    cantidad=qty,
                    costo_unitario=applied_cost,
                    created_at=now,
                )
            )

        db.commit()
    except APIError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    return _hydrate_documento(db, doc, include_detalles=True)


def list_movimientos(
    db: Session,
    claims: TokenClaimsResponse,
    *,
    tipo_movimiento_id: int | None = None,
    ubicacion_id: int | None = None,
    articulo_id: int | None = None,
    fecha_desde: str | None = None,
    fecha_hasta: str | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> ListaMovimientosResponse:
    dt_desde = _parse_timestamp(fecha_desde) if fecha_desde else None
    dt_hasta = _parse_timestamp(fecha_hasta) if fecha_hasta else None

    stmt = select(InvDocumento).where(InvDocumento.empresa_id == claims.empresa_id)
    allowed = claims.allowed_sucursal_ids()
    if allowed is not None:
        stmt = stmt.where(InvDocumento.sucursal_id.in_(allowed))

    if tipo_movimiento_id is not None:
        stmt = stmt.where(InvDocumento.tipo_movimiento_id == tipo_movimiento_id)
    if dt_desde is not None:
        stmt = stmt.where(InvDocumento.fecha >= dt_desde)
    if dt_hasta is not None:
        stmt = stmt.where(InvDocumento.fecha < dt_hasta + timedelta(days=1))
    if ubicacion_id is not None:
        sub_ub = select(InvMovimientoDetalle.documento_id).where(
            or_(
                InvMovimientoDetalle.ubicacion_origen_id == ubicacion_id,
                InvMovimientoDetalle.ubicacion_destino_id == ubicacion_id,
            )
        )
        stmt = stmt.where(InvDocumento.id.in_(sub_ub))
    if articulo_id is not None:
        sub_art = select(InvMovimientoDetalle.documento_id).where(
            InvMovimientoDetalle.articulo_id == articulo_id
        )
        stmt = stmt.where(InvDocumento.id.in_(sub_art))
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                InvDocumento.consecutivo.ilike(like),
                InvDocumento.motivo.ilike(like),
                InvDocumento.observaciones.ilike(like),
            )
        )

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(InvDocumento.fecha.desc(), InvDocumento.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    return ListaMovimientosResponse(
        data=[_hydrate_documento(db, d, include_detalles=False) for d in rows],
        page=page,
        page_size=page_size,
        total=total,
    )


def get_movimiento(
    db: Session,
    claims: TokenClaimsResponse,
    documento_id: int,
) -> DocumentoInventarioResponse:
    doc = db.scalar(
        select(InvDocumento).where(
            InvDocumento.empresa_id == claims.empresa_id,
            InvDocumento.id == documento_id,
        )
    )
    if doc is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="movimiento_no_encontrado",
            message="El documento de inventario solicitado no existe.",
        )
    assert_sucursal_access(claims, doc.sucursal_id)
    return _hydrate_documento(db, doc, include_detalles=True)
