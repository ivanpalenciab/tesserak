"""Servicio transaccional del módulo de Ventas para la API Externa.

Mantiene paridad con las reglas de negocio de la API interna (`backend/internal/ventas`):
- Resolución de artículos por `articulo_id` o `articulo_codigo` (SKU).
- Cálculo automático de IVA desde `grupos_impuesto` (o respeto de impuesto explícito en e-commerce).
- Resolución flexible de cliente (`cliente_id`, búsqueda/creación inline o Consumidor Final).
- Generación atómica de consecutivos (`secuencias_documento`).
- Descuento idempotente de inventario (`SALIDA_VENTA`) con rollback completo si falta stock.
- Idempotencia por `referencia_externa` / `Idempotency-Key` para reintentos de webhooks.
- Adaptadores nativos para órdenes de Shopify y WooCommerce.
"""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4

from fastapi import status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from models.auth import Sucursal, Usuario
from models.ventas import (
    Articulo,
    GrupoImpuesto,
    InvDocumento,
    InvMovimientoDetalle,
    InvStock,
    InvTipoMovimiento,
    InvUbicacion,
    Moneda,
    Producto,
    RolTercero,
    SecuenciaDocumento,
    TerceroEmpresaRol,
    TerceroMaestro,
    TipoDocumento,
    Venta,
    VentaDetalle,
)
from schemas.auth import TokenClaimsResponse
from schemas.ventas import (
    ActualizarVentaRequest,
    ClienteExternoInput,
    CrearVentaRequest,
    ListaVentasResponse,
    ShopifyOrderWebhookRequest,
    VentaDetalleInput,
    VentaDetalleResponse,
    VentaResponse,
    WooCommerceOrderWebhookRequest,
)
from services.authorization import assert_sucursal_access, resolve_target_sucursal
from services.exceptions import APIError
from services.lealtad_ventas_service import (
    acumular_por_venta_tx,
    redimir_por_venta_tx,
    revertir_por_venta_tx,
)

CONSUMIDOR_FINAL_TIPO = "CC"
CONSUMIDOR_FINAL_NUM = "222222222222"
CONSUMIDOR_FINAL_NOMBRE = "Consumidor Final"
CONSUMIDOR_FINAL_NATURALEZA = "NATURAL"

ESTADOS_CON_INVENTARIO = {"REGISTRADA", "PAGADA"}
_EXT_MARKER_RE = re.compile(r"^\[EXT:([^|\]]+)\|([^\]]+)\](?:\n|$)")


def _round4(value: Decimal | float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _to_float(value: Decimal | float | None) -> float:
    if value is None:
        return 0.0
    return float(value)


def _parse_timestamp(raw: str) -> datetime:
    text = raw.strip()
    if not text:
        raise APIError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="fecha_invalida",
            message="El formato de fecha debe ser YYYY-MM-DD o ISO-8601/RFC3339.",
        )
    # Fecha corta YYYY-MM-DD
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        try:
            return datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=UTC)
        except ValueError as exc:
            raise APIError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="fecha_invalida",
                message="El formato de fecha debe ser YYYY-MM-DD o ISO-8601/RFC3339.",
            ) from exc

    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise APIError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="fecha_invalida",
            message="El formato de fecha debe ser YYYY-MM-DD o ISO-8601/RFC3339.",
        ) from exc
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _encode_observaciones(
    observaciones: str | None,
    canal_origen: str | None,
    referencia_externa: str | None,
) -> str | None:
    clean_obs = (observaciones or "").strip() or None
    if referencia_externa:
        canal = (canal_origen or "API_EXTERNA").strip().upper()
        marker = f"[EXT:{canal}|{referencia_externa}]"
        return f"{marker}\n{clean_obs}" if clean_obs else marker
    return clean_obs


def _decode_observaciones(raw: str | None) -> tuple[str | None, str | None, str | None]:
    """Extrae (canal_origen, referencia_externa, observaciones_limpias) de `ven_ventas.observaciones`."""
    if not raw:
        return None, None, None
    match = _EXT_MARKER_RE.match(raw)
    if not match:
        return None, None, raw
    canal = match.group(1)
    ref = match.group(2)
    rest = raw[match.end() :].strip() or None
    return canal, ref, rest


def _calcular_clave_periodo(frecuencia: str, fecha_ref: datetime) -> str | None:
    freq = (frecuencia or "NUNCA").upper()
    if freq == "ANUAL":
        return f"{fecha_ref.year:04d}"
    if freq == "MENSUAL":
        return f"{fecha_ref.year:04d}{fecha_ref.month:02d}"
    return None


def _generar_consecutivo_tx(
    db: Session,
    empresa_id: int,
    codigo_tipo: str,
    fecha_ref: datetime,
) -> str:
    codigo = codigo_tipo.strip().upper()
    tipo = db.scalar(
        select(TipoDocumento).where(
            func.upper(TipoDocumento.codigo) == codigo,
            TipoDocumento.activo.is_(True),
        )
    )
    if tipo is None:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="tipo_documento_no_encontrado",
            message=f"No existe el tipo de documento '{codigo}' configurado en la base de datos.",
        )

    now = datetime.now(UTC)
    stmt = select(SecuenciaDocumento).where(
        SecuenciaDocumento.empresa_id == empresa_id,
        SecuenciaDocumento.tipo_documento_id == tipo.id,
    )
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()

    seq = db.scalar(stmt)
    if seq is None:
        seq = SecuenciaDocumento(
            empresa_id=empresa_id,
            tipo_documento_id=tipo.id,
            prefijo=tipo.prefijo_defecto,
            siguiente_numero=1,
            longitud_relleno=6,
            frecuencia_reinicio="NUNCA",
            clave_periodo=None,
            activo=True,
            created_at=now,
            updated_at=now,
        )
        db.add(seq)
        db.flush()

    if not seq.activo:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="secuencia_inactiva",
            message=f"La secuencia de consecutivos para '{codigo}' se encuentra inactiva.",
        )

    periodo_actual = _calcular_clave_periodo(seq.frecuencia_reinicio, fecha_ref)
    numero = seq.siguiente_numero
    if periodo_actual is not None and seq.clave_periodo != periodo_actual:
        numero = 1

    seq.siguiente_numero = numero + 1
    seq.clave_periodo = periodo_actual
    seq.updated_at = now
    db.flush()

    relleno = max(1, int(seq.longitud_relleno or 6))
    num_str = str(numero).zfill(relleno)
    if periodo_actual:
        return f"{seq.prefijo}-{periodo_actual}-{num_str}"
    return f"{seq.prefijo}-{num_str}"


