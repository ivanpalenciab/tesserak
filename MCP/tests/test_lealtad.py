"""Pruebas completas del módulo MCP de Lealtad (programas, adhesiones, reglas, cuentas, puntos, conciliación y RBAC)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from tesserak_mcp.auth.claims import Claims
from tesserak_mcp.auth.context import SessionTokenStore
from tesserak_mcp.auth.service import AuthService
from tesserak_mcp.errors import AppError
from tesserak_mcp.lealtad.service import LealtadService
from tesserak_mcp.server import create_http_app, create_mcp_server

from tests.fake_lealtad_db import build_lealtad_db

SECRET = "lealtad-test-secret"


def _parse_tool_result(result: object) -> dict:
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
        return result[1]
    if hasattr(result, "structuredContent") and isinstance(result.structuredContent, dict):
        return result.structuredContent
    content = result[0] if isinstance(result, tuple) else getattr(result, "content", result)
    return json.loads(content[0].text)


def _admin_claims(user_id: int = 100, empresa_id: int = 1) -> Claims:
    return Claims(
        sub=user_id,
        empresa_id=empresa_id,
        sucursal_id=10,
        sucursal_ids=[10, 11],
        roles=["ADMINISTRADOR"],
    )


# =====================================================================
# 1. Programas, Adhesiones y Reglas (permisos global vs empresa)
# =====================================================================


def test_programas_adhesiones_y_reglas_ciclo_completo() -> None:
    db = build_lealtad_db()
    svc = LealtadService(db)
    admin_local = _admin_claims(user_id=100, empresa_id=1)
    admin_global = _admin_claims(user_id=103, empresa_id=1)

    # Admin normal NO puede crear plan GLOBAL ni editar/eliminar el plan del sistema
    with pytest.raises(AppError) as e_glob:
        svc.programas.crear_programa(
            admin_local,
            codigo="GLOBAL2",
            nombre="Global No Permitido",
            alcance="GLOBAL",
            moneda_referencia_id=1,
            valor_punto_redencion=10.0,
        )
    assert e_glob.value.code == "solo_admin_plan_global"

    with pytest.raises(AppError) as e_sys:
        svc.programas.eliminar_programa(admin_global, 1)
    assert e_sys.value.code == "plan_sistema_protegido"

    # Admin normal crea plan LOCAL -> crea adhesión PROPIETARIA automáticamente
    local = svc.programas.crear_programa(
        admin_local,
        codigo="VIP_DEMO",
        nombre="Club VIP Demo",
        alcance="LOCAL",
        moneda_referencia_id=1,
        valor_punto_redencion=20.0,
        dias_vencimiento=180,
    )
    assert local["alcance"] == "LOCAL"
    assert local["adhesion"]["rol_empresa"] == "PROPIETARIA"
    assert local["puede_editar"] is True

    # Marcar VIP_DEMO como principal desmarca automáticamente el plan #1 como principal
    adh = svc.programas.actualizar_adhesion(admin_local, local["id"], es_programa_principal=True)
    assert adh["es_programa_principal"] is True
    plan_sis = svc.programas.obtener_programa(admin_local, 1)
    assert plan_sis["adhesion"]["es_programa_principal"] is False

    # Regla propia de empresa en plan global (empresa 1 está adherida activamente)
    regla_emp = svc.programas.crear_regla(
        admin_local,
        1,
        nombre="Bono Doble Empresa 1",
        es_global=False,
        tipo_regla="POR_MONTO",
        puntos_por_monto=2.0,
        monto_base=1000.0,
    )
    assert regla_emp["es_global"] is False
    assert regla_emp["empresa_id"] == 1

    # Admin normal NO puede crear regla global en plan GLOBAL
    with pytest.raises(AppError) as e_rg:
        svc.programas.crear_regla(
            admin_local,
            1,
            nombre="Global Bloqueada",
            es_global=True,
            puntos_por_monto=5.0,
        )
    assert e_rg.value.code == "solo_admin_plan_global"

    # Eliminar regla y programa local
    svc.programas.eliminar_regla(admin_local, 1, regla_emp["id"])
    svc.programas.eliminar_programa(admin_local, local["id"])
    with pytest.raises(AppError) as e_nf:
        svc.programas.obtener_programa(admin_local, local["id"])
    assert e_nf.value.code == "programa_no_encontrado"


# =====================================================================
# 2. Miembros, Cuentas, Acumulación, Redención, Conciliación y Vencimientos
# =====================================================================


def test_miembros_cuentas_puntos_conciliacion_y_vencimientos() -> None:
    db = build_lealtad_db()
    svc = LealtadService(db)
    admin_global = _admin_claims(user_id=103, empresa_id=1)

    # Consultar cuenta del cliente existente (tercero #500 -> CC 1010101010 -> cuenta #1 con 100 pts)
    cta_cli = svc.operacion.consultar_cuenta_por_cliente(1, 500)
    assert cta_cli["tiene_cuenta"] is True
    assert cta_cli["saldo_puntos"] == 100
    assert cta_cli["valor_maximo_descuento"] == 1000.0

    # Registrar nuevo miembro y abrir cuenta en plan #1 (idempotente)
    cta = svc.operacion.registrar_miembro_y_abrir_cuenta(
        1,
        pais_id=1,
        tipo_identificacion="CC",
        numero_identificacion="987654321",
        nombre_completo="María López",
        programa_id=1,
        email="maria@demo.co",
    )
    assert cta["saldo_puntos"] == 0
    assert cta["miembro_nombre"] == "María López"

    # Acumular por monto_compra=5500 -> regla base (1 pt cada 1000) => 5 puntos
    tx_acum = svc.operacion.acumular_o_ajustar_puntos(admin_global, cta["id"], monto_compra=5500.0)
    assert tx_acum["tipo_transaccion"] == "ACUMULACION"
    assert tx_acum["puntos"] == 5
    assert tx_acum["saldo_posterior"] == 5

    # Ajuste positivo manual +20 pts -> saldo 25
    tx_aj = svc.operacion.acumular_o_ajustar_puntos(
        admin_global, cta["id"], puntos=20, observaciones="Bono bienvenida"
    )
    assert tx_aj["tipo_transaccion"] == "AJUSTE_POSITIVO"
    assert tx_aj["saldo_posterior"] == 25

    # Redimir 10 pts -> saldo 15, descuento = 10 * 10.0 = 100.0
    red = svc.operacion.redimir_puntos(admin_global, cta["id"], puntos_redimidos=10)
    assert red["puntos_redimidos"] == 10
    assert red["monto_descontado"] == 100.0
    assert red["saldo_posterior"] == 15

    # Redimir más del saldo -> saldo_insuficiente
    with pytest.raises(AppError) as e_sal:
        svc.operacion.redimir_puntos(admin_global, cta["id"], puntos_redimidos=999)
    assert e_sal.value.code == "saldo_insuficiente"

    # Conciliación del programa #1 (solo admin global)
    conc = svc.programas.obtener_conciliacion(admin_global, 1)
    assert conc["total_emitidos"] == 25
    assert conc["total_redimidos"] == 10
    assert conc["empresas"][0]["balance_neto_puntos"] == 15
    assert conc["empresas"][0]["valor_neto"] == 150.0

    # Simular lote vencido (hace 1 día) en tx_acum y procesar vencimientos
    for tx in db.lealtad_transacciones:
        if tx["id"] == tx_acum["id"]:
            tx["fecha_vencimiento"] = datetime.now(timezone.utc) - timedelta(days=1)

    venc = svc.programas.procesar_vencimientos(admin_global, 1)
    assert venc["lotes_procesados"] == 1
    assert venc["cuentas_afectadas"] == 1
    assert venc["puntos_vencidos_total"] == 5

    # Segunda ejecución de vencimientos es idempotente (0 lotes)
    venc2 = svc.programas.procesar_vencimientos(admin_global, 1)
    assert venc2["lotes_procesados"] == 0

    # Verificar historial de transacciones (4 movimientos: ACUM, AJUSTE, REDENCION, VENCIMIENTO)
    hist = svc.operacion.listar_transacciones_cuenta(1, cta["id"])
    assert len(hist) == 4
    assert hist[0]["tipo_transaccion"] == "VENCIMIENTO"
    assert hist[0]["saldo_posterior"] == 10


# =====================================================================
# 3. RBAC de los 3 niveles (ADMIN / VENTAS / OPERACION) y HTTP E2E
# =====================================================================


@pytest.mark.asyncio
async def test_lealtad_mcp_tools_rbac_tres_niveles() -> None:
    db = build_lealtad_db()
    auth_svc = AuthService(db=db, jwt_secret=SECRET)
    store = SessionTokenStore()
    mcp = create_mcp_server(auth_svc, db=db, session_store=store, enable_write_tools=True)

    # 1. GESTOR_VENTAS:
    await mcp.call_tool("auth_login", {"identificador": "vendedor", "password": "Secreta123!"})

    # - SÍ puede consultar programas de operación y saldo de un cliente
    progs_op = _parse_tool_result(await mcp.call_tool("lealtad_programas_operacion_listar", {}))
    assert len(progs_op["data"]) == 1
    cta_cli = _parse_tool_result(
        await mcp.call_tool("lealtad_cuenta_cliente_consultar", {"tercero_id": 500})
    )
    assert cta_cli["tiene_cuenta"] is True
    assert cta_cli["saldo_puntos"] == 100

    # - NO tiene acceso a administración (ADMINISTRADOR) ni a operación de cuentas (can_manage_operacion)
    with pytest.raises(Exception, match="solo_administrador"):
        await mcp.call_tool("lealtad_programas_listar", {})
    with pytest.raises(Exception, match="permiso_denegado"):
        await mcp.call_tool("lealtad_cuentas_listar", {})

    # 2. ASESOR_COMERCIAL: no tiene can_access_ventas ni can_manage_operacion ni admin
    await mcp.call_tool(
        "auth_login",
        {
            "identificador": "duplicado@tesserak.co",
            "password": "Secreta123!",
            "identificador_fiscal": "900999888-2",
        },
    )
    with pytest.raises(Exception, match="permiso_denegado"):
        await mcp.call_tool("lealtad_programas_operacion_listar", {})

    # 3. ADMINISTRADOR tiene acceso a los 3 niveles
    await mcp.call_tool("auth_login", {"identificador": "admin", "password": "Secreta123!"})
    progs = _parse_tool_result(await mcp.call_tool("lealtad_programas_listar", {}))
    assert len(progs["data"]) == 1
    assert progs["es_admin_global"] is False

    cuentas = _parse_tool_result(await mcp.call_tool("lealtad_cuentas_listar", {}))
    assert len(cuentas["data"]) == 1


@pytest.mark.asyncio
async def test_http_streamable_lealtad_solo_lectura_por_defecto() -> None:
    db = build_lealtad_db()
    auth_svc = AuthService(db=db, jwt_secret=SECRET)
    mcp = create_mcp_server(auth_svc, db=db)  # enable_write_tools=False por defecto
    app = create_http_app(mcp, auth_svc, stateless_http=True, json_response=True)

    base_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }

    async with mcp.session_manager.run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            r_login = await client.post(
                "/auth/login",
                json={"identificador": "ipalenciab", "password": "Secreta123!"},
            )
            token = r_login.json()["access_token"]
            headers = {**base_headers, "Authorization": f"Bearer {token}"}

            r_prog = await client.post(
                "/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "lealtad_programas_listar", "arguments": {}},
                },
                headers=headers,
            )
            assert r_prog.status_code == 200
            payload = r_prog.json()["result"]["structuredContent"]
            assert payload["es_admin_global"] is True
            assert payload["data"][0]["codigo"] == "LEALTAD_TESSERAK"
