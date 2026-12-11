"""Herramientas MCP de Usuarios, Roles de Sistema y Perfil (por defecto solo lectura)."""

from __future__ import annotations

from typing import Any

import anyio
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from tesserak_mcp.auth.claims import Claims
from tesserak_mcp.auth.context import (
    SessionTokenStore,
    require_admin_or_branch_admin,
    resolve_current_claims,
)
from tesserak_mcp.auth.service import AuthService
from tesserak_mcp.errors import AppError
from tesserak_mcp.usuarios.service import UsuariosService


def register_usuarios_tools(
    mcp: MCPServer,
    auth_service: AuthService,
    usuarios_service: UsuariosService,
    session_store: SessionTokenStore | None = None,
    *,
    enable_write_tools: bool = False,
) -> None:
    """Registra herramientas MCP de Usuarios (lectura siempre; escritura según enable_write_tools)."""

    async def _require_claims() -> Claims:
        return await anyio.to_thread.run_sync(resolve_current_claims, auth_service, session_store)

    def write_tool(*args: Any, **kwargs: Any):
        if not enable_write_tools:
            return lambda fn: fn
        return mcp.tool(*args, **kwargs)

    # ---- LECTURA (siempre habilitadas) ----

    @mcp.tool(
        name="usuarios_roles_listar",
        title="Listar roles de sistema asignables",
        description="Lista los roles de sistema activos (excluye ADMINISTRADOR si el usuario no es ADMINISTRADOR).",
    )
    async def usuarios_roles_listar() -> dict[str, Any]:
        try:
            claims = await _require_claims()
            items = await anyio.to_thread.run_sync(usuarios_service.listar_roles, claims)
            return {"data": items}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="usuarios_sucursales_listar",
        title="Listar sucursales accesibles del usuario",
        description="Lista las sucursales activas asignables por el usuario autenticado.",
    )
    async def usuarios_sucursales_listar() -> dict[str, Any]:
        try:
            claims = await _require_claims()
            items = await anyio.to_thread.run_sync(
                usuarios_service.listar_sucursales_caller, claims
            )
            return {"data": items}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="usuarios_mi_perfil_obtener",
        title="Obtener perfil del usuario autenticado",
        description="Devuelve los datos, roles y sucursales del propio usuario autenticado.",
    )
    async def usuarios_mi_perfil_obtener() -> dict[str, Any]:
        try:
            claims = await _require_claims()
            return await anyio.to_thread.run_sync(usuarios_service.obtener, claims, claims.sub)
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="usuarios_listar",
        title="Listar usuarios de la empresa",
        description=(
            "Lista usuarios de la empresa con filtros por sucursal, estado y búsqueda libre. "
            "Los no-administradores solo ven usuarios que compartan sus sucursales."
        ),
    )
    async def usuarios_listar(
        sucursal_id: int = 0,
        activo: bool | None = None,
        q: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            return await anyio.to_thread.run_sync(
                lambda: usuarios_service.listar(
                    claims,
                    sucursal_id=sucursal_id,
                    activo=activo,
                    q=q,
                    page=page,
                    page_size=page_size,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="usuarios_obtener",
        title="Obtener usuario por ID",
        description="Obtiene detalle, roles y sucursales de un usuario de la empresa.",
    )
    async def usuarios_obtener(usuario_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            return await anyio.to_thread.run_sync(usuarios_service.obtener, claims, usuario_id)
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    # ---- ESCRITURA (habilitadas solo con MCP_ENABLE_WRITE_TOOLS=true) ----

    @write_tool(
        name="usuarios_mi_perfil_actualizar",
        title="Actualizar mi perfil",
        description="Actualiza los datos personales o la contraseña (validando password_actual) del usuario autenticado.",
    )
    async def usuarios_mi_perfil_actualizar(
        nombre_usuario: str | None = None,
        nombres: str | None = None,
        apellidos: str | None = None,
        email: str | None = None,
        password_actual: str | None = None,
        password_nueva: str | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            return await anyio.to_thread.run_sync(
                lambda: usuarios_service.actualizar_mi_perfil(
                    claims,
                    nombre_usuario=nombre_usuario,
                    nombres=nombres,
                    apellidos=apellidos,
                    email=email,
                    password_actual=password_actual,
                    password_nueva=password_nueva,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="usuarios_crear",
        title="Crear usuario",
        description=(
            "Crea un usuario en la empresa con sus roles y sucursales. "
            "Requiere ADMINISTRADOR o ADMINISTRADOR_SUCURSAL (este último acotado a sus sucursales y sin asignar ADMINISTRADOR)."
        ),
    )
    async def usuarios_crear(
        nombre_usuario: str,
        nombres: str,
        apellidos: str,
        email: str,
        password: str,
        rol_id: int | None = None,
        rol_ids: list[int] | None = None,
        sucursal_id: int | None = None,
        sucursal_ids: list[int] | None = None,
        activo: bool = True,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin_or_branch_admin(claims)
            return await anyio.to_thread.run_sync(
                lambda: usuarios_service.crear(
                    claims,
                    nombre_usuario=nombre_usuario,
                    nombres=nombres,
                    apellidos=apellidos,
                    email=email,
                    password=password,
                    rol_id=rol_id,
                    rol_ids=rol_ids,
                    sucursal_id=sucursal_id,
                    sucursal_ids=sucursal_ids,
                    activo=activo,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="usuarios_actualizar",
        title="Actualizar usuario",
        description="Actualiza datos, roles o sucursales de un usuario. Requiere ADMINISTRADOR o ADMINISTRADOR_SUCURSAL.",
    )
    async def usuarios_actualizar(
        usuario_id: int,
        nombre_usuario: str | None = None,
        nombres: str | None = None,
        apellidos: str | None = None,
        email: str | None = None,
        password: str | None = None,
        activo: bool | None = None,
        rol_id: int | None = None,
        rol_ids: list[int] | None = None,
        sucursal_id: int | None = None,
        sucursal_ids: list[int] | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin_or_branch_admin(claims)
            return await anyio.to_thread.run_sync(
                lambda: usuarios_service.actualizar(
                    claims,
                    usuario_id,
                    nombre_usuario=nombre_usuario,
                    nombres=nombres,
                    apellidos=apellidos,
                    email=email,
                    password=password,
                    activo=activo,
                    rol_id=rol_id,
                    rol_ids=rol_ids,
                    sucursal_id=sucursal_id,
                    sucursal_ids=sucursal_ids,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="usuarios_eliminar",
        title="Eliminar usuario",
        description="Realiza soft delete de un usuario. Requiere ADMINISTRADOR o ADMINISTRADOR_SUCURSAL.",
    )
    async def usuarios_eliminar(usuario_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin_or_branch_admin(claims)
            await anyio.to_thread.run_sync(usuarios_service.eliminar, claims, usuario_id)
            return {"ok": True, "usuario_id": usuario_id}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="usuarios_regenerar_key",
        title="Regenerar key UUID de usuario",
        description="Genera un nuevo UUID v4 en usuarios.key (solo el propio usuario o ADMINISTRADOR).",
    )
    async def usuarios_regenerar_key(usuario_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            return await anyio.to_thread.run_sync(
                usuarios_service.regenerar_key, claims, usuario_id
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err
