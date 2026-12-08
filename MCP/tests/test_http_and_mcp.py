"""Pruebas de integración ASGI (Streamable HTTP), herramientas MCP y guards de autorización."""

from __future__ import annotations

import json
import time

import httpx
import pytest

from tesserak_mcp.auth.claims import Claims
from tesserak_mcp.auth.context import (
    SessionTokenStore,
    reject_asesor_comercial,
    reject_gestor_ventas,
    require_admin,
    require_admin_or_branch_admin,
    require_module,
    require_permission,
    require_sucursal,
)
from tesserak_mcp.auth.jwt_codec import sign_hs256
from tesserak_mcp.auth.service import AuthService
from tesserak_mcp.errors import AppError
from tesserak_mcp.server import create_http_app, create_mcp_server

from tests.fake_db import build_sample_db

SECRET = "integration-jwt-secret"


def _parse_tool_result(result: object) -> dict:
    """Extrae el diccionario devuelto por MCPServer.call_tool (compatible con mcp 2.x)."""
    # call_tool puede retornar tuple (content_list, structured_dict) o lista de ContentBlock
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
        return result[1]
    if hasattr(result, "structuredContent") and isinstance(result.structuredContent, dict):
        return result.structuredContent
    content = result[0] if isinstance(result, tuple) else getattr(result, "content", result)
    text = content[0].text
    return json.loads(text)


@pytest.mark.asyncio
async def test_http_health_and_login_endpoints() -> None:
    db = build_sample_db()
    auth_svc = AuthService(db=db, jwt_secret=SECRET)
    mcp = create_mcp_server(auth_svc, db=db)
    app = create_http_app(mcp, auth_svc, stateless_http=True, json_response=True)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # /health ok
        r_health = await client.get("/health")
        assert r_health.status_code == 200
        assert r_health.json() == {"status": "ok"}

        # /health db_down
        db.healthy = False
        r_down = await client.get("/health")
        assert r_down.status_code == 503
        assert r_down.json() == {"status": "db_down"}
        db.healthy = True

        # OPTIONS preflight CORS
        r_opt = await client.options("/mcp", headers={"Origin": "http://localhost:4200"})
        assert r_opt.status_code == 204
        assert r_opt.headers["access-control-allow-origin"] == "http://localhost:4200"
        assert "Mcp-Session-Id" in r_opt.headers["access-control-expose-headers"]

        # POST /auth/login exitoso
        r_login = await client.post(
            "/auth/login",
            json={"identificador": "admin@demo.co", "password": "Secreta123!"},
        )
        assert r_login.status_code == 200
        body = r_login.json()
        assert body["token_type"] == "Bearer"
        assert body["usuario"]["email"] == "admin@demo.co"
        assert body["usuario"]["es_administrador"] is True

        # POST /api/v1/auth/login alias también funciona y respeta 409 empresa_requerida
        r_conflict = await client.post(
            "/api/v1/auth/login",
            json={"identificador": "duplicado@tesserak.co", "password": "Secreta123!"},
        )
        assert r_conflict.status_code == 409
        assert r_conflict.json()["error"]["code"] == "empresa_requerida"

        # JSON malformado -> 400
        r_bad = await client.post(
            "/auth/login",
            content="{invalido",
            headers={"Content-Type": "application/json"},
        )
        assert r_bad.status_code == 400
        assert r_bad.json()["error"]["code"] == "validacion"


@pytest.mark.asyncio
async def test_http_mcp_bearer_middleware_and_roundtrip() -> None:
    db = build_sample_db()
    auth_svc = AuthService(db=db, jwt_secret=SECRET)
    mcp = create_mcp_server(auth_svc, db=db)
    app = create_http_app(mcp, auth_svc, stateless_http=True, json_response=True)

    mcp_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    init_payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pytest-client", "version": "1.0.0"},
        },
    }

    async with mcp.session_manager.run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # 1. Sin token -> 401 no_autenticado
            r_unauth = await client.post("/mcp", json=init_payload, headers=mcp_headers)
            assert r_unauth.status_code == 401
            assert r_unauth.json()["error"]["code"] == "no_autenticado"

            # 2. Token expirado -> 401 no_autenticado
            expired_token = sign_hs256(
                Claims(sub=100, empresa_id=1, email="admin@demo.co", iat=100, exp=200),
                SECRET,
            )
            r_exp = await client.post(
                "/mcp",
                json=init_payload,
                headers={**mcp_headers, "Authorization": f"Bearer {expired_token}"},
            )
            assert r_exp.status_code == 401
            assert r_exp.json()["error"]["code"] == "no_autenticado"

            # 3. Obtener token válido vía /auth/login
            r_login = await client.post(
                "/auth/login",
                json={"identificador": "admin", "password": "Secreta123!"},
            )
            assert r_login.status_code == 200
            token = r_login.json()["access_token"]
            auth_headers = {**mcp_headers, "Authorization": f"Bearer {token}"}

            # 4. Initialize MCP autenticado
            r_init = await client.post("/mcp", json=init_payload, headers=auth_headers)
            assert r_init.status_code == 200
            assert "result" in r_init.json()

            # 5. Llamar herramienta auth_whoami vía JSON-RPC Streamable HTTP
            whoami_payload = {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "auth_whoami", "arguments": {}},
            }
            r_who = await client.post("/mcp", json=whoami_payload, headers=auth_headers)
            assert r_who.status_code == 200
            rpc_result = r_who.json()["result"]
            assert rpc_result.get("isError") is not True
            structured = rpc_result.get("structuredContent") or json.loads(
                rpc_result["content"][0]["text"]
            )
            assert structured["id"] == 100
            assert structured["empresa_id"] == 1
            assert structured["permisos"]["es_administrador"] is True
            assert structured["modulos_activos"] == ["CRM", "VENTAS"]

            # 6. Desactivar usuario -> petición inmediata a /mcp bloqueada con 403 usuario_inactivo
            db.usuarios[0]["activo"] = False
            r_blocked = await client.post("/mcp", json=whoami_payload, headers=auth_headers)
            assert r_blocked.status_code == 403
            assert r_blocked.json()["error"]["code"] == "usuario_inactivo"

            # 7. Reactivar usuario y suspender empresa -> 403 empresa_inactiva
            db.usuarios[0]["activo"] = True
            db.empresas[0]["activo"] = False
            r_emp_blocked = await client.post("/mcp", json=whoami_payload, headers=auth_headers)
            assert r_emp_blocked.status_code == 403
            assert r_emp_blocked.json()["error"]["code"] == "empresa_inactiva"


