"""Herramientas MCP de Listas de Precios y Detalles (por defecto solo lectura)."""

from __future__ import annotations

from typing import Any

import anyio
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from tesserak_mcp.auth.claims import Claims
from tesserak_mcp.auth.context import (
    SessionTokenStore,
    require_permission,
    resolve_current_claims,
)
from tesserak_mcp.auth.service import AuthService
from tesserak_mcp.errors import AppError
from tesserak_mcp.precios.service import PreciosService


def register_precios_tools(
    mcp: MCPServer,
    auth_service: AuthService,
    precios_service: PreciosService,
    session_store: SessionTokenStore | None = None,
    *,
    enable_write_tools: bool = False,
) -> None:
    """Registra herramientas MCP de Precios (lectura siempre; escritura según enable_write_tools)."""

    async def _require_claims() -> Claims:
        return await anyio.to_thread.run_sync(resolve_current_claims, auth_service, session_store)

    def write_tool(*args: Any, **kwargs: Any):
        if not enable_write_tools:
            return lambda fn: fn
        return mcp.tool(*args, **kwargs)

    # ---- LECTURA (siempre habilitadas) ----

    @mcp.tool(
        name="precios_listas_listar",
        title="Listar listas de precios",
        description=(
            "Lista las listas de precios de la empresa con filtros por tipo_lista "
            "(GENERAL, MAYORISTA, MINORISTA, ESPECIAL), moneda, estado y búsqueda libre."
        ),
    )
    async def precios_listas_listar(
        tipo_lista: str = "",
        moneda_id: int = 0,
        estado: bool | None = None,
        q: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            return await anyio.to_thread.run_sync(
                lambda: precios_service.listar_listas(
                    claims.empresa_id,
                    tipo_lista=tipo_lista,
                    moneda_id=moneda_id,
                    estado=estado,
                    q=q,
                    page=page,
                    page_size=page_size,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="precios_listas_obtener",
        title="Obtener lista de precios por ID",
        description="Obtiene el detalle de una lista de precios incluyendo moneda y vigencias.",
    )
    async def precios_listas_obtener(lista_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            return await anyio.to_thread.run_sync(
                precios_service.obtener_lista, claims.empresa_id, lista_id
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="precios_detalles_listar",
        title="Listar detalles de una lista de precios",
        description=(
            "Lista los precios configurados por artículo, unidad de medida y cantidad mínima "
            "dentro de una lista de precios."
        ),
    )
    async def precios_detalles_listar(
        lista_id: int,
        articulo_id: int = 0,
        unidad_medida_id: int = 0,
        q: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            return await anyio.to_thread.run_sync(
                lambda: precios_service.listar_detalles(
                    claims.empresa_id,
                    lista_id,
                    articulo_id=articulo_id,
                    unidad_medida_id=unidad_medida_id,
                    q=q,
                    page=page,
                    page_size=page_size,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="precios_detalles_obtener",
        title="Obtener detalle de precio",
        description="Obtiene un ítem específico de una lista de precios por ID.",
    )
    async def precios_detalles_obtener(lista_id: int, detalle_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            return await anyio.to_thread.run_sync(
                precios_service.obtener_detalle, claims.empresa_id, lista_id, detalle_id
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    # ---- ESCRITURA (habilitadas solo con MCP_ENABLE_WRITE_TOOLS=true) ----

    @write_tool(
        name="precios_listas_crear",
        title="Crear lista de precios",
        description="Crea una lista de precios para la empresa. Requiere can_manage_operacion.",
    )
    async def precios_listas_crear(
        nombre: str,
        moneda_id: int,
        tipo_lista: str,
        vigencia_desde: str,
        vigencia_hasta: str | None = None,
        estado: bool = True,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            return await anyio.to_thread.run_sync(
                lambda: precios_service.crear_lista(
                    claims.empresa_id,
                    nombre=nombre,
                    moneda_id=moneda_id,
                    tipo_lista=tipo_lista,
                    vigencia_desde=vigencia_desde,
                    vigencia_hasta=vigencia_hasta,
                    estado=estado,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="precios_listas_actualizar",
        title="Actualizar lista de precios",
        description="Actualiza una lista de precios existente. Requiere can_manage_operacion.",
    )
    async def precios_listas_actualizar(
        lista_id: int,
        nombre: str | None = None,
        moneda_id: int | None = None,
        tipo_lista: str | None = None,
        vigencia_desde: str | None = None,
        vigencia_hasta: str | None = None,
        limpiar_vigencia_hasta: bool = False,
        estado: bool | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            return await anyio.to_thread.run_sync(
                lambda: precios_service.actualizar_lista(
                    claims.empresa_id,
                    lista_id,
                    nombre=nombre,
                    moneda_id=moneda_id,
                    tipo_lista=tipo_lista,
                    vigencia_desde=vigencia_desde,
                    vigencia_hasta=vigencia_hasta,
                    limpiar_vigencia_hasta=limpiar_vigencia_hasta,
                    estado=estado,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="precios_listas_eliminar",
        title="Eliminar lista de precios",
        description="Realiza soft delete de una lista de precios. Requiere can_manage_operacion.",
    )
    async def precios_listas_eliminar(lista_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            await anyio.to_thread.run_sync(
                precios_service.eliminar_lista, claims.empresa_id, lista_id
            )
            return {"ok": True, "lista_id": lista_id}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="precios_detalles_crear",
        title="Agregar precio de artículo a lista",
        description="Crea un detalle de precio dentro de una lista. Requiere can_manage_operacion.",
    )
    async def precios_detalles_crear(
        lista_id: int,
        articulo_id: int,
        precio: float,
        unidad_medida_id: int,
        cantidad_minima: float = 1.0,
        vigencia_desde: str | None = None,
        vigencia_hasta: str | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            return await anyio.to_thread.run_sync(
                lambda: precios_service.crear_detalle(
                    claims.empresa_id,
                    lista_id,
                    articulo_id=articulo_id,
                    precio=precio,
                    unidad_medida_id=unidad_medida_id,
                    cantidad_minima=cantidad_minima,
                    vigencia_desde=vigencia_desde,
                    vigencia_hasta=vigencia_hasta,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="precios_detalles_actualizar",
        title="Actualizar detalle de precio",
        description="Actualiza un ítem de precio en una lista. Requiere can_manage_operacion.",
    )
    async def precios_detalles_actualizar(
        lista_id: int,
        detalle_id: int,
        articulo_id: int | None = None,
        precio: float | None = None,
        unidad_medida_id: int | None = None,
        cantidad_minima: float | None = None,
        vigencia_desde: str | None = None,
        vigencia_hasta: str | None = None,
        limpiar_vigencia_desde: bool = False,
        limpiar_vigencia_hasta: bool = False,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            return await anyio.to_thread.run_sync(
                lambda: precios_service.actualizar_detalle(
                    claims.empresa_id,
                    lista_id,
                    detalle_id,
                    articulo_id=articulo_id,
                    precio=precio,
                    unidad_medida_id=unidad_medida_id,
                    cantidad_minima=cantidad_minima,
                    vigencia_desde=vigencia_desde,
                    vigencia_hasta=vigencia_hasta,
                    limpiar_vigencia_desde=limpiar_vigencia_desde,
                    limpiar_vigencia_hasta=limpiar_vigencia_hasta,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="precios_detalles_eliminar",
        title="Eliminar detalle de precio",
        description="Elimina un detalle de precio de una lista. Requiere can_manage_operacion.",
    )
    async def precios_detalles_eliminar(lista_id: int, detalle_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            await anyio.to_thread.run_sync(
                precios_service.eliminar_detalle, claims.empresa_id, lista_id, detalle_id
            )
            return {"ok": True, "lista_id": lista_id, "detalle_id": detalle_id}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err
