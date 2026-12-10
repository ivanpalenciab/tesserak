"""Herramientas MCP del módulo de Ventas y Entregas con autorización RBAC y por sucursal."""

from __future__ import annotations

from typing import Any

import anyio
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from tesserak_mcp.auth.claims import Claims
from tesserak_mcp.auth.context import (
    SessionTokenStore,
    require_permission,
    require_sucursal,
    resolve_current_claims,
)
from tesserak_mcp.auth.service import AuthService
from tesserak_mcp.errors import AppError
from tesserak_mcp.ventas.models import (
    ActualizarEntregaRequest,
    ActualizarVentaRequest,
    CambiarEstadoEntregaRequest,
    CrearEntregaRequest,
    CrearVentaRequest,
    ListarEntregasQuery,
    ListarVentasQuery,
    VentaDetalleInput,
)
from tesserak_mcp.ventas.service import VentasService


class VentaDetalleItemSchema(BaseModel):
    """Línea de artículo dentro de una venta."""

    articulo_id: int = Field(..., gt=0, description="ID del artículo en la empresa.")
    cantidad: float = Field(..., gt=0, description="Cantidad vendida (mayor a 0).")
    precio_unitario: float = Field(
        ..., ge=0, description="Precio unitario antes de impuestos (>= 0)."
    )
    descripcion: str | None = Field(
        default=None, max_length=255, description="Descripción opcional de la línea."
    )


def _to_detalle_inputs(items: list[VentaDetalleItemSchema]) -> list[VentaDetalleInput]:
    return [
        VentaDetalleInput(
            articulo_id=i.articulo_id,
            cantidad=i.cantidad,
            precio_unitario=i.precio_unitario,
            descripcion=i.descripcion,
        )
        for i in items
    ]


