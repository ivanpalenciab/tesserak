"""Pruebas completas del módulo MCP de Ventas y Entregas (servicio, hooks, RBAC y HTTP)."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import httpx
import pytest

from tesserak_mcp.auth.context import SessionTokenStore
from tesserak_mcp.auth.service import AuthService
from tesserak_mcp.errors import AppError
from tesserak_mcp.server import create_http_app, create_mcp_server
from tesserak_mcp.ventas.hooks import (
    calcular_clave_periodo,
    calcular_puntos_por_reglas,
    formatear_consecutivo,
)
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

from tests.fake_ventas_db import build_ventas_db

SECRET = "ventas-test-secret"


def _parse_tool_result(result: object) -> dict:
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
        return result[1]
    if hasattr(result, "structuredContent") and isinstance(result.structuredContent, dict):
        return result.structuredContent
    content = result[0] if isinstance(result, tuple) else getattr(result, "content", result)
    return json.loads(content[0].text)


# =====================================================================
# 1. Utilidades puras (consecutivos y cálculo de puntos de lealtad)
# =====================================================================


def test_formateo_consecutivos_y_periodos() -> None:
    ref = datetime(2026, 11, 5, tzinfo=timezone.utc)
    assert calcular_clave_periodo("NUNCA", ref) is None
    assert calcular_clave_periodo("ANUAL", ref) == "2026"
    assert calcular_clave_periodo("MENSUAL", ref) == "2026-11"

    assert formatear_consecutivo("VEN", None, 6, 1) == "VEN-000001"
    assert formatear_consecutivo("VEN", "2026", 6, 42) == "VEN-2026-000042"
    assert formatear_consecutivo("VEN", "2026-11", 4, 7) == "VEN-2026-11-0007"


def test_calcular_puntos_por_reglas_prioridad_y_multiplicador() -> None:
    ahora = datetime(2026, 6, 15, tzinfo=timezone.utc)
    reglas = [
        {
            "id": 1,
            "empresa_id": None,
            "tipo_regla": "POR_MONTO",
            "monto_base": 1000,
            "puntos_por_monto": 1,
            "compra_minima": 0,
            "fecha_inicio": datetime(2025, 1, 1, tzinfo=timezone.utc),
            "fecha_fin": None,
            "activo": True,
            "deleted_at": None,
        },
        {
            "id": 2,
            "empresa_id": 1,
            "tipo_regla": "POR_MONTO",
            "monto_base": 1000,
            "puntos_por_monto": 2,
            "compra_minima": 0,
            "fecha_inicio": datetime(2025, 1, 1, tzinfo=timezone.utc),
            "fecha_fin": None,
            "activo": True,
            "deleted_at": None,
        },
        {
            "id": 3,
            "empresa_id": 1,
            "tipo_regla": "MULTIPLICADOR",
            "monto_base": 0,
            "puntos_por_monto": 3,
            "compra_minima": 5000,
            "fecha_inicio": datetime(2025, 1, 1, tzinfo=timezone.utc),
            "fecha_fin": None,
            "activo": True,
            "deleted_at": None,
        },
    ]
    # 5500 -> regla empresa #2 da floor(5500/1000)*2 = 10, multiplicador #3 (x3) -> 30 puntos
    pts, regla_id = calcular_puntos_por_reglas(5500, reglas, ahora)
    assert pts == 30
    assert regla_id == 2


# =====================================================================
# 2. VentasService: creación, IVA, stock, rollback, lealtad, borrado
# =====================================================================


def test_crear_venta_con_defaults_iva_stock_y_entrega_inicial() -> None:
    db = build_ventas_db()
    svc = VentasService(db)

    venta = svc.crear(
        empresa_id=1,
        sucursal_default_id=10,
        usuario_id=100,
        req=CrearVentaRequest(
            fecha_venta="2026-12-08",
            detalles=[
                VentaDetalleInput(articulo_id=1, cantidad=2, precio_unitario=1000.0),
                VentaDetalleInput(articulo_id=2, cantidad=1, precio_unitario=500.0),
            ],
        ),
    )

    # Consecutivo generado automáticamente
    assert venta["consecutivo"] == "VEN-000001"
    # Consumidor Final asegurado automáticamente
    assert venta["cliente_nombre"] == "Consumidor Final"
    assert venta["cliente_identificacion"] == "CC 222222222222"
    # Efectivo por defecto
    assert venta["metodo_pago_nombre"] == "Efectivo"
    # IVA automático: artículo 1 (2000 * 19% = 380), artículo 2 (500 * 0% = 0)
    assert venta["subtotal"] == 2500.0
    assert venta["total_iva"] == 380.0
    assert venta["total"] == 2880.0
    assert len(venta["detalles"]) == 2

    # Stock descontado solo para artículo 1 (PRODUCTO con control_inventario=True): 10 - 2 = 8
    stock_prod = next(s for s in db.inv_stock if s["articulo_id"] == 1 and s["ubicacion_id"] == 100)
    assert stock_prod["cantidad"] == 8.0
    assert len(db.inv_documentos) == 1
    assert db.inv_documentos[0]["consecutivo"] == "INV-000001"
    assert len(db.inv_movimientos_detalle) == 1

    # Entrega inicial creada automáticamente en PENDIENTE + historial
    assert len(db.ven_entregas) == 1
    assert db.ven_entregas[0]["estado_entrega"] == "PENDIENTE"
    assert db.ven_entregas[0]["tipo_entrega"] == "RETIRO_TIENDA"
    assert len(db.ven_entrega_historial) == 1


def test_crear_venta_stock_insuficiente_hace_rollback_completo() -> None:
    db = build_ventas_db()
    svc = VentasService(db)

    with pytest.raises(AppError) as exc_info:
        svc.crear(
            empresa_id=1,
            sucursal_default_id=10,
            usuario_id=100,
            req=CrearVentaRequest(
                fecha_venta="2026-12-08",
                detalles=[VentaDetalleInput(articulo_id=1, cantidad=99, precio_unitario=1000.0)],
            ),
        )

    assert exc_info.value.status == 409
    assert exc_info.value.code == "stock_insuficiente"
    # Rollback total: ni venta, ni entrega, ni documento inventario, ni consecutivo consumido
    assert db.ven_ventas == []
    assert db.ven_entregas == []
    assert db.inv_documentos == []
    assert db.secuencias_documento == []
    stock_prod = next(s for s in db.inv_stock if s["articulo_id"] == 1 and s["ubicacion_id"] == 100)
    assert stock_prod["cantidad"] == 10.0


def test_crear_venta_con_redencion_acumulacion_y_reverso_al_anular() -> None:
    db = build_ventas_db()
    svc = VentasService(db)

    # Cliente 500 tiene 200 puntos (valor $10 c/u). Total bruto: 10 * 1000 + 19% = 11900.
    # Redime 100 puntos -> descuento $1000 -> total neto = $10900 -> acumula floor(10900/1000) = 10 pts.
    # Saldo esperado: 200 - 100 + 10 = 110 puntos.
    venta = svc.crear(
        empresa_id=1,
        sucursal_default_id=10,
        usuario_id=100,
        req=CrearVentaRequest(
            fecha_venta="2026-12-08",
            cliente_id=500,
            metodo_pago_id=2,
            puntos_redimir=100,
            detalles=[VentaDetalleInput(articulo_id=1, cantidad=10, precio_unitario=1000.0)],
        ),
    )

    assert venta["puntos_redimidos"] == 100
    assert venta["descuento_lealtad"] == 1000.0
    assert venta["total"] == 10900.0
    assert venta["metodo_pago_nombre"] == "Tarjeta Crédito"
    assert db.lealtad_cuentas[0]["saldo_puntos"] == 110
    assert len(db.lealtad_redenciones) == 1
    assert db.lealtad_redenciones[0]["estado"] == "APLICADA"

    # Anular la venta -> revierte redención (+100) y acumulación (-10) -> vuelve a 200 puntos
    anulada = svc.actualizar(
        empresa_id=1,
        venta_id=venta["id"],
        req=ActualizarVentaRequest(estado="ANULADA"),
    )
    assert anulada["estado"] == "ANULADA"
    assert db.lealtad_cuentas[0]["saldo_puntos"] == 200
    assert db.lealtad_redenciones[0]["estado"] == "ANULADA"

    # Eliminar la venta después de anulada -> reverso idempotente (no duplica)
    svc.eliminar(empresa_id=1, venta_id=venta["id"])
    assert db.lealtad_cuentas[0]["saldo_puntos"] == 200
    with pytest.raises(AppError) as e_nf:
        svc.obtener(empresa_id=1, venta_id=venta["id"])
    assert e_nf.value.code == "venta_no_encontrada"


def test_borrador_no_descuenta_stock_hasta_registrada_y_es_idempotente() -> None:
    db = build_ventas_db()
    svc = VentasService(db)

    v = svc.crear(
        empresa_id=1,
        sucursal_default_id=10,
        usuario_id=100,
        req=CrearVentaRequest(
            fecha_venta="2026-12-08",
            estado="BORRADOR",
            detalles=[VentaDetalleInput(articulo_id=1, cantidad=3, precio_unitario=100.0)],
        ),
    )
    stock = next(s for s in db.inv_stock if s["articulo_id"] == 1 and s["ubicacion_id"] == 100)
    assert stock["cantidad"] == 10.0

    # Pasar a REGISTRADA descuenta stock una sola vez
    svc.actualizar(1, v["id"], ActualizarVentaRequest(estado="REGISTRADA"))
    assert stock["cantidad"] == 7.0

    # Actualizar a PAGADA NO descuenta stock por segunda vez
    svc.actualizar(1, v["id"], ActualizarVentaRequest(estado="PAGADA"))
    assert stock["cantidad"] == 7.0


def test_validaciones_cliente_proveedor_y_fechas() -> None:
    db = build_ventas_db()
    svc = VentasService(db)

    # Cliente 501 tiene solo rol PROVEEDOR -> 422 cliente_invalido
    with pytest.raises(AppError) as e_cli:
        svc.crear(
            1,
            10,
            100,
            CrearVentaRequest(
                fecha_venta="2026-12-08",
                cliente_id=501,
                detalles=[VentaDetalleInput(articulo_id=2, cantidad=1, precio_unitario=100.0)],
            ),
        )
    assert e_cli.value.code == "cliente_invalido"

    # fecha_vencimiento < fecha_venta -> 400 fechas_invalidas
    with pytest.raises(AppError) as e_fec:
        svc.crear(
            1,
            10,
            100,
            CrearVentaRequest(
                fecha_venta="2026-12-10",
                fecha_vencimiento="2026-12-05",
                detalles=[VentaDetalleInput(articulo_id=2, cantidad=1, precio_unitario=100.0)],
            ),
        )
    assert e_fec.value.code == "fechas_invalidas"


# =====================================================================
# 3. Entregas de ventas
# =====================================================================


def test_entregas_ciclo_completo() -> None:
    db = build_ventas_db()
    svc = VentasService(db)

    venta = svc.crear(
        1,
        10,
        100,
        CrearVentaRequest(
            fecha_venta="2026-12-08",
            detalles=[VentaDetalleInput(articulo_id=2, cantidad=1, precio_unitario=300.0)],
        ),
    )

    lista = svc.listar_entregas(1, ListarEntregasQuery())
    assert lista["total"] == 1
    assert lista["resumen_estados"] == {"PENDIENTE": 1}
    entrega_id = lista["data"][0]["id"]

    # Actualizar datos logísticos
    act = svc.actualizar_entrega(
        1,
        entrega_id,
        100,
        ActualizarEntregaRequest(
            tipo_entrega="TRANSPORTADORA",
            transportadora="Servientrega",
            numero_guia="GUIA-999",
            direccion_entrega="Calle 10 # 20-30",
        ),
    )
    assert act["tipo_entrega"] == "TRANSPORTADORA"
    assert act["numero_guia"] == "GUIA-999"

    # Cambiar estados: EN_CAMINO -> ENTREGADO (marca fecha_entrega_real)
    svc.cambiar_estado_entrega(
        1,
        entrega_id,
        100,
        CambiarEstadoEntregaRequest(estado_entrega="EN_CAMINO", observaciones="Despachado"),
    )
    entregada = svc.cambiar_estado_entrega(
        1,
        entrega_id,
        100,
        CambiarEstadoEntregaRequest(estado_entrega="ENTREGADO", observaciones="Recibido por cliente"),
    )
    assert entregada["estado_entrega"] == "ENTREGADO"
    assert entregada["fecha_entrega_real"] is not None
    assert len(entregada["historial"]) == 3
    assert entregada["historial"][0]["estado_anterior"] == "EN_CAMINO"
    assert entregada["historial"][0]["estado_nuevo"] == "ENTREGADO"
    assert len(entregada["detalles_venta"]) == 1

    # Crear una segunda entrega manual para la misma venta
    manual = svc.crear_entrega(
        1,
        100,
        CrearEntregaRequest(
            venta_id=venta["id"],
            tipo_entrega="DOMICILIO",
            receptor_nombre="Carlos Pérez",
        ),
    )
    assert manual["tipo_entrega"] == "DOMICILIO"
    assert manual["estado_entrega"] == "PENDIENTE"


# =====================================================================
# 4. Herramientas MCP: RBAC, aislamiento por sucursal y Streamable HTTP
# =====================================================================


@pytest.mark.asyncio
async def test_mcp_tools_rbac_y_aislamiento_por_sucursal() -> None:
    db = build_ventas_db()
    auth_svc = AuthService(db=db, jwt_secret=SECRET)
    store = SessionTokenStore()
    mcp = create_mcp_server(auth_svc, db=db, session_store=store, enable_write_tools=True)

    # 1. Admin crea ventas en sucursal 10 y sucursal 11
    await mcp.call_tool("auth_login", {"identificador": "admin", "password": "Secreta123!"})
    v10 = _parse_tool_result(
        await mcp.call_tool(
            "ventas_crear",
            {
                "fecha_venta": "2026-12-08",
                "sucursal_id": 10,
                "detalles": [{"articulo_id": 2, "cantidad": 1, "precio_unitario": 100}],
            },
        )
    )
    v11 = _parse_tool_result(
        await mcp.call_tool(
            "ventas_crear",
            {
                "fecha_venta": "2026-12-08",
                "sucursal_id": 11,
                "detalles": [{"articulo_id": 2, "cantidad": 1, "precio_unitario": 200}],
            },
        )
    )
    assert v10["sucursal_id"] == 10
    assert v11["sucursal_id"] == 11

    # Listar métodos de pago
    mps = _parse_tool_result(await mcp.call_tool("ventas_metodos_pago_listar", {}))
    assert len(mps["data"]) == 2

    # 2. Cambiar a GESTOR_VENTAS (solo tiene sucursal 10)
    await mcp.call_tool("auth_login", {"identificador": "vendedor", "password": "Secreta123!"})

    # Solo ve ventas de sucursal 10
    lista_gv = _parse_tool_result(await mcp.call_tool("ventas_listar", {}))
    assert lista_gv["total"] == 1
    assert lista_gv["data"][0]["id"] == v10["id"]

    # No puede ver venta de sucursal 11
    with pytest.raises(Exception, match="sucursal_no_autorizada"):
        await mcp.call_tool("ventas_obtener", {"venta_id": v11["id"]})

    # No puede crear venta en sucursal 11
    with pytest.raises(Exception, match="sucursal_no_autorizada"):
        await mcp.call_tool(
            "ventas_crear",
            {
                "fecha_venta": "2026-12-08",
                "sucursal_id": 11,
                "detalles": [{"articulo_id": 2, "cantidad": 1, "precio_unitario": 50}],
            },
        )

    # GESTOR_VENTAS no puede eliminar ventas (CanDeleteVentas = False)
    with pytest.raises(Exception, match="permiso_denegado"):
        await mcp.call_tool("ventas_eliminar", {"venta_id": v10["id"]})

    # 3. Cambiar a ASESOR_COMERCIAL (solo CRM, empresa 2) -> sin acceso a Ventas
    await mcp.call_tool(
        "auth_login",
        {
            "identificador": "duplicado@tesserak.co",
            "password": "Secreta123!",
            "identificador_fiscal": "900999888-2",
        },
    )
    with pytest.raises(Exception, match="permiso_denegado"):
        await mcp.call_tool("ventas_listar", {})
    with pytest.raises(Exception, match="permiso_denegado"):
        await mcp.call_tool("ventas_entregas_listar", {})

    # 4. Volver a ADMIN -> sí puede eliminar ventas
    await mcp.call_tool("auth_login", {"identificador": "admin", "password": "Secreta123!"})
    del_res = _parse_tool_result(await mcp.call_tool("ventas_eliminar", {"venta_id": v11["id"]}))
    assert del_res["ok"] is True


@pytest.mark.asyncio
async def test_http_streamable_ventas_tools_end_to_end() -> None:
    db = build_ventas_db()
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
                json={"identificador": "admin", "password": "Secreta123!"},
            )
            token = r_login.json()["access_token"]
            headers = {**base_headers, "Authorization": f"Bearer {token}"}

            # tools/list debe exponer las herramientas de auth + ventas + entregas
            r_tools = await client.post(
                "/mcp",
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                headers=headers,
            )
            assert r_tools.status_code == 200
            tool_names = {t["name"] for t in r_tools.json()["result"]["tools"]}
            assert {
                "auth_login",
                "auth_whoami",
                "auth_logout",
                "ventas_listar",
                "ventas_obtener",
                "ventas_crear",
                "ventas_actualizar",
                "ventas_eliminar",
                "ventas_entregas_listar",
                "ventas_entregas_obtener",
                "ventas_entregas_crear",
                "ventas_entregas_actualizar",
                "ventas_entregas_cambiar_estado",
                "ventas_metodos_pago_listar",
            }.issubset(tool_names)

            # Crear una venta vía JSON-RPC Streamable HTTP
            r_create = await client.post(
                "/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "ventas_crear",
                        "arguments": {
                            "fecha_venta": "2026-12-08",
                            "sucursal_id": 10,
                            "detalles": [
                                {"articulo_id": 1, "cantidad": 1, "precio_unitario": 1000.0}
                            ],
                        },
                    },
                },
                headers=headers,
            )
            assert r_create.status_code == 200
            res = r_create.json()["result"]
            assert res.get("isError") is not True
            venta = res.get("structuredContent") or json.loads(res["content"][0]["text"])
            assert venta["consecutivo"] == "VEN-000001"
            assert venta["total"] == 1190.0
