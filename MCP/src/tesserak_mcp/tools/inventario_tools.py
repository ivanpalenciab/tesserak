"""Herramientas MCP de Inventario (por defecto solo lectura, con aislamiento por sucursal)."""

from __future__ import annotations

from typing import Any

import anyio
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from tesserak_mcp.auth.claims import Claims
from tesserak_mcp.auth.context import (
    SessionTokenStore,
    require_permission,
    require_sucursal,
    resolve_current_claims,
)
from tesserak_mcp.auth.service import AuthService
from tesserak_mcp.errors import AppError
from tesserak_mcp.inventario.service import InventarioService


def register_inventario_tools(
    mcp: MCPServer,
    auth_service: AuthService,
    inventario_service: InventarioService,
    session_store: SessionTokenStore | None = None,
    *,
    enable_write_tools: bool = False,
) -> None:
    """Registra herramientas MCP de Inventario (lectura siempre; escritura según enable_write_tools)."""

    async def _require_claims() -> Claims:
        return await anyio.to_thread.run_sync(resolve_current_claims, auth_service, session_store)

    def write_tool(*args: Any, **kwargs: Any):
        if not enable_write_tools:
            return lambda fn: fn
        return mcp.tool(*args, **kwargs)

    # ---- LECTURA (siempre habilitadas, con aislamiento por sucursal) ----

    @mcp.tool(
        name="inventario_sucursales_listar",
        title="Listar sucursales activas para inventario",
        description=(
            "Lista las sucursales activas de la empresa autorizadas para el usuario autenticado."
        ),
    )
    async def inventario_sucursales_listar() -> dict[str, Any]:
        try:
            claims = await _require_claims()
            scope = claims.allowed_sucursal_ids()
            items = await anyio.to_thread.run_sync(
                lambda: inventario_service.listar_sucursales(
                    claims.empresa_id, sucursal_ids_scope=scope
                )
            )
            return {"data": items}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="inventario_tipos_movimiento_listar",
        title="Listar tipos de movimiento de inventario",
        description="Lista los tipos de movimiento activos (ENTRADA, SALIDA, TRASLADO).",
    )
    async def inventario_tipos_movimiento_listar() -> dict[str, Any]:
        try:
            await _require_claims()
            items = await anyio.to_thread.run_sync(inventario_service.listar_tipos_movimiento)
            return {"data": items}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="inventario_ubicaciones_listar",
        title="Listar ubicaciones (bodegas) de inventario",
        description=(
            "Lista las ubicaciones/bodegas de la empresa filtradas por las sucursales "
            "autorizadas al usuario autenticado."
        ),
    )
    async def inventario_ubicaciones_listar(
        sucursal_id: int = 0,
        activo: bool | None = None,
        q: str = "",
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            if sucursal_id > 0:
                require_sucursal(claims, sucursal_id)
            scope = claims.allowed_sucursal_ids()
            items = await anyio.to_thread.run_sync(
                lambda: inventario_service.listar_ubicaciones(
                    claims.empresa_id,
                    sucursal_id=sucursal_id,
                    activo=activo,
                    q=q,
                    sucursal_ids_scope=scope,
                )
            )
            return {"data": items}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="inventario_ubicaciones_obtener",
        title="Obtener ubicación por ID",
        description="Obtiene el detalle de una ubicación validando acceso a su sucursal.",
    )
    async def inventario_ubicaciones_obtener(ubicacion_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            ubic = await anyio.to_thread.run_sync(
                inventario_service.obtener_ubicacion, claims.empresa_id, ubicacion_id
            )
            require_sucursal(claims, ubic["sucursal_id"])
            return ubic
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="inventario_stock_listar",
        title="Consultar stock por ubicación",
        description=(
            "Consulta existencias y costo promedio ponderado por artículo y ubicación, "
            "limitado a las sucursales autorizadas al usuario."
        ),
    )
    async def inventario_stock_listar(
        ubicacion_id: int = 0,
        articulo_id: int = 0,
        solo_con_stock: bool | None = None,
        q: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            scope = claims.allowed_sucursal_ids()
            return await anyio.to_thread.run_sync(
                lambda: inventario_service.listar_stock(
                    claims.empresa_id,
                    ubicacion_id=ubicacion_id,
                    articulo_id=articulo_id,
                    solo_con_stock=solo_con_stock,
                    q=q,
                    sucursal_ids_scope=scope,
                    page=page,
                    page_size=page_size,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="inventario_movimientos_listar",
        title="Listar movimientos de inventario (Kardex)",
        description=(
            "Lista los documentos de movimiento de inventario (entradas, salidas, traslados) "
            "de las sucursales autorizadas."
        ),
    )
    async def inventario_movimientos_listar(
        tipo_movimiento_id: int = 0,
        ubicacion_id: int = 0,
        articulo_id: int = 0,
        fecha_desde: str = "",
        fecha_hasta: str = "",
        q: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            scope = claims.allowed_sucursal_ids()
            return await anyio.to_thread.run_sync(
                lambda: inventario_service.listar_movimientos(
                    claims.empresa_id,
                    tipo_movimiento_id=tipo_movimiento_id,
                    ubicacion_id=ubicacion_id,
                    articulo_id=articulo_id,
                    fecha_desde=fecha_desde,
                    fecha_hasta=fecha_hasta,
                    q=q,
                    sucursal_ids_scope=scope,
                    page=page,
                    page_size=page_size,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="inventario_movimientos_obtener",
        title="Obtener movimiento de inventario por ID",
        description="Obtiene un documento de inventario con todas sus líneas de detalle.",
    )
    async def inventario_movimientos_obtener(documento_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            doc = await anyio.to_thread.run_sync(
                inventario_service.obtener_movimiento, claims.empresa_id, documento_id
            )
            require_sucursal(claims, doc["sucursal_id"])
            return doc
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    # ---- ESCRITURA (habilitadas solo con MCP_ENABLE_WRITE_TOOLS=true) ----

    @write_tool(
        name="inventario_ubicaciones_crear",
        title="Crear ubicación de inventario",
        description="Crea una ubicación/bodega en una sucursal autorizada. Requiere can_manage_operacion.",
    )
    async def inventario_ubicaciones_crear(
        codigo: str,
        nombre: str,
        sucursal_id: int | None = None,
        descripcion: str | None = None,
        activo: bool = True,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            target_suc = sucursal_id if sucursal_id is not None else claims.sucursal_id
            require_sucursal(claims, target_suc)
            return await anyio.to_thread.run_sync(
                lambda: inventario_service.crear_ubicacion(
                    claims.empresa_id,
                    claims.sucursal_id,
                    codigo=codigo,
                    nombre=nombre,
                    sucursal_id=sucursal_id,
                    descripcion=descripcion,
                    activo=activo,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="inventario_ubicaciones_actualizar",
        title="Actualizar ubicación de inventario",
        description="Actualiza una ubicación existente. Requiere can_manage_operacion y acceso a la sucursal.",
    )
    async def inventario_ubicaciones_actualizar(
        ubicacion_id: int,
        sucursal_id: int | None = None,
        codigo: str | None = None,
        nombre: str | None = None,
        descripcion: str | None = None,
        activo: bool | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            actual = await anyio.to_thread.run_sync(
                inventario_service.obtener_ubicacion, claims.empresa_id, ubicacion_id
            )
            require_sucursal(claims, actual["sucursal_id"])
            if sucursal_id is not None:
                require_sucursal(claims, sucursal_id)
            return await anyio.to_thread.run_sync(
                lambda: inventario_service.actualizar_ubicacion(
                    claims.empresa_id,
                    ubicacion_id,
                    sucursal_id=sucursal_id,
                    codigo=codigo,
                    nombre=nombre,
                    descripcion=descripcion,
                    activo=activo,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="inventario_ubicaciones_eliminar",
        title="Eliminar ubicación de inventario",
        description="Realiza soft delete de una ubicación. Requiere can_manage_operacion y acceso a la sucursal.",
    )
    async def inventario_ubicaciones_eliminar(ubicacion_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            actual = await anyio.to_thread.run_sync(
                inventario_service.obtener_ubicacion, claims.empresa_id, ubicacion_id
            )
            require_sucursal(claims, actual["sucursal_id"])
            await anyio.to_thread.run_sync(
                inventario_service.eliminar_ubicacion, claims.empresa_id, ubicacion_id
            )
            return {"ok": True, "ubicacion_id": ubicacion_id}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="inventario_movimientos_crear",
        title="Registrar movimiento de inventario",
        description=(
            "Registra atómicamente un movimiento de inventario (ENTRADA, SALIDA o TRASLADO), "
            "actualizando inv_stock (costo promedio ponderado y bloqueo FOR UPDATE) y generando consecutivo. "
            "Requiere can_manage_operacion y acceso a la sucursal."
        ),
    )
    async def inventario_movimientos_crear(
        tipo_movimiento_id: int,
        motivo: str,
        detalles: list[dict[str, Any]],
        sucursal_id: int | None = None,
        fecha: str | None = None,
        tercero_id: int | None = None,
        observaciones: str | None = None,
        documento_origen_tipo: str | None = None,
        documento_origen_id: int | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            target_suc = sucursal_id if sucursal_id is not None else claims.sucursal_id
            require_sucursal(claims, target_suc)
            return await anyio.to_thread.run_sync(
                lambda: inventario_service.crear_movimiento(
                    claims.empresa_id,
                    claims.sucursal_id,
                    claims.sub,
                    tipo_movimiento_id=tipo_movimiento_id,
                    motivo=motivo,
                    detalles=detalles,
                    sucursal_id=sucursal_id,
                    fecha=fecha,
                    tercero_id=tercero_id,
                    observaciones=observaciones,
                    documento_origen_tipo=documento_origen_tipo,
                    documento_origen_id=documento_origen_id,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err
