"""Pruebas de modo solo lectura por defecto y CRUD completo de Terceros, Productos, Precios e Inventario."""

from __future__ import annotations

import json

import httpx
import pytest

from tesserak_mcp.auth.context import SessionTokenStore
from tesserak_mcp.auth.service import AuthService
from tesserak_mcp.config import Config
from tesserak_mcp.errors import AppError
from tesserak_mcp.inventario.service import InventarioService
from tesserak_mcp.precios.service import PreciosService
from tesserak_mcp.productos.service import ProductosService
from tesserak_mcp.server import create_http_app, create_mcp_server
from tesserak_mcp.terceros.service import TercerosService

from tests.fake_operacion_db import build_operacion_db

SECRET = "operacion-test-secret"


def _parse_tool_result(result: object) -> dict:
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
        return result[1]
    if hasattr(result, "structuredContent") and isinstance(result.structuredContent, dict):
        return result.structuredContent
    content = result[0] if isinstance(result, tuple) else getattr(result, "content", result)
    return json.loads(content[0].text)


# =====================================================================
# 1. Modo solo lectura por defecto (MCP_ENABLE_WRITE_TOOLS=false)
# =====================================================================


def test_config_enable_write_tools_default_false(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgres://user:pass@localhost:5432/tesserak")
    monkeypatch.setenv("JWT_SECRET", "super-secret")
    monkeypatch.delenv("MCP_ENABLE_WRITE_TOOLS", raising=False)
    cfg = Config.load()
    assert cfg.enable_write_tools is False

    monkeypatch.setenv("MCP_ENABLE_WRITE_TOOLS", "true")
    cfg_rw = Config.load()
    assert cfg_rw.enable_write_tools is True


@pytest.mark.asyncio
async def test_default_server_exposes_only_read_and_auth_tools() -> None:
    db = build_operacion_db()
    auth_svc = AuthService(db=db, jwt_secret=SECRET)
    # Por defecto enable_write_tools=False
    mcp = create_mcp_server(auth_svc, db=db)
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

            r_tools = await client.post(
                "/mcp",
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                headers=headers,
            )
            assert r_tools.status_code == 200
            tool_names = {t["name"] for t in r_tools.json()["result"]["tools"]}

            expected_read_tools = {
                # Auth
                "auth_login",
                "auth_whoami",
                "auth_logout",
                # Ventas lectura
                "ventas_listar",
                "ventas_obtener",
                "ventas_entregas_listar",
                "ventas_entregas_obtener",
                "ventas_metodos_pago_listar",
                # CRM lectura
                "crm_resumen",
                "crm_catalogos_listar",
                "crm_leads_listar",
                "crm_leads_obtener",
                "crm_actividades_listar",
                "crm_lead_intereses_listar",
                "crm_oportunidades_listar",
                "crm_oportunidades_obtener",
                "crm_oportunidad_items_listar",
                "crm_cotizaciones_listar",
                "crm_cotizaciones_obtener",
                "crm_campanas_listar",
                "crm_campanas_obtener",
                "crm_campanas_leads_listar",
                "crm_campanas_gastos_listar",
                # Terceros lectura
                "terceros_listar",
                "terceros_obtener",
                "terceros_roles_listar",
                "terceros_roles_obtener",
                # Productos lectura
                "productos_listar",
                "productos_obtener",
                "productos_catalogos_listar",
                # Precios lectura
                "precios_listas_listar",
                "precios_listas_obtener",
                "precios_detalles_listar",
                "precios_detalles_obtener",
                # Inventario lectura
                "inventario_sucursales_listar",
                "inventario_tipos_movimiento_listar",
                "inventario_ubicaciones_listar",
                "inventario_ubicaciones_obtener",
                "inventario_stock_listar",
                "inventario_movimientos_listar",
                "inventario_movimientos_obtener",
                # Compras lectura
                "compras_listar",
                "compras_obtener",
                # Lealtad lectura (3 niveles RBAC)
                "lealtad_monedas_listar",
                "lealtad_programas_listar",
                "lealtad_programas_obtener",
                "lealtad_programas_empresas_listar",
                "lealtad_reglas_listar",
                "lealtad_conciliacion_obtener",
                "lealtad_programas_operacion_listar",
                "lealtad_cuenta_cliente_consultar",
                "lealtad_paises_listar",
                "lealtad_clientes_disponibles_listar",
                "lealtad_miembros_buscar",
                "lealtad_cuentas_listar",
                "lealtad_cuentas_transacciones_listar",
                # Empresas lectura
                "empresa_obtener",
                "empresa_sucursales_listar",
                "empresa_metodos_pago_listar",
                # Usuarios lectura
                "usuarios_roles_listar",
                "usuarios_sucursales_listar",
                "usuarios_mi_perfil_obtener",
                "usuarios_listar",
                "usuarios_obtener",
                # Consecutivos lectura
                "consecutivos_tipos_listar",
                "consecutivos_secuencias_listar",
            }
            assert tool_names == expected_read_tools

            # Ninguna tool de escritura debe estar expuesta
            write_sample = {
                "ventas_crear",
                "crm_leads_crear",
                "terceros_crear",
                "productos_crear",
                "precios_listas_crear",
                "inventario_movimientos_crear",
                "compras_crear",
                "compras_actualizar",
                "compras_eliminar",
                "lealtad_programas_crear",
                "lealtad_reglas_crear",
                "lealtad_cuentas_acumular",
                "lealtad_cuentas_redimir",
                "empresa_actualizar",
                "empresa_sucursales_crear",
                "usuarios_crear",
                "usuarios_mi_perfil_actualizar",
                "consecutivos_secuencias_crear",
            }
            assert tool_names.isdisjoint(write_sample)

            # Probar invocaciones reales de lectura vía HTTP Streamable
            r_inv = await client.post(
                "/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "inventario_stock_listar", "arguments": {"solo_con_stock": True}},
                },
                headers=headers,
            )
            assert r_inv.status_code == 200
            stock_res = r_inv.json()["result"]["structuredContent"]
            assert stock_res["total"] == 2