@pytest.mark.asyncio
async def test_stdio_session_tools_lifecycle() -> None:
    db = build_sample_db()
    auth_svc = AuthService(db=db, jwt_secret=SECRET)
    session_store = SessionTokenStore()
    mcp = create_mcp_server(auth_svc, db=db, session_store=session_store)

    # Sin login previo, auth_whoami debe fallar con [no_autenticado]
    with pytest.raises(Exception, match="no_autenticado"):
        await mcp.call_tool("auth_whoami", {})

    # Login vía tool MCP en modo stdio
    login_res = await mcp.call_tool(
        "auth_login",
        {"identificador": "vendedor", "password": "Secreta123!"},
    )
    login_data = _parse_tool_result(login_res)
    assert login_data["usuario"]["id"] == 101
    assert session_store.get_token() == login_data["access_token"]

    # auth_whoami devuelve el perfil y permisos del gestor de ventas
    who_res = await mcp.call_tool("auth_whoami", {})
    who_data = _parse_tool_result(who_res)
    assert who_data["id"] == 101
    assert who_data["permisos"]["can_access_ventas"] is True
    assert who_data["permisos"]["can_delete_ventas"] is False
    assert who_data["allowed_sucursal_ids"] == [10]

    # Si el usuario se desactiva en BD durante la sesión stdio, se bloquea de inmediato
    db.usuarios[1]["activo"] = False
    with pytest.raises(Exception, match="usuario_inactivo"):
        await mcp.call_tool("auth_whoami", {})
    db.usuarios[1]["activo"] = True

    # Logout limpia la sesión
    logout_res = await mcp.call_tool("auth_logout", {})
    logout_data = _parse_tool_result(logout_res)
    assert logout_data["ok"] is True
    assert session_store.get_token() is None

    with pytest.raises(Exception, match="no_autenticado"):
        await mcp.call_tool("auth_whoami", {})


def test_authorization_guards() -> None:
    db = build_sample_db()
    auth_svc = AuthService(db=db, jwt_secret=SECRET)
    now = int(time.time())

    gestor_ventas = Claims(
        sub=101,
        empresa_id=1,
        sucursal_id=10,
        sucursal_ids=[10],
        roles=["GESTOR_VENTAS"],
        es_gestor_ventas=True,
        iat=now,
        exp=now + 3600,
    )
    asesor = Claims(
        sub=201,
        empresa_id=2,
        sucursal_id=20,
        sucursal_ids=[20],
        roles=["ASESOR_COMERCIAL"],
        es_asesor_comercial=True,
        iat=now,
        exp=now + 3600,
    )

    with pytest.raises(AppError) as e_admin:
        require_admin(gestor_ventas)
    assert e_admin.value.code == "solo_administrador"

    with pytest.raises(AppError) as e_branch_admin:
        require_admin_or_branch_admin(gestor_ventas)
    assert e_branch_admin.value.code == "permiso_denegado"

    # Permitido: ventas; denegado: compras
    require_permission(gestor_ventas, Claims.can_access_ventas)
    with pytest.raises(AppError) as e_perm:
        require_permission(gestor_ventas, Claims.can_access_compras)
    assert e_perm.value.code == "permiso_denegado"

    with pytest.raises(AppError) as e_gv:
        reject_gestor_ventas(gestor_ventas)
    assert e_gv.value.status == 403

    with pytest.raises(AppError) as e_ac:
        reject_asesor_comercial(asesor)
    assert e_ac.value.status == 403

    # Sucursales
    require_sucursal(gestor_ventas, 10)
    with pytest.raises(AppError) as e_suc:
        require_sucursal(gestor_ventas, 11)
    assert e_suc.value.code == "sucursal_no_autorizada"

    # Módulos activos por empresa (empresa 1 tiene CRM y VENTAS activos, COMPRAS inactivo)
    require_module(auth_svc, gestor_ventas, "VENTAS")
    with pytest.raises(AppError) as e_mod:
        require_module(auth_svc, gestor_ventas, "COMPRAS")
    assert e_mod.value.code == "modulo_inactivo"