def _asegurar_rol_cliente(db: Session, tercero_id: int) -> None:
    rol = db.scalar(select(RolTercero).where(func.upper(RolTercero.codigo) == "CLIENTE"))
    if rol is None:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="rol_cliente_no_encontrado",
            message="No existe el rol de tercero 'CLIENTE' configurado en la base de datos.",
        )
    existe = db.scalar(
        select(TerceroEmpresaRol).where(
            TerceroEmpresaRol.tercero_id == tercero_id,
            TerceroEmpresaRol.rol_id == rol.id,
        )
    )
    if existe is None:
        db.add(TerceroEmpresaRol(tercero_id=tercero_id, rol_id=rol.id, created_at=datetime.now(UTC)))
        db.flush()


def _asegurar_consumidor_final(db: Session, empresa_id: int) -> int:
    existente = db.scalar(
        select(TerceroMaestro).where(
            TerceroMaestro.empresa_id == empresa_id,
            func.lower(TerceroMaestro.numero_identificacion) == CONSUMIDOR_FINAL_NUM,
            TerceroMaestro.deleted_at.is_(None),
        )
    )
    if existente is not None:
        _asegurar_rol_cliente(db, existente.id)
        return existente.id

    now = datetime.now(UTC)
    nuevo = TerceroMaestro(
        empresa_id=empresa_id,
        tipo_identificacion=CONSUMIDOR_FINAL_TIPO,
        numero_identificacion=CONSUMIDOR_FINAL_NUM,
        razon_social=CONSUMIDOR_FINAL_NOMBRE,
        naturaleza_juridica=CONSUMIDOR_FINAL_NATURALEZA,
        activo=True,
        created_at=now,
        updated_at=now,
    )
    db.add(nuevo)
    db.flush()
    _asegurar_rol_cliente(db, nuevo.id)
    return nuevo.id


def _validate_cliente_id(db: Session, empresa_id: int, cliente_id: int) -> int:
    found = db.scalar(
        select(TerceroMaestro.id)
        .join(TerceroEmpresaRol, TerceroEmpresaRol.tercero_id == TerceroMaestro.id)
        .join(RolTercero, RolTercero.id == TerceroEmpresaRol.rol_id)
        .where(
            TerceroMaestro.empresa_id == empresa_id,
            TerceroMaestro.id == cliente_id,
            TerceroMaestro.activo.is_(True),
            TerceroMaestro.deleted_at.is_(None),
            func.upper(RolTercero.codigo) == "CLIENTE",
        )
    )
    if found is None:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="cliente_invalido",
            message="El cliente indicado no existe, está inactivo o no tiene el rol CLIENTE.",
        )
    return found


def _resolve_cliente(
    db: Session,
    empresa_id: int,
    cliente_id: int | None,
    cliente_input: ClienteExternoInput | None,
    crear_si_no_existe: bool,
) -> int:
    if cliente_id is not None:
        return _validate_cliente_id(db, empresa_id, cliente_id)

    if cliente_input is None:
        return _asegurar_consumidor_final(db, empresa_id)

    # 1. Buscar por número de identificación (si viene informado)
    existente: TerceroMaestro | None = None
    if cliente_input.numero_identificacion:
        existente = db.scalar(
            select(TerceroMaestro).where(
                TerceroMaestro.empresa_id == empresa_id,
                func.lower(TerceroMaestro.numero_identificacion)
                == cliente_input.numero_identificacion.strip().lower(),
                TerceroMaestro.deleted_at.is_(None),
            )
        )

    # 2. Si no hubo match por documento, buscar por email
    if existente is None and cliente_input.email:
        existente = db.scalar(
            select(TerceroMaestro).where(
                TerceroMaestro.empresa_id == empresa_id,
                func.lower(TerceroMaestro.email) == cliente_input.email.strip().lower(),
                TerceroMaestro.deleted_at.is_(None),
            )
        )

    if existente is not None:
        if not existente.activo:
            raise APIError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="cliente_invalido",
                message="El cliente encontrado se encuentra inactivo en la empresa.",
            )
        _asegurar_rol_cliente(db, existente.id)
        return existente.id

    if not crear_si_no_existe:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="cliente_invalido",
            message="El cliente indicado no existe en la empresa y la creación automática está deshabilitada.",
        )

    # Crear tercero automáticamente con rol CLIENTE
    now = datetime.now(UTC)
    if cliente_input.numero_identificacion:
        num_id = cliente_input.numero_identificacion.strip()
        tipo_id = cliente_input.tipo_identificacion
    elif cliente_input.email:
        digest = hashlib.sha256(cliente_input.email.strip().lower().encode("utf-8")).hexdigest()[:12].upper()
        num_id = f"EXT-{digest}"
        tipo_id = "OTRO"
    else:
        num_id = f"EXT-{uuid4().hex[:12].upper()}"
        tipo_id = "OTRO"

    nuevo = TerceroMaestro(
        empresa_id=empresa_id,
        tipo_identificacion=tipo_id,
        numero_identificacion=num_id,
        razon_social=cliente_input.razon_social.strip(),
        naturaleza_juridica=cliente_input.naturaleza_juridica,
        email=cliente_input.email,
        telefono=cliente_input.telefono,
        direccion=cliente_input.direccion,
        activo=True,
        created_at=now,
        updated_at=now,
    )
    db.add(nuevo)
    db.flush()
    _asegurar_rol_cliente(db, nuevo.id)
    return nuevo.id


def _resolve_moneda_id(
    db: Session,
    moneda_id: int | None,
    moneda_codigo: str | None,
) -> int | None:
    if moneda_id is not None:
        exists = db.scalar(select(Moneda.id).where(Moneda.id == moneda_id))
        if exists is None:
            raise APIError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="moneda_invalida",
                message=f"La moneda con id {moneda_id} no existe.",
            )
        return exists

    if moneda_codigo:
        code = moneda_codigo.strip().upper()
        found = db.scalar(select(Moneda.id).where(func.upper(func.trim(Moneda.codigo_iso)) == code))
        if found is None:
            raise APIError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="moneda_invalida",
                message=f"La moneda con código '{code}' no existe en el catálogo de Tesserak.",
            )
        return found

    return None


