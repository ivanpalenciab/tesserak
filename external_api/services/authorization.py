"""Capa de autorización de Tesserak External API.

Replica las reglas de autorización de la API interna (`backend/internal/auth`):
- Validación en tiempo real de empresa y usuario activos por petición.
- Modelo aditivo de roles de sistema (`ADMINISTRADOR`, `ADMINISTRADOR_SUCURSAL`,
  `GESTOR_VENTAS`, `ASESOR_COMERCIAL`, `GESTOR_COMPRAS`, `USUARIO`).
- Dependencias FastAPI reutilizables para roles, capacidades, sucursales y módulos.
- Aislamiento multi-empresa (`empresa_id`) y por sucursal (`sucursal_ids`) con política fail-closed.
"""

from collections.abc import Callable, Iterable

from fastapi import Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from config.db import get_db
from models.auth import Empresa, Modulo, ModuloEmpresa, Usuario
from schemas.auth import (
    AlcanceSucursales,
    PermisosDetalle,
    PermisosEfectivosResponse,
    TokenClaimsResponse,
)
from services.auth_service import _load_modulos_activos
from services.exceptions import APIError
from services.security import get_current_token_claims

PermissionCheck = Callable[[TokenClaimsResponse], bool]


# =====================================================================
# Validación de sesión activa en tiempo real (paridad con validateActiveSession)
# =====================================================================


def validate_active_session(db: Session, claims: TokenClaimsResponse) -> None:
    """Verifica en BD que la empresa y el usuario sigan activos y no eliminados.

    Si una empresa se suspende o un usuario se desactiva/elimina después de emitir el JWT,
    sus solicitudes son rechazadas inmediatamente con HTTP 403.
    """
    row = db.execute(
        select(
            Empresa.activo.label("empresa_activa"),
            Usuario.activo.label("usuario_activo"),
        )
        .join(Usuario, Usuario.empresa_id == Empresa.id)
        .where(
            Empresa.id == claims.empresa_id,
            Empresa.deleted_at.is_(None),
            Usuario.id == claims.usuario_id,
            Usuario.deleted_at.is_(None),
        )
        .limit(1)
    ).first()

    if row is None or not row.empresa_activa:
        raise APIError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="empresa_inactiva",
            message="La empresa asociada al usuario se encuentra suspendida o inactiva.",
        )

    if not row.usuario_activo:
        raise APIError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="usuario_inactivo",
            message="El usuario se encuentra inactivo. Comunícate con el administrador de tu empresa.",
        )


def get_current_user(
    claims: TokenClaimsResponse = Depends(get_current_token_claims),
    db: Session = Depends(get_db),
) -> TokenClaimsResponse:
    """Dependencia principal de autenticación + sesión activa en tiempo real.

    Valida el JWT Bearer y comprueba en PostgreSQL que tanto la empresa como el usuario
    permanezcan activos y sin eliminación lógica.
    """
    validate_active_session(db=db, claims=claims)
    return claims


# =====================================================================
# Dependencias de autorización por roles y capacidades (paridad con middleware.go)
# =====================================================================


def require_admin() -> Callable[..., TokenClaimsResponse]:
    """Exige que el usuario autenticado posea el rol de sistema ADMINISTRADOR."""

    def _dependency(claims: TokenClaimsResponse = Depends(get_current_user)) -> TokenClaimsResponse:
        if not claims.is_admin:
            raise APIError(
                status_code=status.HTTP_403_FORBIDDEN,
                code="solo_administrador",
                message="Esta acción requiere el rol de sistema ADMINISTRADOR.",
            )
        return claims

    return _dependency


def require_admin_or_branch_admin() -> Callable[..., TokenClaimsResponse]:
    """Exige rol ADMINISTRADOR o ADMINISTRADOR_SUCURSAL."""

    def _dependency(claims: TokenClaimsResponse = Depends(get_current_user)) -> TokenClaimsResponse:
        if not claims.can_manage_users:
            raise APIError(
                status_code=status.HTTP_403_FORBIDDEN,
                code="permiso_denegado",
                message="Esta acción requiere rol ADMINISTRADOR o ADMINISTRADOR_SUCURSAL.",
            )
        return claims

    return _dependency