# =====================================================================
# 2. Terceros: CRUD completo + restricciones RBAC (GESTOR_VENTAS solo CLIENTE)
# =====================================================================


def test_terceros_crud_y_roles_protegidos() -> None:
    db = build_operacion_db()
    svc = TercerosService(db)

    # No permite eliminar rol de sistema (CLIENTE id=1)
    with pytest.raises(AppError) as err_sys:
        svc.eliminar_rol(1)
    assert err_sys.value.code == "rol_sistema_protegido"

    # Crear, actualizar y eliminar rol personalizado
    rol = svc.crear_rol(codigo="TRANSPORTISTA", nombre_rol="Transportista")
    assert rol["es_sistema"] is False
    rol_upd = svc.actualizar_rol(rol["id"], nombre_rol="Transportista Nacional")
    assert rol_upd["nombre_rol"] == "Transportista Nacional"
    svc.eliminar_rol(rol["id"])
    with pytest.raises(AppError) as err_nf:
        svc.obtener_rol(rol["id"])
    assert err_nf.value.code == "rol_tercero_no_encontrado"

    # Crear tercero cliente y validar unicidad de identificación
    t = svc.crear_tercero(
        1,
        tipo_identificacion="NIT",
        numero_identificacion="901555666-1",
        razon_social="Distribuidora Andina SAS",
        naturaleza_juridica="JURIDICA",
        rol_ids=[1, 2],
        email="contacto@andina.co",
    )
    assert len(t["roles"]) == 2

    with pytest.raises(AppError) as err_dup:
        svc.crear_tercero(
            1,
            tipo_identificacion="NIT",
            numero_identificacion="901555666-1",
            razon_social="Duplicada",
            naturaleza_juridica="JURIDICA",
            rol_ids=[1],
        )
    assert err_dup.value.code == "identificacion_duplicada"

    # GESTOR_VENTAS (solo_cliente=True) NO puede crear tercero con rol PROVEEDOR
    with pytest.raises(AppError) as err_sc:
        svc.crear_tercero(
            1,
            tipo_identificacion="CC",
            numero_identificacion="79123456",
            razon_social="Proveedor Bloqueado",
            naturaleza_juridica="NATURAL",
            rol_ids=[2],
            solo_cliente=True,
        )
    assert err_sc.value.code == "solo_rol_cliente"

    # Actualizar y eliminar tercero
    t_upd = svc.actualizar_tercero(1, t["id"], razon_social="Andina Global SAS", rol_ids=[1])
    assert t_upd["razon_social"] == "Andina Global SAS"
    assert [r["codigo"] for r in t_upd["roles"]] == ["CLIENTE"]

    svc.eliminar_tercero(1, t["id"])
    with pytest.raises(AppError) as err_del:
        svc.obtener_tercero(1, t["id"])
    assert err_del.value.code == "tercero_no_encontrado"


