"""Servicio de Listas de Precios para la API Externa de Tesserak."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal, ROUND_HALF_UP

from fastapi import status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from models.precios import ListaPrecio, ListaPrecioDetalle
from models.productos import UnidadMedida
from models.ventas import Articulo, GrupoImpuesto, Moneda
from schemas.auth import TokenClaimsResponse
from schemas.precios import (
    ActualizarDetallePrecioRequest,
    ActualizarListaPrecioRequest,
    CrearDetallePrecioRequest,
    CrearListaPrecioRequest,
    DetallePrecioResponse,
    DetallesPrecioPaginadosResponse,
    ListaPrecioResponse,
    ListasPreciosPaginadasResponse,
    PrecioVigenteItem,
    PrecioVigenteSkuResponse,
)
from services.exceptions import APIError
from services.ventas_service import _parse_timestamp, _resolve_moneda_id


def _round2(value: Decimal | float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _round4(value: Decimal | float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _parse_date(raw: str) -> date:
    text = raw.strip()
    if len(text) >= 10:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            pass
    raise APIError(
        status_code=status.HTTP_400_BAD_REQUEST,
        code="fecha_invalida",
        message="El formato de fecha debe ser YYYY-MM-DD.",
    )


def _fmt_date(d: date | None) -> str | None:
    return d.isoformat() if d is not None else None


def _hydrate_lista(db: Session, lp: ListaPrecio) -> ListaPrecioResponse:
    moneda = db.get(Moneda, lp.moneda_id)
    return ListaPrecioResponse(
        id=lp.id,
        empresa_id=lp.empresa_id,
        nombre=lp.nombre,
        moneda_id=lp.moneda_id,
        moneda_codigo=moneda.codigo if moneda else None,
        moneda_simbolo=moneda.simbolo if moneda else None,
        tipo_lista=lp.tipo_lista,
        vigencia_desde=lp.vigencia_desde.isoformat(),
        vigencia_hasta=_fmt_date(lp.vigencia_hasta),
        estado=lp.estado,
        created_at=lp.created_at,
        updated_at=lp.updated_at,
    )


def _hydrate_detalle(db: Session, det: ListaPrecioDetalle) -> DetallePrecioResponse:
    art = db.get(Articulo, det.articulo_id)
    um = db.get(UnidadMedida, det.unidad_medida_id)
    return DetallePrecioResponse(
        id=det.id,
        lista_precio_id=det.lista_precio_id,
        articulo_id=det.articulo_id,
        articulo_codigo=art.codigo if art else None,
        articulo_nombre=art.nombre if art else None,
        precio=float(det.precio),
        unidad_medida_id=det.unidad_medida_id,
        unidad_medida_nombre=um.nombre if um else None,
        cantidad_minima=float(det.cantidad_minima),
        vigencia_desde=_fmt_date(det.vigencia_desde),
        vigencia_hasta=_fmt_date(det.vigencia_hasta),
        created_at=det.created_at,
        updated_at=det.updated_at,
    )


def _get_lista_or_404(db: Session, empresa_id: int, lista_id: int) -> ListaPrecio:
    lp = db.scalar(
        select(ListaPrecio).where(
            ListaPrecio.empresa_id == empresa_id,
            ListaPrecio.id == lista_id,
            ListaPrecio.deleted_at.is_(None),
        )
    )
    if lp is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="lista_precio_no_encontrada",
            message="La lista de precios solicitada no existe.",
        )
    return lp


def _resolve_articulo_empresa(
    db: Session,
    empresa_id: int,
    articulo_id: int | None,
    articulo_codigo: str | None,
) -> Articulo:
    art: Articulo | None = None
    if articulo_id is not None:
        art = db.scalar(
            select(Articulo).where(
                Articulo.empresa_id == empresa_id,
                Articulo.id == articulo_id,
                Articulo.deleted_at.is_(None),
            )
        )
    elif articulo_codigo:
        art = db.scalar(
            select(Articulo).where(
                Articulo.empresa_id == empresa_id,
                func.lower(Articulo.codigo) == articulo_codigo.strip().lower(),
                Articulo.deleted_at.is_(None),
            )
        )
    if art is None:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="articulo_invalido",
            message="El artículo indicado no existe o no pertenece a la empresa.",
        )
    return art


# =====================================================================
# Cabecera: listas_precios
# =====================================================================


def list_listas_precios(
    db: Session,
    claims: TokenClaimsResponse,
    *,
    tipo_lista: str | None = None,
    moneda_id: int | None = None,
    moneda_codigo: str | None = None,
    estado: bool | None = None,
    vigentes_hoy: bool | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> ListasPreciosPaginadasResponse:
    stmt = select(ListaPrecio).where(
        ListaPrecio.empresa_id == claims.empresa_id,
        ListaPrecio.deleted_at.is_(None),
    )

    if tipo_lista:
        stmt = stmt.where(ListaPrecio.tipo_lista == tipo_lista.strip().upper())
    if moneda_id is not None:
        stmt = stmt.where(ListaPrecio.moneda_id == moneda_id)
    elif moneda_codigo:
        resolved_m = _resolve_moneda_id(db, None, moneda_codigo)
        stmt = stmt.where(ListaPrecio.moneda_id == resolved_m)
    if estado is not None:
        stmt = stmt.where(ListaPrecio.estado.is_(estado))
    if vigentes_hoy is True:
        today = datetime.now(UTC).date()
        stmt = stmt.where(
            ListaPrecio.estado.is_(True),
            ListaPrecio.vigencia_desde <= today,
            or_(ListaPrecio.vigencia_hasta.is_(None), ListaPrecio.vigencia_hasta >= today),
        )
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(ListaPrecio.nombre.ilike(like))

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(ListaPrecio.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    return ListasPreciosPaginadasResponse(
        data=[_hydrate_lista(db, lp) for lp in rows],
        page=page,
        page_size=page_size,
        total=total,
    )


def get_lista_precio(
    db: Session,
    claims: TokenClaimsResponse,
    lista_id: int,
) -> ListaPrecioResponse:
    lp = _get_lista_or_404(db, claims.empresa_id, lista_id)
    return _hydrate_lista(db, lp)


def create_lista_precio(
    db: Session,
    claims: TokenClaimsResponse,
    payload: CrearListaPrecioRequest,
) -> ListaPrecioResponse:
    v_desde = _parse_date(payload.vigencia_desde)
    v_hasta = _parse_date(payload.vigencia_hasta) if payload.vigencia_hasta else None
    if v_hasta is not None and v_hasta < v_desde:
        raise APIError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="fechas_invalidas",
            message="vigencia_hasta debe ser mayor o igual a vigencia_desde.",
        )

    moneda_id = _resolve_moneda_id(db, payload.moneda_id, payload.moneda_codigo)
    assert moneda_id is not None

    dup = db.scalar(
        select(ListaPrecio.id).where(
            ListaPrecio.empresa_id == claims.empresa_id,
            func.lower(ListaPrecio.nombre) == payload.nombre.strip().lower(),
            ListaPrecio.deleted_at.is_(None),
        )
    )
    if dup is not None:
        raise APIError(
            status_code=status.HTTP_409_CONFLICT,
            code="nombre_duplicado",
            message=f"Ya existe una lista de precios activa con el nombre '{payload.nombre}'.",
        )

    now = datetime.now(UTC)
    lp = ListaPrecio(
        empresa_id=claims.empresa_id,
        nombre=payload.nombre.strip(),
        moneda_id=moneda_id,
        tipo_lista=payload.tipo_lista,
        vigencia_desde=v_desde,
        vigencia_hasta=v_hasta,
        estado=payload.estado,
        created_at=now,
        updated_at=now,
    )
    db.add(lp)
    db.commit()
    return _hydrate_lista(db, lp)


def update_lista_precio(
    db: Session,
    claims: TokenClaimsResponse,
    lista_id: int,
    payload: ActualizarListaPrecioRequest,
) -> ListaPrecioResponse:
    lp = _get_lista_or_404(db, claims.empresa_id, lista_id)

    if payload.nombre is not None:
        new_name = payload.nombre.strip()
        dup = db.scalar(
            select(ListaPrecio.id).where(
                ListaPrecio.empresa_id == claims.empresa_id,
                func.lower(ListaPrecio.nombre) == new_name.lower(),
                ListaPrecio.id != lp.id,
                ListaPrecio.deleted_at.is_(None),
            )
        )
        if dup is not None:
            raise APIError(
                status_code=status.HTTP_409_CONFLICT,
                code="nombre_duplicado",
                message=f"Ya existe otra lista de precios activa con el nombre '{new_name}'.",
            )
        lp.nombre = new_name

    if payload.moneda_id is not None or payload.moneda_codigo is not None:
        resolved_m = _resolve_moneda_id(db, payload.moneda_id, payload.moneda_codigo)
        assert resolved_m is not None
        lp.moneda_id = resolved_m
    if payload.tipo_lista is not None:
        lp.tipo_lista = payload.tipo_lista

    eff_desde = _parse_date(payload.vigencia_desde) if payload.vigencia_desde is not None else lp.vigencia_desde
    if payload.limpiar_vigencia_hasta:
        eff_hasta = None
    elif payload.vigencia_hasta is not None:
        eff_hasta = _parse_date(payload.vigencia_hasta)
    else:
        eff_hasta = lp.vigencia_hasta

    if eff_hasta is not None and eff_hasta < eff_desde:
        raise APIError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="fechas_invalidas",
            message="vigencia_hasta debe ser mayor o igual a vigencia_desde.",
        )

    lp.vigencia_desde = eff_desde
    lp.vigencia_hasta = eff_hasta
    if payload.estado is not None:
        lp.estado = payload.estado
    lp.updated_at = datetime.now(UTC)
    db.commit()
    return _hydrate_lista(db, lp)


def delete_lista_precio(db: Session, claims: TokenClaimsResponse, lista_id: int) -> None:
    lp = _get_lista_or_404(db, claims.empresa_id, lista_id)
    now = datetime.now(UTC)
    lp.deleted_at = now
    lp.updated_at = now
    db.commit()


# =====================================================================
# Detalle: lista_precios_detalle
# =====================================================================


def list_detalles_precio(
    db: Session,
    claims: TokenClaimsResponse,
    lista_id: int,
    *,
    articulo_id: int | None = None,
    articulo_codigo: str | None = None,
    unidad_medida_id: int | None = None,
    updated_since: str | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> DetallesPrecioPaginadosResponse:
    _get_lista_or_404(db, claims.empresa_id, lista_id)

    stmt = (
        select(ListaPrecioDetalle)
        .join(Articulo, Articulo.id == ListaPrecioDetalle.articulo_id)
        .where(
            ListaPrecioDetalle.lista_precio_id == lista_id,
            Articulo.empresa_id == claims.empresa_id,
            Articulo.deleted_at.is_(None),
        )
    )
    if articulo_id is not None:
        stmt = stmt.where(ListaPrecioDetalle.articulo_id == articulo_id)
    if articulo_codigo and articulo_codigo.strip():
        stmt = stmt.where(func.lower(Articulo.codigo) == articulo_codigo.strip().lower())
    if unidad_medida_id is not None:
        stmt = stmt.where(ListaPrecioDetalle.unidad_medida_id == unidad_medida_id)
    if updated_since:
        dt_since = _parse_timestamp(updated_since)
        stmt = stmt.where(ListaPrecioDetalle.updated_at >= dt_since)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Articulo.codigo.ilike(like), Articulo.nombre.ilike(like)))

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(ListaPrecioDetalle.updated_at.desc(), ListaPrecioDetalle.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    return DetallesPrecioPaginadosResponse(
        data=[_hydrate_detalle(db, d) for d in rows],
        page=page,
        page_size=page_size,
        total=total,
    )


def get_detalle_precio(
    db: Session,
    claims: TokenClaimsResponse,
    lista_id: int,
    detalle_id: int,
) -> DetallePrecioResponse:
    _get_lista_or_404(db, claims.empresa_id, lista_id)
    det = db.scalar(
        select(ListaPrecioDetalle).where(
            ListaPrecioDetalle.lista_precio_id == lista_id,
            ListaPrecioDetalle.id == detalle_id,
        )
    )
    if det is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="detalle_precio_no_encontrado",
            message="El detalle de precio solicitado no existe en esta lista.",
        )
    return _hydrate_detalle(db, det)


def create_detalle_precio(
    db: Session,
    claims: TokenClaimsResponse,
    lista_id: int,
    payload: CrearDetallePrecioRequest,
) -> DetallePrecioResponse:
    _get_lista_or_404(db, claims.empresa_id, lista_id)
    art = _resolve_articulo_empresa(
        db, claims.empresa_id, payload.articulo_id, payload.articulo_codigo
    )

    unidad_id = payload.unidad_medida_id if payload.unidad_medida_id is not None else art.unidad_medida_id
    if db.get(UnidadMedida, unidad_id) is None:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="referencia_invalida",
            message="La unidad de medida indicada no existe.",
        )

    v_desde = _parse_date(payload.vigencia_desde) if payload.vigencia_desde else None
    v_hasta = _parse_date(payload.vigencia_hasta) if payload.vigencia_hasta else None
    if v_desde is not None and v_hasta is not None and v_hasta < v_desde:
        raise APIError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="fechas_invalidas",
            message="vigencia_hasta debe ser mayor o igual a vigencia_desde.",
        )

    now = datetime.now(UTC)
    det = ListaPrecioDetalle(
        lista_precio_id=lista_id,
        articulo_id=art.id,
        precio=_round2(payload.precio),
        unidad_medida_id=unidad_id,
        cantidad_minima=_round4(payload.cantidad_minima),
        vigencia_desde=v_desde,
        vigencia_hasta=v_hasta,
        created_at=now,
        updated_at=now,
    )
    db.add(det)
    db.commit()
    return _hydrate_detalle(db, det)


def update_detalle_precio(
    db: Session,
    claims: TokenClaimsResponse,
    lista_id: int,
    detalle_id: int,
    payload: ActualizarDetallePrecioRequest,
) -> DetallePrecioResponse:
    _get_lista_or_404(db, claims.empresa_id, lista_id)
    det = db.scalar(
        select(ListaPrecioDetalle).where(
            ListaPrecioDetalle.lista_precio_id == lista_id,
            ListaPrecioDetalle.id == detalle_id,
        )
    )
    if det is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="detalle_precio_no_encontrado",
            message="El detalle de precio solicitado no existe en esta lista.",
        )

    if payload.articulo_id is not None or payload.articulo_codigo is not None:
        art = _resolve_articulo_empresa(
            db, claims.empresa_id, payload.articulo_id, payload.articulo_codigo
        )
        det.articulo_id = art.id
    if payload.precio is not None:
        det.precio = _round2(payload.precio)
    if payload.unidad_medida_id is not None:
        if db.get(UnidadMedida, payload.unidad_medida_id) is None:
            raise APIError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="referencia_invalida",
                message="La unidad de medida indicada no existe.",
            )
        det.unidad_medida_id = payload.unidad_medida_id
    if payload.cantidad_minima is not None:
        det.cantidad_minima = _round4(payload.cantidad_minima)

    eff_desde = (
        None
        if payload.limpiar_vigencia_desde
        else (_parse_date(payload.vigencia_desde) if payload.vigencia_desde is not None else det.vigencia_desde)
    )
    eff_hasta = (
        None
        if payload.limpiar_vigencia_hasta
        else (_parse_date(payload.vigencia_hasta) if payload.vigencia_hasta is not None else det.vigencia_hasta)
    )
    if eff_desde is not None and eff_hasta is not None and eff_hasta < eff_desde:
        raise APIError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="fechas_invalidas",
            message="vigencia_hasta debe ser mayor o igual a vigencia_desde.",
        )

    det.vigencia_desde = eff_desde
    det.vigencia_hasta = eff_hasta
    det.updated_at = datetime.now(UTC)
    db.commit()
    return _hydrate_detalle(db, det)


def delete_detalle_precio(
    db: Session,
    claims: TokenClaimsResponse,
    lista_id: int,
    detalle_id: int,
) -> None:
    _get_lista_or_404(db, claims.empresa_id, lista_id)
    det = db.scalar(
        select(ListaPrecioDetalle).where(
            ListaPrecioDetalle.lista_precio_id == lista_id,
            ListaPrecioDetalle.id == detalle_id,
        )
    )
    if det is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="detalle_precio_no_encontrado",
            message="El detalle de precio solicitado no existe en esta lista.",
        )
    db.delete(det)
    db.commit()


# =====================================================================
# Consulta de Precio Vigente por SKU (para tiendas e-commerce y clientes)
# =====================================================================


def get_precios_vigentes_by_sku(
    db: Session,
    claims: TokenClaimsResponse,
    codigo: str,
    *,
    lista_precio_id: int | None = None,
    tipo_lista: str | None = None,
    moneda_codigo: str | None = None,
    cantidad: float = 1.0,
    fecha: str | None = None,
) -> PrecioVigenteSkuResponse:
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

    fecha_eval = _parse_date(fecha) if fecha else datetime.now(UTC).date()
    qty_dec = _round4(cantidad)

    imp = db.get(GrupoImpuesto, art.grupo_impuesto_id)
    tarifa = Decimal(str(imp.tarifa)) if imp is not None else Decimal("0")

    stmt = (
        select(ListaPrecioDetalle, ListaPrecio, Moneda)
        .join(ListaPrecio, ListaPrecio.id == ListaPrecioDetalle.lista_precio_id)
        .join(Moneda, Moneda.id == ListaPrecio.moneda_id)
        .where(
            ListaPrecio.empresa_id == claims.empresa_id,
            ListaPrecio.deleted_at.is_(None),
            ListaPrecio.estado.is_(True),
            ListaPrecio.vigencia_desde <= fecha_eval,
            or_(ListaPrecio.vigencia_hasta.is_(None), ListaPrecio.vigencia_hasta >= fecha_eval),
            ListaPrecioDetalle.articulo_id == art.id,
            ListaPrecioDetalle.cantidad_minima <= qty_dec,
            or_(
                ListaPrecioDetalle.vigencia_desde.is_(None),
                ListaPrecioDetalle.vigencia_desde <= fecha_eval,
            ),
            or_(
                ListaPrecioDetalle.vigencia_hasta.is_(None),
                ListaPrecioDetalle.vigencia_hasta >= fecha_eval,
            ),
        )
        .order_by(
            ListaPrecio.id.asc(),
            ListaPrecioDetalle.cantidad_minima.desc(),
            ListaPrecioDetalle.updated_at.desc(),
            ListaPrecioDetalle.id.desc(),
        )
    )

    if lista_precio_id is not None:
        stmt = stmt.where(ListaPrecio.id == lista_precio_id)
    if tipo_lista:
        stmt = stmt.where(ListaPrecio.tipo_lista == tipo_lista.strip().upper())
    if moneda_codigo:
        stmt = stmt.where(func.upper(func.trim(Moneda.codigo_iso)) == moneda_codigo.strip().upper())

    rows = db.execute(stmt).all()

    # Seleccionar la mejor escala de volumen (mayor cantidad_minima <= cantidad) por (lista, unidad)
    seen_keys: set[tuple[int, int]] = set()
    precios: list[PrecioVigenteItem] = []

    for det, lp, mon in rows:
        key = (lp.id, det.unidad_medida_id)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        um = db.get(UnidadMedida, det.unidad_medida_id)
        precio_dec = Decimal(str(det.precio))
        precio_con_imp = _round2(precio_dec * (Decimal("1") + tarifa / Decimal("100")))
        precios.append(
            PrecioVigenteItem(
                lista_precio_id=lp.id,
                lista_precio_nombre=lp.nombre,
                tipo_lista=lp.tipo_lista,
                moneda_id=mon.id,
                moneda_codigo=mon.codigo,
                moneda_simbolo=mon.simbolo,
                detalle_id=det.id,
                unidad_medida_id=det.unidad_medida_id,
                unidad_medida_nombre=um.nombre if um else None,
                cantidad_minima=float(det.cantidad_minima),
                precio=float(precio_dec),
                tarifa_impuesto=float(tarifa),
                precio_con_impuesto=float(precio_con_imp),
                vigencia_desde=_fmt_date(det.vigencia_desde or lp.vigencia_desde),
                vigencia_hasta=_fmt_date(det.vigencia_hasta or lp.vigencia_hasta),
            )
        )

    return PrecioVigenteSkuResponse(
        articulo_id=art.id,
        articulo_codigo=art.codigo,
        articulo_nombre=art.nombre,
        tarifa_impuesto=float(tarifa),
        fecha_consulta=fecha_eval.isoformat(),
        cantidad_consulta=float(qty_dec),
        precios=precios,
    )