def _resolve_ubicacion_id(
    db: Session,
    empresa_id: int,
    sucursal_id: int,
    requested_ubicacion_id: int | None,
) -> int:
    if requested_ubicacion_id is not None:
        found = db.scalar(
            select(InvUbicacion.id).where(
                InvUbicacion.id == requested_ubicacion_id,
                InvUbicacion.empresa_id == empresa_id,
                InvUbicacion.activo.is_(True),
                InvUbicacion.deleted_at.is_(None),
            )
        )
        if found is None:
            raise APIError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="referencia_invalida",
                message="La ubicación de inventario indicada no existe o no pertenece a la empresa.",
            )
        return found

    by_branch = db.scalar(
        select(InvUbicacion.id)
        .where(
            InvUbicacion.empresa_id == empresa_id,
            InvUbicacion.sucursal_id == sucursal_id,
            InvUbicacion.activo.is_(True),
            InvUbicacion.deleted_at.is_(None),
        )
        .order_by(InvUbicacion.id.asc())
        .limit(1)
    )
    if by_branch is not None:
        return by_branch

    by_company = db.scalar(
        select(InvUbicacion.id)
        .where(
            InvUbicacion.empresa_id == empresa_id,
            InvUbicacion.activo.is_(True),
            InvUbicacion.deleted_at.is_(None),
        )
        .order_by(InvUbicacion.id.asc())
        .limit(1)
    )
    if by_company is None:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="ubicacion_requerida",
            message="No existe una ubicación activa configurada para descontar el inventario.",
        )
    return by_company


def _resolve_articulos_and_build_detalles(
    db: Session,
    empresa_id: int,
    inputs: list[VentaDetalleInput],
) -> tuple[list[VentaDetalle], Decimal, Decimal, Decimal]:
    ids_to_lookup = {d.articulo_id for d in inputs if d.articulo_id is not None}
    codes_to_lookup = {
        d.articulo_codigo.strip().lower()
        for d in inputs
        if d.articulo_id is None and d.articulo_codigo
    }

    articulos_by_id: dict[int, Articulo] = {}
    articulos_by_code: dict[str, Articulo] = {}

    if ids_to_lookup:
        rows = db.scalars(
            select(Articulo).where(
                Articulo.empresa_id == empresa_id,
                Articulo.deleted_at.is_(None),
                Articulo.id.in_(ids_to_lookup),
            )
        ).all()
        for art in rows:
            articulos_by_id[art.id] = art

    if codes_to_lookup:
        rows = db.scalars(
            select(Articulo).where(
                Articulo.empresa_id == empresa_id,
                Articulo.deleted_at.is_(None),
                func.lower(Articulo.codigo).in_(codes_to_lookup),
            )
        ).all()
        for art in rows:
            articulos_by_code[art.codigo.strip().lower()] = art

    resolved_arts: list[Articulo] = []
    missing_refs: list[str] = []
    for item in inputs:
        art: Articulo | None = None
        if item.articulo_id is not None:
            art = articulos_by_id.get(item.articulo_id)
            if art is None:
                missing_refs.append(f"id={item.articulo_id}")
        elif item.articulo_codigo:
            art = articulos_by_code.get(item.articulo_codigo.strip().lower())
            if art is None:
                missing_refs.append(f"sku='{item.articulo_codigo}'")
        if art is not None:
            resolved_arts.append(art)

    if missing_refs:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="articulo_invalido",
            message=f"Uno o más artículos indicados no existen o no pertenecen a la empresa ({', '.join(missing_refs)}).",
        )

    # Cargar tarifas de grupos_impuesto
    grupo_ids = {a.grupo_impuesto_id for a in resolved_arts}
    tarifas_by_grupo: dict[int, Decimal] = {}
    if grupo_ids:
        imp_rows = db.execute(
            select(GrupoImpuesto.id, GrupoImpuesto.tarifa).where(
                GrupoImpuesto.empresa_id == empresa_id,
                GrupoImpuesto.id.in_(grupo_ids),
            )
        ).all()
        for gid, tarifa in imp_rows:
            tarifas_by_grupo[gid] = Decimal(str(tarifa or 0))

    detalles: list[VentaDetalle] = []
    subtotal_total = Decimal("0")
    iva_total = Decimal("0")
    gran_total = Decimal("0")

    for item, art in zip(inputs, resolved_arts, strict=True):
        cantidad = _round4(item.cantidad)
        precio = _round4(item.precio_unitario)
        sub = _round4(cantidad * precio)
        if item.impuesto is not None:
            imp = _round4(item.impuesto)
        else:
            tarifa = tarifas_by_grupo.get(art.grupo_impuesto_id, Decimal("0"))
            imp = _round4(sub * tarifa / Decimal("100"))
        tot = _round4(sub + imp)

        detalles.append(
            VentaDetalle(
                articulo_id=art.id,
                descripcion=(item.descripcion or "").strip() or None,
                cantidad=cantidad,
                precio_unitario=precio,
                subtotal=sub,
                impuesto=imp,
                total=tot,
            )
        )
        subtotal_total = _round4(subtotal_total + sub)
        iva_total = _round4(iva_total + imp)
        gran_total = _round4(gran_total + tot)

    return detalles, subtotal_total, iva_total, gran_total