# =====================================================================
# 3. Productos: CRUD completo (PRODUCTO + SERVICIO + Catálogos)
# =====================================================================


def test_productos_crud_y_validaciones() -> None:
    db = build_operacion_db()
    svc = ProductosService(db)

    # Catálogos CRUD
    cat = svc.gestionar_catalogo(1, catalogo="categoria", accion="crear", nombre="Accesorios")
    assert cat["nombre"] == "Accesorios"
    imp = svc.gestionar_catalogo(1, catalogo="grupo_impuesto", accion="crear", nombre="IVA 5%", tarifa=5.0)
    assert imp["tarifa"] == 5.0

    # PRODUCTO con control_inventario=True exige metodo_valoracion_id
    with pytest.raises(AppError) as err_mv:
        svc.crear(
            1,
            codigo="MOU-01",
            nombre="Mouse Inalámbrico",
            tipo_articulo_id=1,
            unidad_medida_id=1,
            categoria_id=cat["id"],
            grupo_impuesto_id=imp["id"],
            producto={"control_inventario": True},
        )
    assert err_mv.value.code == "metodo_valoracion_requerido"

    # Crear PRODUCTO válido
    prod = svc.crear(
        1,
        codigo="MOU-01",
        nombre="Mouse Inalámbrico",
        tipo_articulo_id=1,
        unidad_medida_id=1,
        categoria_id=cat["id"],
        marca_id=1,
        grupo_impuesto_id=imp["id"],
        producto={"control_inventario": True, "metodo_valoracion_id": 1},
    )
    assert prod["tipo_codigo"] == "PRODUCTO"
    assert prod["producto"]["metodo_valoracion_codigo"] == "PROMEDIO_PONDERADO"

    # SERVICIO exige modalidad_id
    with pytest.raises(AppError) as err_mod:
        svc.crear(
            1,
            codigo="CONS-01",
            nombre="Consultoría ERP",
            tipo_articulo_id=2,
            unidad_medida_id=2,
            categoria_id=cat["id"],
            grupo_impuesto_id=2,
            servicio={},
        )
    assert err_mod.value.code == "modalidad_requerida"

    serv = svc.crear(
        1,
        codigo="CONS-01",
        nombre="Consultoría ERP",
        tipo_articulo_id=2,
        unidad_medida_id=2,
        categoria_id=cat["id"],
        grupo_impuesto_id=2,
        servicio={"modalidad_id": 2, "duracion_estimada": 4.0, "requiere_programacion": True},
    )
    assert serv["tipo_codigo"] == "SERVICIO"
    assert serv["servicio"]["duracion_estimada"] == 4.0

    # Actualizar y eliminar
    prod_upd = svc.actualizar(1, prod["id"], nombre="Mouse Pro Wireless", limpiar_marca=True)
    assert prod_upd["nombre"] == "Mouse Pro Wireless"
    assert prod_upd["marca_id"] is None

    svc.eliminar(1, prod["id"])
    with pytest.raises(AppError) as err_nf:
        svc.obtener(1, prod["id"])
    assert err_nf.value.code == "articulo_no_encontrado"


# =====================================================================
# 4. Precios: CRUD completo de listas y detalles + validaciones
# =====================================================================


