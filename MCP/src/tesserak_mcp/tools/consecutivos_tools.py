"""Herramientas MCP de Consecutivos (solo ADMINISTRADOR, por defecto solo lectura)."""

from __future__ import annotations

from typing import Any

import anyio
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from tesserak_mcp.auth.claims import Claims
from tesserak_mcp.auth.context import (
    SessionTokenStore,
    require_admin,
    resolve_current_claims,
)
from tesserak_mcp.auth.service import AuthService
from tesserak_mcp.consecutivos.service import ConsecutivosService
from tesserak_mcp.errors import AppError


def register_consecutivos_tools(
    mcp: MCPServer,
    auth_service: AuthService,
    consecutivos_service: ConsecutivosService,
    session_store: SessionTokenStore | None = None,
    *,
    enable_write_tools: bool = False,
) -> None:
    """Registra herramientas MCP de Consecutivos (requiere ADMINISTRADOR en todas)."""

    async def _require_claims() -> Claims:
        return await anyio.to_thread.run_sync(resolve_current_claims, auth_service, session_store)

    def write_tool(*args: Any, **kwargs: Any):
        if not enable_write_tools:
            return lambda fn: fn
        return mcp.tool(*args, **kwargs)

    # ---- LECTURA (siempre habilitadas, requieren ADMINISTRADOR) ----

    @mcp.tool(
        name="consecutivos_tipos_listar",
        title="Listar tipos de documento",
        description="Lista los tipos de documento configurables (VENTA, COMPRA, INVENTARIO, COTIZACION, etc.). Requiere ADMINISTRADOR.",
    )
    async def consecutivos_tipos_listar() -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            items = await anyio.to_thread.run_sync(consecutivos_service.listar_tipos)
            return {"data": items}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="consecutivos_secuencias_listar",
        title="Listar secuencias de numeración",
        description="Lista las secuencias de consecutivos de la empresa con su vista previa formateada. Requiere ADMINISTRADOR.",
    )
    async def consecutivos_secuencias_listar() -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            items = await anyio.to_thread.run_sync(
                consecutivos_service.listar_secuencias, claims.empresa_id
            )
            return {"data": items}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    # ---- ESCRITURA (habilitadas solo con MCP_ENABLE_WRITE_TOOLS=true, requieren ADMINISTRADOR) ----

    @write_tool(
        name="consecutivos_tipos_crear",
        title="Crear tipo de documento",
        description="Crea un tipo de documento en el catálogo de consecutivos. Requiere ADMINISTRADOR.",
    )
    async def consecutivos_tipos_crear(
        codigo: str,
        nombre: str,
        prefijo_defecto: str,
        descripcion: str | None = None,
        activo: bool = True,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            return await anyio.to_thread.run_sync(
                lambda: consecutivos_service.crear_tipo(
                    codigo=codigo,
                    nombre=nombre,
                    prefijo_defecto=prefijo_defecto,
                    descripcion=descripcion,
                    activo=activo,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="consecutivos_secuencias_crear",
        title="Crear secuencia de numeración",
        description="Configura una secuencia de consecutivos para un tipo de documento en la empresa. Requiere ADMINISTRADOR.",
    )
    async def consecutivos_secuencias_crear(
        tipo_documento_id: int,
        prefijo: str,
        siguiente_numero: int = 1,
        longitud_relleno: int = 6,
        frecuencia_reinicio: str = "NUNCA",
        activo: bool = True,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            return await anyio.to_thread.run_sync(
                lambda: consecutivos_service.crear_secuencia(
                    claims.empresa_id,
                    tipo_documento_id=tipo_documento_id,
                    prefijo=prefijo,
                    siguiente_numero=siguiente_numero,
                    longitud_relleno=longitud_relleno,
                    frecuencia_reinicio=frecuencia_reinicio,
                    activo=activo,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="consecutivos_secuencias_actualizar",
        title="Actualizar secuencia de numeración",
        description="Actualiza prefijo, siguiente número, relleno, frecuencia o estado de una secuencia. Requiere ADMINISTRADOR.",
    )
    async def consecutivos_secuencias_actualizar(
        secuencia_id: int,
        prefijo: str | None = None,
        siguiente_numero: int | None = None,
        longitud_relleno: int | None = None,
        frecuencia_reinicio: str | None = None,
        activo: bool | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            return await anyio.to_thread.run_sync(
                lambda: consecutivos_service.actualizar_secuencia(
                    claims.empresa_id,
                    secuencia_id,
                    prefijo=prefijo,
                    siguiente_numero=siguiente_numero,
                    longitud_relleno=longitud_relleno,
                    frecuencia_reinicio=frecuencia_reinicio,
                    activo=activo,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err
