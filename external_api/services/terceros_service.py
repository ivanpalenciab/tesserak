"""Servicio de Terceros y Roles de Tercero para la API Externa de Tesserak."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import status
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from models.ventas import RolTercero, TerceroEmpresaRol, TerceroMaestro
from schemas.auth import TokenClaimsResponse
from schemas.terceros import (
    ActualizarRolTerceroRequest,
    ActualizarTerceroRequest,
    CrearRolTerceroRequest,
    CrearTerceroRequest,
    ListaTercerosResponse,
    RolAsignadoResponse,
    RolTerceroResponse,
    TerceroResponse,
)
from services.exceptions import APIError
from services.ventas_service import _parse_timestamp


# =====================================================================
# Roles de Tercero (roles_tercero)
# =====================================================================


def _hydrate_rol(r: RolTercero) -> RolTerceroResponse:
    return RolTerceroResponse(
        id=r.id,
        codigo=r.codigo,
        nombre_rol=r.nombre_rol,
        descripcion=r.descripcion,
        activo=r.activo,
        es_sistema=r.es_sistema,
        created_at=r.created_at,
        updated_at=r.updated_at,
    )


def list_roles_tercero(
    db: Session,
    *,
    activo: bool | None = None,
    q: str | None = None,
) -> list[RolTerceroResponse]:
    stmt = select(RolTercero).where(RolTercero.deleted_at.is_(None))
    if activo is not None:
        stmt = stmt.where(RolTercero.activo.is_(activo))
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(RolTercero.codigo.ilike(like), RolTercero.nombre_rol.ilike(like))
        )
    rows = db.scalars(stmt.order_by(RolTercero.id.asc())).all()
    return [_hydrate_rol(r) for r in rows]


def get_rol_tercero(db: Session, rol_id: int) -> RolTerceroResponse:
    r = db.scalar(
        select(RolTercero).where(RolTercero.id == rol_id, RolTercero.deleted_at.is_(None))
    )
    if r is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="rol_no_encontrado",
            message="El rol de tercero solicitado no existe.",
        )
    return _hydrate_rol(r)


def create_rol_tercero(db: Session, payload: CrearRolTerceroRequest) -> RolTerceroResponse:
    code = payload.codigo.strip().upper()
    name = payload.nombre_rol.strip()
    dup = db.scalar(
        select(RolTercero.id).where(
            RolTercero.deleted_at.is_(None),
            or_(
                func.upper(RolTercero.codigo) == code,
                func.lower(RolTercero.nombre_rol) == name.lower(),
            ),
        )
    )
    if dup is not None:
        raise APIError(
            status_code=status.HTTP_409_CONFLICT,
            code="rol_duplicado",
            message="Ya existe un rol de tercero activo con ese código o nombre.",
        )

    now = datetime.now(UTC)
    r = RolTercero(
        codigo=code,
        nombre_rol=name,
        descripcion=(payload.descripcion or "").strip() or None,
        activo=payload.activo,
        es_sistema=False,
        created_at=now,
        updated_at=now,
    )
    db.add(r)
    db.commit()
    return _hydrate_rol(r)


def update_rol_tercero(
    db: Session,
    rol_id: int,
    payload: ActualizarRolTerceroRequest,
) -> RolTerceroResponse:
    r = db.scalar(
        select(RolTercero).where(RolTercero.id == rol_id, RolTercero.deleted_at.is_(None))
    )
    if r is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="rol_no_encontrado",
            message="El rol de tercero solicitado no existe.",
        )

    if payload.codigo is not None:
        new_code = payload.codigo.strip().upper()
        dup = db.scalar(
            select(RolTercero.id).where(
                RolTercero.deleted_at.is_(None),
                RolTercero.id != r.id,
                func.upper(RolTercero.codigo) == new_code,
            )
        )
        if dup is not None:
            raise APIError(
                status_code=status.HTTP_409_CONFLICT,
                code="rol_duplicado",
                message="Ya existe otro rol de tercero activo con ese código.",
            )
        r.codigo = new_code

    if payload.nombre_rol is not None:
        new_name = payload.nombre_rol.strip()
        dup = db.scalar(
            select(RolTercero.id).where(
                RolTercero.deleted_at.is_(None),
                RolTercero.id != r.id,
                func.lower(RolTercero.nombre_rol) == new_name.lower(),
            )
        )
        if dup is not None:
            raise APIError(
                status_code=status.HTTP_409_CONFLICT,
                code="rol_duplicado",
                message="Ya existe otro rol de tercero activo con ese nombre.",
            )
        r.nombre_rol = new_name

    if payload.descripcion is not None:
        r.descripcion = payload.descripcion.strip() or None
    if payload.activo is not None:
        r.activo = payload.activo
    r.updated_at = datetime.now(UTC)
    db.commit()
    return _hydrate_rol(r)


def delete_rol_tercero(db: Session, rol_id: int) -> None:
    r = db.scalar(
        select(RolTercero).where(RolTercero.id == rol_id, RolTercero.deleted_at.is_(None))
    )
    if r is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="rol_no_encontrado",
            message="El rol de tercero solicitado no existe.",
        )
    if r.es_sistema:
        raise APIError(
            status_code=status.HTTP_409_CONFLICT,
            code="rol_sistema_protegido",
            message="No es posible eliminar un rol de sistema predefinido.",
        )
    now = datetime.now(UTC)
    r.deleted_at = now
    r.updated_at = now
    db.commit()


# =====================================================================
# Tercero Maestro (tercero_maestro)
# =====================================================================


def _resolve_rol_ids(
    db: Session,
    rol_ids: list[int] | None,
    rol_codigos: list[str] | None,
) -> list[int]:
    resolved: list[int] = []
    if rol_ids:
        uniq_ids = list(dict.fromkeys(rol_ids))
        found = db.scalars(
            select(RolTercero.id).where(
                RolTercero.id.in_(uniq_ids),
                RolTercero.activo.is_(True),
                RolTercero.deleted_at.is_(None),
            )
        ).all()
        if len(found) != len(uniq_ids):
            raise APIError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="roles_invalidos",
                message="Uno o más roles seleccionados no existen o están inactivos.",
            )
        resolved.extend(found)

    if rol_codigos:
        uniq_codes = list(dict.fromkeys(c.strip().upper() for c in rol_codigos if c.strip()))
        rows = db.scalars(
            select(RolTercero).where(
                func.upper(RolTercero.codigo).in_(uniq_codes),
                RolTercero.activo.is_(True),
                RolTercero.deleted_at.is_(None),
            )
        ).all()
        if len(rows) != len(uniq_codes):
            raise APIError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="roles_invalidos",
                message="Uno o más códigos de rol indicados no existen o están inactivos.",
            )
        for r in rows:
            if r.id not in resolved:
                resolved.append(r.id)

    if not resolved:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="roles_invalidos",
            message="Debe asignar al menos un rol válido al tercero.",
        )
    return resolved


def _get_cliente_rol_id(db: Session) -> int:
    cid = db.scalar(
        select(RolTercero.id).where(
            func.upper(RolTercero.codigo) == "CLIENTE",
            RolTercero.activo.is_(True),
            RolTercero.deleted_at.is_(None),
        )
    )
    if cid is None:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="roles_invalidos",
            message="El rol de sistema CLIENTE no se encuentra activo.",
        )
    return cid


def _hydrate_tercero(db: Session, t: TerceroMaestro) -> TerceroResponse:
    role_rows = db.execute(
        select(TerceroEmpresaRol, RolTercero)
        .join(RolTercero, RolTercero.id == TerceroEmpresaRol.rol_id)
        .where(TerceroEmpresaRol.tercero_id == t.id)
        .order_by(RolTercero.id.asc())
    ).all()

    roles = [
        RolAsignadoResponse(
            tercero_rol_id=tr.id,
            rol_id=rol.id,
            codigo=rol.codigo,
            nombre_rol=rol.nombre_rol,
        )
        for tr, rol in role_rows
    ]

    return TerceroResponse(
        id=t.id,
        empresa_id=t.empresa_id,
        tipo_identificacion=t.tipo_identificacion,
        numero_identificacion=t.numero_identificacion,
        razon_social=t.razon_social,
        pais_id=t.pais_id,
        naturaleza_juridica=t.naturaleza_juridica,
        email=t.email,
        telefono=t.telefono,
        direccion=t.direccion,
        activo=t.activo,
        roles=roles,
        created_at=t.created_at,
        updated_at=t.updated_at,
    )


def list_terceros(
    db: Session,
    claims: TokenClaimsResponse,
    *,
    tipo_identificacion: str | None = None,
    naturaleza_juridica: str | None = None,
    pais_id: int | None = None,
    rol_id: int | None = None,
    rol_codigo: str | None = None,
    email: str | None = None,
    activo: bool | None = None,
    updated_since: str | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> ListaTercerosResponse:
    stmt = select(TerceroMaestro).where(
        TerceroMaestro.empresa_id == claims.empresa_id,
        TerceroMaestro.deleted_at.is_(None),
    )

    if tipo_identificacion:
        stmt = stmt.where(TerceroMaestro.tipo_identificacion == tipo_identificacion.strip().upper())
    if naturaleza_juridica:
        stmt = stmt.where(TerceroMaestro.naturaleza_juridica == naturaleza_juridica.strip().upper())
    if pais_id is not None:
        stmt = stmt.where(TerceroMaestro.pais_id == pais_id)
    if rol_id is not None:
        sub = select(TerceroEmpresaRol.tercero_id).where(TerceroEmpresaRol.rol_id == rol_id)
        stmt = stmt.where(TerceroMaestro.id.in_(sub))
    elif rol_codigo and rol_codigo.strip():
        sub = (
            select(TerceroEmpresaRol.tercero_id)
            .join(RolTercero, RolTercero.id == TerceroEmpresaRol.rol_id)
            .where(func.upper(RolTercero.codigo) == rol_codigo.strip().upper())
        )
        stmt = stmt.where(TerceroMaestro.id.in_(sub))
    if email and email.strip():
        stmt = stmt.where(func.lower(TerceroMaestro.email) == email.strip().lower())
    if activo is not None:
        stmt = stmt.where(TerceroMaestro.activo.is_(activo))
    if updated_since:
        dt_since = _parse_timestamp(updated_since)
        stmt = stmt.where(TerceroMaestro.updated_at >= dt_since)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                TerceroMaestro.numero_identificacion.ilike(like),
                TerceroMaestro.razon_social.ilike(like),
                TerceroMaestro.email.ilike(like),
                TerceroMaestro.telefono.ilike(like),
            )
        )

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(TerceroMaestro.updated_at.desc(), TerceroMaestro.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    return ListaTercerosResponse(
        data=[_hydrate_tercero(db, r) for r in rows],
        page=page,
        page_size=page_size,
        total=total,
    )


def get_tercero(db: Session, claims: TokenClaimsResponse, tercero_id: int) -> TerceroResponse:
    t = db.scalar(
        select(TerceroMaestro).where(
            TerceroMaestro.empresa_id == claims.empresa_id,
            TerceroMaestro.id == tercero_id,
            TerceroMaestro.deleted_at.is_(None),
        )
    )
    if t is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="tercero_no_encontrado",
            message="El tercero solicitado no existe.",
        )
    return _hydrate_tercero(db, t)


def get_tercero_by_identificacion(
    db: Session,
    claims: TokenClaimsResponse,
    numero_identificacion: str,
    *,
    tipo_identificacion: str | None = None,
) -> TerceroResponse:
    stmt = select(TerceroMaestro).where(
        TerceroMaestro.empresa_id == claims.empresa_id,
        func.lower(TerceroMaestro.numero_identificacion) == numero_identificacion.strip().lower(),
        TerceroMaestro.deleted_at.is_(None),
    )
    if tipo_identificacion:
        stmt = stmt.where(TerceroMaestro.tipo_identificacion == tipo_identificacion.strip().upper())

    t = db.scalar(stmt.order_by(TerceroMaestro.id.asc()).limit(1))
    if t is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="tercero_no_encontrado",
            message=f"No existe un tercero activo con identificación '{numero_identificacion}'.",
        )
    return _hydrate_tercero(db, t)


def create_tercero(
    db: Session,
    claims: TokenClaimsResponse,
    payload: CrearTerceroRequest,
) -> TerceroResponse:
    rol_ids = _resolve_rol_ids(db, payload.rol_ids, payload.rol_codigos)

    if claims.is_only_terceros_cliente:
        cliente_rol_id = _get_cliente_rol_id(db)
        if len(rol_ids) != 1 or rol_ids[0] != cliente_rol_id:
            raise APIError(
                status_code=status.HTTP_403_FORBIDDEN,
                code="solo_rol_cliente",
                message="El rol Gestor de ventas únicamente puede crear clientes o asignar el rol CLIENTE a terceros existentes.",
            )

    tipo_id = payload.tipo_identificacion.strip().upper()
    num_id = payload.numero_identificacion.strip()

    dup = db.scalar(
        select(TerceroMaestro.id).where(
            TerceroMaestro.empresa_id == claims.empresa_id,
            func.upper(TerceroMaestro.tipo_identificacion) == tipo_id,
            func.lower(TerceroMaestro.numero_identificacion) == num_id.lower(),
            TerceroMaestro.deleted_at.is_(None),
        )
    )
    if dup is not None:
        raise APIError(
            status_code=status.HTTP_409_CONFLICT,
            code="identificacion_duplicada",
            message="Ya existe un tercero activo con ese tipo y número de identificación en la empresa.",
        )

    now = datetime.now(UTC)
    t = TerceroMaestro(
        empresa_id=claims.empresa_id,
        tipo_identificacion=tipo_id,
        numero_identificacion=num_id,
        razon_social=payload.razon_social.strip(),
        pais_id=payload.pais_id,
        naturaleza_juridica=payload.naturaleza_juridica.strip().upper(),
        email=(payload.email or "").strip() or None,
        telefono=(payload.telefono or "").strip() or None,
        direccion=(payload.direccion or "").strip() or None,
        activo=payload.activo,
        created_at=now,
        updated_at=now,
    )
    db.add(t)
    db.flush()

    for rid in rol_ids:
        db.add(TerceroEmpresaRol(tercero_id=t.id, rol_id=rid, created_at=now))

    db.commit()
    return _hydrate_tercero(db, t)


def update_tercero(
    db: Session,
    claims: TokenClaimsResponse,
    tercero_id: int,
    payload: ActualizarTerceroRequest,
) -> TerceroResponse:
    t = db.scalar(
        select(TerceroMaestro).where(
            TerceroMaestro.empresa_id == claims.empresa_id,
            TerceroMaestro.id == tercero_id,
            TerceroMaestro.deleted_at.is_(None),
        )
    )
    if t is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="tercero_no_encontrado",
            message="El tercero solicitado no existe.",
        )

    new_tipo = payload.tipo_identificacion.strip().upper() if payload.tipo_identificacion else t.tipo_identificacion
    new_num = payload.numero_identificacion.strip() if payload.numero_identificacion else t.numero_identificacion

    if new_tipo != t.tipo_identificacion or new_num.lower() != t.numero_identificacion.lower():
        dup = db.scalar(
            select(TerceroMaestro.id).where(
                TerceroMaestro.empresa_id == claims.empresa_id,
                TerceroMaestro.id != t.id,
                func.upper(TerceroMaestro.tipo_identificacion) == new_tipo,
                func.lower(TerceroMaestro.numero_identificacion) == new_num.lower(),
                TerceroMaestro.deleted_at.is_(None),
            )
        )
        if dup is not None:
            raise APIError(
                status_code=status.HTTP_409_CONFLICT,
                code="identificacion_duplicada",
                message="Ya existe otro tercero activo con ese tipo y número de identificación en la empresa.",
            )

    new_rol_ids: list[int] | None = None
    if payload.rol_ids is not None or payload.rol_codigos is not None:
        new_rol_ids = _resolve_rol_ids(db, payload.rol_ids, payload.rol_codigos)
        if claims.is_only_terceros_cliente:
            cliente_rol_id = _get_cliente_rol_id(db)
            current_ids = set(
                db.scalars(
                    select(TerceroEmpresaRol.rol_id).where(TerceroEmpresaRol.tercero_id == t.id)
                ).all()
            )
            requested_set = set(new_rol_ids)
            added = requested_set - current_ids
            removed = current_ids - requested_set
            if removed or (added - {cliente_rol_id}):
                raise APIError(
                    status_code=status.HTTP_403_FORBIDDEN,
                    code="solo_rol_cliente",
                    message="El rol Gestor de ventas únicamente puede crear clientes o asignar el rol CLIENTE a terceros existentes.",
                )

    t.tipo_identificacion = new_tipo
    t.numero_identificacion = new_num
    if payload.razon_social is not None:
        t.razon_social = payload.razon_social.strip()
    if payload.limpiar_pais:
        t.pais_id = None
    elif payload.pais_id is not None:
        t.pais_id = payload.pais_id
    if payload.naturaleza_juridica is not None:
        t.naturaleza_juridica = payload.naturaleza_juridica.strip().upper()
    if payload.email is not None:
        t.email = payload.email.strip() or None
    if payload.telefono is not None:
        t.telefono = payload.telefono.strip() or None
    if payload.direccion is not None:
        t.direccion = payload.direccion.strip() or None
    if payload.activo is not None:
        t.activo = payload.activo

    now = datetime.now(UTC)
    t.updated_at = now

    if new_rol_ids is not None:
        db.execute(delete(TerceroEmpresaRol).where(TerceroEmpresaRol.tercero_id == t.id))
        for rid in new_rol_ids:
            db.add(TerceroEmpresaRol(tercero_id=t.id, rol_id=rid, created_at=now))

    db.commit()
    return _hydrate_tercero(db, t)


def delete_tercero(db: Session, claims: TokenClaimsResponse, tercero_id: int) -> None:
    t = db.scalar(
        select(TerceroMaestro).where(
            TerceroMaestro.empresa_id == claims.empresa_id,
            TerceroMaestro.id == tercero_id,
            TerceroMaestro.deleted_at.is_(None),
        )
    )
    if t is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="tercero_no_encontrado",
            message="El tercero solicitado no existe.",
        )
    now = datetime.now(UTC)
    t.deleted_at = now
    t.updated_at = now
    db.commit()
