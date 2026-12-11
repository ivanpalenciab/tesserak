"""Pruebas completas del módulo MCP de Compras (CRUD, ENTRADA_COMPRA idempotente, RBAC y HTTP)."""

from __future__ import annotations

import json

import httpx
import pytest

from tesserak_mcp.auth.context import SessionTokenStore
from tesserak_mcp.auth.service import AuthService
from tesserak_mcp.compras.service import ComprasService
from tesserak_mcp.errors import AppError
from tesserak_mcp.inventario.service import InventarioService
from tesserak_mcp.server import create_http_app, create_mcp_server

from tests.fake_operacion_db import build_operacion_db

SECRET = "compras-test-secret"


def _parse_tool_result(result: object) -> dict:
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
        return result[1]
    if hasattr(result, "structuredContent") and isinstance(result.structuredContent, dict):
        return result.structuredContent
    content = result[0] if isinstance(result, tuple) else getattr(result, "content", result)
    return json.loads(content[0].text)


# =====================================================================
# 1. ComprasService: CRUD, consecutivos, ENTRADA_COMPRA e idempotencia
# =====================================================================


def test_crear_compra_registrada_genera_consecutivo_y_entrada_inventario() -> None:
    db = build_operacion_db()
    svc = ComprasService(db)
    inv_svc = InventarioService(db)

    # Stock inicial en bodega 100 (sucursal 10): 10 unidades de art=1 @ 500.0
    # Compramos 10 unidades de art=1 @ 700.0 + 1 servicio (art=2, no inventariable)
    compra = svc.crear(
        empresa_id=1,
        sucursal_default_id=10,
        usuario_id=100,
        fecha_compra="2026-12-10",
        proveedor_nombre="Mayorista Tech SAS",
        numero_factura_proveedor="FV-9001",
        moneda_id=1,
        detalles=[
            {"articulo_id": 1, "cantidad": 10, "costo_unitario": 700.0, "impuesto": 1330.0},
            {"articulo_id": 2, "cantidad": 2, "costo_unitario": 100.0, "impuesto": 0.0},
        ],
    )
    assert compra["consecutivo"] == "COM-000001"
    assert compra["estado"] == "REGISTRADA"
    assert compra["subtotal"] == 7200.0
    assert compra["total_iva"] == 1330.0
    assert compra["total"] == 8530.0
    assert len(compra["detalles"]) == 2

    # Stock actualizado en bodega 100: (10*500 + 10*700) / 20 = 600.0
    st = inv_svc.listar_stock(1, ubicacion_id=100, articulo_id=1)["data"][0]
    assert st["cantidad"] == 20.0
    assert st["costo_promedio"] == 600.0

    # El servicio (art=2) NO debe haber generado línea en inv_movimientos_detalle ni inv_stock
    assert inv_svc.listar_stock(1, articulo_id=2)["total"] == 0
    movs = inv_svc.listar_movimientos(1)
    assert movs["total"] == 1
    doc_inv = inv_svc.obtener_movimiento(1, movs["data"][0]["id"])
    assert doc_inv["documento_origen_tipo"] == "COMPRA"
    assert doc_inv["documento_origen_id"] == compra["id"]
    assert len(doc_inv["detalles"]) == 1
    assert doc_inv["detalles"][0]["articulo_id"] == 1


def test_borrador_no_ingresa_stock_hasta_registrada_y_es_idempotente() -> None:
    db = build_operacion_db()
    svc = ComprasService(db)
    inv_svc = InventarioService(db)

    borrador = svc.crear(
        empresa_id=1,
        sucursal_default_id=10,
        usuario_id=100,
        fecha_compra="2026-12-10",
        estado="BORRADOR",
        detalles=[{"articulo_id": 1, "cantidad": 5, "costo_unitario": 800.0}],
    )
    assert borrador["estado"] == "BORRADOR"
    # Stock sin cambios (sigue en 10)
    assert inv_svc.listar_stock(1, ubicacion_id=100, articulo_id=1)["data"][0]["cantidad"] == 10.0
    assert inv_svc.listar_movimientos(1)["total"] == 0

    # Actualizar a REGISTRADA -> ingresa stock (10 + 5 = 15)
    reg = svc.actualizar(1, borrador["id"], estado="REGISTRADA")
    assert reg["estado"] == "REGISTRADA"
    assert inv_svc.listar_stock(1, ubicacion_id=100, articulo_id=1)["data"][0]["cantidad"] == 15.0
    assert inv_svc.listar_movimientos(1)["total"] == 1

    # Actualizar de REGISTRADA a PAGADA -> idempotente, NO vuelve a sumar stock
    pag = svc.actualizar(1, borrador["id"], estado="PAGADA", observaciones="Pagada con transferencia")
    assert pag["estado"] == "PAGADA"
    assert inv_svc.listar_stock(1, ubicacion_id=100, articulo_id=1)["data"][0]["cantidad"] == 15.0
    assert inv_svc.listar_movimientos(1)["total"] == 1