def test_precios_crud_y_validaciones() -> None:
    db = build_operacion_db()
    svc = PreciosService(db)

    # Vigencia inválida
    with pytest.raises(AppError) as err_vig:
        svc.crear_lista(
            1,
            nombre="Lista Inválida",
            moneda_id=1,
            tipo_lista="MAYORISTA",
            vigencia_desde="2026-06-01",
            vigencia_hasta="2026-05-01",
        )
    assert err_vig.value.code == "vigencia_invalida"

    lp = svc.crear_lista(
        1,
        nombre="Lista Mayorista 2026",
        moneda_id=1,
        tipo_lista="MAYORISTA",
        vigencia_desde="2026-01-01",
        vigencia_hasta="2026-12-31",
    )
    assert lp["tipo_lista"] == "MAYORISTA"
    assert lp["moneda"]["codigo_iso"] == "COP"

    # Detalle con artículo inexistente en empresa -> articulo_invalido
    with pytest.raises(AppError) as err_art:
        svc.crear_detalle(1, lp["id"], articulo_id=9999, precio=1500.0, unidad_medida_id=1)
    assert err_art.value.code == "articulo_invalido"

    det = svc.crear_detalle(
        1,
        lp["id"],
        articulo_id=1,
        precio=2100.0,
        unidad_medida_id=1,
        cantidad_minima=10.0,
    )
    assert det["precio"] == 2100.0
    assert det["articulo"]["codigo"] == "PROD-001"

    det_upd = svc.actualizar_detalle(1, lp["id"], det["id"], precio=1990.0)
    assert det_upd["precio"] == 1990.0

    lista_dets = svc.listar_detalles(1, lp["id"], q="Laptop")
    assert lista_dets["total"] == 1

    svc.eliminar_detalle(1, lp["id"], det["id"])
    assert svc.listar_detalles(1, lp["id"])["total"] == 0

    svc.eliminar_lista(1, lp["id"])
    with pytest.raises(AppError) as err_lnf:
        svc.obtener_lista(1, lp["id"])
    assert err_lnf.value.code == "lista_precio_no_encontrada"


# =====================================================================
# 5. Inventario: Ubicaciones, Stock, ENTRADA/SALIDA/TRASLADO atómicos
# =====================================================================


def test_inventario_ubicaciones_y_kardex_atomico() -> None:
    db = build_operacion_db()
    svc = InventarioService(db)

    # CRUD Ubicaciones
    ub = svc.crear_ubicacion(1, 10, codigo="bod-aux", nombre="Bodega Auxiliar Norte")
    assert ub["codigo"] == "BOD-AUX"
    ub_upd = svc.actualizar_ubicacion(1, ub["id"], nombre="Bodega Auxiliar 1")
    assert ub_upd["nombre"] == "Bodega Auxiliar 1"

    # ENTRADA: stock inicial en ub=100 es 10 @ 500.0 -> entran 10 @ 700.0 => 20 @ 600.0
    doc_in = svc.crear_movimiento(
        1,
        10,
        100,
        tipo_movimiento_id=1,
        motivo="Compra reposición",
        detalles=[{"articulo_id": 1, "ubicacion_destino_id": 100, "cantidad": 10, "costo_unitario": 700.0}],
    )
    assert doc_in["consecutivo"] == "INV-000001"
    st_100 = svc.listar_stock(1, ubicacion_id=100, articulo_id=1)["data"][0]
    assert st_100["cantidad"] == 20.0
    assert st_100["costo_promedio"] == 600.0

    # TRASLADO misma ubicación -> error
    with pytest.raises(AppError) as err_same:
        svc.crear_movimiento(
            1,
            10,
            100,
            tipo_movimiento_id=3,
            motivo="Traslado inválido",
            detalles=[
                {
                    "articulo_id": 1,
                    "ubicacion_origen_id": 100,
                    "ubicacion_destino_id": 100,
                    "cantidad": 2,
                }
            ],
        )
    assert err_same.value.code == "ubicaciones_iguales"

    # TRASLADO válido de ub 100 (20 @ 600) hacia ub nueva (0 -> 5 @ 600)
    doc_tr = svc.crear_movimiento(
        1,
        10,
        100,
        tipo_movimiento_id=3,
        motivo="Traslado a auxiliar",
        detalles=[
            {
                "articulo_id": 1,
                "ubicacion_origen_id": 100,
                "ubicacion_destino_id": ub["id"],
                "cantidad": 5,
            }
        ],
    )
    assert doc_tr["consecutivo"] == "INV-000002"
    assert svc.listar_stock(1, ubicacion_id=100, articulo_id=1)["data"][0]["cantidad"] == 15.0
    st_aux = svc.listar_stock(1, ubicacion_id=ub["id"], articulo_id=1)["data"][0]
    assert st_aux["cantidad"] == 5.0
    assert st_aux["costo_promedio"] == 600.0

    # SALIDA superior al stock -> rollback atómico
    with pytest.raises(AppError) as err_stk:
        svc.crear_movimiento(
            1,
            10,
            100,
            tipo_movimiento_id=2,
            motivo="Ajuste excesivo",
            detalles=[{"articulo_id": 1, "ubicacion_origen_id": ub["id"], "cantidad": 99}],
        )
    assert err_stk.value.code == "stock_insuficiente"
    # El stock y los documentos no deben haber cambiado tras el rollback
    assert svc.listar_stock(1, ubicacion_id=ub["id"], articulo_id=1)["data"][0]["cantidad"] == 5.0
    assert svc.listar_movimientos(1)["total"] == 2

    svc.eliminar_ubicacion(1, ub["id"])


