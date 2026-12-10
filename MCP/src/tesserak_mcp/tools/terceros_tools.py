"""Herramientas MCP de Terceros (por defecto solo lectura si enable_write_tools=False)."""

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
from tesserak_mcp.errors import AppError, err_validacion
from tesserak_mcp.terceros.service import TercerosService


def register_terceros_tools(
    mcp: MCPServer,
    auth_service: AuthService,
    terceros_service: TercerosService,
    session_store: SessionTokenStore | None = None,
    *,
    enable_write_tools: bool = False,
) -> None:
    """Registra herramientas MCP de Terceros y Roles de Tercero."""

    async def _require_claims() -> Claims:
        return await anyio.to_thread.run_sync(resolve_current_claims, auth_service, session_store)

    def write_tool(*args: Any, **kwargs: Any):
        if not enable_write_tools:
            return lambda fn: fn
        return mcp.tool(*args, **kwargs)

    # ---- LECTURA (siempre habilitadas) ----

    @mcp.tool(
        name="terceros_listar",
        title="Listar terceros (clientes, proveedores, empleados)",
        description=(
            "Busca y lista terceros de la empresa autenticada con filtros por rol (rol_id o "
            "rol_codigo como CLIENTE/PROVEEDOR/EMPLEADO), tipo_identificacion, naturaleza_juridica, "
            "activo y búsqueda libre (razón social, identificación, correo o teléfono)."
        ),
    )
    async def terceros_listar(
        rol_id: int = 0,
        rol_codigo: str = "",
        tipo_identificacion: str = "",
        naturaleza_juridica: str = "",
        activo: bool | None = None,
        q: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            return await anyio.to_thread.run_sync(
                lambda: terceros_service.listar_terceros(
                    claims.empresa_id,
                    rol_id=rol_id,
                    rol_codigo=rol_codigo,
                    tipo_identificacion=tipo_identificacion,
                    naturaleza_juridica=naturaleza_juridica,
                    activo=activo,
                    q=q,
                    page=page,
                    page_size=page_size,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="terceros_obtener",
        title="Obtener detalle de un tercero",
        description="Obtiene un tercero por ID junto con todos sus roles asignados.",
    )
    async def terceros_obtener(tercero_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            return await anyio.to_thread.run_sync(
                terceros_service.obtener_tercero, claims.empresa_id, tercero_id
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="terceros_roles_listar",
        title="Listar roles de tercero",
        description="Lista el catálogo global de roles de tercero (CLIENTE, PROVEEDOR, EMPLEADO, etc.).",
    )
    async def terceros_roles_listar(activo: bool | None = None, q: str = "") -> dict[str, Any]:
        try:
            await _require_claims()
            return await anyio.to_thread.run_sync(
                lambda: terceros_service.listar_roles(activo=activo, q=q)
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="terceros_roles_obtener",
        title="Obtener un rol de tercero",
        description="Obtiene un rol de tercero por su ID.",
    )
    async def terceros_roles_obtener(rol_id: int) -> dict[str, Any]:
        try:
            await _require_claims()
            return await anyio.to_thread.run_sync(terceros_service.obtener_rol, rol_id)
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    # ---- ESCRITURA (habilitadas solo con MCP_ENABLE_WRITE_TOOLS=true) ----

    @write_tool(
        name="terceros_crear",
        title="Crear un tercero",
        description=(
            "Crea un tercero en la empresa autenticada asignando sus roles. "
            "GESTOR_VENTAS solo puede crear clientes con el rol CLIENTE."
        ),
    )
    async def terceros_crear(
        tipo_identificacion: str,
        numero_identificacion: str,
        razon_social: str,
        naturaleza_juridica: str,
        rol_ids: list[int],
        pais_id: int | None = None,
        email: str | None = None,
        telefono: str | None = None,
        direccion: str | None = None,
        activo: bool = True,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_terceros_cliente)
            return await anyio.to_thread.run_sync(
                lambda: terceros_service.crear_tercero(
                    claims.empresa_id,
                    tipo_identificacion=tipo_identificacion,
                    numero_identificacion=numero_identificacion,
                    razon_social=razon_social,
                    naturaleza_juridica=naturaleza_juridica,
                    rol_ids=rol_ids,
                    pais_id=pais_id,
                    email=email,
                    telefono=telefono,
                    direccion=direccion,
                    activo=activo,
                    solo_cliente=claims.is_only_terceros_cliente(),
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="terceros_actualizar",
        title="Actualizar un tercero",
        description="Actualiza datos y roles de un tercero existente.",
    )
    async def terceros_actualizar(
        tercero_id: int,
        tipo_identificacion: str | None = None,
        numero_identificacion: str | None = None,
        razon_social: str | None = None,
        pais_id: int | None = None,
        limpiar_pais: bool = False,
        naturaleza_juridica: str | None = None,
        email: str | None = None,
        telefono: str | None = None,
        direccion: str | None = None,
        activo: bool | None = None,
        rol_ids: list[int] | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_terceros_cliente)
            return await anyio.to_thread.run_sync(
                lambda: terceros_service.actualizar_tercero(
                    claims.empresa_id,
                    tercero_id,
                    tipo_identificacion=tipo_identificacion,
                    numero_identificacion=numero_identificacion,
                    razon_social=razon_social,
                    pais_id=pais_id,
                    limpiar_pais=limpiar_pais,
                    naturaleza_juridica=naturaleza_juridica,
                    email=email,
                    telefono=telefono,
                    direccion=direccion,
                    activo=activo,
                    rol_ids=rol_ids,
                    solo_cliente=claims.is_only_terceros_cliente(),
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="terceros_eliminar",
        title="Eliminar un tercero",
        description="Realiza soft delete de un tercero (requiere acceso operativo completo).",
    )
    async def terceros_eliminar(tercero_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_terceros_full)
            await anyio.to_thread.run_sync(
                terceros_service.eliminar_tercero, claims.empresa_id, tercero_id
            )
            return {"ok": True, "tercero_id": tercero_id}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="terceros_roles_gestionar",
        title="Crear, actualizar o eliminar roles de tercero",
        description="Gestiona el catálogo global de roles de tercero (accion: crear, actualizar, eliminar).",
    )
    async def terceros_roles_gestionar(
        accion: str,
        rol_id: int | None = None,
        codigo: str | None = None,
        nombre_rol: str | None = None,
        descripcion: str | None = None,
        activo: bool | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_terceros_full)
            act = (accion or "").strip().lower()
            if act == "crear":
                return await anyio.to_thread.run_sync(
                    lambda: terceros_service.crear_rol(
                        codigo=codigo or "",
                        nombre_rol=nombre_rol or "",
                        descripcion=descripcion,
                        activo=True if activo is None else activo,
                    )
                )
            if act == "actualizar":
                if not rol_id:
                    raise err_validacion("rol_id es obligatorio para actualizar")
                return await anyio.to_thread.run_sync(
                    lambda: terceros_service.actualizar_rol(
                        rol_id,
                        codigo=codigo,
                        nombre_rol=nombre_rol,
                        descripcion=descripcion,
                        activo=activo,
                    )
                )
            if act == "eliminar":
                if not rol_id:
                    raise err_validacion("rol_id es obligatorio para eliminar")
                await anyio.to_thread.run_sync(terceros_service.eliminar_rol, rol_id)
                return {"ok": True, "rol_id": rol_id}
            raise err_validacion("accion debe ser 'crear', 'actualizar' o 'eliminar'")
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err