def require_roles(*role_codes: str) -> Callable[..., TokenClaimsResponse]:
    """Exige que el usuario posea al menos uno de los roles indicados (unión aditiva)."""
    normalized_roles = [r.strip().upper() for r in role_codes if r.strip()]

    def _dependency(claims: TokenClaimsResponse = Depends(get_current_user)) -> TokenClaimsResponse:
        if not any(claims.has_role(code) for code in normalized_roles):
            raise APIError(
                status_code=status.HTTP_403_FORBIDDEN,
                code="permiso_denegado",
                message="No tiene permisos para realizar esta acción con sus roles actuales.",
            )
        return claims

    return _dependency


def require_permission(
    check: PermissionCheck,
    *,
    code: str = "permiso_denegado",
    message: str = "No tiene permisos para realizar esta acción con sus roles actuales.",
) -> Callable[..., TokenClaimsResponse]:
    """Verifica una capacidad aditiva sobre los claims del usuario autenticado."""

    def _dependency(claims: TokenClaimsResponse = Depends(get_current_user)) -> TokenClaimsResponse:
        if not check(claims):
            raise APIError(
                status_code=status.HTTP_403_FORBIDDEN,
                code=code,
                message=message,
            )
        return claims

    return _dependency


def reject_gestor_ventas() -> Callable[..., TokenClaimsResponse]:
    """Impide que un usuario restringido al rol GESTOR_VENTAS ejecute la ruta."""
    return require_permission(
        lambda c: not c.is_only_gestor_ventas,
        code="permiso_denegado",
        message="El rol Gestor de ventas no tiene permisos para realizar esta acción.",
    )


def reject_asesor_comercial() -> Callable[..., TokenClaimsResponse]:
    """Impide que un usuario restringido al rol ASESOR_COMERCIAL ejecute la ruta."""
    return require_permission(
        lambda c: not c.is_only_asesor_comercial,
        code="permiso_denegado",
        message="El rol Asesor comercial no tiene permisos para realizar esta acción.",
    )


# Dependencias nombradas listas para usar en routers de módulos de negocio
require_crm_access = require_permission(lambda c: c.can_access_crm)
require_ventas_access = require_permission(lambda c: c.can_access_ventas)
require_ventas_delete = require_permission(lambda c: c.can_delete_ventas)
require_compras_access = require_permission(lambda c: c.can_access_compras)
require_compras_delete = require_permission(lambda c: c.can_delete_compras)
require_terceros_cliente = require_permission(lambda c: c.can_manage_terceros_cliente)
require_terceros_full = require_permission(lambda c: c.can_manage_terceros_full)
require_operacion_write = require_permission(lambda c: c.can_manage_operacion)


# =====================================================================
# Validación de módulos contratados por empresa (modulo_empresa)
# =====================================================================


def require_module(codigo_modulo: str) -> Callable[..., TokenClaimsResponse]:
    """Exige que la empresa del usuario tenga contratado y activo el módulo indicado."""
    target_code = codigo_modulo.strip().upper()

    def _dependency(
        claims: TokenClaimsResponse = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> TokenClaimsResponse:
        activo = db.scalar(
            select(ModuloEmpresa.activo)
            .join(Modulo, Modulo.id == ModuloEmpresa.modulo_id)
            .where(
                ModuloEmpresa.empresa_id == claims.empresa_id,
                ModuloEmpresa.activo.is_(True),
                Modulo.activo.is_(True),
                func.upper(Modulo.codigo) == target_code,
            )
            .limit(1)
        )
        if not activo:
            raise APIError(
                status_code=status.HTTP_403_FORBIDDEN,
                code="modulo_no_activo",
                message=f"El módulo '{target_code}' no se encuentra activo para su empresa.",
            )
        return claims

    return _dependency


# =====================================================================
# Aislamiento Multi-Empresa (Tenant) y por Sucursal
# =====================================================================


def assert_empresa_access(claims: TokenClaimsResponse, empresa_id: int) -> None:
    """Garantiza aislamiento multi-tenant estricto por `empresa_id`."""
    if empresa_id != claims.empresa_id:
        raise APIError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="empresa_no_autorizada",
            message="No tiene permisos para operar sobre recursos de otra empresa.",
        )