def _registrar_salida_venta_tx(db: Session, venta: Venta, detalles: list[VentaDetalle]) -> None:
    """Descuenta inv_stock y registra SALIDA_VENTA de forma idempotente dentro de la transacción."""
    if not detalles:
        return

    # Evitar duplicar movimiento si ya existe uno para esta venta
    existente = db.scalar(
        select(func.count(InvDocumento.id)).where(
            InvDocumento.empresa_id == venta.empresa_id,
            InvDocumento.documento_origen_tipo == "VENTA",
            InvDocumento.documento_origen_id == venta.id,
        )
    )
    if existente and existente > 0:
        return

    # Solo productos con control_inventario = TRUE descuentan stock (servicios se omiten)
    art_ids = {d.articulo_id for d in detalles}
    inventariables = set(
        db.scalars(
            select(Producto.articulo_id).where(
                Producto.articulo_id.in_(art_ids),
                Producto.control_inventario.is_(True),
            )
        ).all()
    )

    cantidades_por_articulo: dict[int, Decimal] = {}
    for d in detalles:
        if d.articulo_id in inventariables:
            cantidades_por_articulo[d.articulo_id] = _round4(
                cantidades_por_articulo.get(d.articulo_id, Decimal("0")) + Decimal(str(d.cantidad))
            )

    if not cantidades_por_articulo:
        return

    tipo_mov = db.scalar(
        select(InvTipoMovimiento).where(
            func.upper(InvTipoMovimiento.codigo) == "SALIDA_VENTA",
            InvTipoMovimiento.activo.is_(True),
        )
    )
    if tipo_mov is None:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="tipo_movimiento_no_encontrado",
            message="No existe el tipo de movimiento de inventario 'SALIDA_VENTA' activo.",
        )

    consecutivo_inv = _generar_consecutivo_tx(db, venta.empresa_id, "INVENTARIO", venta.fecha_venta)
    now = datetime.now(UTC)

    doc = InvDocumento(
        empresa_id=venta.empresa_id,
        sucursal_id=venta.sucursal_id,
        tipo_movimiento_id=tipo_mov.id,
        consecutivo=consecutivo_inv,
        fecha=venta.fecha_venta,
        tercero_id=venta.cliente_id,
        motivo=f"Salida automática por venta {venta.consecutivo}",
        observaciones=venta.observaciones,
        documento_origen_tipo="VENTA",
        documento_origen_id=venta.id,
        usuario_id=venta.usuario_id,
        estado="APLICADO",
        created_at=now,
        updated_at=now,
    )
    db.add(doc)
    db.flush()

    for articulo_id, cantidad_requerida in cantidades_por_articulo.items():
        stock_stmt = select(InvStock).where(
            InvStock.empresa_id == venta.empresa_id,
            InvStock.articulo_id == articulo_id,
            InvStock.ubicacion_id == venta.ubicacion_id,
        )
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            stock_stmt = stock_stmt.with_for_update()

        stock = db.scalar(stock_stmt)
        disponible = Decimal(str(stock.cantidad)) if stock is not None else Decimal("0")
        if stock is None or disponible < cantidad_requerida:
            raise APIError(
                status_code=status.HTTP_409_CONFLICT,
                code="stock_insuficiente",
                message=(
                    f"Stock insuficiente para el artículo {articulo_id} en la ubicación {venta.ubicacion_id} "
                    f"(disponible: {disponible}, requerido: {cantidad_requerida})."
                ),
            )

        stock.cantidad = _round4(disponible - cantidad_requerida)
        stock.updated_at = now
        db.add(
            InvMovimientoDetalle(
                documento_id=doc.id,
                articulo_id=articulo_id,
                ubicacion_origen_id=venta.ubicacion_id,
                ubicacion_destino_id=None,
                cantidad=cantidad_requerida,
                costo_unitario=stock.costo_promedio,
                created_at=now,
            )
        )

    db.flush()


def _registrar_devolucion_venta_tx(db: Session, venta: Venta) -> None:
    """Reingresa stock de forma idempotente (DEVOLUCION_CLIENTE) al anular una venta despachada."""
    doc_salida = db.scalar(
        select(InvDocumento).where(
            InvDocumento.empresa_id == venta.empresa_id,
            InvDocumento.documento_origen_tipo == "VENTA",
            InvDocumento.documento_origen_id == venta.id,
        )
    )
    if doc_salida is None:
        return

    ya_devuelta = db.scalar(
        select(func.count(InvDocumento.id)).where(
            InvDocumento.empresa_id == venta.empresa_id,
            InvDocumento.documento_origen_tipo == "VENTA_ANULACION",
            InvDocumento.documento_origen_id == venta.id,
        )
    )
    if ya_devuelta and ya_devuelta > 0:
        return

    lineas_salida = list(
        db.scalars(
            select(InvMovimientoDetalle)
            .where(InvMovimientoDetalle.documento_id == doc_salida.id)
            .order_by(InvMovimientoDetalle.id.asc())
        ).all()
    )
    if not lineas_salida:
        return

    tipo_dev = db.scalar(
        select(InvTipoMovimiento).where(
            func.upper(InvTipoMovimiento.codigo) == "DEVOLUCION_CLIENTE",
            InvTipoMovimiento.activo.is_(True),
        )
    )
    if tipo_dev is None:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="tipo_movimiento_no_encontrado",
            message="No existe el tipo de movimiento de inventario 'DEVOLUCION_CLIENTE' activo.",
        )

    now = datetime.now(UTC)
    consecutivo_inv = _generar_consecutivo_tx(db, venta.empresa_id, "INVENTARIO", now)
    doc_dev = InvDocumento(
        empresa_id=venta.empresa_id,
        sucursal_id=venta.sucursal_id,
        tipo_movimiento_id=tipo_dev.id,
        consecutivo=consecutivo_inv,
        fecha=now,
        tercero_id=venta.cliente_id,
        motivo=f"Reingreso automático por anulación de venta {venta.consecutivo}",
        observaciones=venta.observaciones,
        documento_origen_tipo="VENTA_ANULACION",
        documento_origen_id=venta.id,
        usuario_id=venta.usuario_id,
        estado="APLICADO",
        created_at=now,
        updated_at=now,
    )
    db.add(doc_dev)
    db.flush()

    for linea in lineas_salida:
        ubic_id = linea.ubicacion_origen_id or venta.ubicacion_id
        stock_stmt = select(InvStock).where(
            InvStock.empresa_id == venta.empresa_id,
            InvStock.articulo_id == linea.articulo_id,
            InvStock.ubicacion_id == ubic_id,
        )
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            stock_stmt = stock_stmt.with_for_update()

        stock = db.scalar(stock_stmt)
        qty = _round4(linea.cantidad)
        if stock is None:
            stock = InvStock(
                empresa_id=venta.empresa_id,
                articulo_id=linea.articulo_id,
                ubicacion_id=ubic_id,
                cantidad=qty,
                costo_promedio=linea.costo_unitario,
                updated_at=now,
            )
            db.add(stock)
        else:
            stock.cantidad = _round4(Decimal(str(stock.cantidad)) + qty)
            stock.updated_at = now

        db.add(
            InvMovimientoDetalle(
                documento_id=doc_dev.id,
                articulo_id=linea.articulo_id,
                ubicacion_origen_id=None,
                ubicacion_destino_id=ubic_id,
                cantidad=qty,
                costo_unitario=linea.costo_unitario,
                created_at=now,
            )
        )

    db.flush()


