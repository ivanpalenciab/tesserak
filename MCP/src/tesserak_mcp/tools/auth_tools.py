"""Herramientas MCP de autenticación (login, perfil/permisos actuales y cierre de sesión)."""

from __future__ import annotations

from typing import Any

import anyio
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from tesserak_mcp.auth.context import (
    SessionTokenStore,
    get_request_claims,
    resolve_current_claims,
)
from tesserak_mcp.auth.service import AuthService, LoginRequest
from tesserak_mcp.errors import AppError


def register_auth_tools(
    mcp: MCPServer,
    auth_service: AuthService,
    session_store: SessionTokenStore | None = None,
) -> None:
    """Registra las herramientas de autenticación y verificación de sesión en MCPServer."""

    @mcp.tool(
        name="auth_login",
        title="Iniciar sesión en Tesserak",
        description=(
            "Autentica un usuario de empresa con correo o nombre de usuario y contraseña "
            "(opcionalmente identificador_fiscal si el usuario existe en varias empresas), "
            "aplicando las mismas reglas que el backend Go. Devuelve el JWT HS256 y los datos "
            "del usuario, roles, sucursales y módulos activos. En modo stdio guarda la sesión."
        ),
    )
    async def auth_login(
        identificador: str,
        password: str,
        identificador_fiscal: str | None = None,
    ) -> dict[str, Any]:
        req = LoginRequest(
            identificador=identificador,
            password=password,
            identificador_fiscal=identificador_fiscal,
        )
        try:
            resp = await anyio.to_thread.run_sync(auth_service.login, req)
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

        # Solo persistir en sesión local cuando estamos en modo stdio (sin contexto HTTP)
        if session_store is not None and get_request_claims() is None:
            session_store.set_token(resp.access_token)

        return resp.to_dict()

    @mcp.tool(
        name="auth_whoami",
        title="Consultar sesión y permisos actuales",
        description=(
            "Devuelve la información del usuario autenticado actualmente, su empresa, "
            "sucursales autorizadas, roles de sistema, matriz de permisos RBAC y módulos activos."
        ),
    )
    async def auth_whoami() -> dict[str, Any]:
        try:
            claims = await anyio.to_thread.run_sync(
                resolve_current_claims,
                auth_service,
                session_store,
            )
            return await anyio.to_thread.run_sync(auth_service.get_user_summary, claims)
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="auth_logout",
        title="Cerrar sesión MCP local",
        description=(
            "Limpia el token de la sesión activa en modo stdio. En modo Streamable HTTP "
            "la autenticación es sin estado mediante el header Authorization: Bearer <jwt>."
        ),
    )
    async def auth_logout() -> dict[str, Any]:
        if session_store is not None and get_request_claims() is None:
            session_store.clear()
            return {
                "ok": True,
                "message": "Sesión local MCP cerrada correctamente.",
            }
        return {
            "ok": True,
            "message": (
                "El transporte HTTP usa autenticación sin estado por header "
                "Authorization: Bearer <jwt>; descarta el token en el cliente."
            ),
        }
