"""Módulo de autenticación y autorización de Tesserak MCP."""

from tesserak_mcp.auth.claims import (
    ROL_ADMIN_SUCURSAL,
    ROL_ADMINISTRADOR,
    ROL_ASESOR_COMERCIAL,
    ROL_GESTOR_COMPRAS,
    ROL_GESTOR_VENTAS,
    ROL_USUARIO,
    Claims,
)
from tesserak_mcp.auth.context import (
    SessionTokenStore,
    get_request_claims,
    reject_asesor_comercial,
    reject_gestor_ventas,
    require_admin,
    require_admin_or_branch_admin,
    require_module,
    require_permission,
    require_sucursal,
    reset_request_claims,
    resolve_current_claims,
    set_request_claims,
)
from tesserak_mcp.auth.jwt_codec import (
    TokenExpiredError,
    TokenInvalidError,
    sign_hs256,
    verify_hs256,
)
from tesserak_mcp.auth.service import (
    TOKEN_TTL_SECONDS,
    AuthService,
    LoginRequest,
    LoginResponse,
    UsuarioAutenticado,
)

__all__ = [
    "AuthService",
    "Claims",
    "LoginRequest",
    "LoginResponse",
    "ROL_ADMIN_SUCURSAL",
    "ROL_ADMINISTRADOR",
    "ROL_ASESOR_COMERCIAL",
    "ROL_GESTOR_COMPRAS",
    "ROL_GESTOR_VENTAS",
    "ROL_USUARIO",
    "SessionTokenStore",
    "TOKEN_TTL_SECONDS",
    "TokenExpiredError",
    "TokenInvalidError",
    "UsuarioAutenticado",
    "get_request_claims",
    "reject_asesor_comercial",
    "reject_gestor_ventas",
    "require_admin",
    "require_admin_or_branch_admin",
    "require_module",
    "require_permission",
    "require_sucursal",
    "reset_request_claims",
    "resolve_current_claims",
    "set_request_claims",
    "sign_hs256",
    "verify_hs256",
]