def _hydrate_venta_response(
    db: Session,
    venta: Venta,
    *,
    include_detalles: bool,
) -> VentaResponse:
    sucursal = db.get(Sucursal, venta.sucursal_id)
    ubicacion = db.get(InvUbicacion, venta.ubicacion_id)
    cliente = db.get(TerceroMaestro, venta.cliente_id)
    moneda = db.get(Moneda, venta.moneda_id) if venta.moneda_id is not None else None
    usuario = db.get(Usuario, venta.usuario_id)

    canal_origen, ref_externa, clean_obs = _decode_observaciones(venta.observaciones)

    detalles_resp: list[VentaDetalleResponse] | None = None
    if include_detalles:
        art_ids = {d.articulo_id for d in venta.detalles}
        art_map: dict[int, Articulo] = {}
        if art_ids:
            for art in db.scalars(select(Articulo).where(Articulo.id.in_(art_ids))).all():
                art_map[art.id] = art
        detalles_resp = [
            VentaDetalleResponse(
                id=d.id,
                articulo_id=d.articulo_id,
                articulo_codigo=art_map[d.articulo_id].codigo if d.articulo_id in art_map else None,
                articulo_nombre=art_map[d.articulo_id].nombre if d.articulo_id in art_map else None,
                descripcion=d.descripcion,
                cantidad=_to_float(d.cantidad),
                precio_unitario=_to_float(d.precio_unitario),
                subtotal=_to_float(d.subtotal),
                impuesto=_to_float(d.impuesto),
                total=_to_float(d.total),
            )
            for d in venta.detalles
        ]

    cliente_ident = None
    if cliente is not None:
        cliente_ident = f"{cliente.tipo_identificacion} {cliente.numero_identificacion}".strip()

    usuario_nombre = None
    if usuario is not None:
        usuario_nombre = f"{usuario.nombres} {usuario.apellidos}".strip()

    return VentaResponse(
        id=venta.id,
        empresa_id=venta.empresa_id,
        sucursal_id=venta.sucursal_id,
        sucursal_nombre=sucursal.nombre if sucursal else None,
        ubicacion_id=venta.ubicacion_id,
        ubicacion_nombre=ubicacion.nombre if ubicacion else None,
        cliente_id=venta.cliente_id,
        cliente_nombre=cliente.razon_social if cliente else None,
        cliente_identificacion=cliente_ident,
        consecutivo=venta.consecutivo,
        moneda_id=venta.moneda_id,
        moneda_codigo=moneda.codigo if moneda else None,
        estado=venta.estado,
        fecha_venta=venta.fecha_venta,
        fecha_vencimiento=venta.fecha_vencimiento,
        subtotal=_to_float(venta.subtotal),
        total_iva=_to_float(venta.total_iva),
        puntos_redimidos=venta.puntos_redimidos,
        descuento_lealtad=_to_float(venta.descuento_lealtad),
        total=_to_float(venta.total),
        canal_origen=canal_origen,
        referencia_externa=ref_externa,
        observaciones=clean_obs,
        usuario_id=venta.usuario_id,
        usuario_nombre=usuario_nombre,
        detalles=detalles_resp,
        created_at=venta.created_at,
        updated_at=venta.updated_at,
    )


def _find_by_referencia_externa(
    db: Session,
    empresa_id: int,
    referencia_externa: str,
    canal_origen: str | None = None,
) -> Venta | None:
    if canal_origen:
        prefix = f"[EXT:{canal_origen.upper()}|{referencia_externa}]%"
    else:
        prefix = f"[EXT:%|{referencia_externa}]%"

    return db.scalar(
        select(Venta)
        .options(selectinload(Venta.detalles))
        .where(
            Venta.empresa_id == empresa_id,
            Venta.deleted_at.is_(None),
            Venta.observaciones.like(prefix),
        )
        .limit(1)
    )


# =====================================================================
# Operaciones CRUD de Ventas
# =====================================================================


