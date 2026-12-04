"""Servicio de Productos y Catálogos para la API Externa de Tesserak."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from fastapi import status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from models.productos import (
    CategoriaProducto,
    Marca,
    MetodoValoracion,
    ModalidadServicio,
    Servicio,
    TipoArticulo,
    UnidadMedida,
)
from models.ventas import Articulo, GrupoImpuesto, InvStock, InvUbicacion, Producto
from schemas.auth import TokenClaimsResponse
from schemas.productos import (
    ActualizarProductoRequest,
    CatalogoItemResponse,
    CatalogosProductoResponse,
    CrearProductoRequest,
    GrupoImpuestoCatalogoResponse,
    ListaProductosResponse,
    ProductoDetalleResponse,
    ProductoResponse,
    ServicioDetalleResponse,
)
from services.exceptions import APIError
from services.ventas_service import _parse_timestamp


def _compute_stock_map(
    db: Session,
    claims: TokenClaimsResponse,
    articulo_ids: list[int],
) -> dict[int, float]:
    if not articulo_ids:
        return {}
    stmt = (
        select(InvStock.articulo_id, func.coalesce(func.sum(InvStock.cantidad), 0))
        .join(InvUbicacion, InvUbicacion.id == InvStock.ubicacion_id)
        .where(
            InvStock.empresa_id == claims.empresa_id,
            InvStock.articulo_id.in_(articulo_ids),
            InvUbicacion.activo.is_(True),
            InvUbicacion.deleted_at.is_(None),
        )
        .group_by(InvStock.articulo_id)
    )
    allowed_branches = claims.allowed_sucursal_ids()
    if allowed_branches is not None:
        stmt = stmt.where(InvUbicacion.sucursal_id.in_(allowed_branches))

    return {int(aid): float(qty) for aid, qty in db.execute(stmt).all()}


def _hydrate_producto(
    db: Session,
    art: Articulo,
    *,
    stock_disponible: float | None = None,
) -> ProductoResponse:
    tipo = db.get(TipoArticulo, art.tipo_articulo_id)
    unidad = db.get(UnidadMedida, art.unidad_medida_id)
    categoria = db.get(CategoriaProducto, art.categoria_id)
    marca = db.get(Marca, art.marca_id) if art.marca_id is not None else None
    impuesto = db.get(GrupoImpuesto, art.grupo_impuesto_id)
    prod = db.get(Producto, art.id)
    serv = db.get(Servicio, art.id)

    prod_resp = (
        ProductoDetalleResponse(
            control_inventario=prod.control_inventario,
            metodo_valoracion_id=prod.metodo_valoracion_id,
            permite_compra=prod.permite_compra,
            permite_venta=prod.permite_venta,
        )
        if prod is not None
        else None
    )
    serv_resp = (
        ServicioDetalleResponse(
            modalidad_id=serv.modalidad_id,
            duracion_estimada=float(serv.duracion_estimada) if serv.duracion_estimada is not None else None,
            requiere_programacion=serv.requiere_programacion,
            control_consumos=serv.control_consumos,
        )
        if serv is not None
        else None
    )

    return ProductoResponse(
        id=art.id,
        empresa_id=art.empresa_id,
        codigo=art.codigo,
        nombre=art.nombre,
        descripcion=art.descripcion,
        tipo_articulo_id=art.tipo_articulo_id,
        tipo_articulo_codigo=tipo.codigo if tipo else None,
        unidad_medida_id=art.unidad_medida_id,
        unidad_medida_nombre=unidad.nombre if unidad else None,
        categoria_id=art.categoria_id,
        categoria_nombre=categoria.nombre if categoria else None,
        marca_id=art.marca_id,
        marca_nombre=marca.nombre if marca else None,
        grupo_impuesto_id=art.grupo_impuesto_id,
        grupo_impuesto_nombre=impuesto.nombre if impuesto else None,
        tarifa_impuesto=float(impuesto.tarifa) if impuesto is not None else 0.0,
        estado=art.estado,
        stock_disponible=stock_disponible,
        producto=prod_resp,
        servicio=serv_resp,
        created_at=art.created_at,
        updated_at=art.updated_at,
    )


def list_catalogos(db: Session, claims: TokenClaimsResponse) -> CatalogosProductoResponse:
    tipos = db.scalars(select(TipoArticulo).order_by(TipoArticulo.id.asc())).all()
    unidades = db.scalars(select(UnidadMedida).order_by(UnidadMedida.id.asc())).all()
    categorias = db.scalars(
        select(CategoriaProducto)
        .where(
            CategoriaProducto.empresa_id == claims.empresa_id,
            CategoriaProducto.activo.is_(True),
            CategoriaProducto.deleted_at.is_(None),
        )
        .order_by(CategoriaProducto.id.asc())
    ).all()
    marcas = db.scalars(
        select(Marca)
        .where(
            Marca.empresa_id == claims.empresa_id,
            Marca.activo.is_(True),
            Marca.deleted_at.is_(None),
        )
        .order_by(Marca.id.asc())
    ).all()
    impuestos = db.scalars(
        select(GrupoImpuesto)
        .where(
            GrupoImpuesto.empresa_id == claims.empresa_id,
            GrupoImpuesto.activo.is_(True),
            GrupoImpuesto.deleted_at.is_(None),
        )
        .order_by(GrupoImpuesto.id.asc())
    ).all()
    metodos = db.scalars(select(MetodoValoracion).order_by(MetodoValoracion.id.asc())).all()
    modalidades = db.scalars(select(ModalidadServicio).order_by(ModalidadServicio.id.asc())).all()

    return CatalogosProductoResponse(
        tipos_articulo=[CatalogoItemResponse(id=t.id, codigo=t.codigo, nombre=t.nombre) for t in tipos],
        unidades_medida=[CatalogoItemResponse(id=u.id, nombre=u.nombre) for u in unidades],
        categorias=[CatalogoItemResponse(id=c.id, nombre=c.nombre) for c in categorias],
        marcas=[CatalogoItemResponse(id=m.id, nombre=m.nombre) for m in marcas],
        grupos_impuesto=[
            GrupoImpuestoCatalogoResponse(id=g.id, nombre=g.nombre, tarifa=float(g.tarifa))
            for g in impuestos
        ],
        metodos_valoracion=[
            CatalogoItemResponse(id=mv.id, codigo=mv.codigo, nombre=mv.nombre) for mv in metodos
        ],
        modalidades_servicio=[
            CatalogoItemResponse(id=ms.id, codigo=ms.codigo, nombre=ms.nombre) for ms in modalidades
        ],
    )


def list_productos(
    db: Session,
    claims: TokenClaimsResponse,
    *,
    tipo_articulo_id: int | None = None,
    tipo_articulo_codigo: str | None = None,
    estado: bool | None = None,
    categoria_id: int | None = None,
    marca_id: int | None = None,
    unidad_medida_id: int | None = None,
    q: str | None = None,
    updated_since: str | None = None,
    incluir_stock: bool = False,
    page: int = 1,
    page_size: int = 20,
) -> ListaProductosResponse:
    stmt = select(Articulo).where(
        Articulo.empresa_id == claims.empresa_id,
        Articulo.deleted_at.is_(None),
    )

    if tipo_articulo_id is not None:
        stmt = stmt.where(Articulo.tipo_articulo_id == tipo_articulo_id)
    elif tipo_articulo_codigo:
        tipo = db.scalar(
            select(TipoArticulo.id).where(
                func.upper(TipoArticulo.codigo) == tipo_articulo_codigo.strip().upper()
            )
        )
        if tipo is None:
            return ListaProductosResponse(data=[], page=page, page_size=page_size, total=0)
        stmt = stmt.where(Articulo.tipo_articulo_id == tipo)

    if estado is not None:
        stmt = stmt.where(Articulo.estado.is_(estado))
    if categoria_id is not None:
        stmt = stmt.where(Articulo.categoria_id == categoria_id)
    if marca_id is not None:
        stmt = stmt.where(Articulo.marca_id == marca_id)
    if unidad_medida_id is not None:
        stmt = stmt.where(Articulo.unidad_medida_id == unidad_medida_id)
    if updated_since:
        dt_since = _parse_timestamp(updated_since)
        stmt = stmt.where(Articulo.updated_at >= dt_since)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Articulo.codigo.ilike(like),
                Articulo.nombre.ilike(like),
                Articulo.descripcion.ilike(like),
            )
        )

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(Articulo.updated_at.desc(), Articulo.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    stock_map = (
        _compute_stock_map(db, claims, [r.id for r in rows]) if incluir_stock and rows else {}
    )
    data = [
        _hydrate_producto(
            db,
            r,
            stock_disponible=(stock_map.get(r.id, 0.0) if incluir_stock else None),
        )
        for r in rows
    ]
    return ListaProductosResponse(data=data, page=page, page_size=page_size, total=total)


def get_producto(
    db: Session,
    claims: TokenClaimsResponse,
    articulo_id: int,
    *,
    incluir_stock: bool = True,
) -> ProductoResponse:
    art = db.scalar(
        select(Articulo).where(
            Articulo.empresa_id == claims.empresa_id,
            Articulo.id == articulo_id,
            Articulo.deleted_at.is_(None),
        )
    )
    if art is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="producto_no_encontrado",
            message="El artículo solicitado no existe.",
        )
    stock_val = _compute_stock_map(db, claims, [art.id]).get(art.id, 0.0) if incluir_stock else None
    return _hydrate_producto(db, art, stock_disponible=stock_val)


def get_producto_by_sku(
    db: Session,
    claims: TokenClaimsResponse,
    codigo: str,
    *,
    incluir_stock: bool = True,
) -> ProductoResponse:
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
    stock_val = _compute_stock_map(db, claims, [art.id]).get(art.id, 0.0) if incluir_stock else None
    return _hydrate_producto(db, art, stock_disponible=stock_val)


def _resolve_tipo_articulo(
    db: Session,
    tipo_id: int | None,
    tipo_codigo: str | None,
) -> TipoArticulo:
    tipo: TipoArticulo | None = None
    if tipo_id is not None:
        tipo = db.get(TipoArticulo, tipo_id)
    else:
        code = (tipo_codigo or "PRODUCTO").strip().upper()
        tipo = db.scalar(select(TipoArticulo).where(func.upper(TipoArticulo.codigo) == code))
    if tipo is None:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="referencia_invalida",
            message="El tipo de artículo indicado no es válido.",
        )
    return tipo


def create_producto(
    db: Session,
    claims: TokenClaimsResponse,
    payload: CrearProductoRequest,
) -> ProductoResponse:
    dup = db.scalar(
        select(Articulo.id).where(
            Articulo.empresa_id == claims.empresa_id,
            func.lower(Articulo.codigo) == payload.codigo.strip().lower(),
            Articulo.deleted_at.is_(None),
        )
    )
    if dup is not None:
        raise APIError(
            status_code=status.HTTP_409_CONFLICT,
            code="codigo_duplicado",
            message=f"Ya existe un artículo activo con el código/SKU '{payload.codigo}'.",
        )

    tipo = _resolve_tipo_articulo(db, payload.tipo_articulo_id, payload.tipo_articulo_codigo)

    # Resolver unidad de medida
    if payload.unidad_medida_id is not None:
        unidad_id = db.scalar(select(UnidadMedida.id).where(UnidadMedida.id == payload.unidad_medida_id))
    else:
        unidad_id = db.scalar(select(UnidadMedida.id).order_by(UnidadMedida.id.asc()).limit(1))
    if unidad_id is None:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="referencia_invalida",
            message="La unidad de medida indicada no existe.",
        )

    # Resolver categoría
    if payload.categoria_id is not None:
        categoria_id = db.scalar(
            select(CategoriaProducto.id).where(
                CategoriaProducto.id == payload.categoria_id,
                CategoriaProducto.empresa_id == claims.empresa_id,
                CategoriaProducto.deleted_at.is_(None),
            )
        )
    else:
        categoria_id = db.scalar(
            select(CategoriaProducto.id)
            .where(
                CategoriaProducto.empresa_id == claims.empresa_id,
                CategoriaProducto.activo.is_(True),
                CategoriaProducto.deleted_at.is_(None),
            )
            .order_by(CategoriaProducto.id.asc())
            .limit(1)
        )
    if categoria_id is None:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="referencia_invalida",
            message="La categoría indicada no existe o no hay categorías activas en la empresa.",
        )

    # Validar marca opcional
    if payload.marca_id is not None:
        marca_ok = db.scalar(
            select(Marca.id).where(
                Marca.id == payload.marca_id,
                Marca.empresa_id == claims.empresa_id,
                Marca.deleted_at.is_(None),
            )
        )
        if marca_ok is None:
            raise APIError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="referencia_invalida",
                message="La marca indicada no existe o no pertenece a la empresa.",
            )

    # Resolver grupo de impuesto
    if payload.grupo_impuesto_id is not None:
        impuesto_id = db.scalar(
            select(GrupoImpuesto.id).where(
                GrupoImpuesto.id == payload.grupo_impuesto_id,
                GrupoImpuesto.empresa_id == claims.empresa_id,
                GrupoImpuesto.deleted_at.is_(None),
            )
        )
    else:
        impuesto_id = db.scalar(
            select(GrupoImpuesto.id)
            .where(
                GrupoImpuesto.empresa_id == claims.empresa_id,
                GrupoImpuesto.activo.is_(True),
                GrupoImpuesto.deleted_at.is_(None),
            )
            .order_by(GrupoImpuesto.id.asc())
            .limit(1)
        )
    if impuesto_id is None:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="referencia_invalida",
            message="El grupo de impuesto indicado no existe o no hay grupos activos en la empresa.",
        )

    now = datetime.now(UTC)
    try:
        art = Articulo(
            empresa_id=claims.empresa_id,
            codigo=payload.codigo.strip(),
            nombre=payload.nombre.strip(),
            descripcion=(payload.descripcion or "").strip() or None,
            tipo_articulo_id=tipo.id,
            unidad_medida_id=unidad_id,
            categoria_id=categoria_id,
            marca_id=payload.marca_id,
            grupo_impuesto_id=impuesto_id,
            estado=payload.estado,
            created_at=now,
            updated_at=now,
        )
        db.add(art)
        db.flush()

        if tipo.codigo.upper() == "PRODUCTO":
            p_in = payload.producto
            ctrl_inv = p_in.control_inventario if (p_in and p_in.control_inventario is not None) else True
            metodo_id = p_in.metodo_valoracion_id if p_in else None
            if ctrl_inv and metodo_id is None:
                metodo_id = db.scalar(
                    select(MetodoValoracion.id)
                    .where(func.upper(MetodoValoracion.codigo) == "PROMEDIO_PONDERADO")
                    .limit(1)
                ) or db.scalar(select(MetodoValoracion.id).order_by(MetodoValoracion.id.asc()).limit(1))
            db.add(
                Producto(
                    articulo_id=art.id,
                    control_inventario=ctrl_inv,
                    metodo_valoracion_id=metodo_id,
                    permite_compra=p_in.permite_compra if (p_in and p_in.permite_compra is not None) else True,
                    permite_venta=p_in.permite_venta if (p_in and p_in.permite_venta is not None) else True,
                )
            )
        elif tipo.codigo.upper() == "SERVICIO":
            s_in = payload.servicio
            modalidad_id = s_in.modalidad_id if s_in else None
            if modalidad_id is None:
                modalidad_id = db.scalar(
                    select(ModalidadServicio.id).order_by(ModalidadServicio.id.asc()).limit(1)
                )
            if modalidad_id is None:
                raise APIError(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    code="referencia_invalida",
                    message="No existe una modalidad de servicio configurada.",
                )
            db.add(
                Servicio(
                    articulo_id=art.id,
                    modalidad_id=modalidad_id,
                    duracion_estimada=(
                        Decimal(str(s_in.duracion_estimada))
                        if (s_in and s_in.duracion_estimada is not None)
                        else None
                    ),
                    requiere_programacion=bool(s_in.requiere_programacion) if s_in else False,
                    control_consumos=bool(s_in.control_consumos) if s_in else False,
                )
            )

        db.commit()
    except APIError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    return _hydrate_producto(db, art, stock_disponible=0.0)


def update_producto(
    db: Session,
    claims: TokenClaimsResponse,
    articulo_id: int,
    payload: ActualizarProductoRequest,
) -> ProductoResponse:
    art = db.scalar(
        select(Articulo).where(
            Articulo.empresa_id == claims.empresa_id,
            Articulo.id == articulo_id,
            Articulo.deleted_at.is_(None),
        )
    )
    if art is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="producto_no_encontrado",
            message="El artículo solicitado no existe.",
        )

    try:
        if payload.codigo is not None:
            new_code = payload.codigo.strip()
            dup = db.scalar(
                select(Articulo.id).where(
                    Articulo.empresa_id == claims.empresa_id,
                    func.lower(Articulo.codigo) == new_code.lower(),
                    Articulo.id != art.id,
                    Articulo.deleted_at.is_(None),
                )
            )
            if dup is not None:
                raise APIError(
                    status_code=status.HTTP_409_CONFLICT,
                    code="codigo_duplicado",
                    message=f"Ya existe otro artículo activo con el código/SKU '{new_code}'.",
                )
            art.codigo = new_code

        if payload.nombre is not None:
            art.nombre = payload.nombre.strip()
        if payload.descripcion is not None:
            art.descripcion = payload.descripcion.strip() or None
        if payload.unidad_medida_id is not None:
            art.unidad_medida_id = payload.unidad_medida_id
        if payload.categoria_id is not None:
            art.categoria_id = payload.categoria_id
        if payload.limpiar_marca:
            art.marca_id = None
        elif payload.marca_id is not None:
            art.marca_id = payload.marca_id
        if payload.grupo_impuesto_id is not None:
            art.grupo_impuesto_id = payload.grupo_impuesto_id
        if payload.estado is not None:
            art.estado = payload.estado

        if payload.producto is not None:
            prod = db.get(Producto, art.id)
            if prod is not None:
                if payload.producto.control_inventario is not None:
                    prod.control_inventario = payload.producto.control_inventario
                if payload.producto.metodo_valoracion_id is not None:
                    prod.metodo_valoracion_id = payload.producto.metodo_valoracion_id
                if payload.producto.permite_compra is not None:
                    prod.permite_compra = payload.producto.permite_compra
                if payload.producto.permite_venta is not None:
                    prod.permite_venta = payload.producto.permite_venta

        if payload.servicio is not None:
            serv = db.get(Servicio, art.id)
            if serv is not None:
                if payload.servicio.modalidad_id is not None:
                    serv.modalidad_id = payload.servicio.modalidad_id
                if payload.servicio.duracion_estimada is not None:
                    serv.duracion_estimada = Decimal(str(payload.servicio.duracion_estimada))
                if payload.servicio.requiere_programacion is not None:
                    serv.requiere_programacion = payload.servicio.requiere_programacion
                if payload.servicio.control_consumos is not None:
                    serv.control_consumos = payload.servicio.control_consumos

        art.updated_at = datetime.now(UTC)
        db.commit()
    except APIError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    stock_val = _compute_stock_map(db, claims, [art.id]).get(art.id, 0.0)
    return _hydrate_producto(db, art, stock_disponible=stock_val)


def delete_producto(db: Session, claims: TokenClaimsResponse, articulo_id: int) -> None:
    art = db.scalar(
        select(Articulo).where(
            Articulo.empresa_id == claims.empresa_id,
            Articulo.id == articulo_id,
            Articulo.deleted_at.is_(None),
        )
    )
    if art is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="producto_no_encontrado",
            message="El artículo solicitado no existe.",
        )
    now = datetime.now(UTC)
    art.deleted_at = now
    art.updated_at = now
    db.commit()
