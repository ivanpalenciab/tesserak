"""Contexto de autenticación por petición/sesión y guards RBAC para herramientas MCP."""

from __future__ import annotations

from collections.abc import Callable
from contextvars import ContextVar, Token

from tesserak_mcp.auth.claims import Claims
from tesserak_mcp.auth.service import AuthService
from tesserak_mcp.errors import (
    ERR_MODULO_INACTIVO,
    ERR_NO_AUTENTICADO,
    ERR_PERMISO_ASESOR_COMERCIAL,
    ERR_PERMISO_DENEGADO,
    ERR_PERMISO_GESTOR_VENTAS,
    ERR_SOLO_ADMIN_O_SUCURSAL,
    ERR_SOLO_ADMINISTRADOR,
    ERR_SUCURSAL_NO_AUTORIZADA,
)

# Claims autenticados para la petición HTTP actual (aislados por corrutina/request)
_current_claims: ContextVar[Claims | None] = ContextVar("tesserak_auth_claims", default=None)


class SessionTokenStore:
    """Almacena el token JWT activo en modo stdio (cliente local de sesión única).

    Cada uso vuelve a validar el token y el estado activo de usuario/empresa en BD.
    """

    def __init__(self, initial_token: str | None = None) -> None:
        self._token: str | None = (initial_token or "").strip() or None

    def set_token(self, token: str) -> None:
        cleaned = token.strip()
        self._token = cleaned or None

    def get_token(self) -> str | None:
        return self._token

    def clear(self) -> None:
        self._token = None


def set_request_claims(claims: Claims | None) -> Token[Claims | None]:
    """Asocia los claims autenticados al contexto de la petición actual."""
    return _current_claims.set(claims)


def reset_request_claims(token: Token[Claims | None]) -> None:
    """Restaura el ContextVar de claims al finalizar la petición."""
    _current_claims.reset(token)


def get_request_claims() -> Claims | None:
    """Obtiene los claims inyectados por el middleware HTTP si existen."""
    return _current_claims.get()


def resolve_current_claims(
    auth_service: AuthService,
    session_store: SessionTokenStore | None = None,
    *,
    access_token: str | None = None,
) -> Claims:
    """Resuelve y valida los claims del usuario actual para cualquier herramienta MCP.

    Orden de resolución:
    1. Contexto HTTP autenticado por Bearer middleware (si ya fue validado en la petición).
    2. `access_token` explícito pasado al invocador (si se provee).
    3. `SessionTokenStore` (modo stdio: precargado por `MCP_ACCESS_TOKEN` o tras `auth_login`).

    Siempre garantiza verificación de firma, expiración y estado activo en BD.
    """
    claims = get_request_claims()
    if claims is not None:
        return claims

    if access_token and access_token.strip():
        return auth_service.authenticate_token(access_token)

    if session_store is not None:
        session_token = session_store.get_token()
        if session_token:
            return auth_service.authenticate_token(session_token)

    raise ERR_NO_AUTENTICADO


def require_admin(claims: Claims) -> None:
    """Exige rol ADMINISTRADOR (paridad con auth.RequireAdmin)."""
    if not claims.is_admin():
        raise ERR_SOLO_ADMINISTRADOR


def require_admin_or_branch_admin(claims: Claims) -> None:
    """Exige rol ADMINISTRADOR o ADMINISTRADOR_SUCURSAL."""
    if not claims.can_manage_users():
        raise ERR_SOLO_ADMIN_O_SUCURSAL


def require_permission(claims: Claims, check: Callable[[Claims], bool]) -> None:
    """Verifica una capacidad aditiva sobre Claims (paridad con auth.RequirePermission)."""
    if not check(claims):
        raise ERR_PERMISO_DENEGADO


def reject_gestor_ventas(claims: Claims) -> None:
    """Bloquea usuarios restringidos al rol GESTOR_VENTAS."""
    if claims.is_only_gestor_ventas():
        raise ERR_PERMISO_GESTOR_VENTAS


def reject_asesor_comercial(claims: Claims) -> None:
    """Bloquea usuarios restringidos al rol ASESOR_COMERCIAL."""
    if claims.is_only_asesor_comercial():
        raise ERR_PERMISO_ASESOR_COMERCIAL


def require_sucursal(claims: Claims, sucursal_id: int) -> None:
    """Valida que el usuario tenga permiso para operar sobre la sucursal indicada."""
    if not claims.has_sucursal(sucursal_id):
        raise ERR_SUCURSAL_NO_AUTORIZADA


def require_module(auth_service: AuthService, claims: Claims, module_code: str) -> None:
    """Valida que la empresa del usuario tenga activo el módulo funcional solicitado."""
    active_modules = auth_service.get_active_modules(claims.empresa_id)
    target = module_code.casefold()
    if not any(m.casefold() == target for m in active_modules):
        raise ERR_MODULO_INACTIVO