def test_compra_crea_bodega_principal_si_empresa_no_tiene_ubicaciones() -> None:
    db = build_operacion_db()
    db.inv_ubicaciones.clear()
    db.inv_stock.clear()

    svc = ComprasService(db)
    inv_svc = InventarioService(db)

    compra = svc.crear(
        empresa_id=1,
        sucursal_default_id=10,
        usuario_id=100,
        fecha_compra="2026-12-10",
        detalles=[{"articulo_id": 1, "cantidad": 4, "costo_unitario": 450.0}],
    )
    assert compra["total"] == 1800.0
    ubicaciones = inv_svc.listar_ubicaciones(1)
    assert len(ubicaciones) == 1
    assert ubicaciones[0]["codigo"] == "BOD-10"
    assert ubicaciones[0]["nombre"] == "Bodega Principal"

    st = inv_svc.listar_stock(1, articulo_id=1)["data"][0]
    assert st["cantidad"] == 4.0
    assert st["costo_promedio"] == 450.0


def test_compras_validaciones_y_soft_delete() -> None:
    db = build_operacion_db()
    svc = ComprasService(db)

    # Fecha vencimiento < fecha compra
    with pytest.raises(AppError) as err_f:
        svc.crear(
            1,
            10,
            100,
            fecha_compra="2026-12-10",
            fecha_vencimiento="2026-12-01",
            detalles=[{"articulo_id": 1, "cantidad": 1, "costo_unitario": 100.0}],
        )
    assert err_f.value.code == "fechas_invalidas"

    # Artículo de otra empresa / inexistente
    with pytest.raises(AppError) as err_a:
        svc.crear(
            1,
            10,
            100,
            fecha_compra="2026-12-10",
            detalles=[{"articulo_id": 9999, "cantidad": 1, "costo_unitario": 100.0}],
        )
    assert err_a.value.code == "articulo_invalido"

    c1 = svc.crear(
        1,
        10,
        100,
        fecha_compra="2026-12-10",
        consecutivo="COM-MANUAL-01",
        detalles=[{"articulo_id": 2, "cantidad": 1, "costo_unitario": 200.0}],
    )
    # Consecutivo duplicado
    with pytest.raises(AppError) as err_dup:
        svc.crear(
            1,
            10,
            100,
            fecha_compra="2026-12-10",
            consecutivo="COM-MANUAL-01",
            detalles=[{"articulo_id": 2, "cantidad": 1, "costo_unitario": 200.0}],
        )
    assert err_dup.value.code == "consecutivo_duplicado"

    # Soft delete
    svc.eliminar(1, c1["id"])
    with pytest.raises(AppError) as err_nf:
        svc.obtener(1, c1["id"])
    assert err_nf.value.code == "compra_no_encontrada"


# =====================================================================
# 2. RBAC, aislamiento por sucursal y Streamable HTTP End-to-End
# =====================================================================


