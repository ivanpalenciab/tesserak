"""Herramientas MCP de Empresa, Sucursales y Métodos de Pago (por defecto solo lectura)."""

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
from tesserak_mcp.empresas.service import EmpresasService
from tesserak_mcp.errors import AppError


def register_empresas_tools(
    mcp: MCPServer,
    auth_service: AuthService,
    empresas_service: EmpresasService,
    session_store: SessionTokenStore | None = None,
    *,
    enable_write_tools: bool = False,
) -> None:
    """Registra herramientas MCP de Empresa, Sucursales y Métodos de Pago."""

    async def _require_claims() -> Claims:
        return await anyio.to_thread.run_sync(resolve_current_claims, auth_service, session_store)

    def write_tool(*args: Any, **kwargs: Any):
        if not enable_write_tools:
            return lambda fn: fn
        return mcp.tool(*args, **kwargs)

    # ---- LECTURA (siempre habilitadas) ----

    @mcp.tool(
        name="empresa_obtener",
        title="Obtener datos de la empresa autenticada",
        description="Devuelve la configuración general de la empresa del usuario autenticado (NIT, razón social, dirección, correo).",
    )
    async def empresa_obtener() -> dict[str, Any]:
        try:
            claims = await _require_claims()
            return await anyio.to_thread.run_sync(
                empresas_service.obtener_empresa, claims.empresa_id
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="empresa_sucursales_listar",
        title="Listar sucursales de la empresa",
        description="Lista las sucursales de la empresa (ADMINISTRADOR ve todas; otros roles solo sus sucursales autorizadas).",
    )
    async def empresa_sucursales_listar() -> dict[str, Any]:
        try:
            claims = await _require_claims()
            scope = claims.allowed_sucursal_ids()
            items = await anyio.to_thread.run_sync(
                lambda: empresas_service.listar_sucursales(
                    claims.empresa_id, sucursal_ids_scope=scope
                )
            )
            return {"data": items}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="empresa_metodos_pago_listar",
        title="Listar métodos de pago de la empresa",
        description="Lista los métodos de pago de la empresa autenticada con filtro opcional por estado activo.",
    )
    async def empresa_metodos_pago_listar(activo: bool | None = None) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            items = await anyio.to_thread.run_sync(
                lambda: empresas_service.listar_metodos_pago(claims.empresa_id, activo=activo)
            )
            return {"data": items}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    # ---- ESCRITURA (habilitadas solo con MCP_ENABLE_WRITE_TOOLS=true, requieren ADMINISTRADOR) ----

    @write_tool(
        name="empresa_actualizar",
        title="Actualizar datos de la empresa",
        description="Actualiza los datos generales de la empresa autenticada. Requiere ADMINISTRADOR.",
    )
    async def empresa_actualizar(
        nombre_legal: str | None = None,
        razon_social: str | None = None,
        identificador_fiscal: str | None = None,
        email: str | None = None,
        direccion: str | None = None,
        logo: str | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            return await anyio.to_thread.run_sync(
                lambda: empresas_service.actualizar_empresa(
                    claims.empresa_id,
                    nombre_legal=nombre_legal,
                    razon_social=razon_social,
                    identificador_fiscal=identificador_fiscal,
                    email=email,
                    direccion=direccion,
                    logo=logo,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="empresa_sucursales_crear",
        title="Crear sucursal",
        description="Crea una sucursal y su bodega principal automática BOD-<id>. Requiere ADMINISTRADOR.",
    )
    async def empresa_sucursales_crear(
        nombre: str,
        direccion: str | None = None,
        ciudad_id: int | None = None,
        activo: bool = True,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            return await anyio.to_thread.run_sync(
                lambda: empresas_service.crear_sucursal(
                    claims.empresa_id,
                    nombre=nombre,
                    direccion=direccion,
                    ciudad_id=ciudad_id,
                    activo=activo,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="empresa_sucursales_actualizar",
        title="Actualizar sucursal",
        description="Actualiza los datos de una sucursal de la empresa. Requiere ADMINISTRADOR.",
    )
    async def empresa_sucursales_actualizar(
        sucursal_id: int,
        nombre: str | None = None,
        direccion: str | None = None,
        ciudad_id: int | None = None,
        activo: bool | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            return await anyio.to_thread.run_sync(
                lambda: empresas_service.actualizar_sucursal(
                    claims.empresa_id,
                    sucursal_id,
                    nombre=nombre,
                    direccion=direccion,
                    ciudad_id=ciudad_id,
                    activo=activo,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="empresa_sucursales_eliminar",
        title="Eliminar sucursal",
        description="Realiza soft delete de una sucursal (impide eliminar la última sucursal). Requiere ADMINISTRADOR.",
    )
    async def empresa_sucursales_eliminar(sucursal_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            await anyio.to_thread.run_sync(
                empresas_service.eliminar_sucursal, claims.empresa_id, sucursal_id
            )
            return {"ok": True, "sucursal_id": sucursal_id}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="empresa_metodos_pago_crear",
        title="Crear método de pago",
        description="Crea un método de pago para la empresa. Requiere ADMINISTRADOR.",
    )
    async def empresa_metodos_pago_crear(
        nombre: str,
        descripcion: str | None = None,
        activo: bool = True,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            return await anyio.to_thread.run_sync(
                lambda: empresas_service.crear_metodo_pago(
                    claims.empresa_id,
                    nombre=nombre,
                    descripcion=descripcion,
                    activo=activo,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="empresa_metodos_pago_actualizar",
        title="Actualizar método de pago",
        description="Actualiza un método de pago de la empresa. Requiere ADMINISTRADOR.",
    )
    async def empresa_metodos_pago_actualizar(
        metodo_pago_id: int,
        nombre: str | None = None,
        descripcion: str | None = None,
        activo: bool | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            return await anyio.to_thread.run_sync(
                lambda: empresas_service.actualizar_metodo_pago(
                    claims.empresa_id,
                    metodo_pago_id,
                    nombre=nombre,
                    descripcion=descripcion,
                    activo=activo,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="empresa_metodos_pago_eliminar",
        title="Eliminar método de pago",
        description="Elimina un método de pago no-defecto (Efectivo está protegido). Requiere ADMINISTRADOR.",
    )
    async def empresa_metodos_pago_eliminar(metodo_pago_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            await anyio.to_thread.run_sync(
                empresas_service.eliminar_metodo_pago, claims.empresa_id, metodo_pago_id
            )
            return {"ok": True, "metodo_pago_id": metodo_pago_id}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err