def create_venta(
    db: Session,
    claims: TokenClaimsResponse,
    payload: CrearVentaRequest,
    *,
    idempotency_key: str | None = None,
) -> tuple[VentaResponse, bool]:
    """Crea una venta de forma transaccional y retorna `(venta, is_idempotent_replay)`."""
    target_sucursal_id = resolve_target_sucursal(claims, payload.sucursal_id)

    effective_ref = payload.referencia_externa or (
        idempotency_key.strip().replace("|", "_").replace("]", "_")
        if idempotency_key and idempotency_key.strip()
        else None
    )
    effective_canal = payload.canal_origen or ("API_EXTERNA" if effective_ref else None)

    # Idempotencia + manejo de cancelación/reembolso por webhook
    if effective_ref:
        existing = _find_by_referencia_externa(db, claims.empresa_id, effective_ref, effective_canal)
        if existing is not None:
            assert_sucursal_access(claims, existing.sucursal_id)
            if payload.estado == "ANULADA" and existing.estado != "ANULADA":
                try:
                    existing.estado = "ANULADA"
                    existing.updated_at = datetime.now(UTC)
                    db.flush()
                    _registrar_devolucion_venta_tx(db, existing)
                    revertir_por_venta_tx(
                        db,
                        empresa_id=claims.empresa_id,
                        sucursal_id=existing.sucursal_id,
                        usuario_id=claims.usuario_id,
                        venta_id=existing.id,
                        consecutivo=existing.consecutivo,
                        motivo="anulación externa",
                    )
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
                return _hydrate_venta_response(db, existing, include_detalles=True), True
            return _hydrate_venta_response(db, existing, include_detalles=True), True

    fecha_venta = _parse_timestamp(payload.fecha_venta) if payload.fecha_venta else datetime.now(UTC)
    fecha_vencimiento = (
        _parse_timestamp(payload.fecha_vencimiento) if payload.fecha_vencimiento else None
    )
    if fecha_vencimiento is not None and fecha_vencimiento < fecha_venta:
        raise APIError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="fechas_invalidas",
            message="fecha_vencimiento debe ser mayor o igual a fecha_venta.",
        )

    try:
        detalles, subtotal, total_iva, total = _resolve_articulos_and_build_detalles(
            db, claims.empresa_id, payload.detalles
        )
        cliente_id = _resolve_cliente(
            db,
            claims.empresa_id,
            payload.cliente_id,
            payload.cliente,
            payload.crear_cliente_si_no_existe,
        )
        moneda_id = _resolve_moneda_id(db, payload.moneda_id, payload.moneda_codigo)
        ubicacion_id = _resolve_ubicacion_id(
            db, claims.empresa_id, target_sucursal_id, payload.ubicacion_id
        )

        consecutivo = (payload.consecutivo or "").strip()
        if not consecutivo:
            consecutivo = _generar_consecutivo_tx(db, claims.empresa_id, "VENTA", fecha_venta)
        else:
            dup = db.scalar(
                select(Venta.id).where(
                    Venta.empresa_id == claims.empresa_id,
                    func.lower(Venta.consecutivo) == consecutivo.lower(),
                    Venta.deleted_at.is_(None),
                )
            )
            if dup is not None:
                raise APIError(
                    status_code=status.HTTP_409_CONFLICT,
                    code="consecutivo_duplicado",
                    message="Ya existe una venta activa con ese consecutivo en la empresa.",
                )

        now = datetime.now(UTC)
        obs_encoded = _encode_observaciones(payload.observaciones, effective_canal, effective_ref)

        venta = Venta(
            empresa_id=claims.empresa_id,
            sucursal_id=target_sucursal_id,
            ubicacion_id=ubicacion_id,
            cliente_id=cliente_id,
            consecutivo=consecutivo,
            moneda_id=moneda_id,
            estado=payload.estado,
            fecha_venta=fecha_venta,
            fecha_vencimiento=fecha_vencimiento,
            subtotal=subtotal,
            total_iva=total_iva,
            puntos_redimidos=0,
            descuento_lealtad=Decimal("0"),
            total=total,
            observaciones=obs_encoded,
            usuario_id=claims.usuario_id,
            created_at=now,
            updated_at=now,
        )
        db.add(venta)
        db.flush()

        for det in detalles:
            det.venta_id = venta.id
            db.add(det)
        db.flush()

        if venta.estado in ESTADOS_CON_INVENTARIO:
            _registrar_salida_venta_tx(db, venta, detalles)

            total_neto = venta.total
            if payload.puntos_redimir and payload.puntos_redimir > 0:
                descuento = redimir_por_venta_tx(
                    db,
                    empresa_id=claims.empresa_id,
                    sucursal_id=venta.sucursal_id,
                    cliente_id=venta.cliente_id,
                    usuario_id=claims.usuario_id,
                    venta_id=venta.id,
                    consecutivo=venta.consecutivo,
                    puntos_redimir=payload.puntos_redimir,
                    total_antes_desc=venta.total,
                )
                total_neto = _round4(venta.total - descuento)
                venta.puntos_redimidos = payload.puntos_redimir
                venta.descuento_lealtad = descuento
                venta.total = total_neto
                db.flush()

            acumular_por_venta_tx(
                db,
                empresa_id=claims.empresa_id,
                sucursal_id=venta.sucursal_id,
                cliente_id=venta.cliente_id,
                usuario_id=claims.usuario_id,
                venta_id=venta.id,
                consecutivo=venta.consecutivo,
                total_venta=total_neto,
                fecha=venta.fecha_venta,
            )

        db.commit()
    except APIError:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise APIError(
            status_code=status.HTTP_409_CONFLICT,
            code="consecutivo_duplicado",
            message="Conflicto de integridad al registrar la venta (verifique consecutivo y referencias).",
        ) from exc
    except Exception:
        db.rollback()
        raise

    reloaded = db.scalar(
        select(Venta).options(selectinload(Venta.detalles)).where(Venta.id == venta.id)
    )
    assert reloaded is not None
    return _hydrate_venta_response(db, reloaded, include_detalles=True), False


def get_venta(db: Session, claims: TokenClaimsResponse, venta_id: int) -> VentaResponse:
    venta = db.scalar(
        select(Venta)
        .options(selectinload(Venta.detalles))
        .where(
            Venta.empresa_id == claims.empresa_id,
            Venta.id == venta_id,
            Venta.deleted_at.is_(None),
        )
    )
    if venta is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="venta_no_encontrada",
            message="La venta solicitada no existe.",
        )
    assert_sucursal_access(claims, venta.sucursal_id)
    return _hydrate_venta_response(db, venta, include_detalles=True)