@pytest.mark.asyncio
async def test_compras_mcp_rbac_y_aislamiento_por_sucursal() -> None:
    db = build_operacion_db()
    auth_svc = AuthService(db=db, jwt_secret=SECRET)
    store = SessionTokenStore()
    mcp = create_mcp_server(auth_svc, db=db, session_store=store, enable_write_tools=True)

    # 1. ADMIN crea compras en sucursal 10 y sucursal 11
    await mcp.call_tool("auth_login", {"identificador": "admin", "password": "Secreta123!"})
    c10 = _parse_tool_result(
        await mcp.call_tool(
            "compras_crear",
            {
                "fecha_compra": "2026-12-10",
                "sucursal_id": 10,
                "proveedor_nombre": "Proveedor Norte",
                "detalles": [{"articulo_id": 2, "cantidad": 1, "costo_unitario": 300.0}],
            },
        )
    )
    c11 = _parse_tool_result(
        await mcp.call_tool(
            "compras_crear",
            {
                "fecha_compra": "2026-12-10",
                "sucursal_id": 11,
                "proveedor_nombre": "Proveedor Sur",
                "detalles": [{"articulo_id": 2, "cantidad": 1, "costo_unitario": 400.0}],
            },
        )
    )

    # 2. GESTOR_COMPRAS (sucursal 10): solo ve compras de sucursal 10, no puede eliminar
    await mcp.call_tool("auth_login", {"identificador": "comprador", "password": "Secreta123!"})
    lista_gc = _parse_tool_result(await mcp.call_tool("compras_listar", {}))
    assert lista_gc["total"] == 1
    assert lista_gc["data"][0]["id"] == c10["id"]

    with pytest.raises(Exception, match="sucursal_no_autorizada"):
        await mcp.call_tool("compras_obtener", {"compra_id": c11["id"]})

    with pytest.raises(Exception, match="sucursal_no_autorizada"):
        await mcp.call_tool(
            "compras_crear",
            {
                "fecha_compra": "2026-12-10",
                "sucursal_id": 11,
                "detalles": [{"articulo_id": 2, "cantidad": 1, "costo_unitario": 100.0}],
            },
        )

    # GESTOR_COMPRAS sí puede actualizar compra de su sucursal
    upd_gc = _parse_tool_result(
        await mcp.call_tool("compras_actualizar", {"compra_id": c10["id"], "estado": "PAGADA"})
    )
    assert upd_gc["estado"] == "PAGADA"

    # GESTOR_COMPRAS NO puede eliminar compras (can_delete_compras = False)
    with pytest.raises(Exception, match="permiso_denegado"):
        await mcp.call_tool("compras_eliminar", {"compra_id": c10["id"]})

    # 3. GESTOR_VENTAS NO tiene acceso a compras
    await mcp.call_tool("auth_login", {"identificador": "vendedor", "password": "Secreta123!"})
    with pytest.raises(Exception, match="permiso_denegado"):
        await mcp.call_tool("compras_listar", {})

    # 4. ADMIN sí puede eliminar compras de cualquier sucursal
    await mcp.call_tool("auth_login", {"identificador": "admin", "password": "Secreta123!"})
    del_res = _parse_tool_result(await mcp.call_tool("compras_eliminar", {"compra_id": c11["id"]}))
    assert del_res["ok"] is True


@pytest.mark.asyncio
async def test_http_streamable_compras_lectura_y_escritura() -> None:
    db = build_operacion_db()
    auth_svc = AuthService(db=db, jwt_secret=SECRET)
    mcp = create_mcp_server(auth_svc, db=db, enable_write_tools=True)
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
                json={"identificador": "comprador", "password": "Secreta123!"},
            )
            token = r_login.json()["access_token"]
            headers = {**base_headers, "Authorization": f"Bearer {token}"}

            r_create = await client.post(
                "/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {
                        "name": "compras_crear",
                        "arguments": {
                            "fecha_compra": "2026-12-11",
                            "proveedor_nombre": "Importadora Global",
                            "detalles": [
                                {"articulo_id": 1, "cantidad": 2, "costo_unitario": 550.0, "impuesto": 209.0}
                            ],
                        },
                    },
                },
                headers=headers,
            )
            assert r_create.status_code == 200
            res = r_create.json()["result"]
            assert res.get("isError") is not True
            compra = res.get("structuredContent") or json.loads(res["content"][0]["text"])
            assert compra["consecutivo"] == "COM-000001"
            assert compra["total"] == 1309.0

            r_list = await client.post(
                "/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "compras_listar", "arguments": {"q": "Importadora"}},
                },
                headers=headers,
            )
            assert r_list.status_code == 200
            lista = r_list.json()["result"]["structuredContent"]
            assert lista["total"] == 1