def register_ventas_tools(
    mcp: MCPServer,
    auth_service: AuthService,
    ventas_service: VentasService,
    session_store: SessionTokenStore | None = None,
    *,
    enable_write_tools: bool = False,
) -> None:
    """Registra las herramientas MCP de Ventas, Entregas y Métodos de Pago.

    Por defecto (`enable_write_tools=False`) solo registra herramientas de lectura.
    """

    async def _require_ventas_claims(*, delete: bool = False) -> Claims:
        claims = await anyio.to_thread.run_sync(
            resolve_current_claims,
            auth_service,
            session_store,
        )
        check = Claims.can_delete_ventas if delete else Claims.can_access_ventas
        require_permission(claims, check)
        return claims

    # =====================================================================
    # HERRAMIENTAS DE LECTURA (siempre habilitadas)
    # =====================================================================

    @mcp.tool(
        name="ventas_listar",
        title="Listar ventas",
        description=(
            "Lista las ventas de la empresa autenticada con filtros opcionales "
            "(sucursal, ubicación, cliente, estado, rango de fechas YYYY-MM-DD/RFC3339, "
            "búsqueda libre en consecutivo/cliente/observaciones) y paginación. "
            "Respeta automáticamente el aislamiento por sucursales autorizadas."
        ),
    )
    async def ventas_listar(
        sucursal_id: int = 0,
        ubicacion_id: int = 0,
        cliente_id: int = 0,
        estado: str = "",
        fecha_desde: str = "",
        fecha_hasta: str = "",
        q: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        try:
            claims = await _require_ventas_claims()
            if sucursal_id > 0:
                require_sucursal(claims, sucursal_id)
            query = ListarVentasQuery(
                sucursal_id=sucursal_id,
                sucursal_ids_scope=claims.allowed_sucursal_ids(),
                ubicacion_id=ubicacion_id,
                cliente_id=cliente_id,
                estado=estado,
                fecha_desde=fecha_desde,
                fecha_hasta=fecha_hasta,
                q=q,
                page=page,
                page_size=page_size,
            )
            return await anyio.to_thread.run_sync(ventas_service.listar, claims.empresa_id, query)
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="ventas_obtener",
        title="Obtener detalle de una venta",
        description=(
            "Obtiene una venta por su ID incluyendo cabecera, cliente, método de pago, "
            "totales, lealtad y todas sus líneas de detalle."
        ),
    )
    async def ventas_obtener(venta_id: int) -> dict[str, Any]:
        try:
            claims = await _require_ventas_claims()
            resp = await anyio.to_thread.run_sync(
                ventas_service.obtener, claims.empresa_id, venta_id
            )
            require_sucursal(claims, int(resp["sucursal_id"]))
            return resp
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="ventas_entregas_listar",
        title="Listar entregas de ventas",
        description=(
            "Lista los registros de entrega y despacho de ventas con resumen de conteos por estado "
            "(PENDIENTE, CONFIRMADO, EMPACANDO, LISTO_PARA_ENVIO, EN_CAMINO, ENTREGADO, "
            "ENTREGA_PARCIAL, DEVUELTO, CANCELADO), respetando sucursales autorizadas."
        ),
    )
    async def ventas_entregas_listar(
        estado_entrega: str = "",
        tipo_entrega: str = "",
        venta_id: int = 0,
        sucursal_id: int = 0,
        q: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        try:
            claims = await _require_ventas_claims()
            if sucursal_id > 0:
                require_sucursal(claims, sucursal_id)
            query = ListarEntregasQuery(
                estado_entrega=estado_entrega,
                tipo_entrega=tipo_entrega,
                venta_id=venta_id,
                sucursal_id=sucursal_id,
                sucursal_ids_scope=claims.allowed_sucursal_ids(),
                q=q,
                page=page,
                page_size=page_size,
            )
            return await anyio.to_thread.run_sync(
                ventas_service.listar_entregas, claims.empresa_id, query
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="ventas_entregas_obtener",
        title="Obtener detalle de una entrega",
        description=(
            "Obtiene una entrega por su ID incluyendo artículos de la venta asociada "
            "y el historial cronológico completo de cambios de estado."
        ),
    )
    async def ventas_entregas_obtener(entrega_id: int) -> dict[str, Any]:
        try:
            claims = await _require_ventas_claims()
            resp = await anyio.to_thread.run_sync(
                ventas_service.obtener_entrega, claims.empresa_id, entrega_id
            )
            require_sucursal(claims, int(resp["sucursal_id"]))
            return resp
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="ventas_metodos_pago_listar",
        title="Listar métodos de pago de la empresa",
        description=(
            "Devuelve los métodos de pago disponibles para la empresa autenticada "
            "(por defecto solo los activos) para usar su ID al crear o actualizar ventas."
        ),
    )
    async def ventas_metodos_pago_listar(solo_activos: bool = True) -> dict[str, Any]:
        try:
            claims = await _require_ventas_claims()
            return await anyio.to_thread.run_sync(
                lambda: ventas_service.listar_metodos_pago(
                    claims.empresa_id,
                    solo_activos=solo_activos,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    if not enable_write_tools:
        return

    # =====================================================================
    # HERRAMIENTAS DE ESCRITURA (habilitadas con MCP_ENABLE_WRITE_TOOLS=true)
    # =====================================================================

    @mcp.tool(
        name="ventas_crear",
        title="Crear una venta",
        description=(
            "Registra una nueva venta con IVA automático según grupo de impuesto de cada artículo, "
            "consecutivo automático si no se indica, Consumidor Final si no se indica cliente_id, "
            "método de pago Efectivo por defecto, creación automática de entrega inicial, "
            "salida atómica de inventario (SALIDA_VENTA) y redención/acumulación de puntos de lealtad."
        ),
    )
    async def ventas_crear(
        fecha_venta: str,
        detalles: list[VentaDetalleItemSchema],
        sucursal_id: int | None = None,
        ubicacion_id: int | None = None,
        cliente_id: int | None = None,
        consecutivo: str = "",
        moneda_id: int | None = None,
        metodo_pago_id: int | None = None,
        estado: str | None = None,
        fecha_vencimiento: str | None = None,
        observaciones: str | None = None,
        puntos_redimir: int | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_ventas_claims()
            target_sucursal = sucursal_id if sucursal_id is not None else claims.sucursal_id
            require_sucursal(claims, target_sucursal)

            req = CrearVentaRequest(
                fecha_venta=fecha_venta,
                detalles=_to_detalle_inputs(detalles),
                sucursal_id=sucursal_id,
                ubicacion_id=ubicacion_id,
                cliente_id=cliente_id,
                consecutivo=consecutivo,
                moneda_id=moneda_id,
                metodo_pago_id=metodo_pago_id,
                estado=estado,
                fecha_vencimiento=fecha_vencimiento,
                observaciones=observaciones,
                puntos_redimir=puntos_redimir,
            )
            return await anyio.to_thread.run_sync(
                ventas_service.crear,
                claims.empresa_id,
                claims.sucursal_id,
                claims.sub,
                req,
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="ventas_actualizar",
        title="Actualizar una venta",
        description=(
            "Actualiza campos de una venta (estado, fechas, cliente, método de pago, "
            "observaciones o líneas de detalle). Si pasa a REGISTRADA/PAGADA registra salida "
            "de inventario idempotente; si pasa a ANULADA revierte automáticamente puntos de lealtad."
        ),
    )
    async def ventas_actualizar(
        venta_id: int,
        sucursal_id: int | None = None,
        ubicacion_id: int | None = None,
        cliente_id: int | None = None,
        consecutivo: str | None = None,
        moneda_id: int | None = None,
        metodo_pago_id: int | None = None,
        estado: str | None = None,
        fecha_venta: str | None = None,
        fecha_vencimiento: str | None = None,
        limpiar_fecha_vencimiento: bool = False,
        observaciones: str | None = None,
        detalles: list[VentaDetalleItemSchema] | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_ventas_claims()
            if not claims.is_admin():
                if sucursal_id is not None:
                    require_sucursal(claims, sucursal_id)
                actual = await anyio.to_thread.run_sync(
                    ventas_service.obtener, claims.empresa_id, venta_id
                )
                require_sucursal(claims, int(actual["sucursal_id"]))

            req = ActualizarVentaRequest(
                sucursal_id=sucursal_id,
                ubicacion_id=ubicacion_id,
                cliente_id=cliente_id,
                consecutivo=consecutivo,
                moneda_id=moneda_id,
                metodo_pago_id=metodo_pago_id,
                estado=estado,
                fecha_venta=fecha_venta,
                fecha_vencimiento=fecha_vencimiento,
                limpiar_fecha_vencimiento=limpiar_fecha_vencimiento,
                observaciones=observaciones,
                detalles=_to_detalle_inputs(detalles) if detalles is not None else None,
            )
            return await anyio.to_thread.run_sync(
                ventas_service.actualizar,
                claims.empresa_id,
                venta_id,
                req,
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="ventas_eliminar",
        title="Eliminar una venta",
        description=(
            "Realiza borrado lógico (soft delete) de una venta y revierte de forma idempotente "
            "sus puntos de lealtad. Requiere acceso operativo completo (no permitido para GESTOR_VENTAS)."
        ),
    )
    async def ventas_eliminar(venta_id: int) -> dict[str, Any]:
        try:
            claims = await _require_ventas_claims(delete=True)
            if not claims.is_admin():
                actual = await anyio.to_thread.run_sync(
                    ventas_service.obtener, claims.empresa_id, venta_id
                )
                require_sucursal(claims, int(actual["sucursal_id"]))

            await anyio.to_thread.run_sync(ventas_service.eliminar, claims.empresa_id, venta_id)
            return {"ok": True, "venta_id": venta_id, "message": "Venta eliminada correctamente."}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="ventas_entregas_crear",
        title="Crear registro de entrega",
        description=(
            "Crea manualmente un registro de entrega para una venta existente "
            "(tipos: RETIRO_TIENDA, DOMICILIO, TRANSPORTADORA) e inicializa su historial en PENDIENTE."
        ),
    )
    async def ventas_entregas_crear(
        venta_id: int,
        tipo_entrega: str | None = None,
        direccion_entrega: str | None = None,
        receptor_nombre: str | None = None,
        receptor_telefono: str | None = None,
        transportadora: str | None = None,
        numero_guia: str | None = None,
        fecha_estimada_entrega: str | None = None,
        observaciones: str | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_ventas_claims()
            if not claims.is_admin():
                venta = await anyio.to_thread.run_sync(
                    ventas_service.obtener, claims.empresa_id, venta_id
                )
                require_sucursal(claims, int(venta["sucursal_id"]))

            req = CrearEntregaRequest(
                venta_id=venta_id,
                tipo_entrega=tipo_entrega,
                direccion_entrega=direccion_entrega,
                receptor_nombre=receptor_nombre,
                receptor_telefono=receptor_telefono,
                transportadora=transportadora,
                numero_guia=numero_guia,
                fecha_estimada_entrega=fecha_estimada_entrega,
                observaciones=observaciones,
            )
            return await anyio.to_thread.run_sync(
                ventas_service.crear_entrega, claims.empresa_id, claims.sub, req
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="ventas_entregas_actualizar",
        title="Actualizar datos logísticos de una entrega",
        description=(
            "Actualiza tipo de entrega, dirección, datos del receptor, transportadora, "
            "número de guía, fecha estimada u observaciones de una entrega existente."
        ),
    )
    async def ventas_entregas_actualizar(
        entrega_id: int,
        tipo_entrega: str | None = None,
        direccion_entrega: str | None = None,
        receptor_nombre: str | None = None,
        receptor_telefono: str | None = None,
        transportadora: str | None = None,
        numero_guia: str | None = None,
        fecha_estimada_entrega: str | None = None,
        observaciones: str | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_ventas_claims()
            if not claims.is_admin():
                actual = await anyio.to_thread.run_sync(
                    ventas_service.obtener_entrega, claims.empresa_id, entrega_id
                )
                require_sucursal(claims, int(actual["sucursal_id"]))

            req = ActualizarEntregaRequest(
                tipo_entrega=tipo_entrega,
                direccion_entrega=direccion_entrega,
                receptor_nombre=receptor_nombre,
                receptor_telefono=receptor_telefono,
                transportadora=transportadora,
                numero_guia=numero_guia,
                fecha_estimada_entrega=fecha_estimada_entrega,
                observaciones=observaciones,
            )
            return await anyio.to_thread.run_sync(
                ventas_service.actualizar_entrega,
                claims.empresa_id,
                entrega_id,
                claims.sub,
                req,
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="ventas_entregas_cambiar_estado",
        title="Cambiar estado de una entrega",
        description=(
            "Actualiza el estado de una entrega (PENDIENTE, CONFIRMADO, EMPACANDO, "
            "LISTO_PARA_ENVIO, EN_CAMINO, ENTREGADO, ENTREGA_PARCIAL, DEVUELTO, CANCELADO), "
            "registra fecha_entrega_real automáticamente al pasar a ENTREGADO y añade "
            "la entrada inmutable en ven_entrega_historial."
        ),
    )
    async def ventas_entregas_cambiar_estado(
        entrega_id: int,
        estado_entrega: str,
        observaciones: str | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_ventas_claims()
            if not claims.is_admin():
                actual = await anyio.to_thread.run_sync(
                    ventas_service.obtener_entrega, claims.empresa_id, entrega_id
                )
                require_sucursal(claims, int(actual["sucursal_id"]))

            req = CambiarEstadoEntregaRequest(
                estado_entrega=estado_entrega,
                observaciones=observaciones,
            )
            return await anyio.to_thread.run_sync(
                ventas_service.cambiar_estado_entrega,
                claims.empresa_id,
                entrega_id,
                claims.sub,
                req,
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err
