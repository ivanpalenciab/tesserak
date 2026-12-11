"""Pruebas completas de Empresas, Usuarios y Consecutivos (CRUD, protecciones, RBAC y HTTP)."""

from __future__ import annotations

import json

import httpx
import pytest

from tesserak_mcp.auth.context import SessionTokenStore
from tesserak_mcp.auth.service import AuthService
from tesserak_mcp.consecutivos.service import ConsecutivosService
from tesserak_mcp.empresas.service import EmpresasService
from tesserak_mcp.errors import AppError
from tesserak_mcp.inventario.service import InventarioService
from tesserak_mcp.server import create_http_app, create_mcp_server

from tests.fake_admin_db import build_admin_db

SECRET = "admin-modules-test-secret"


def _parse_tool_result(result: object) -> dict:
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
        return result[1]
    if hasattr(result, "structuredContent") and isinstance(result.structuredContent, dict):
        return result.structuredContent
    content = result[0] if isinstance(result, tuple) else getattr(result, "content", result)
    return json.loads(content[0].text)


# =====================================================================
# 1. Empresas: empresa propia, sucursales (+ BOD-<id>) y métodos de pago
# =====================================================================


def test_empresas_sucursales_y_metodos_pago_crud() -> None:
    db = build_admin_db()
    emp_svc = EmpresasService(db)
    inv_svc = InventarioService(db)

    # Empresa propia + duplicado de NIT
    e = emp_svc.obtener_empresa(1)
    assert e["identificador_fiscal"] == "900123456-1"
    e_upd = emp_svc.actualizar_empresa(1, direccion="Calle 100 # 10-20", email="INFO@DEMO.CO")
    assert e_upd["email"] == "info@demo.co"

    with pytest.raises(AppError) as err_nit:
        emp_svc.actualizar_empresa(1, identificador_fiscal="900999888-2")
    assert err_nit.value.code == "identificador_fiscal_duplicado"

    # Crear sucursal -> crea automáticamente bodega principal BOD-<id>
    nueva_suc = emp_svc.crear_sucursal(1, nombre="Sede Occidente", direccion="Av 68")
    ubics = inv_svc.listar_ubicaciones(1, sucursal_id=nueva_suc["id"])
    assert len(ubics) == 1
    assert ubics[0]["codigo"] == f"BOD-{nueva_suc['id']}"
    assert "Sede Occidente" in ubics[0]["nombre"]

    # Actualizar y eliminar sucursal nueva; proteger última sucursal en empresa 2 (solo tiene sucursal 20)
    suc_upd = emp_svc.actualizar_sucursal(1, nueva_suc["id"], nombre="Sede Occidente 2")
    assert suc_upd["nombre"] == "Sede Occidente 2"
    emp_svc.eliminar_sucursal(1, nueva_suc["id"])

    with pytest.raises(AppError) as err_last:
        emp_svc.eliminar_sucursal(2, 20)
    assert err_last.value.code == "ultima_sucursal"

    # Métodos de pago CRUD + protección Efectivo (es_defecto=True)
    mp = emp_svc.crear_metodo_pago(1, nombre="Nequi", descripcion="Billetera digital")
    assert mp["es_defecto"] is False
    mp_upd = emp_svc.actualizar_metodo_pago(1, mp["id"], nombre="Nequi / Daviplata")
    assert mp_upd["nombre"] == "Nequi / Daviplata"
    emp_svc.eliminar_metodo_pago(1, mp["id"])

    with pytest.raises(AppError) as err_def:
        emp_svc.eliminar_metodo_pago(1, 1)
    assert err_def.value.code == "metodo_pago_defecto"


# =====================================================================
# 2. Consecutivos: tipos de documento y secuencias con vista previa
# =====================================================================


def test_consecutivos_tipos_y_secuencias_crud() -> None:
    db = build_admin_db()
    svc = ConsecutivosService(db)

    tipo = svc.crear_tipo(codigo="remision", nombre="Remisión", prefijo_defecto="rem")
    assert tipo["codigo"] == "REMISION"
    assert tipo["prefijo_defecto"] == "REM"

    with pytest.raises(AppError) as err_dup:
        svc.crear_tipo(codigo="REMISION", nombre="Duplicada", prefijo_defecto="REM")
    assert err_dup.value.code == "tipo_documento_duplicado"

    seq = svc.crear_secuencia(
        1,
        tipo_documento_id=tipo["id"],
        prefijo="rem",
        siguiente_numero=10,
        longitud_relleno=5,
        frecuencia_reinicio="NUNCA",
    )
    assert seq["vista_previa"] == "REM-00010"

    with pytest.raises(AppError) as err_sdup:
        svc.crear_secuencia(1, tipo_documento_id=tipo["id"], prefijo="REM2")
    assert err_sdup.value.code == "secuencia_duplicada"

    # Cambiar frecuencia a ANUAL recalcula clave_periodo y vista_previa
    seq_upd = svc.actualizar_secuencia(1, seq["id"], frecuencia_reinicio="ANUAL", siguiente_numero=1)
    assert seq_upd["frecuencia_reinicio"] == "ANUAL"
    assert seq_upd["clave_periodo"] is not None
    assert seq_upd["vista_previa"].startswith(f"REM-{seq_upd['clave_periodo']}-00001")


# =====================================================================
# 3. Usuarios y Consecutivos + Empresas MCP Tools: RBAC completo
# =====================================================================


