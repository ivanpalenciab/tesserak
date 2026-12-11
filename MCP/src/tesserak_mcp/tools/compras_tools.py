"""Herramientas MCP de Compras (por defecto solo lectura, con RBAC y aislamiento por sucursal)."""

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
from tesserak_mcp.compras.service import ComprasService
from tesserak_mcp.errors import AppError


def register_compras_tools(
    mcp: MCPServer,
    auth_service: AuthService,
    compras_service: ComprasService,
    session_store: SessionTokenStore | None = None,
    *,
    enable_write_tools: bool = False,
) -> None:
    """Registra herramientas MCP de Compras (lectura siempre; escritura según enable_write_tools)."""

    async def _require_claims() -> Claims:
        return await anyio.to_thread.run_sync(resolve_current_claims, auth_service, session_store)

    def write_tool(*args: Any, **kwargs: Any):
        if not enable_write_tools:
            return lambda fn: fn
        return mcp.tool(*args, **kwargs)

    # ---- LECTURA (siempre habilitadas) ----

    @mcp.tool(
        name="compras_listar",
        title="Listar compras",
        description=(
            "Lista las compras de la empresa filtradas por sucursal, estado "
            "(BORRADOR, REGISTRADA, PAGADA, ANULADA), moneda, rango de fechas y búsqueda libre. "
            "Requiere permiso de Compras y respeta aislamiento por sucursal."
        ),
    )
    async def compras_listar(
        sucursal_id: int = 0,
        estado: str = "",
        moneda_id: int = 0,
        fecha_desde: str = "",
        fecha_hasta: str = "",
        q: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_access_compras)
            if sucursal_id > 0:
                require_sucursal(claims, sucursal_id)
            scope = claims.allowed_sucursal_ids()
            return await anyio.to_thread.run_sync(
                lambda: compras_service.listar(
                    claims.empresa_id,
                    sucursal_id=sucursal_id,
                    sucursal_ids_scope=scope,
                    estado=estado,
                    moneda_id=moneda_id,
                    fecha_desde=fecha_desde,
                    fecha_hasta=fecha_hasta,
                    q=q,
                    page=page,
                    page_size=page_size,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="compras_obtener",
        title="Obtener compra por ID",
        description=(
            "Obtiene una compra por ID incluyendo cabecera, proveedor, moneda, sucursal "
            "y líneas de detalle. Requiere permiso de Compras y acceso a la sucursal."
        ),
    )
    async def compras_obtener(compra_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_access_compras)
            compra = await anyio.to_thread.run_sync(
                compras_service.obtener, claims.empresa_id, compra_id
            )
            require_sucursal(claims, compra["sucursal_id"])
            return compra
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    # ---- ESCRITURA (habilitadas solo con MCP_ENABLE_WRITE_TOOLS=true) ----

    @write_tool(
        name="compras_crear",
        title="Crear compra",
        description=(
            "Crea una compra transaccional con consecutivo automático (si no se envía) y, "
            "si su estado es REGISTRADA o PAGADA, registra la entrada de inventario ENTRADA_COMPRA "
            "de forma idempotente actualizando costo promedio. Requiere can_access_compras."
        ),
    )
    async def compras_crear(
        fecha_compra: str,
        detalles: list[dict[str, Any]],
        sucursal_id: int | None = None,
        tercero_empresa_rol_id: int | None = None,
        proveedor_nombre: str | None = None,
        consecutivo: str = "",
        numero_factura_proveedor: str | None = None,
        moneda_id: int | None = None,
        estado: str | None = None,
        fecha_vencimiento: str | None = None,
        observaciones: str | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_access_compras)
            target_suc = sucursal_id if sucursal_id is not None else claims.sucursal_id
            require_sucursal(claims, target_suc)
            return await anyio.to_thread.run_sync(
                lambda: compras_service.crear(
                    claims.empresa_id,
                    claims.sucursal_id,
                    claims.sub,
                    fecha_compra=fecha_compra,
                    detalles=detalles,
                    sucursal_id=sucursal_id,
                    tercero_empresa_rol_id=tercero_empresa_rol_id,
                    proveedor_nombre=proveedor_nombre,
                    consecutivo=consecutivo,
                    numero_factura_proveedor=numero_factura_proveedor,
                    moneda_id=moneda_id,
                    estado=estado,
                    fecha_vencimiento=fecha_vencimiento,
                    observaciones=observaciones,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="compras_actualizar",
        title="Actualizar compra",
        description=(
            "Actualiza cabecera, estado o detalles de una compra. Si pasa a REGISTRADA o PAGADA, "
            "ejecuta la entrada a inventario ENTRADA_COMPRA de forma idempotente. "
            "Requiere can_access_compras y acceso a la sucursal."
        ),
    )
    async def compras_actualizar(
        compra_id: int,
        sucursal_id: int | None = None,
        tercero_empresa_rol_id: int | None = None,
        proveedor_nombre: str | None = None,
        consecutivo: str | None = None,
        numero_factura_proveedor: str | None = None,
        moneda_id: int | None = None,
        estado: str | None = None,
        fecha_compra: str | None = None,
        fecha_vencimiento: str | None = None,
        limpiar_fecha_vencimiento: bool = False,
        observaciones: str | None = None,
        detalles: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_access_compras)
            if sucursal_id is not None:
                require_sucursal(claims, sucursal_id)
            actual = await anyio.to_thread.run_sync(
                compras_service.obtener, claims.empresa_id, compra_id
            )
            require_sucursal(claims, actual["sucursal_id"])
            return await anyio.to_thread.run_sync(
                lambda: compras_service.actualizar(
                    claims.empresa_id,
                    compra_id,
                    sucursal_id=sucursal_id,
                    tercero_empresa_rol_id=tercero_empresa_rol_id,
                    proveedor_nombre=proveedor_nombre,
                    consecutivo=consecutivo,
                    numero_factura_proveedor=numero_factura_proveedor,
                    moneda_id=moneda_id,
                    estado=estado,
                    fecha_compra=fecha_compra,
                    fecha_vencimiento=fecha_vencimiento,
                    limpiar_fecha_vencimiento=limpiar_fecha_vencimiento,
                    observaciones=observaciones,
                    detalles=detalles,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="compras_eliminar",
        title="Eliminar compra",
        description=(
            "Realiza soft delete de una compra. Requiere can_delete_compras "
            "(bloqueado para GESTOR_COMPRAS) y acceso a la sucursal."
        ),
    )
    async def compras_eliminar(compra_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_delete_compras)
            actual = await anyio.to_thread.run_sync(
                compras_service.obtener, claims.empresa_id, compra_id
            )
            require_sucursal(claims, actual["sucursal_id"])
            await anyio.to_thread.run_sync(
                compras_service.eliminar, claims.empresa_id, compra_id
            )
            return {"ok": True, "compra_id": compra_id}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err