# =====================================================================
# 6. MCP Tools con enable_write_tools=True: RBAC y aislamiento por sucursal
# =====================================================================


@pytest.mark.asyncio
async def test_operacion_mcp_tools_rbac_y_sucursales() -> None:
    db = build_operacion_db()
    auth_svc = AuthService(db=db, jwt_secret=SECRET)
    store = SessionTokenStore()
    mcp = create_mcp_server(auth_svc, db=db, session_store=store, enable_write_tools=True)

    # 1. GESTOR_VENTAS (solo sucursal 10):
    await mcp.call_tool("auth_login", {"identificador": "vendedor", "password": "Secreta123!"})

    # - Puede consultar terceros, productos, precios y su stock de sucursal 10
    stock_gv = _parse_tool_result(await mcp.call_tool("inventario_stock_listar", {}))
    assert stock_gv["total"] == 1
    assert stock_gv["data"][0]["ubicacion_id"] == 100

    # - No puede ver ubicación de sucursal 11
    with pytest.raises(Exception, match="sucursal_no_autorizada"):
        await mcp.call_tool("inventario_ubicaciones_obtener", {"ubicacion_id": 101})

    # - Puede crear cliente en terceros, pero NO proveedor ni eliminar terceros
    cli = _parse_tool_result(
        await mcp.call_tool(
            "terceros_crear",
            {
                "tipo_identificacion": "CC",
                "numero_identificacion": "55667788",
                "razon_social": "Cliente Vendedor",
                "naturaleza_juridica": "NATURAL",
                "rol_ids": [1],
            },
        )
    )
    assert cli["razon_social"] == "Cliente Vendedor"

    with pytest.raises(Exception, match="solo_rol_cliente"):
        await mcp.call_tool(
            "terceros_crear",
            {
                "tipo_identificacion": "NIT",
                "numero_identificacion": "900777888-1",
                "razon_social": "Proveedor No Permitido",
                "naturaleza_juridica": "JURIDICA",
                "rol_ids": [2],
            },
        )

    with pytest.raises(Exception, match="permiso_denegado"):
        await mcp.call_tool("terceros_eliminar", {"tercero_id": cli["id"]})

    # - NO tiene can_manage_operacion -> bloqueado en escritura de productos, precios e inventario
    with pytest.raises(Exception, match="permiso_denegado"):
        await mcp.call_tool(
            "productos_catalogos_gestionar",
            {"catalogo": "marca", "accion": "crear", "nombre": "Bloqueada"},
        )
    with pytest.raises(Exception, match="permiso_denegado"):
        await mcp.call_tool(
            "precios_listas_crear",
            {
                "nombre": "Bloqueada",
                "moneda_id": 1,
                "tipo_lista": "GENERAL",
                "vigencia_desde": "2026-01-01",
            },
        )
    with pytest.raises(Exception, match="permiso_denegado"):
        await mcp.call_tool(
            "inventario_ubicaciones_crear",
            {"codigo": "BLK", "nombre": "Bloqueada"},
        )

    # 2. ADMIN puede operar sobre todos los módulos y todas las sucursales
    await mcp.call_tool("auth_login", {"identificador": "admin", "password": "Secreta123!"})
    stock_admin = _parse_tool_result(await mcp.call_tool("inventario_stock_listar", {}))
    assert stock_admin["total"] == 2

    ub_admin = _parse_tool_result(
        await mcp.call_tool(
            "inventario_ubicaciones_crear",
            {"codigo": "BOD-S2", "nombre": "Bodega Sucursal 11", "sucursal_id": 11},
        )
    )
    assert ub_admin["sucursal_id"] == 11