def assert_sucursal_access(claims: TokenClaimsResponse, sucursal_id: int) -> None:
    """Verifica que el usuario pueda operar sobre la sucursal indicada."""
    if not claims.has_sucursal(sucursal_id):
        raise APIError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="sucursal_no_autorizada",
            message="No tiene permisos para operar sobre una o más de las sucursales indicadas.",
        )


def assert_sucursales_access(claims: TokenClaimsResponse, sucursal_ids: Iterable[int]) -> None:
    """Verifica que el usuario pueda operar sobre todas las sucursales indicadas."""
    for sucursal_id in sucursal_ids:
        assert_sucursal_access(claims, sucursal_id)


def resolve_target_sucursal(
    claims: TokenClaimsResponse,
    requested_sucursal_id: int | None,
) -> int:
    """Resuelve la sucursal objetivo (explícita o principal del token) y valida autorización."""
    target = requested_sucursal_id if requested_sucursal_id is not None else claims.sucursal_id
    if target is None or target <= 0 or not claims.has_sucursal(target):
        raise APIError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="sucursal_no_autorizada",
            message="No tiene permisos para operar sobre una o más de las sucursales indicadas.",
        )
    return target


def require_sucursal_query(param_name: str = "sucursal_id") -> Callable[..., TokenClaimsResponse]:
    """Dependencia opcional para validar un parámetro query `sucursal_id` si viene informado."""

    def _dependency(
        sucursal_id: int | None = Query(default=None, alias=param_name, ge=1),
        claims: TokenClaimsResponse = Depends(get_current_user),
    ) -> TokenClaimsResponse:
        if sucursal_id is not None:
            assert_sucursal_access(claims, sucursal_id)
        return claims

    return _dependency


# =====================================================================
# Introspección de permisos efectivos
# =====================================================================


def build_effective_permissions(
    claims: TokenClaimsResponse,
    db: Session,
) -> PermisosEfectivosResponse:
    """Construye la matriz completa de autorización efectiva para el token autenticado."""
    modulos_activos = _load_modulos_activos(db, claims.empresa_id)
    return PermisosEfectivosResponse(
        usuario_id=claims.usuario_id,
        empresa_id=claims.empresa_id,
        roles=list(claims.roles),
        modulos_activos=modulos_activos,
        sucursales=AlcanceSucursales(
            acceso_todas_sucursales=claims.is_admin,
            sucursal_principal_id=claims.sucursal_id,
            sucursal_ids_autorizadas=list(claims.sucursal_ids),
        ),
        permisos=PermisosDetalle(
            es_administrador=claims.is_admin,
            es_admin_sucursal=claims.is_admin_sucursal,
            es_gestor_ventas=claims.is_gestor_ventas,
            es_asesor_comercial=claims.is_asesor_comercial,
            es_gestor_compras=claims.is_gestor_compras,
            puede_gestionar_usuarios=claims.can_manage_users,
            acceso_operativo_completo=claims.has_full_operational_access,
            puede_acceder_crm=claims.can_access_crm,
            puede_acceder_ventas=claims.can_access_ventas,
            puede_eliminar_ventas=claims.can_delete_ventas,
            puede_acceder_compras=claims.can_access_compras,
            puede_eliminar_compras=claims.can_delete_compras,
            puede_gestionar_terceros_completo=claims.can_manage_terceros_full,
            puede_gestionar_terceros_cliente=claims.can_manage_terceros_cliente,
            solo_terceros_cliente=claims.is_only_terceros_cliente,
            puede_gestionar_operacion=claims.can_manage_operacion,
            puede_administrar_consecutivos=claims.is_admin,
            puede_administrar_lealtad=claims.is_admin,
            puede_administrar_sucursales=claims.is_admin,
        ),
    )
