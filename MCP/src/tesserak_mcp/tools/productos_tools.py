"""Herramientas MCP de Productos, Servicios y Catálogos (por defecto solo lectura)."""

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
from tesserak_mcp.productos.service import ProductosService


def register_productos_tools(
    mcp: MCPServer,
    auth_service: AuthService,
    productos_service: ProductosService,
    session_store: SessionTokenStore | None = None,
    *,
    enable_write_tools: bool = False,
) -> None:
    """Registra herramientas MCP de Productos y Catálogos."""

    async def _require_claims() -> Claims:
        return await anyio.to_thread.run_sync(resolve_current_claims, auth_service, session_store)

    def write_tool(*args: Any, **kwargs: Any):
        if not enable_write_tools:
            return lambda fn: fn
        return mcp.tool(*args, **kwargs)

    # ---- LECTURA (siempre habilitadas) ----

    @mcp.tool(
        name="productos_listar",
        title="Listar productos y servicios",
        description=(
            "Lista los artículos (productos físicos y servicios) de la empresa autenticada "
            "con filtros por tipo (PRODUCTO/SERVICIO), categoría, marca, estado y búsqueda libre."
        ),
    )
    async def productos_listar(
        tipo_articulo_id: int = 0,
        tipo_codigo: str = "",
        categoria_id: int = 0,
        marca_id: int = 0,
        estado: bool | None = None,
        q: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            return await anyio.to_thread.run_sync(
                lambda: productos_service.listar(
                    claims.empresa_id,
                    tipo_articulo_id=tipo_articulo_id,
                    tipo_codigo=tipo_codigo,
                    categoria_id=categoria_id,
                    marca_id=marca_id,
                    estado=estado,
                    q=q,
                    page=page,
                    page_size=page_size,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="productos_obtener",
        title="Obtener detalle de producto o servicio",
        description="Obtiene un artículo por ID incluyendo tarifa de impuesto y datos de producto o servicio.",
    )
    async def productos_obtener(articulo_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            return await anyio.to_thread.run_sync(
                productos_service.obtener, claims.empresa_id, articulo_id
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="productos_catalogos_listar",
        title="Listar catálogos de productos",
        description=(
            "Consulta tipos_articulo, metodos_valoracion, modalidades_servicio, unidades_medida, "
            "categorias, marcas y grupos_impuesto de la empresa (tipo='todos' o uno específico)."
        ),
    )
    async def productos_catalogos_listar(
        tipo: str = "todos",
        solo_activos: bool | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            return await anyio.to_thread.run_sync(
                lambda: productos_service.listar_catalogos(
                    claims.empresa_id, tipo=tipo, solo_activos=solo_activos
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    # ---- ESCRITURA (habilitadas solo con MCP_ENABLE_WRITE_TOOLS=true) ----

    @write_tool(
        name="productos_crear",
        title="Crear producto o servicio",
        description=(
            "Crea un artículo (PRODUCTO o SERVICIO) validando metodo_valoracion_id si "
            "control_inventario=true o modalidad_id para servicios. Requiere can_manage_operacion."
        ),
    )
    async def productos_crear(
        codigo: str,
        nombre: str,
        tipo_articulo_id: int,
        unidad_medida_id: int,
        categoria_id: int,
        grupo_impuesto_id: int,
        marca_id: int | None = None,
        descripcion: str | None = None,
        estado: bool = True,
        producto: dict[str, Any] | None = None,
        servicio: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            return await anyio.to_thread.run_sync(
                lambda: productos_service.crear(
                    claims.empresa_id,
                    codigo=codigo,
                    nombre=nombre,
                    tipo_articulo_id=tipo_articulo_id,
                    unidad_medida_id=unidad_medida_id,
                    categoria_id=categoria_id,
                    grupo_impuesto_id=grupo_impuesto_id,
                    marca_id=marca_id,
                    descripcion=descripcion,
                    estado=estado,
                    producto=producto,
                    servicio=servicio,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="productos_actualizar",
        title="Actualizar producto o servicio",
        description="Actualiza un artículo y su extensión producto/servicio. Requiere can_manage_operacion.",
    )
    async def productos_actualizar(
        articulo_id: int,
        codigo: str | None = None,
        nombre: str | None = None,
        descripcion: str | None = None,
        unidad_medida_id: int | None = None,
        categoria_id: int | None = None,
        marca_id: int | None = None,
        limpiar_marca: bool = False,
        grupo_impuesto_id: int | None = None,
        estado: bool | None = None,
        producto: dict[str, Any] | None = None,
        servicio: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            return await anyio.to_thread.run_sync(
                lambda: productos_service.actualizar(
                    claims.empresa_id,
                    articulo_id,
                    codigo=codigo,
                    nombre=nombre,
                    descripcion=descripcion,
                    unidad_medida_id=unidad_medida_id,
                    categoria_id=categoria_id,
                    marca_id=marca_id,
                    limpiar_marca=limpiar_marca,
                    grupo_impuesto_id=grupo_impuesto_id,
                    estado=estado,
                    producto=producto,
                    servicio=servicio,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="productos_eliminar",
        title="Eliminar producto o servicio",
        description="Realiza soft delete de un artículo. Requiere can_manage_operacion.",
    )
    async def productos_eliminar(articulo_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            await anyio.to_thread.run_sync(
                productos_service.eliminar, claims.empresa_id, articulo_id
            )
            return {"ok": True, "articulo_id": articulo_id}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="productos_catalogos_gestionar",
        title="Crear, actualizar o eliminar catálogos de productos",
        description=(
            "Gestiona categorias, marcas y grupos_impuesto de la empresa "
            "(catalogo: 'categoria'|'marca'|'grupo_impuesto', accion: 'crear'|'actualizar'|'eliminar')."
        ),
    )
    async def productos_catalogos_gestionar(
        catalogo: str,
        accion: str,
        registro_id: int | None = None,
        nombre: str | None = None,
        tarifa: float | None = None,
        activo: bool | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            return await anyio.to_thread.run_sync(
                lambda: productos_service.gestionar_catalogo(
                    claims.empresa_id,
                    catalogo=catalogo,
                    accion=accion,
                    registro_id=registro_id,
                    nombre=nombre,
                    tarifa=tarifa,
                    activo=activo,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err
