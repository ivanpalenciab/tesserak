import hmac
from datetime import UTC, datetime

from fastapi import status
from sqlalchemy import and_, case, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from config.settings import Settings, get_settings
from models.auth import (
    Empresa,
    Modulo,
    ModuloEmpresa,
    RolSistema,
    Sucursal,
    Usuario,
    UsuarioRol,
    UsuarioSucursal,
)
from schemas.auth import TokenRequest, TokenResponse, UsuarioTokenInfo
from services.exceptions import APIError
from services.security import create_access_token

ROL_ADMINISTRADOR = "ADMINISTRADOR"


def _matches_identifier(provided: str, nombre_usuario: str, email: str) -> bool:
    """Compara el usuario ingresado contra nombre_usuario o email en tiempo constante."""
    normalized = provided.strip().lower()
    matches_username = hmac.compare_digest(normalized, nombre_usuario.strip().lower())
    matches_email = hmac.compare_digest(normalized, email.strip().lower())
    return matches_username or matches_email


def _load_roles(db: Session, usuario_id: int) -> list[str]:
    stmt = (
        select(RolSistema.codigo)
        .join(UsuarioRol, UsuarioRol.rol_id == RolSistema.id)
        .where(
            UsuarioRol.usuario_id == usuario_id,
            RolSistema.activo.is_(True),
        )
        .order_by(RolSistema.id.asc())
    )
    return list(db.scalars(stmt).all())


def _load_sucursal_ids(db: Session, usuario_id: int, empresa_id: int, es_admin: bool) -> list[int]:
    if es_admin:
        es_principal_col = case(
            (UsuarioSucursal.es_principal.is_(True), 1),
            else_=0,
        )
        stmt = (
            select(Sucursal.id)
            .outerjoin(
                UsuarioSucursal,
                and_(
                    UsuarioSucursal.sucursal_id == Sucursal.id,
                    UsuarioSucursal.usuario_id == usuario_id,
                ),
            )
            .where(
                Sucursal.empresa_id == empresa_id,
                Sucursal.activo.is_(True),
                Sucursal.deleted_at.is_(None),
            )
            .order_by(es_principal_col.desc(), Sucursal.id.asc())
        )
        return list(db.scalars(stmt).all())

    stmt = (
        select(UsuarioSucursal.sucursal_id)
        .join(Sucursal, Sucursal.id == UsuarioSucursal.sucursal_id)
        .where(
            UsuarioSucursal.usuario_id == usuario_id,
            Sucursal.empresa_id == empresa_id,
            Sucursal.activo.is_(True),
            Sucursal.deleted_at.is_(None),
        )
        .order_by(UsuarioSucursal.es_principal.desc(), UsuarioSucursal.sucursal_id.asc())
    )
    return list(db.scalars(stmt).all())


def _load_modulos_activos(db: Session, empresa_id: int) -> list[str]:
    """Consulta los módulos contratados activos de la empresa de forma segura."""
    try:
        with db.begin_nested():
            stmt = (
                select(Modulo.codigo)
                .join(ModuloEmpresa, ModuloEmpresa.modulo_id == Modulo.id)
                .where(
                    ModuloEmpresa.empresa_id == empresa_id,
                    ModuloEmpresa.activo.is_(True),
                    Modulo.activo.is_(True),
                )
                .order_by(Modulo.orden.asc(), Modulo.id.asc())
            )
            return list(db.scalars(stmt).all())
    except SQLAlchemyError:
        return []


def authenticate_with_key(
    db: Session,
    payload: TokenRequest,
    settings: Settings | None = None,
) -> TokenResponse:
    """Autentica un cliente externo usando `usuario` + `key` (UUID v4) y emite un Access Token JWT."""
    usuario = db.scalar(
        select(Usuario).where(
            Usuario.key == payload.key,
            Usuario.deleted_at.is_(None),
        )
    )

    if usuario is None or not _matches_identifier(
        payload.usuario, usuario.nombre_usuario, usuario.email
    ):
        raise APIError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="credenciales_invalidas",
            message="El usuario o la key proporcionados no son válidos.",
        )

    if not usuario.activo:
        raise APIError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="usuario_inactivo",
            message="El usuario se encuentra inactivo. Comunícate con el administrador de tu empresa.",
        )

    empresa = db.scalar(
        select(Empresa).where(
            Empresa.id == usuario.empresa_id,
            Empresa.deleted_at.is_(None),
        )
    )
    if empresa is None or not empresa.activo:
        raise APIError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="empresa_inactiva",
            message="La empresa asociada al usuario se encuentra suspendida o inactiva.",
        )

    roles = _load_roles(db, usuario.id)
    es_admin = any(rol.upper() == ROL_ADMINISTRADOR for rol in roles)
    sucursal_ids = _load_sucursal_ids(db, usuario.id, usuario.empresa_id, es_admin)
    sucursal_principal = sucursal_ids[0] if sucursal_ids else None
    modulos_activos = _load_modulos_activos(db, usuario.empresa_id)

    # Registrar último acceso de forma no bloqueante
    try:
        usuario.ultimo_login_at = datetime.now(UTC)
        db.commit()
    except SQLAlchemyError:
        db.rollback()

    access_token, expires_in, expires_at = create_access_token(
        usuario_id=usuario.id,
        empresa_id=usuario.empresa_id,
        sucursal_id=sucursal_principal,
        sucursal_ids=sucursal_ids,
        roles=roles,
        modulos_activos=modulos_activos,
        nombre_usuario=usuario.nombre_usuario,
        email=usuario.email,
        settings=settings or get_settings(),
    )

    return TokenResponse(
        access_token=access_token,
        token_type="Bearer",
        expires_in=expires_in,
        expires_at=expires_at,
        usuario=UsuarioTokenInfo(
            id=usuario.id,
            empresa_id=usuario.empresa_id,
            empresa_nombre=empresa.nombre_legal,
            sucursal_id=sucursal_principal,
            sucursal_ids=sucursal_ids,
            roles=roles,
            modulos_activos=modulos_activos,
            nombre_usuario=usuario.nombre_usuario,
            nombres=usuario.nombres,
            apellidos=usuario.apellidos,
            email=usuario.email,
        ),
    )
