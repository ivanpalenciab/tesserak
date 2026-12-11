"""Herramientas MCP de Lealtad (por defecto solo lectura, con 3 niveles RBAC idénticos al backend)."""

from __future__ import annotations

from typing import Any

import anyio
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from tesserak_mcp.auth.claims import Claims
from tesserak_mcp.auth.context import (
    SessionTokenStore,
    require_admin,
    require_permission,
    resolve_current_claims,
)
from tesserak_mcp.auth.service import AuthService
from tesserak_mcp.errors import AppError, err_validacion
from tesserak_mcp.lealtad.service import LealtadService


def register_lealtad_tools(
    mcp: MCPServer,
    auth_service: AuthService,
    lealtad_service: LealtadService,
    session_store: SessionTokenStore | None = None,
    *,
    enable_write_tools: bool = False,
) -> None:
    """Registra herramientas MCP de Lealtad (lectura siempre; escritura según enable_write_tools)."""

    async def _require_claims() -> Claims:
        return await anyio.to_thread.run_sync(resolve_current_claims, auth_service, session_store)

    def write_tool(*args: Any, **kwargs: Any):
        if not enable_write_tools:
            return lambda fn: fn
        return mcp.tool(*args, **kwargs)

    # =====================================================================
    # LECTURA — Administración de planes y reglas (ADMINISTRADOR)
    # =====================================================================

    @mcp.tool(
        name="lealtad_monedas_listar",
        title="Listar monedas para planes de lealtad",
        description="Lista las monedas disponibles para configurar planes y reglas de lealtad. Requiere ADMINISTRADOR.",
    )
    async def lealtad_monedas_listar() -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            items = await anyio.to_thread.run_sync(lealtad_service.programas.listar_monedas)
            return {"data": items}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="lealtad_programas_listar",
        title="Listar planes de lealtad",
        description=(
            "Lista planes de lealtad visibles para la empresa (GLOBAL, COALICION y LOCAL propios) "
            "con su adhesión y conteo de empresas adheridas. Requiere ADMINISTRADOR."
        ),
    )
    async def lealtad_programas_listar(
        search: str = "",
        alcance: str = "",
        estado: str = "",
        solo_adheridos: bool = False,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            return await anyio.to_thread.run_sync(
                lambda: lealtad_service.programas.listar_programas(
                    claims,
                    search=search,
                    alcance=alcance,
                    estado=estado,
                    solo_adheridos=solo_adheridos,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="lealtad_programas_obtener",
        title="Obtener plan de lealtad por ID",
        description="Obtiene el detalle de un plan de lealtad y el estado de adhesión de la empresa. Requiere ADMINISTRADOR.",
    )
    async def lealtad_programas_obtener(programa_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            return await anyio.to_thread.run_sync(
                lealtad_service.programas.obtener_programa, claims, programa_id
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="lealtad_programas_empresas_listar",
        title="Listar empresas adheridas a un plan",
        description="Lista las empresas adheridas a un plan de lealtad (requiere administrar el plan).",
    )
    async def lealtad_programas_empresas_listar(programa_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            items = await anyio.to_thread.run_sync(
                lealtad_service.programas.listar_empresas_adheridas, claims, programa_id
            )
            return {"data": items}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="lealtad_reglas_listar",
        title="Listar reglas de acumulación de un plan",
        description="Lista reglas globales y propias de la empresa en un plan de lealtad. Requiere ADMINISTRADOR.",
    )
    async def lealtad_reglas_listar(programa_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            return await anyio.to_thread.run_sync(
                lealtad_service.programas.listar_reglas, claims, programa_id
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="lealtad_conciliacion_obtener",
        title="Obtener conciliación de puntos de coalición",
        description=(
            "Genera el reporte de conciliación por empresa (emitidos, redimidos, reversados, "
            "vencidos y balance neto) de un plan. Requiere administrar el plan."
        ),
    )
    async def lealtad_conciliacion_obtener(
        programa_id: int,
        fecha_desde: str = "",
        fecha_hasta: str = "",
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            return await anyio.to_thread.run_sync(
                lambda: lealtad_service.programas.obtener_conciliacion(
                    claims, programa_id, fecha_desde=fecha_desde, fecha_hasta=fecha_hasta
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    # =====================================================================
    # LECTURA — Consultas de Ventas / Operación
    # =====================================================================

    @mcp.tool(
        name="lealtad_programas_operacion_listar",
        title="Listar planes de lealtad adheridos",
        description="Lista los planes de lealtad activamente adheridos de la empresa. Requiere can_access_ventas.",
    )
    async def lealtad_programas_operacion_listar() -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_access_ventas)
            items = await anyio.to_thread.run_sync(
                lealtad_service.operacion.listar_programas_operacion, claims.empresa_id
            )
            return {"data": items}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="lealtad_cuenta_cliente_consultar",
        title="Consultar cuenta y saldo de lealtad por cliente",
        description=(
            "Consulta si un tercero cliente tiene cuenta activa de lealtad, su saldo de puntos "
            "y el valor máximo de descuento aplicable. Requiere can_access_ventas."
        ),
    )
    async def lealtad_cuenta_cliente_consultar(tercero_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_access_ventas)
            return await anyio.to_thread.run_sync(
                lealtad_service.operacion.consultar_cuenta_por_cliente,
                claims.empresa_id,
                tercero_id,
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="lealtad_paises_listar",
        title="Listar países para miembros de lealtad",
        description="Lista países disponibles para registro/búsqueda de miembros. Requiere can_manage_operacion.",
    )
    async def lealtad_paises_listar() -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            items = await anyio.to_thread.run_sync(lealtad_service.operacion.listar_paises)
            return {"data": items}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="lealtad_clientes_disponibles_listar",
        title="Listar clientes disponibles para inscribir en lealtad",
        description="Lista terceros con rol CLIENTE activos de la empresa. Requiere can_manage_operacion.",
    )
    async def lealtad_clientes_disponibles_listar(search: str = "") -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            items = await anyio.to_thread.run_sync(
                lealtad_service.operacion.listar_clientes_disponibles, claims.empresa_id, search
            )
            return {"data": items}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="lealtad_miembros_buscar",
        title="Buscar miembro de lealtad por documento",
        description="Busca la identidad global de un miembro por país, tipo y número de documento. Requiere can_manage_operacion.",
    )
    async def lealtad_miembros_buscar(
        pais_id: int,
        tipo_identificacion: str,
        numero_identificacion: str,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            return await anyio.to_thread.run_sync(
                lealtad_service.operacion.buscar_miembro_por_documento,
                pais_id,
                tipo_identificacion,
                numero_identificacion,
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="lealtad_cuentas_listar",
        title="Listar cuentas de lealtad",
        description="Lista cuentas de lealtad en planes adheridos de la empresa con saldo y valor estimado. Requiere can_manage_operacion.",
    )
    async def lealtad_cuentas_listar(
        programa_id: int = 0,
        estado: str = "",
        search: str = "",
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            items = await anyio.to_thread.run_sync(
                lambda: lealtad_service.operacion.listar_cuentas(
                    claims.empresa_id, programa_id=programa_id, estado=estado, search=search
                )
            )
            return {"data": items}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @mcp.tool(
        name="lealtad_cuentas_transacciones_listar",
        title="Listar historial de transacciones de una cuenta",
        description="Lista hasta las últimas 100 transacciones (acumulación, redención, ajuste, reverso, vencimiento) de una cuenta. Requiere can_manage_operacion.",
    )
    async def lealtad_cuentas_transacciones_listar(cuenta_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            items = await anyio.to_thread.run_sync(
                lealtad_service.operacion.listar_transacciones_cuenta, claims.empresa_id, cuenta_id
            )
            return {"data": items}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    # =====================================================================
    # ESCRITURA — Administración (MCP_ENABLE_WRITE_TOOLS=true)
    # =====================================================================

    @write_tool(
        name="lealtad_programas_crear",
        title="Crear plan de lealtad",
        description="Crea un plan de lealtad (LOCAL, COALICION o GLOBAL). Requiere ADMINISTRADOR.",
    )
    async def lealtad_programas_crear(
        codigo: str,
        nombre: str,
        moneda_referencia_id: int,
        valor_punto_redencion: float,
        descripcion: str | None = None,
        alcance: str = "LOCAL",
        dias_vencimiento: int | None = None,
        estado: str = "ACTIVO",
        fecha_inicio: str | None = None,
        fecha_fin: str | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            return await anyio.to_thread.run_sync(
                lambda: lealtad_service.programas.crear_programa(
                    claims,
                    codigo=codigo,
                    nombre=nombre,
                    moneda_referencia_id=moneda_referencia_id,
                    valor_punto_redencion=valor_punto_redencion,
                    descripcion=descripcion,
                    alcance=alcance,
                    dias_vencimiento=dias_vencimiento,
                    estado=estado,
                    fecha_inicio=fecha_inicio,
                    fecha_fin=fecha_fin,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="lealtad_programas_actualizar",
        title="Actualizar plan de lealtad",
        description="Actualiza un plan de lealtad existente. Requiere ADMINISTRADOR propietario/global.",
    )
    async def lealtad_programas_actualizar(
        programa_id: int,
        codigo: str | None = None,
        nombre: str | None = None,
        descripcion: str | None = None,
        moneda_referencia_id: int | None = None,
        valor_punto_redencion: float | None = None,
        dias_vencimiento: int | None = None,
        limpiar_dias_vencimiento: bool = False,
        estado: str | None = None,
        fecha_inicio: str | None = None,
        fecha_fin: str | None = None,
        limpiar_fecha_fin: bool = False,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            return await anyio.to_thread.run_sync(
                lambda: lealtad_service.programas.actualizar_programa(
                    claims,
                    programa_id,
                    codigo=codigo,
                    nombre=nombre,
                    descripcion=descripcion,
                    moneda_referencia_id=moneda_referencia_id,
                    valor_punto_redencion=valor_punto_redencion,
                    dias_vencimiento=dias_vencimiento,
                    limpiar_dias_vencimiento=limpiar_dias_vencimiento,
                    estado=estado,
                    fecha_inicio=fecha_inicio,
                    fecha_fin=fecha_fin,
                    limpiar_fecha_fin=limpiar_fecha_fin,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="lealtad_programas_eliminar",
        title="Eliminar plan de lealtad",
        description="Realiza soft delete de un plan de lealtad no-sistema y desactiva sus adhesiones. Requiere ADMINISTRADOR.",
    )
    async def lealtad_programas_eliminar(programa_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            await anyio.to_thread.run_sync(
                lealtad_service.programas.eliminar_programa, claims, programa_id
            )
            return {"ok": True, "programa_id": programa_id}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="lealtad_programas_adhesion_gestionar",
        title="Gestionar adhesión de la empresa a un plan",
        description="Adhiere, actualiza o desadhiere la empresa a un plan (accion: 'adherir'|'actualizar'|'desadherir'). Requiere ADMINISTRADOR.",
    )
    async def lealtad_programas_adhesion_gestionar(
        programa_id: int,
        accion: str,
        permite_acumular: bool | None = None,
        permite_redimir: bool | None = None,
        es_programa_principal: bool | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            act = accion.strip().lower()
            if act == "adherir":
                return await anyio.to_thread.run_sync(
                    lambda: lealtad_service.programas.adherir_empresa(
                        claims,
                        programa_id,
                        permite_acumular=True if permite_acumular is None else permite_acumular,
                        permite_redimir=True if permite_redimir is None else permite_redimir,
                        es_programa_principal=False if es_programa_principal is None else es_programa_principal,
                    )
                )
            if act == "actualizar":
                return await anyio.to_thread.run_sync(
                    lambda: lealtad_service.programas.actualizar_adhesion(
                        claims,
                        programa_id,
                        permite_acumular=permite_acumular,
                        permite_redimir=permite_redimir,
                        es_programa_principal=es_programa_principal,
                    )
                )
            if act == "desadherir":
                await anyio.to_thread.run_sync(
                    lealtad_service.programas.desadherir_empresa, claims, programa_id
                )
                return {"ok": True, "programa_id": programa_id}
            raise err_validacion("accion debe ser 'adherir', 'actualizar' o 'desadherir'")
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="lealtad_reglas_crear",
        title="Crear regla de acumulación",
        description="Crea una regla (POR_MONTO, BONO_FIJO, MULTIPLICADOR) global o de empresa en un plan. Requiere ADMINISTRADOR.",
    )
    async def lealtad_reglas_crear(
        programa_id: int,
        nombre: str,
        puntos_por_monto: float,
        es_global: bool = False,
        tipo_regla: str = "POR_MONTO",
        monto_base: float | None = None,
        compra_minima: float = 0.0,
        moneda_id: int | None = None,
        prioridad: int = 100,
        fecha_inicio: str | None = None,
        fecha_fin: str | None = None,
        activo: bool = True,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            return await anyio.to_thread.run_sync(
                lambda: lealtad_service.programas.crear_regla(
                    claims,
                    programa_id,
                    nombre=nombre,
                    puntos_por_monto=puntos_por_monto,
                    es_global=es_global,
                    tipo_regla=tipo_regla,
                    monto_base=monto_base,
                    compra_minima=compra_minima,
                    moneda_id=moneda_id,
                    prioridad=prioridad,
                    fecha_inicio=fecha_inicio,
                    fecha_fin=fecha_fin,
                    activo=activo,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="lealtad_reglas_actualizar",
        title="Actualizar regla de acumulación",
        description="Actualiza una regla de acumulación existente. Requiere ADMINISTRADOR con permiso sobre la regla.",
    )
    async def lealtad_reglas_actualizar(
        programa_id: int,
        regla_id: int,
        nombre: str | None = None,
        tipo_regla: str | None = None,
        puntos_por_monto: float | None = None,
        monto_base: float | None = None,
        compra_minima: float | None = None,
        moneda_id: int | None = None,
        prioridad: int | None = None,
        fecha_inicio: str | None = None,
        fecha_fin: str | None = None,
        limpiar_fecha_fin: bool = False,
        activo: bool | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            return await anyio.to_thread.run_sync(
                lambda: lealtad_service.programas.actualizar_regla(
                    claims,
                    programa_id,
                    regla_id,
                    nombre=nombre,
                    tipo_regla=tipo_regla,
                    puntos_por_monto=puntos_por_monto,
                    monto_base=monto_base,
                    compra_minima=compra_minima,
                    moneda_id=moneda_id,
                    prioridad=prioridad,
                    fecha_inicio=fecha_inicio,
                    fecha_fin=fecha_fin,
                    limpiar_fecha_fin=limpiar_fecha_fin,
                    activo=activo,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="lealtad_reglas_eliminar",
        title="Eliminar regla de acumulación",
        description="Realiza soft delete de una regla de acumulación. Requiere ADMINISTRADOR con permiso sobre la regla.",
    )
    async def lealtad_reglas_eliminar(programa_id: int, regla_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            await anyio.to_thread.run_sync(
                lealtad_service.programas.eliminar_regla, claims, programa_id, regla_id
            )
            return {"ok": True, "programa_id": programa_id, "regla_id": regla_id}
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="lealtad_vencimientos_procesar",
        title="Procesar vencimiento de puntos expirados",
        description="Expira lotes vencidos de un plan y registra transacciones VENCIMIENTO. Requiere administrar el plan.",
    )
    async def lealtad_vencimientos_procesar(programa_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_admin(claims)
            return await anyio.to_thread.run_sync(
                lealtad_service.programas.procesar_vencimientos, claims, programa_id
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    # =====================================================================
    # ESCRITURA — Operación de miembros y cuentas (can_manage_operacion)
    # =====================================================================

    @write_tool(
        name="lealtad_miembros_registrar",
        title="Registrar miembro y abrir cuenta",
        description="Crea o reutiliza un miembro por documento y abre su cuenta en un plan adherido. Requiere can_manage_operacion.",
    )
    async def lealtad_miembros_registrar(
        pais_id: int,
        tipo_identificacion: str,
        numero_identificacion: str,
        nombre_completo: str,
        programa_id: int,
        email: str | None = None,
        telefono: str | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            return await anyio.to_thread.run_sync(
                lambda: lealtad_service.operacion.registrar_miembro_y_abrir_cuenta(
                    claims.empresa_id,
                    pais_id=pais_id,
                    tipo_identificacion=tipo_identificacion,
                    numero_identificacion=numero_identificacion,
                    nombre_completo=nombre_completo,
                    programa_id=programa_id,
                    email=email,
                    telefono=telefono,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="lealtad_miembros_inscribir_desde_tercero",
        title="Inscribir tercero existente en plan de lealtad",
        description="Inscribe un tercero cliente de la empresa en un plan adherido. Requiere can_manage_operacion.",
    )
    async def lealtad_miembros_inscribir_desde_tercero(
        tercero_id: int,
        programa_id: int,
        pais_id: int | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            return await anyio.to_thread.run_sync(
                lambda: lealtad_service.operacion.inscribir_desde_tercero(
                    claims.empresa_id,
                    tercero_id=tercero_id,
                    programa_id=programa_id,
                    pais_id=pais_id,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="lealtad_miembros_actualizar",
        title="Actualizar datos de miembro de lealtad",
        description="Actualiza nombre, correo o teléfono de un miembro. Requiere can_manage_operacion.",
    )
    async def lealtad_miembros_actualizar(
        miembro_id: int,
        nombre_completo: str | None = None,
        email: str | None = None,
        telefono: str | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            return await anyio.to_thread.run_sync(
                lambda: lealtad_service.operacion.actualizar_miembro(
                    miembro_id,
                    nombre_completo=nombre_completo,
                    email=email,
                    telefono=telefono,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="lealtad_cuentas_abrir",
        title="Abrir cuenta de lealtad para miembro existente",
        description="Abre una cuenta para un miembro ya registrado en un plan adherido. Requiere can_manage_operacion.",
    )
    async def lealtad_cuentas_abrir(programa_id: int, miembro_id: int) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            return await anyio.to_thread.run_sync(
                lambda: lealtad_service.operacion.abrir_cuenta(
                    claims.empresa_id, programa_id=programa_id, miembro_id=miembro_id
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="lealtad_cuentas_actualizar_estado",
        title="Cambiar estado de cuenta de lealtad",
        description="Cambia el estado de una cuenta (ACTIVA, BLOQUEADA, CERRADA). Requiere can_manage_operacion.",
    )
    async def lealtad_cuentas_actualizar_estado(cuenta_id: int, estado: str) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            return await anyio.to_thread.run_sync(
                lealtad_service.operacion.actualizar_estado_cuenta,
                claims.empresa_id,
                cuenta_id,
                estado,
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="lealtad_cuentas_acumular",
        title="Acumular o ajustar puntos en una cuenta",
        description=(
            "Acumula puntos calculados por reglas (monto_compra) o aplica un ajuste manual "
            "(puntos positivos o negativos). Requiere can_manage_operacion."
        ),
    )
    async def lealtad_cuentas_acumular(
        cuenta_id: int,
        monto_compra: float | None = None,
        puntos: int | None = None,
        observaciones: str | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            return await anyio.to_thread.run_sync(
                lambda: lealtad_service.operacion.acumular_o_ajustar_puntos(
                    claims,
                    cuenta_id,
                    monto_compra=monto_compra,
                    puntos=puntos,
                    observaciones=observaciones,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err

    @write_tool(
        name="lealtad_cuentas_redimir",
        title="Redimir puntos de una cuenta",
        description=(
            "Descuenta puntos atómicamente (FOR UPDATE), calcula el monto descontado y registra "
            "transacción y redención. Requiere can_manage_operacion."
        ),
    )
    async def lealtad_cuentas_redimir(
        cuenta_id: int,
        puntos_redimidos: int,
        venta_id: int | None = None,
        observaciones: str | None = None,
    ) -> dict[str, Any]:
        try:
            claims = await _require_claims()
            require_permission(claims, Claims.can_manage_operacion)
            return await anyio.to_thread.run_sync(
                lambda: lealtad_service.operacion.redimir_puntos(
                    claims,
                    cuenta_id,
                    puntos_redimidos=puntos_redimidos,
                    venta_id=venta_id,
                    observaciones=observaciones,
                )
            )
        except AppError as err:
            raise ToolError(f"[{err.code}] {err.message}") from err
