"""Herramientas MCP del módulo CRM con autorización RBAC (CanAccessCRM) y por sucursal."""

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
from tesserak_mcp.crm.service import CRMService
from tesserak_mcp.errors import AppError, err_validacion


class CotizacionDetalleSchema(BaseModel):
    """Línea de artículo dentro de una cotización CRM."""

    articulo_id: int = Field(..., gt=0, description="ID del artículo en la empresa.")
    cantidad: float = Field(..., gt=0, description="Cantidad cotizada (> 0).")
    precio_unitario: float = Field(..., ge=0, description="Precio unitario antes de descuento/IVA.")
    descuento_pct: float = Field(default=0.0, ge=0, le=100, description="Descuento porcentual (0-100).")
    impuesto_pct: float | None = Field(
        default=None, ge=0, le=100, description="Tarifa IVA opcional; si se omite usa la del artículo."
    )
    descripcion: str | None = Field(default=None, max_length=255, description="Descripción opcional.")


def _check_optional_sucursal(claims: Claims, sucursal_id: int | None) -> None:
    if sucursal_id is not None and sucursal_id > 0:
        require_sucursal(claims, sucursal_id)


def register_crm_tools(
    mcp: MCPServer,
    auth_service: AuthService,
    crm_service: CRMService,
    session_store: SessionTokenStore | None = None,
    *,
    enable_write_tools: bool = False,
) -> None:
    """Registra herramientas MCP de CRM (por defecto solo lectura si enable_write_tools=False)."""

    async def _require_crm_claims() -> Claims:
        claims = await anyio.to_thread.run_sync(
            resolve_current_claims,
            auth_service,
            session_store,
        )
        require_permission(claims, Claims.can_access_crm)
        return claims

    def write_tool(*args: Any, **kwargs: Any):
        """Registra una herramienta de escritura únicamente cuando enable_write_tools=True."""
        if not enable_write_tools:
            return lambda fn: fn
        return mcp.tool(*args, **kwargs)

    # =====================================================================
    # 1. RESUMEN Y CATÁLOGOS
    # =====================================================================

    @mcp.tool(
        name="crm_resumen",
        title="Resumen y KPIs del CRM",
        description=(
            "Devuelve el dashboard completo del CRM para la empresa autenticada: "
            "leads por etapa y temperatura, tasa de conversión, actividades pendientes/vencidas, "
            "oportunidades abiertas/ganadas/perdidas, valor ponderado, cotizaciones y ventas desde CRM."
        ),
    )
    async def crm_resumen() -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            return await anyio.to_thread.run_sync(crm_service.catalogos.resumen, claims.empresa_id)
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="crm_catalogos_listar",
        title="Listar catálogos CRM",
        description=(
            "Consulta los catálogos CRM necesarios para operar (tipo: 'todos', 'monedas', "
            "'origenes', 'estados_lead', 'motivos_descarte', 'etapas_oportunidad' o 'tipos_campana')."
        ),
    )
    async def crm_catalogos_listar(
        tipo: str = "todos",
        solo_activos: bool | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            return await anyio.to_thread.run_sync(
                lambda: crm_service.catalogos.listar_catalogos(
                    claims.empresa_id, tipo=tipo, solo_activos=solo_activos
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_catalogos_gestionar",
        title="Crear, actualizar o eliminar catálogos CRM",
        description=(
            "Permite crear, actualizar o eliminar (soft delete) registros de catálogos CRM: "
            "catalogo in ['origen', 'estado_lead', 'motivo_descarte', 'etapa_oportunidad', 'tipo_campana'], "
            "accion in ['crear', 'actualizar', 'eliminar']."
        ),
    )
    async def crm_catalogos_gestionar(
        catalogo: str,
        accion: str,
        registro_id: int | None = None,
        nombre: str | None = None,
        descripcion: str | None = None,
        orden: int | None = None,
        es_estado_final: bool | None = None,
        probabilidad_pct: int | None = None,
        es_ganada: bool | None = None,
        es_perdida: bool | None = None,
        activo: bool | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            return await anyio.to_thread.run_sync(
                lambda: crm_service.catalogos.gestionar_catalogo(
                    claims.empresa_id,
                    catalogo=catalogo,
                    accion=accion,
                    registro_id=registro_id,
                    nombre=nombre,
                    descripcion=descripcion,
                    orden=orden,
                    es_estado_final=es_estado_final,
                    probabilidad_pct=probabilidad_pct,
                    es_ganada=es_ganada,
                    es_perdida=es_perdida,
                    activo=activo,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    # =====================================================================
    # 2. LEADS, ACTIVIDADES E INTERESES
    # =====================================================================

    @mcp.tool(
        name="crm_leads_listar",
        title="Listar leads del CRM",
        description=(
            "Lista leads con paginación y filtros (sucursal, estado, origen, usuario asignado, "
            "temperatura FRIO/TIBIO/CALIENTE, convertido, búsqueda libre). "
            "Respeta aislamiento por empresa y sucursales autorizadas."
        ),
    )
    async def crm_leads_listar(
        sucursal_id: int = 0,
        estado_id: int = 0,
        origen_id: int = 0,
        usuario_asignado_id: int = 0,
        temperatura: str = "",
        convertido: bool | None = None,
        q: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            if sucursal_id > 0:
                require_sucursal(claims, sucursal_id)
            return await anyio.to_thread.run_sync(
                lambda: crm_service.leads.listar_leads(
                    claims.empresa_id,
                    sucursal_ids_scope=claims.allowed_sucursal_ids(),
                    sucursal_id=sucursal_id,
                    estado_id=estado_id,
                    origen_id=origen_id,
                    usuario_asignado_id=usuario_asignado_id,
                    temperatura=temperatura,
                    convertido=convertido,
                    q=q,
                    page=page,
                    page_size=page_size,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="crm_leads_obtener",
        title="Obtener detalle de un lead",
        description="Obtiene un lead por ID junto con sus actividades e intereses en productos.",
    )
    async def crm_leads_obtener(lead_id: int) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            lead = await anyio.to_thread.run_sync(
                crm_service.leads.obtener_lead, claims.empresa_id, lead_id
            )
            _check_optional_sucursal(claims, lead.get("sucursal_id"))
            return lead
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_leads_crear",
        title="Crear un lead",
        description=(
            "Crea un nuevo lead en el pipeline CRM validando sucursal autorizada, "
            "usuarios de la empresa, temperatura (FRIO/TIBIO/CALIENTE) y score (0-100)."
        ),
    )
    async def crm_leads_crear(
        origen_id: int,
        estado_id: int,
        nombre: str,
        apellido: str,
        sucursal_id: int | None = None,
        motivo_descarte_id: int | None = None,
        usuario_asignado_id: int | None = None,
        nombre_empresa: str | None = None,
        cargo: str | None = None,
        email: str | None = None,
        telefono: str | None = None,
        usuario_facebook: str | None = None,
        temperatura: str | None = None,
        score: int | None = None,
        valor_estimado: float | None = None,
        moneda_id: int | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            _check_optional_sucursal(claims, sucursal_id)
            return await anyio.to_thread.run_sync(
                lambda: crm_service.leads.crear_lead(
                    claims.empresa_id,
                    claims.sub,
                    origen_id=origen_id,
                    estado_id=estado_id,
                    nombre=nombre,
                    apellido=apellido,
                    sucursal_id=sucursal_id,
                    motivo_descarte_id=motivo_descarte_id,
                    usuario_asignado_id=usuario_asignado_id,
                    nombre_empresa=nombre_empresa,
                    cargo=cargo,
                    email=email,
                    telefono=telefono,
                    usuario_facebook=usuario_facebook,
                    temperatura=temperatura,
                    score=score,
                    valor_estimado=valor_estimado,
                    moneda_id=moneda_id,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_leads_actualizar",
        title="Actualizar un lead",
        description="Actualiza datos de contacto, asignación, temperatura, score o valor estimado de un lead.",
    )
    async def crm_leads_actualizar(
        lead_id: int,
        sucursal_id: int | None = None,
        origen_id: int | None = None,
        estado_id: int | None = None,
        motivo_descarte_id: int | None = None,
        usuario_asignado_id: int | None = None,
        nombre: str | None = None,
        apellido: str | None = None,
        nombre_empresa: str | None = None,
        cargo: str | None = None,
        email: str | None = None,
        telefono: str | None = None,
        usuario_facebook: str | None = None,
        temperatura: str | None = None,
        score: int | None = None,
        valor_estimado: float | None = None,
        moneda_id: int | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            if not claims.is_admin():
                _check_optional_sucursal(claims, sucursal_id)
                actual = await anyio.to_thread.run_sync(
                    lambda: crm_service.leads.obtener_lead(
                        claims.empresa_id, lead_id, include_relaciones=False
                    )
                )
                _check_optional_sucursal(claims, actual.get("sucursal_id"))
            return await anyio.to_thread.run_sync(
                lambda: crm_service.leads.actualizar_lead(
                    claims.empresa_id,
                    lead_id,
                    sucursal_id=sucursal_id,
                    origen_id=origen_id,
                    estado_id=estado_id,
                    motivo_descarte_id=motivo_descarte_id,
                    usuario_asignado_id=usuario_asignado_id,
                    nombre=nombre,
                    apellido=apellido,
                    nombre_empresa=nombre_empresa,
                    cargo=cargo,
                    email=email,
                    telefono=telefono,
                    usuario_facebook=usuario_facebook,
                    temperatura=temperatura,
                    score=score,
                    valor_estimado=valor_estimado,
                    moneda_id=moneda_id,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_leads_cambiar_estado",
        title="Cambiar etapa de un lead",
        description=(
            "Mueve un lead a otro estado del embudo. Si vuelve a una etapa no final sin motivo, "
            "limpia automáticamente motivo_descarte_id."
        ),
    )
    async def crm_leads_cambiar_estado(
        lead_id: int,
        estado_id: int,
        motivo_descarte_id: int | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            if not claims.is_admin():
                actual = await anyio.to_thread.run_sync(
                    lambda: crm_service.leads.obtener_lead(
                        claims.empresa_id, lead_id, include_relaciones=False
                    )
                )
                _check_optional_sucursal(claims, actual.get("sucursal_id"))
            return await anyio.to_thread.run_sync(
                lambda: crm_service.leads.cambiar_estado_lead(
                    claims.empresa_id,
                    lead_id,
                    estado_id=estado_id,
                    motivo_descarte_id=motivo_descarte_id,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_leads_convertir",
        title="Convertir un lead",
        description=(
            "Marca un lead como convertido registrando fecha_conversion y opcionalmente "
            "tercero_empresa_rol_id y estado final. Impide doble conversión."
        ),
    )
    async def crm_leads_convertir(
        lead_id: int,
        tercero_empresa_rol_id: int | None = None,
        estado_id: int | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            if not claims.is_admin():
                actual = await anyio.to_thread.run_sync(
                    lambda: crm_service.leads.obtener_lead(
                        claims.empresa_id, lead_id, include_relaciones=False
                    )
                )
                _check_optional_sucursal(claims, actual.get("sucursal_id"))
            return await anyio.to_thread.run_sync(
                lambda: crm_service.leads.convertir_lead(
                    claims.empresa_id,
                    lead_id,
                    tercero_empresa_rol_id=tercero_empresa_rol_id,
                    estado_id=estado_id,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_leads_eliminar",
        title="Eliminar un lead",
        description="Realiza borrado lógico (soft delete) de un lead de la empresa autenticada.",
    )
    async def crm_leads_eliminar(lead_id: int) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            if not claims.is_admin():
                actual = await anyio.to_thread.run_sync(
                    lambda: crm_service.leads.obtener_lead(
                        claims.empresa_id, lead_id, include_relaciones=False
                    )
                )
                _check_optional_sucursal(claims, actual.get("sucursal_id"))
            await anyio.to_thread.run_sync(crm_service.leads.eliminar_lead, claims.empresa_id, lead_id)
            return {"ok": True, "lead_id": lead_id}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="crm_actividades_listar",
        title="Listar agenda de actividades CRM",
        description=(
            "Lista actividades globales o de un lead específico (LLAMADA, CORREO, REUNION, "
            "WHATSAPP, TAREA, NOTA), con filtros de estado, usuario y solo_vencidas."
        ),
    )
    async def crm_actividades_listar(
        lead_id: int = 0,
        usuario_id: int = 0,
        estado: str = "",
        tipo_actividad: str = "",
        solo_vencidas: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            return await anyio.to_thread.run_sync(
                lambda: crm_service.leads.listar_actividades(
                    claims.empresa_id,
                    sucursal_ids_scope=claims.allowed_sucursal_ids(),
                    lead_id=lead_id,
                    usuario_id=usuario_id,
                    estado=estado,
                    tipo_actividad=tipo_actividad,
                    solo_vencidas=solo_vencidas,
                    page=page,
                    page_size=page_size,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_actividades_crear",
        title="Registrar actividad sobre un lead",
        description=(
            "Crea una actividad de seguimiento (LLAMADA, CORREO, REUNION, WHATSAPP, TAREA, NOTA) "
            "sobre un lead. Usa el usuario autenticado si no se indica usuario_id."
        ),
    )
    async def crm_actividades_crear(
        lead_id: int,
        tipo_actividad: str,
        asunto: str,
        usuario_id: int | None = None,
        fecha_actividad: str | None = None,
        fecha_vencimiento: str | None = None,
        estado: str | None = None,
        observaciones: str | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            if not claims.is_admin():
                lead = await anyio.to_thread.run_sync(
                    lambda: crm_service.leads.obtener_lead(
                        claims.empresa_id, lead_id, include_relaciones=False
                    )
                )
                _check_optional_sucursal(claims, lead.get("sucursal_id"))
            return await anyio.to_thread.run_sync(
                lambda: crm_service.leads.crear_actividad(
                    claims.empresa_id,
                    lead_id,
                    usuario_id if usuario_id is not None else claims.sub,
                    tipo_actividad=tipo_actividad,
                    asunto=asunto,
                    fecha_actividad=fecha_actividad,
                    fecha_vencimiento=fecha_vencimiento,
                    estado=estado,
                    observaciones=observaciones,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_actividades_actualizar",
        title="Actualizar o completar actividad CRM",
        description="Actualiza estado (PENDIENTE/COMPLETADA/CANCELADA), fechas, asunto u observaciones.",
    )
    async def crm_actividades_actualizar(
        actividad_id: int,
        tipo_actividad: str | None = None,
        fecha_actividad: str | None = None,
        fecha_vencimiento: str | None = None,
        estado: str | None = None,
        asunto: str | None = None,
        observaciones: str | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            if not claims.is_admin():
                suc_id = await anyio.to_thread.run_sync(
                    crm_service.leads.obtener_actividad_sucursal, claims.empresa_id, actividad_id
                )
                _check_optional_sucursal(claims, suc_id)
            return await anyio.to_thread.run_sync(
                lambda: crm_service.leads.actualizar_actividad(
                    claims.empresa_id,
                    actividad_id,
                    tipo_actividad=tipo_actividad,
                    fecha_actividad=fecha_actividad,
                    fecha_vencimiento=fecha_vencimiento,
                    estado=estado,
                    asunto=asunto,
                    observaciones=observaciones,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_actividades_eliminar",
        title="Eliminar actividad CRM",
        description="Realiza soft delete de una actividad CRM.",
    )
    async def crm_actividades_eliminar(actividad_id: int) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            if not claims.is_admin():
                suc_id = await anyio.to_thread.run_sync(
                    crm_service.leads.obtener_actividad_sucursal, claims.empresa_id, actividad_id
                )
                _check_optional_sucursal(claims, suc_id)
            await anyio.to_thread.run_sync(
                crm_service.leads.eliminar_actividad, claims.empresa_id, actividad_id
            )
            return {"ok": True, "actividad_id": actividad_id}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="crm_lead_intereses_listar",
        title="Listar intereses en productos de un lead",
        description="Lista los intereses en productos asociados a un lead.",
    )
    async def crm_lead_intereses_listar(lead_id: int) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            if not claims.is_admin():
                lead = await anyio.to_thread.run_sync(
                    lambda: crm_service.leads.obtener_lead(
                        claims.empresa_id, lead_id, include_relaciones=False
                    )
                )
                _check_optional_sucursal(claims, lead.get("sucursal_id"))
            data = await anyio.to_thread.run_sync(
                crm_service.leads.listar_intereses, claims.empresa_id, lead_id
            )
            return {"data": data}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_lead_intereses_gestionar",
        title="Gestionar intereses en productos de un lead",
        description="Permite listar, agregar o eliminar intereses de productos asociados a un lead.",
    )
    async def crm_lead_intereses_gestionar(
        lead_id: int,
        accion: str,
        interes_id: int | None = None,
        empresa_producto_id: int | None = None,
        categoria_id: int | None = None,
        cantidad_estimada: float = 1.0,
        notas: str | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            if not claims.is_admin():
                lead = await anyio.to_thread.run_sync(
                    lambda: crm_service.leads.obtener_lead(
                        claims.empresa_id, lead_id, include_relaciones=False
                    )
                )
                _check_optional_sucursal(claims, lead.get("sucursal_id"))

            act = (accion or "").strip().lower()
            if act == "listar":
                data = await anyio.to_thread.run_sync(
                    crm_service.leads.listar_intereses, claims.empresa_id, lead_id
                )
                return {"data": data}
            if act == "agregar":
                return await anyio.to_thread.run_sync(
                    lambda: crm_service.leads.agregar_interes(
                        claims.empresa_id,
                        lead_id,
                        empresa_producto_id=empresa_producto_id,
                        categoria_id=categoria_id,
                        cantidad_estimada=cantidad_estimada,
                        notas=notas,
                    )
                )
            if act == "eliminar":
                if not interes_id or interes_id <= 0:
                    raise err_validacion("interes_id es obligatorio para eliminar")
                await anyio.to_thread.run_sync(
                    crm_service.leads.eliminar_interes, claims.empresa_id, lead_id, interes_id
                )
                return {"ok": True, "interes_id": interes_id}
            raise err_validacion("accion debe ser 'listar', 'agregar' o 'eliminar'")
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    # =====================================================================
    # 3. OPORTUNIDADES, ÍTEMS, COTIZACIONES Y CONVERSIÓN A VENTA
    # =====================================================================

    @mcp.tool(
        name="crm_oportunidades_listar",
        title="Listar oportunidades CRM",
        description=(
            "Lista oportunidades del pipeline con filtros por etapa, lead, campaña, prioridad "
            "(BAJA/MEDIA/ALTA) y texto libre, respetando sucursales autorizadas."
        ),
    )
    async def crm_oportunidades_listar(
        estado_oportunidad_id: int = 0,
        lead_id: int = 0,
        campana_id: int = 0,
        prioridad: str = "",
        q: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            return await anyio.to_thread.run_sync(
                lambda: crm_service.oportunidades.listar_oportunidades(
                    claims.empresa_id,
                    sucursal_ids_scope=claims.allowed_sucursal_ids(),
                    estado_oportunidad_id=estado_oportunidad_id,
                    lead_id=lead_id,
                    campana_id=campana_id,
                    prioridad=prioridad,
                    q=q,
                    page=page,
                    page_size=page_size,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="crm_oportunidades_obtener",
        title="Obtener detalle de oportunidad",
        description="Obtiene una oportunidad por ID incluyendo sus ítems (con stock disponible) y cotizaciones.",
    )
    async def crm_oportunidades_obtener(oportunidad_id: int) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            op = await anyio.to_thread.run_sync(
                crm_service.oportunidades.obtener_oportunidad, claims.empresa_id, oportunidad_id
            )
            _check_optional_sucursal(claims, op.get("sucursal_id"))
            return op
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_oportunidades_crear",
        title="Crear una oportunidad",
        description=(
            "Crea una oportunidad en el pipeline comercial. Hereda probabilidad_pct de la etapa "
            "y marca fecha_cierre_real automáticamente si la etapa es ganada o perdida."
        ),
    )
    async def crm_oportunidades_crear(
        estado_oportunidad_id: int,
        titulo: str,
        sucursal_id: int | None = None,
        lead_id: int | None = None,
        campana_id: int | None = None,
        tercero_id: int | None = None,
        lista_precio_id: int | None = None,
        motivo_descarte_id: int | None = None,
        usuario_asignado_id: int | None = None,
        descripcion: str | None = None,
        nombre_cliente: str | None = None,
        valor_estimado: float | None = None,
        moneda_id: int | None = None,
        probabilidad_pct: int | None = None,
        fecha_cierre_estimada: str | None = None,
        prioridad: str | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            _check_optional_sucursal(claims, sucursal_id)
            return await anyio.to_thread.run_sync(
                lambda: crm_service.oportunidades.crear_oportunidad(
                    claims.empresa_id,
                    claims.sub,
                    estado_oportunidad_id=estado_oportunidad_id,
                    titulo=titulo,
                    sucursal_id=sucursal_id,
                    lead_id=lead_id,
                    campana_id=campana_id,
                    tercero_id=tercero_id,
                    lista_precio_id=lista_precio_id,
                    motivo_descarte_id=motivo_descarte_id,
                    usuario_asignado_id=usuario_asignado_id,
                    descripcion=descripcion,
                    nombre_cliente=nombre_cliente,
                    valor_estimado=valor_estimado,
                    moneda_id=moneda_id,
                    probabilidad_pct=probabilidad_pct,
                    fecha_cierre_estimada=fecha_cierre_estimada,
                    prioridad=prioridad,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_oportunidades_actualizar",
        title="Actualizar una oportunidad",
        description="Actualiza campos comerciales o ERP de una oportunidad.",
    )
    async def crm_oportunidades_actualizar(
        oportunidad_id: int,
        sucursal_id: int | None = None,
        lead_id: int | None = None,
        campana_id: int | None = None,
        tercero_id: int | None = None,
        lista_precio_id: int | None = None,
        estado_oportunidad_id: int | None = None,
        motivo_descarte_id: int | None = None,
        usuario_asignado_id: int | None = None,
        titulo: str | None = None,
        descripcion: str | None = None,
        nombre_cliente: str | None = None,
        valor_estimado: float | None = None,
        moneda_id: int | None = None,
        probabilidad_pct: int | None = None,
        fecha_cierre_estimada: str | None = None,
        prioridad: str | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            if not claims.is_admin():
                _check_optional_sucursal(claims, sucursal_id)
                actual = await anyio.to_thread.run_sync(
                    lambda: crm_service.oportunidades.obtener_oportunidad(
                        claims.empresa_id, oportunidad_id, include_relaciones=False
                    )
                )
                _check_optional_sucursal(claims, actual.get("sucursal_id"))
            return await anyio.to_thread.run_sync(
                lambda: crm_service.oportunidades.actualizar_oportunidad(
                    claims.empresa_id,
                    oportunidad_id,
                    sucursal_id=sucursal_id,
                    lead_id=lead_id,
                    campana_id=campana_id,
                    tercero_id=tercero_id,
                    lista_precio_id=lista_precio_id,
                    estado_oportunidad_id=estado_oportunidad_id,
                    motivo_descarte_id=motivo_descarte_id,
                    usuario_asignado_id=usuario_asignado_id,
                    titulo=titulo,
                    descripcion=descripcion,
                    nombre_cliente=nombre_cliente,
                    valor_estimado=valor_estimado,
                    moneda_id=moneda_id,
                    probabilidad_pct=probabilidad_pct,
                    fecha_cierre_estimada=fecha_cierre_estimada,
                    prioridad=prioridad,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_oportunidades_cambiar_estado",
        title="Cambiar etapa de oportunidad",
        description=(
            "Mueve la oportunidad a otra etapa, actualizando probabilidad_pct y fecha_cierre_real "
            "(si es etapa ganada/perdida) y limpiando motivo_descarte_id si no es perdida."
        ),
    )
    async def crm_oportunidades_cambiar_estado(
        oportunidad_id: int,
        estado_oportunidad_id: int,
        motivo_descarte_id: int | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            if not claims.is_admin():
                actual = await anyio.to_thread.run_sync(
                    lambda: crm_service.oportunidades.obtener_oportunidad(
                        claims.empresa_id, oportunidad_id, include_relaciones=False
                    )
                )
                _check_optional_sucursal(claims, actual.get("sucursal_id"))
            return await anyio.to_thread.run_sync(
                lambda: crm_service.oportunidades.cambiar_estado_oportunidad(
                    claims.empresa_id,
                    oportunidad_id,
                    estado_oportunidad_id=estado_oportunidad_id,
                    motivo_descarte_id=motivo_descarte_id,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_oportunidades_eliminar",
        title="Eliminar una oportunidad",
        description="Realiza soft delete de una oportunidad CRM.",
    )
    async def crm_oportunidades_eliminar(oportunidad_id: int) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            if not claims.is_admin():
                actual = await anyio.to_thread.run_sync(
                    lambda: crm_service.oportunidades.obtener_oportunidad(
                        claims.empresa_id, oportunidad_id, include_relaciones=False
                    )
                )
                _check_optional_sucursal(claims, actual.get("sucursal_id"))
            await anyio.to_thread.run_sync(
                crm_service.oportunidades.eliminar_oportunidad, claims.empresa_id, oportunidad_id
            )
            return {"ok": True, "oportunidad_id": oportunidad_id}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="crm_oportunidad_items_listar",
        title="Listar ítems (artículos) de una oportunidad",
        description="Lista los artículos cotizables de una oportunidad con su stock disponible.",
    )
    async def crm_oportunidad_items_listar(oportunidad_id: int) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            if not claims.is_admin():
                actual = await anyio.to_thread.run_sync(
                    lambda: crm_service.oportunidades.obtener_oportunidad(
                        claims.empresa_id, oportunidad_id, include_relaciones=False
                    )
                )
                _check_optional_sucursal(claims, actual.get("sucursal_id"))
            data = await anyio.to_thread.run_sync(
                crm_service.oportunidades.listar_items, claims.empresa_id, oportunidad_id
            )
            return {"data": data}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_oportunidad_items_gestionar",
        title="Gestionar ítems (artículos) de una oportunidad",
        description=(
            "Lista, agrega, actualiza o elimina artículos en una oportunidad, calculando "
            "descuento/IVA automáticamente, consultando stock disponible y sincronizando "
            "el valor_estimado de la oportunidad."
        ),
    )
    async def crm_oportunidad_items_gestionar(
        oportunidad_id: int,
        accion: str,
        item_id: int | None = None,
        articulo_id: int | None = None,
        cantidad: float | None = None,
        precio_unitario: float | None = None,
        descuento_pct: float | None = None,
        impuesto_pct: float | None = None,
        lista_precio_id: int | None = None,
        descripcion: str | None = None,
        notas: str | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            if not claims.is_admin():
                actual = await anyio.to_thread.run_sync(
                    lambda: crm_service.oportunidades.obtener_oportunidad(
                        claims.empresa_id, oportunidad_id, include_relaciones=False
                    )
                )
                _check_optional_sucursal(claims, actual.get("sucursal_id"))

            act = (accion or "").strip().lower()
            if act == "listar":
                data = await anyio.to_thread.run_sync(
                    crm_service.oportunidades.listar_items, claims.empresa_id, oportunidad_id
                )
                return {"data": data}
            if act == "agregar":
                if not articulo_id or cantidad is None:
                    raise err_validacion("articulo_id y cantidad son obligatorios para agregar")
                return await anyio.to_thread.run_sync(
                    lambda: crm_service.oportunidades.agregar_item(
                        claims.empresa_id,
                        oportunidad_id,
                        articulo_id=articulo_id,
                        cantidad=cantidad,
                        precio_unitario=precio_unitario,
                        descuento_pct=0.0 if descuento_pct is None else descuento_pct,
                        impuesto_pct=impuesto_pct,
                        lista_precio_id=lista_precio_id,
                        descripcion=descripcion,
                        notas=notas,
                    )
                )
            if act == "actualizar":
                if not item_id or item_id <= 0:
                    raise err_validacion("item_id es obligatorio para actualizar")
                return await anyio.to_thread.run_sync(
                    lambda: crm_service.oportunidades.actualizar_item(
                        claims.empresa_id,
                        oportunidad_id,
                        item_id,
                        cantidad=cantidad,
                        precio_unitario=precio_unitario,
                        descuento_pct=descuento_pct,
                        impuesto_pct=impuesto_pct,
                        lista_precio_id=lista_precio_id,
                        descripcion=descripcion,
                        notas=notas,
                    )
                )
            if act == "eliminar":
                if not item_id or item_id <= 0:
                    raise err_validacion("item_id es obligatorio para eliminar")
                await anyio.to_thread.run_sync(
                    crm_service.oportunidades.eliminar_item,
                    claims.empresa_id,
                    oportunidad_id,
                    item_id,
                )
                return {"ok": True, "item_id": item_id}
            raise err_validacion("accion debe ser 'listar', 'agregar', 'actualizar' o 'eliminar'")
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_cotizaciones_crear",
        title="Crear cotización versionada",
        description=(
            "Genera una cotización formal con consecutivo COT automático y versión incremental. "
            "Si no se envían detalles, toma automáticamente los ítems actuales de la oportunidad."
        ),
    )
    async def crm_cotizaciones_crear(
        oportunidad_id: int,
        fecha_emision: str | None = None,
        fecha_validez: str | None = None,
        tercero_id: int | None = None,
        lista_precio_id: int | None = None,
        moneda_id: int | None = None,
        condiciones_comerciales: str | None = None,
        notas: str | None = None,
        detalles: list[CotizacionDetalleSchema] | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            if not claims.is_admin():
                actual = await anyio.to_thread.run_sync(
                    lambda: crm_service.oportunidades.obtener_oportunidad(
                        claims.empresa_id, oportunidad_id, include_relaciones=False
                    )
                )
                _check_optional_sucursal(claims, actual.get("sucursal_id"))

            det_dicts = [d.model_dump() for d in detalles] if detalles else None
            return await anyio.to_thread.run_sync(
                lambda: crm_service.oportunidades.crear_cotizacion(
                    claims.empresa_id,
                    oportunidad_id,
                    claims.sub,
                    fecha_emision=fecha_emision,
                    fecha_validez=fecha_validez,
                    tercero_id=tercero_id,
                    lista_precio_id=lista_precio_id,
                    moneda_id=moneda_id,
                    condiciones_comerciales=condiciones_comerciales,
                    notas=notas,
                    detalles=det_dicts,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="crm_cotizaciones_listar",
        title="Listar cotizaciones de una oportunidad",
        description="Lista todas las versiones de cotización asociadas a una oportunidad.",
    )
    async def crm_cotizaciones_listar(oportunidad_id: int) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            if not claims.is_admin():
                actual = await anyio.to_thread.run_sync(
                    lambda: crm_service.oportunidades.obtener_oportunidad(
                        claims.empresa_id, oportunidad_id, include_relaciones=False
                    )
                )
                _check_optional_sucursal(claims, actual.get("sucursal_id"))
            data = await anyio.to_thread.run_sync(
                crm_service.oportunidades.listar_cotizaciones, claims.empresa_id, oportunidad_id
            )
            return {"data": data}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="crm_cotizaciones_obtener",
        title="Obtener detalle de una cotización",
        description="Obtiene una cotización por ID junto con sus líneas detalladas.",
    )
    async def crm_cotizaciones_obtener(cotizacion_id: int) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            cot = await anyio.to_thread.run_sync(
                crm_service.oportunidades.obtener_cotizacion, claims.empresa_id, cotizacion_id
            )
            _check_optional_sucursal(claims, cot.get("sucursal_id"))
            return cot
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_cotizaciones_cambiar_estado",
        title="Cambiar estado de una cotización",
        description="Cambia el estado de una cotización (BORRADOR, ENVIADA, APROBADA, RECHAZADA, VENCIDA).",
    )
    async def crm_cotizaciones_cambiar_estado(cotizacion_id: int, estado: str) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            if not claims.is_admin():
                cot = await anyio.to_thread.run_sync(
                    crm_service.oportunidades.obtener_cotizacion, claims.empresa_id, cotizacion_id
                )
                _check_optional_sucursal(claims, cot.get("sucursal_id"))
            return await anyio.to_thread.run_sync(
                crm_service.oportunidades.cambiar_estado_cotizacion,
                claims.empresa_id,
                cotizacion_id,
                estado,
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_cotizaciones_nueva_version",
        title="Crear nueva versión de cotización",
        description="Clona una cotización existente en una nueva versión incremental con nuevo consecutivo.",
    )
    async def crm_cotizaciones_nueva_version(cotizacion_id: int) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            if not claims.is_admin():
                cot = await anyio.to_thread.run_sync(
                    crm_service.oportunidades.obtener_cotizacion, claims.empresa_id, cotizacion_id
                )
                _check_optional_sucursal(claims, cot.get("sucursal_id"))
            return await anyio.to_thread.run_sync(
                crm_service.oportunidades.nueva_version_cotizacion,
                claims.empresa_id,
                cotizacion_id,
                claims.sub,
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_oportunidades_convertir_venta",
        title="Convertir oportunidad o cotización en venta",
        description=(
            "Genera una venta real en el módulo de Ventas desde una oportunidad (o cotización específica), "
            "descontando inventario, acumulando/redimiendo lealtad, marcando la cotización APROBADA "
            "y moviendo la oportunidad a la etapa ganada (100%)."
        ),
    )
    async def crm_oportunidades_convertir_venta(
        oportunidad_id: int,
        cotizacion_id: int | None = None,
        sucursal_id: int | None = None,
        ubicacion_id: int | None = None,
        cliente_id: int | None = None,
        estado: str | None = None,
        fecha_venta: str | None = None,
        fecha_vencimiento: str | None = None,
        observaciones: str | None = None,
        puntos_redimir: int | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            if not claims.is_admin():
                actual = await anyio.to_thread.run_sync(
                    lambda: crm_service.oportunidades.obtener_oportunidad(
                        claims.empresa_id, oportunidad_id, include_relaciones=False
                    )
                )
                _check_optional_sucursal(claims, actual.get("sucursal_id"))
                target_suc = sucursal_id or actual.get("sucursal_id") or claims.sucursal_id
                require_sucursal(claims, int(target_suc))

            return await anyio.to_thread.run_sync(
                lambda: crm_service.oportunidades.convertir_a_venta(
                    claims.empresa_id,
                    oportunidad_id,
                    claims.sub,
                    claims.sucursal_id,
                    cotizacion_id=cotizacion_id,
                    sucursal_id=sucursal_id,
                    ubicacion_id=ubicacion_id,
                    cliente_id=cliente_id,
                    estado=estado,
                    fecha_venta=fecha_venta,
                    fecha_vencimiento=fecha_vencimiento,
                    observaciones=observaciones,
                    puntos_redimir=puntos_redimir,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    # =====================================================================
    # 4. CAMPAÑAS DE MARKETING, ATRIBUCIÓN DE LEADS Y GASTOS
    # =====================================================================

    @mcp.tool(
        name="crm_campanas_listar",
        title="Listar campañas de marketing",
        description="Lista campañas con filtros por estado, tipo, origen, fechas y búsqueda libre.",
    )
    async def crm_campanas_listar(
        estado: str = "",
        tipo_campana_id: int = 0,
        origen_id: int = 0,
        fecha_desde: str = "",
        fecha_hasta: str = "",
        q: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            return await anyio.to_thread.run_sync(
                lambda: crm_service.campanas.listar_campanas(
                    claims.empresa_id,
                    estado=estado,
                    tipo_campana_id=tipo_campana_id,
                    origen_id=origen_id,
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
        name="crm_campanas_obtener",
        title="Obtener campaña e indicadores",
        description=(
            "Obtiene una campaña por ID junto con sus indicadores (total_leads, gasto_acumulado, "
            "presupuesto_disponible y gastos_por_moneda)."
        ),
    )
    async def crm_campanas_obtener(campana_id: int) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            return await anyio.to_thread.run_sync(
                crm_service.campanas.obtener_campana, claims.empresa_id, campana_id
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_campanas_crear",
        title="Crear campaña de marketing",
        description=(
            "Crea una nueva campaña validando tipo activo, fechas (fecha_fin >= fecha_inicio) "
            "y exigiendo moneda_id cuando se define presupuesto."
        ),
    )
    async def crm_campanas_crear(
        tipo_campana_id: int,
        nombre: str,
        fecha_inicio: str,
        fecha_fin: str | None = None,
        origen_id: int | None = None,
        moneda_id: int | None = None,
        presupuesto: float | None = None,
        descripcion: str | None = None,
        objetivo: str | None = None,
        estado: str | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            return await anyio.to_thread.run_sync(
                lambda: crm_service.campanas.crear_campana(
                    claims.empresa_id,
                    claims.sub,
                    tipo_campana_id=tipo_campana_id,
                    nombre=nombre,
                    fecha_inicio=fecha_inicio,
                    fecha_fin=fecha_fin,
                    origen_id=origen_id,
                    moneda_id=moneda_id,
                    presupuesto=presupuesto,
                    descripcion=descripcion,
                    objetivo=objetivo,
                    estado=estado,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_campanas_actualizar",
        title="Actualizar campaña de marketing",
        description="Actualiza datos de una campaña no finalizada validando fechas y moneda compatible.",
    )
    async def crm_campanas_actualizar(
        campana_id: int,
        tipo_campana_id: int | None = None,
        origen_id: int | None = None,
        moneda_id: int | None = None,
        nombre: str | None = None,
        descripcion: str | None = None,
        objetivo: str | None = None,
        fecha_inicio: str | None = None,
        fecha_fin: str | None = None,
        presupuesto: float | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            return await anyio.to_thread.run_sync(
                lambda: crm_service.campanas.actualizar_campana(
                    claims.empresa_id,
                    campana_id,
                    tipo_campana_id=tipo_campana_id,
                    origen_id=origen_id,
                    moneda_id=moneda_id,
                    nombre=nombre,
                    descripcion=descripcion,
                    objetivo=objetivo,
                    fecha_inicio=fecha_inicio,
                    fecha_fin=fecha_fin,
                    presupuesto=presupuesto,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_campanas_cambiar_estado",
        title="Cambiar estado de campaña",
        description=(
            "Aplica la máquina de estados de campañas (BORRADOR, PROGRAMADA, ACTIVA, PAUSADA, FINALIZADA). "
            "No permite transiciones desde FINALIZADA."
        ),
    )
    async def crm_campanas_cambiar_estado(campana_id: int, estado: str) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            return await anyio.to_thread.run_sync(
                crm_service.campanas.cambiar_estado_campana,
                claims.empresa_id,
                campana_id,
                estado,
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="crm_campanas_leads_listar",
        title="Listar leads asociados a una campaña",
        description="Lista los leads atribuidos a una campaña con sus parámetros UTM.",
    )
    async def crm_campanas_leads_listar(
        campana_id: int, page: int = 1, page_size: int = 20
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            return await anyio.to_thread.run_sync(
                lambda: crm_service.campanas.listar_leads_campana(
                    claims.empresa_id, campana_id, page=page, page_size=page_size
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_campanas_leads_gestionar",
        title="Gestionar atribución de leads en campaña",
        description=(
            "Permite listar, asociar o desasociar leads en una campaña con parámetros UTM "
            "y tipo_atribucion ('first_touch', 'last_touch', 'influencia'). "
            "Solo campañas PROGRAMADA/ACTIVA/PAUSADA aceptan nuevos leads y cada lead tiene máximo un first_touch."
        ),
    )
    async def crm_campanas_leads_gestionar(
        campana_id: int,
        accion: str,
        lead_id: int | None = None,
        tipo_atribucion: str | None = None,
        fecha_asociacion: str | None = None,
        utm_source: str | None = None,
        utm_medium: str | None = None,
        utm_campaign: str | None = None,
        utm_content: str | None = None,
        utm_term: str | None = None,
        landing_page: str | None = None,
        referrer_url: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            act = (accion or "").strip().lower()
            if act == "listar":
                return await anyio.to_thread.run_sync(
                    lambda: crm_service.campanas.listar_leads_campana(
                        claims.empresa_id, campana_id, page=page, page_size=page_size
                    )
                )
            if act == "asociar":
                if not lead_id or lead_id <= 0:
                    raise err_validacion("lead_id es obligatorio para asociar")
                return await anyio.to_thread.run_sync(
                    lambda: crm_service.campanas.asociar_lead(
                        claims.empresa_id,
                        campana_id,
                        lead_id,
                        tipo_atribucion=tipo_atribucion,
                        fecha_asociacion=fecha_asociacion,
                        utm_source=utm_source,
                        utm_medium=utm_medium,
                        utm_campaign=utm_campaign,
                        utm_content=utm_content,
                        utm_term=utm_term,
                        landing_page=landing_page,
                        referrer_url=referrer_url,
                    )
                )
            if act == "desasociar":
                if not lead_id or lead_id <= 0:
                    raise err_validacion("lead_id es obligatorio para desasociar")
                await anyio.to_thread.run_sync(
                    crm_service.campanas.desasociar_lead, claims.empresa_id, campana_id, lead_id
                )
                return {"ok": True, "campana_id": campana_id, "lead_id": lead_id}
            raise err_validacion("accion debe ser 'listar', 'asociar' o 'desasociar'")
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="crm_campanas_gastos_listar",
        title="Listar gastos de una campaña",
        description="Lista los gastos registrados en una campaña de marketing.",
    )
    async def crm_campanas_gastos_listar(
        campana_id: int, page: int = 1, page_size: int = 20
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            return await anyio.to_thread.run_sync(
                lambda: crm_service.campanas.listar_gastos(
                    claims.empresa_id, campana_id, page=page, page_size=page_size
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="crm_campanas_gastos_gestionar",
        title="Gestionar gastos de una campaña",
        description=(
            "Permite listar, crear o eliminar gastos de una campaña, validando compatibilidad "
            "de moneda y bloqueando cambios si la campaña está FINALIZADA."
        ),
    )
    async def crm_campanas_gastos_gestionar(
        accion: str,
        campana_id: int | None = None,
        gasto_id: int | None = None,
        fecha: str | None = None,
        concepto: str | None = None,
        valor: float | None = None,
        moneda_id: int | None = None,
        categoria_gasto: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        try:
            claims = await _require_crm_claims()
            act = (accion or "").strip().lower()
            if act == "listar":
                if not campana_id or campana_id <= 0:
                    raise err_validacion("campana_id es obligatorio para listar gastos")
                return await anyio.to_thread.run_sync(
                    lambda: crm_service.campanas.listar_gastos(
                        claims.empresa_id, campana_id, page=page, page_size=page_size
                    )
                )
            if act == "crear":
                if not campana_id or not fecha or not concepto or valor is None or not moneda_id:
                    raise err_validacion(
                        "campana_id, fecha, concepto, valor y moneda_id son obligatorios para crear gasto"
                    )
                return await anyio.to_thread.run_sync(
                    lambda: crm_service.campanas.crear_gasto(
                        claims.empresa_id,
                        claims.sub,
                        campana_id,
                        fecha=fecha,
                        concepto=concepto,
                        valor=valor,
                        moneda_id=moneda_id,
                        categoria_gasto=categoria_gasto,
                    )
                )
            if act == "eliminar":
                if not gasto_id or gasto_id <= 0:
                    raise err_validacion("gasto_id es obligatorio para eliminar")
                await anyio.to_thread.run_sync(
                    crm_service.campanas.eliminar_gasto, claims.empresa_id, gasto_id
                )
                return {"ok": True, "gasto_id": gasto_id}
            raise err_validacion("accion debe ser 'listar', 'crear' o 'eliminar'")
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err