def list_ventas(
    db: Session,
    claims: TokenClaimsResponse,
    *,
    sucursal_id: int | None = None,
    ubicacion_id: int | None = None,
    cliente_id: int | None = None,
    estado: str | None = None,
    fecha_desde: str | None = None,
    fecha_hasta: str | None = None,
    canal_origen: str | None = None,
    referencia_externa: str | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> ListaVentasResponse:
    dt_desde = _parse_timestamp(fecha_desde) if fecha_desde else None
    dt_hasta = _parse_timestamp(fecha_hasta) if fecha_hasta else None
    if dt_desde and dt_hasta and dt_hasta < dt_desde:
        raise APIError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="fechas_invalidas",
            message="fecha_hasta debe ser mayor o igual a fecha_desde.",
        )

    stmt = (
        select(Venta)
        .outerjoin(TerceroMaestro, TerceroMaestro.id == Venta.cliente_id)
        .where(
            Venta.empresa_id == claims.empresa_id,
            Venta.deleted_at.is_(None),
        )
    )

    allowed_branches = claims.allowed_sucursal_ids()
    if allowed_branches is not None:
        stmt = stmt.where(Venta.sucursal_id.in_(allowed_branches))

    if sucursal_id is not None:
        assert_sucursal_access(claims, sucursal_id)
        stmt = stmt.where(Venta.sucursal_id == sucursal_id)
    if ubicacion_id is not None:
        stmt = stmt.where(Venta.ubicacion_id == ubicacion_id)
    if cliente_id is not None:
        stmt = stmt.where(Venta.cliente_id == cliente_id)
    if estado:
        stmt = stmt.where(Venta.estado == estado.strip().upper())
    if dt_desde is not None:
        stmt = stmt.where(Venta.fecha_venta >= dt_desde)
    if dt_hasta is not None:
        stmt = stmt.where(Venta.fecha_venta < dt_hasta + timedelta(days=1))
    if canal_origen:
        stmt = stmt.where(Venta.observaciones.like(f"[EXT:{canal_origen.strip().upper()}|%"))
    if referencia_externa:
        stmt = stmt.where(Venta.observaciones.like(f"[EXT:%|{referencia_externa.strip()}]%"))
    if q and q.strip():
        like_term = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Venta.consecutivo.ilike(like_term),
                Venta.observaciones.ilike(like_term),
                TerceroMaestro.razon_social.ilike(like_term),
                TerceroMaestro.numero_identificacion.ilike(like_term),
            )
        )

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(Venta.fecha_venta.desc(), Venta.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    data = [_hydrate_venta_response(db, row, include_detalles=False) for row in rows]
    return ListaVentasResponse(data=data, page=page, page_size=page_size, total=total)


def update_venta(
    db: Session,
    claims: TokenClaimsResponse,
    venta_id: int,
    payload: ActualizarVentaRequest,
) -> VentaResponse:
    venta = db.scalar(
        select(Venta)
        .options(selectinload(Venta.detalles))
        .where(
            Venta.empresa_id == claims.empresa_id,
            Venta.id == venta_id,
            Venta.deleted_at.is_(None),
        )
    )
    if venta is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="venta_no_encontrada",
            message="La venta solicitada no existe.",
        )

    assert_sucursal_access(claims, venta.sucursal_id)
    if payload.sucursal_id is not None:
        assert_sucursal_access(claims, payload.sucursal_id)

    try:
        if payload.sucursal_id is not None:
            venta.sucursal_id = payload.sucursal_id
        if payload.ubicacion_id is not None:
            venta.ubicacion_id = _resolve_ubicacion_id(
                db, claims.empresa_id, venta.sucursal_id, payload.ubicacion_id
            )
        if payload.cliente_id is not None:
            venta.cliente_id = _validate_cliente_id(db, claims.empresa_id, payload.cliente_id)
        if payload.consecutivo is not None:
            new_cons = payload.consecutivo.strip()
            dup = db.scalar(
                select(Venta.id).where(
                    Venta.empresa_id == claims.empresa_id,
                    func.lower(Venta.consecutivo) == new_cons.lower(),
                    Venta.id != venta.id,
                    Venta.deleted_at.is_(None),
                )
            )
            if dup is not None:
                raise APIError(
                    status_code=status.HTTP_409_CONFLICT,
                    code="consecutivo_duplicado",
                    message="Ya existe una venta activa con ese consecutivo en la empresa.",
                )
            venta.consecutivo = new_cons
        if payload.moneda_id is not None or payload.moneda_codigo is not None:
            venta.moneda_id = _resolve_moneda_id(db, payload.moneda_id, payload.moneda_codigo)
        if payload.estado is not None:
            venta.estado = payload.estado

        if payload.fecha_venta is not None:
            venta.fecha_venta = _parse_timestamp(payload.fecha_venta)
        if payload.limpiar_fecha_vencimiento:
            venta.fecha_vencimiento = None
        elif payload.fecha_vencimiento is not None:
            venta.fecha_vencimiento = _parse_timestamp(payload.fecha_vencimiento)

        if venta.fecha_vencimiento is not None and venta.fecha_vencimiento < venta.fecha_venta:
            raise APIError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="fechas_invalidas",
                message="fecha_vencimiento debe ser mayor o igual a fecha_venta.",
            )

        if payload.observaciones is not None:
            canal_actual, ref_actual, _ = _decode_observaciones(venta.observaciones)
            venta.observaciones = _encode_observaciones(
                payload.observaciones, canal_actual, ref_actual
            )

        if payload.detalles is not None:
            nuevos_detalles, subtotal, total_iva, total = _resolve_articulos_and_build_detalles(
                db, claims.empresa_id, payload.detalles
            )
            venta.detalles.clear()
            db.flush()
            for det in nuevos_detalles:
                det.venta_id = venta.id
                venta.detalles.append(det)
            venta.subtotal = subtotal
            venta.total_iva = total_iva
            venta.total = total

        venta.updated_at = datetime.now(UTC)
        db.flush()

        if venta.estado in ESTADOS_CON_INVENTARIO:
            _registrar_salida_venta_tx(db, venta, list(venta.detalles))
            acumular_por_venta_tx(
                db,
                empresa_id=claims.empresa_id,
                sucursal_id=venta.sucursal_id,
                cliente_id=venta.cliente_id,
                usuario_id=venta.usuario_id,
                venta_id=venta.id,
                consecutivo=venta.consecutivo,
                total_venta=venta.total,
                fecha=venta.fecha_venta,
            )
        elif venta.estado == "ANULADA":
            _registrar_devolucion_venta_tx(db, venta)
            revertir_por_venta_tx(
                db,
                empresa_id=claims.empresa_id,
                sucursal_id=venta.sucursal_id,
                usuario_id=venta.usuario_id,
                venta_id=venta.id,
                consecutivo=venta.consecutivo,
                motivo="anulación",
            )

        db.commit()
    except APIError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    reloaded = db.scalar(
        select(Venta).options(selectinload(Venta.detalles)).where(Venta.id == venta.id)
    )
    assert reloaded is not None
    return _hydrate_venta_response(db, reloaded, include_detalles=True)


def delete_venta(db: Session, claims: TokenClaimsResponse, venta_id: int) -> None:
    venta = db.scalar(
        select(Venta).where(
            Venta.empresa_id == claims.empresa_id,
            Venta.id == venta_id,
            Venta.deleted_at.is_(None),
        )
    )
    if venta is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="venta_no_encontrada",
            message="La venta solicitada no existe.",
        )
    assert_sucursal_access(claims, venta.sucursal_id)
    now = datetime.now(UTC)
    revertir_por_venta_tx(
        db,
        empresa_id=claims.empresa_id,
        sucursal_id=venta.sucursal_id,
        usuario_id=venta.usuario_id,
        venta_id=venta.id,
        consecutivo=venta.consecutivo,
        motivo="eliminación",
    )
    venta.deleted_at = now
    venta.updated_at = now
    db.commit()


# =====================================================================
# Adaptadores E-Commerce: Shopify y WooCommerce -> CrearVentaRequest
# =====================================================================


def _map_shopify_status(financial_status: str | None) -> str:
    s = (financial_status or "").strip().lower()
    if s in {"paid", "partially_paid"}:
        return "PAGADA"
    if s in {"voided", "refunded", "partially_refunded"}:
        return "ANULADA"
    return "REGISTRADA"