@pytest.mark.asyncio
async def test_admin_mcp_tools_rbac_admin_vs_admin_sucursal() -> None:
    db = build_admin_db()
    auth_svc = AuthService(db=db, jwt_secret=SECRET)
    store = SessionTokenStore()
    mcp = create_mcp_server(auth_svc, db=db, session_store=store, enable_write_tools=True)

    # 1. ADMINISTRADOR_SUCURSAL (sucursal 10):
    await mcp.call_tool("auth_login", {"identificador": "admin_suc10", "password": "Secreta123!"})

    # - En usuarios_roles_listar NO ve el rol ADMINISTRADOR
    roles_suc = _parse_tool_result(await mcp.call_tool("usuarios_roles_listar", {}))["data"]
    assert all(r["codigo"] != "ADMINISTRADOR" for r in roles_suc)

    # - Puede crear usuario en su sucursal 10 (hereda automáticamente su única sucursal si no se envía)
    u_creado = _parse_tool_result(
        await mcp.call_tool(
            "usuarios_crear",
            {
                "nombre_usuario": "cajero_norte",
                "nombres": "Camilo",
                "apellidos": "Cajero",
                "email": "cajero@demo.co",
                "password": "ClaveSegura123!",
                "rol_id": 4,  # GESTOR_VENTAS
            },
        )
    )
    assert u_creado["sucursal_ids"] == [10]
    assert u_creado["roles"][0]["codigo"] == "GESTOR_VENTAS"

    # - NO puede asignar rol ADMINISTRADOR ni asignar sucursal 11
    with pytest.raises(Exception, match="solo_administrador"):
        await mcp.call_tool(
            "usuarios_crear",
            {
                "nombre_usuario": "hack_admin",
                "nombres": "Hack",
                "apellidos": "Admin",
                "email": "hack@demo.co",
                "password": "ClaveSegura123!",
                "rol_id": 1,
                "sucursal_id": 10,
            },
        )
    with pytest.raises(Exception, match="sucursal_no_autorizada"):
        await mcp.call_tool(
            "usuarios_crear",
            {
                "nombre_usuario": "cajero_sur",
                "nombres": "Otro",
                "apellidos": "Sur",
                "email": "sur@demo.co",
                "password": "ClaveSegura123!",
                "rol_id": 4,
                "sucursal_id": 11,
            },
        )

    # - NO puede modificar ni eliminar al ADMINISTRADOR (#100)
    with pytest.raises(Exception, match="solo_administrador"):
        await mcp.call_tool("usuarios_actualizar", {"usuario_id": 100, "nombres": "Editado"})
    with pytest.raises(Exception, match="solo_administrador"):
        await mcp.call_tool("usuarios_eliminar", {"usuario_id": 100})

    # - NO tiene acceso a Consecutivos ni a escritura de Empresas/Sucursales
    with pytest.raises(Exception, match="solo_administrador"):
        await mcp.call_tool("consecutivos_secuencias_listar", {})
    with pytest.raises(Exception, match="solo_administrador"):
        await mcp.call_tool("empresa_sucursales_crear", {"nombre": "Bloqueada"})

    # - SÍ puede actualizar su propio perfil y cambiar su contraseña validando password_actual
    with pytest.raises(Exception, match="password_actual_incorrecta"):
        await mcp.call_tool(
            "usuarios_mi_perfil_actualizar",
            {"password_actual": "Incorrecta!", "password_nueva": "NuevaClave999!"},
        )
    perfil_upd = _parse_tool_result(
        await mcp.call_tool(
            "usuarios_mi_perfil_actualizar",
            {
                "nombres": "Sandra Editada",
                "password_actual": "Secreta123!",
                "password_nueva": "NuevaClave999!",
            },
        )
    )
    assert perfil_upd["nombres"] == "Sandra Editada"

    # - Puede regenerar su propio key UUID, pero NO el de otro usuario
    key_antes = perfil_upd["key"]
    key_res = _parse_tool_result(await mcp.call_tool("usuarios_regenerar_key", {"usuario_id": 104}))
    assert key_res["key"] != key_antes

    with pytest.raises(Exception, match="solo_administrador"):
        await mcp.call_tool("usuarios_regenerar_key", {"usuario_id": 100})

    # - Sí puede eliminar el usuario que creó en su sucursal
    del_u = _parse_tool_result(
        await mcp.call_tool("usuarios_eliminar", {"usuario_id": u_creado["id"]})
    )
    assert del_u["ok"] is True


@pytest.mark.asyncio
async def test_http_streamable_admin_solo_lectura_por_defecto() -> None:
    db = build_admin_db()
    auth_svc = AuthService(db=db, jwt_secret=SECRET)
    mcp = create_mcp_server(auth_svc, db=db)  # modo solo lectura por defecto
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
                json={"identificador": "admin", "password": "Secreta123!"},
            )
            token = r_login.json()["access_token"]
            headers = {**base_headers, "Authorization": f"Bearer {token}"}

            r_emp = await client.post(
                "/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "empresa_obtener", "arguments": {}},
                },
                headers=headers,
            )
            assert r_emp.status_code == 200
            assert r_emp.json()["result"]["structuredContent"]["identificador_fiscal"] == "900123456-1"

            r_perf = await client.post(
                "/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "usuarios_mi_perfil_obtener", "arguments": {}},
                },
                headers=headers,
            )
            assert r_perf.status_code == 200
            assert r_perf.json()["result"]["structuredContent"]["nombre_usuario"] == "admin"

            r_tipos = await client.post(
                "/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "consecutivos_tipos_listar", "arguments": {}},
                },
                headers=headers,
            )
            assert r_tipos.status_code == 200
            assert len(r_tipos.json()["result"]["structuredContent"]["data"]) >= 3