def map_shopify_order_to_venta_request(
    order: ShopifyOrderWebhookRequest,
    *,
    sucursal_id: int | None = None,
    ubicacion_id: int | None = None,
    crear_cliente_si_no_existe: bool = True,
) -> CrearVentaRequest:
    detalles: list[VentaDetalleInput] = []
    for idx, line in enumerate(order.line_items, start=1):
        sku = (line.sku or "").strip()
        if not sku:
            raise APIError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="sku_requerido",
                message=f"La línea #{idx} de la orden de Shopify no contiene 'sku'. Configure el SKU en Shopify para sincronizar con Tesserak.",
            )
        impuesto_linea = (
            sum(float(t.price) for t in line.tax_lines) if line.tax_lines else None
        )
        detalles.append(
            VentaDetalleInput(
                articulo_codigo=sku,
                descripcion=(line.title or line.name or None),
                cantidad=float(line.quantity),
                precio_unitario=float(line.price),
                impuesto=impuesto_linea,
            )
        )

    cliente_input: ClienteExternoInput | None = None
    addr = order.billing_address or (order.customer.default_address if order.customer else None)
    email = (order.customer.email if order.customer and order.customer.email else order.email)
    first_name = (order.customer.first_name if order.customer else None) or (addr.first_name if addr else None)
    last_name = (order.customer.last_name if order.customer else None) or (addr.last_name if addr else None)
    full_name = " ".join(p for p in [first_name, last_name] if p and p.strip()).strip()
    if not full_name and addr and addr.company:
        full_name = addr.company.strip()
    if not full_name and email:
        full_name = email.strip()

    if full_name:
        direccion_parts = [addr.address1, addr.address2, addr.city] if addr else []
        direccion = ", ".join(p.strip() for p in direccion_parts if p and p.strip()) or None
        phone = (order.customer.phone if order.customer else None) or (addr.phone if addr else None)
        cliente_input = ClienteExternoInput(
            tipo_identificacion="OTRO",
            numero_identificacion=f"SHP-{order.customer.id}" if order.customer and order.customer.id else None,
            razon_social=full_name,
            naturaleza_juridica="JURIDICA" if (addr and addr.company and not first_name) else "NATURAL",
            email=email,
            telefono=phone,
            direccion=direccion,
        )

    obs_parts = [f"Orden Shopify {order.name or order.id}"]
    if order.note and order.note.strip():
        obs_parts.append(order.note.strip())

    return CrearVentaRequest(
        sucursal_id=sucursal_id,
        ubicacion_id=ubicacion_id,
        cliente=cliente_input,
        crear_cliente_si_no_existe=crear_cliente_si_no_existe,
        moneda_codigo=order.currency,
        estado=_map_shopify_status(order.financial_status),
        fecha_venta=order.created_at,
        canal_origen="SHOPIFY",
        referencia_externa=f"shopify:{order.id}",
        observaciones=" - ".join(obs_parts),
        detalles=detalles,
    )


def _map_woocommerce_status(wc_status: str | None) -> str:
    s = (wc_status or "").strip().lower()
    if s in {"completed", "processing"}:
        return "PAGADA"
    if s in {"cancelled", "refunded", "failed"}:
        return "ANULADA"
    if s in {"checkout-draft", "auto-draft"}:
        return "BORRADOR"
    return "REGISTRADA"


def map_woocommerce_order_to_venta_request(
    order: WooCommerceOrderWebhookRequest,
    *,
    sucursal_id: int | None = None,
    ubicacion_id: int | None = None,
    crear_cliente_si_no_existe: bool = True,
) -> CrearVentaRequest:
    detalles: list[VentaDetalleInput] = []
    for idx, line in enumerate(order.line_items, start=1):
        sku = (line.sku or "").strip()
        if not sku:
            raise APIError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="sku_requerido",
                message=f"La línea #{idx} de la orden de WooCommerce no contiene 'sku'. Configure el SKU en WooCommerce para sincronizar con Tesserak.",
            )
        qty = float(line.quantity)
        if line.price is not None:
            unit_price = float(line.price)
        elif line.subtotal is not None:
            unit_price = float(line.subtotal) / qty
        elif line.total is not None:
            unit_price = float(line.total) / qty
        else:
            unit_price = 0.0

        impuesto_linea = float(line.total_tax) if line.total_tax is not None else None
        detalles.append(
            VentaDetalleInput(
                articulo_codigo=sku,
                descripcion=line.name,
                cantidad=qty,
                precio_unitario=unit_price,
                impuesto=impuesto_linea,
            )
        )

    cliente_input: ClienteExternoInput | None = None
    if order.billing:
        b = order.billing
        full_name = " ".join(p for p in [b.first_name, b.last_name] if p and p.strip()).strip()
        if not full_name and b.company:
            full_name = b.company.strip()
        if not full_name and b.email:
            full_name = b.email.strip()

        if full_name:
            # Extraer documento fiscal si algún plugin de WooCommerce lo envía en meta_data
            doc_num: str | None = None
            for meta in order.meta_data:
                k = str(meta.get("key", "")).strip().lower()
                if k in {"_billing_document", "_billing_nit", "_billing_cedula", "billing_dni", "vat_number"}:
                    val = str(meta.get("value", "")).strip()
                    if val:
                        doc_num = val
                        break
            direccion_parts = [b.address_1, b.address_2, b.city]
            direccion = ", ".join(p.strip() for p in direccion_parts if p and p.strip()) or None
            cliente_input = ClienteExternoInput(
                tipo_identificacion="OTRO",
                numero_identificacion=doc_num,
                razon_social=full_name,
                naturaleza_juridica="JURIDICA" if (b.company and not b.first_name) else "NATURAL",
                email=b.email,
                telefono=b.phone,
                direccion=direccion,
            )

    obs_parts = [f"Orden WooCommerce #{order.number or order.id}"]
    if order.customer_note and order.customer_note.strip():
        obs_parts.append(order.customer_note.strip())

    return CrearVentaRequest(
        sucursal_id=sucursal_id,
        ubicacion_id=ubicacion_id,
        cliente=cliente_input,
        crear_cliente_si_no_existe=crear_cliente_si_no_existe,
        moneda_codigo=order.currency,
        estado=_map_woocommerce_status(order.status),
        fecha_venta=order.date_created_gmt or order.date_created,
        canal_origen="WOOCOMMERCE",
        referencia_externa=f"woocommerce:{order.id}",
        observaciones=" - ".join(obs_parts),
        detalles=detalles,
    )
