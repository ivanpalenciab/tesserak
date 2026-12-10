"""Pruebas completas del módulo MCP de CRM (catálogos, leads, oportunidades, cotizaciones, campañas y RBAC)."""

from __future__ import annotations

import json

import httpx
import pytest

from tesserak_mcp.auth.context import SessionTokenStore
from tesserak_mcp.auth.service import AuthService
from tesserak_mcp.crm.models import (
    calcular_totales_linea,
    campana_habilitada_para_leads,
    es_transicion_campana_valida,
)
from tesserak_mcp.crm.service import CRMService
from tesserak_mcp.errors import AppError
from tesserak_mcp.server import create_http_app, create_mcp_server
from tesserak_mcp.ventas.service import VentasService

from tests.fake_crm_db import build_crm_db

SECRET = "crm-test-secret"


def _parse_tool_result(result: object) -> dict:
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
        return result[1]
    if hasattr(result, "structuredContent") and isinstance(result.structuredContent, dict):
        return result.structuredContent
    content = result[0] if isinstance(result, tuple) else getattr(result, "content", result)
    return json.loads(content[0].text)


# =====================================================================
# 1. Utilidades puras
# =====================================================================


def test_calcular_totales_linea_y_transiciones_campana() -> None:
    sub, desc, imp, tot = calcular_totales_linea(2, 1000.0, 10.0, 19.0)
    assert desc == 200.0
    assert sub == 1800.0
    assert imp == 342.0
    assert tot == 2142.0

    assert es_transicion_campana_valida("BORRADOR", "ACTIVA") is True
    assert es_transicion_campana_valida("ACTIVA", "BORRADOR") is False
    assert es_transicion_campana_valida("FINALIZADA", "ACTIVA") is False
    assert campana_habilitada_para_leads("ACTIVA") is True
    assert campana_habilitada_para_leads("BORRADOR") is False
    assert campana_habilitada_para_leads("FINALIZADA") is False


# =====================================================================
# 2. Catálogos, Leads, Actividades, Intereses y Resumen
# =====================================================================


def test_catalogos_y_leads_ciclo_completo() -> None:
    db = build_crm_db()
    crm = CRMService(db, ventas_service=VentasService(db))

    # Catálogo: rechaza etapa que sea ganada y perdida simultáneamente
    with pytest.raises(AppError) as e_et:
        crm.catalogos.gestionar_catalogo(
            1,
            catalogo="etapa_oportunidad",
            accion="crear",
            nombre="Inválida",
            es_ganada=True,
            es_perdida=True,
        )
    assert e_et.value.code == "etapa_cierre_invalido"

    nuevo_origen = crm.catalogos.gestionar_catalogo(
        1, catalogo="origen", accion="crear", nombre="Instagram"
    )
    assert nuevo_origen["nombre"] == "Instagram"

    cats = crm.catalogos.listar_catalogos(1, tipo="todos")
    assert len(cats["monedas"]) == 2
    assert len(cats["origenes"]) == 2

    # Crear lead + cambiar estado + actividades + intereses + convertir
    lead = crm.leads.crear_lead(
        1,
        100,
        origen_id=1,
        estado_id=1,
        sucursal_id=10,
        nombre="Laura",
        apellido="Gómez",
        email="LAURA@ACME.CO",
        temperatura="CALIENTE",
        score=85,
        valor_estimado=5000.0,
    )
    assert lead["email"] == "laura@acme.co"
    assert lead["temperatura"] == "CALIENTE"

    # Descartar y volver a etapa abierta -> limpia motivo_descarte_id
    lead_desc = crm.leads.cambiar_estado_lead(1, lead["id"], estado_id=2, motivo_descarte_id=1)
    assert lead_desc["motivo_descarte_id"] == 1
    lead_reabierto = crm.leads.cambiar_estado_lead(1, lead["id"], estado_id=1)
    assert lead_reabierto["motivo_descarte_id"] is None

    # Actividad vencida y completada
    act = crm.leads.crear_actividad(
        1,
        lead["id"],
        100,
        tipo_actividad="LLAMADA",
        asunto="Seguimiento propuesta",
        fecha_vencimiento="2020-01-01T10:00:00Z",
    )
    vencidas = crm.leads.listar_actividades(1, solo_vencidas=True)
    assert vencidas["total"] == 1
    assert vencidas["data"][0]["id"] == act["id"]

    # Interés sin referencia -> error 400
    with pytest.raises(AppError) as e_int:
        crm.leads.agregar_interes(1, lead["id"])
    assert e_int.value.code == "interes_sin_referencia"

    interes = crm.leads.agregar_interes(1, lead["id"], empresa_producto_id=1, cantidad_estimada=3, notas="Urgente")
    assert interes["cantidad_estimada"] == 3.0

    # Convertir lead (y bloquear doble conversión)
    conv = crm.leads.convertir_lead(1, lead["id"], tercero_empresa_rol_id=500)
    assert conv["convertido"] is True
    assert conv["fecha_conversion"] is not None
    with pytest.raises(AppError) as e_dup:
        crm.leads.convertir_lead(1, lead["id"])
    assert e_dup.value.code == "lead_ya_convertido"

    resumen = crm.catalogos.resumen(1)
    assert resumen["total_leads"] == 1
    assert resumen["leads_convertidos"] == 1
    assert resumen["tasa_conversion_pct"] == 100.0
    assert resumen["actividades_vencidas"] == 1


# =====================================================================
# 3. Oportunidades -> Ítems -> Cotizaciones -> Conversión a Venta real
# =====================================================================


def test_oportunidad_items_cotizacion_y_conversion_a_venta() -> None:
    db = build_crm_db()
    ventas_svc = VentasService(db)
    crm = CRMService(db, ventas_service=ventas_svc)

    op = crm.oportunidades.crear_oportunidad(
        1,
        100,
        estado_oportunidad_id=1,
        titulo="Renovación equipos oficina",
        sucursal_id=10,
        tercero_id=500,
        moneda_id=1,
        prioridad="ALTA",
    )
    # Hereda probabilidad 40% de etapa 1 ("Propuesta")
    assert op["probabilidad_pct"] == 40
    assert op["fecha_cierre_real"] is None

    # Agregar ítem (2 x Laptop Pro @ $1000 con 10% desc y 19% IVA automático -> 2142.0)
    item = crm.oportunidades.agregar_item(
        1,
        op["id"],
        articulo_id=1,
        cantidad=2,
        precio_unitario=1000.0,
        descuento_pct=10.0,
    )
    assert item["impuesto_pct"] == 19.0
    assert item["total"] == 2142.0
    assert item["stock_disponible"] == 10.0

    # valor_estimado de la oportunidad se sincronizó automáticamente
    op_check = crm.oportunidades.obtener_oportunidad(1, op["id"])
    assert op_check["valor_estimado"] == 2142.0

    # Crear cotización v1 desde ítems de la oportunidad
    cot1 = crm.oportunidades.crear_cotizacion(1, op["id"], 100, condiciones_comerciales="Pago 30 días")
    assert cot1["consecutivo"] == "COT-000001"
    assert cot1["version"] == 1
    assert cot1["estado"] == "BORRADOR"
    assert cot1["total"] == 2142.0
    assert len(cot1["detalles"]) == 1

    # Nueva versión v2
    cot2 = crm.oportunidades.nueva_version_cotizacion(1, cot1["id"], 100)
    assert cot2["consecutivo"] == "COT-000002"
    assert cot2["version"] == 2

    # Convertir cotización v2 en una VENTA real
    conv = crm.oportunidades.convertir_a_venta(
        1,
        op["id"],
        actor_user_id=100,
        actor_sucursal_id=10,
        cotizacion_id=cot2["id"],
        fecha_venta="2026-12-10",
    )
    venta = conv["venta"]
    op_final = conv["oportunidad"]

    assert venta["consecutivo"] == "VEN-000001"
    assert venta["cliente_id"] == 500
    assert venta["total"] == 2142.0
    # Stock descontado de bodega 100: 10 - 2 = 8
    stock = next(s for s in db.inv_stock if s["articulo_id"] == 1 and s["ubicacion_id"] == 100)
    assert stock["cantidad"] == 8.0

    # Oportunidad vinculada a venta y movida a etapa Ganada (100%)
    assert op_final["venta_id"] == venta["id"]
    assert op_final["venta_consecutivo"] == "VEN-000001"
    assert op_final["estado_oportunidad_id"] == 2
    assert op_final["probabilidad_pct"] == 100
    assert op_final["fecha_cierre_real"] is not None

    # Cotización marcada como APROBADA y vinculada a la venta
    cot2_after = crm.oportunidades.obtener_cotizacion(1, cot2["id"])
    assert cot2_after["estado"] == "APROBADA"
    assert cot2_after["venta_id"] == venta["id"]

    # Doble conversión bloqueada
    with pytest.raises(AppError) as e_dup:
        crm.oportunidades.convertir_a_venta(1, op["id"], 100, 10)
    assert e_dup.value.code == "oportunidad_ya_convertida_venta"


# =====================================================================
# 4. Campañas, atribución UTM/first_touch y gastos
# =====================================================================


def test_campanas_estados_leads_first_touch_y_gastos() -> None:
    db = build_crm_db()
    crm = CRMService(db)

    # Presupuesto sin moneda -> 400 moneda_requerida
    with pytest.raises(AppError) as e_mon:
        crm.campanas.crear_campana(
            1, 100, tipo_campana_id=1, nombre="Sin moneda", fecha_inicio="2026-12-01", presupuesto=1000.0
        )
    assert e_mon.value.code == "moneda_requerida"

    # Tipo inactivo -> 422 tipo_campana_inactivo
    with pytest.raises(AppError) as e_tipo:
        crm.campanas.crear_campana(1, 100, tipo_campana_id=2, nombre="Bad tipo", fecha_inicio="2026-12-01")
    assert e_tipo.value.code == "tipo_campana_inactivo"

    c1 = crm.campanas.crear_campana(
        1, 100, tipo_campana_id=1, nombre="Navidad Ads", fecha_inicio="2026-12-01",
        fecha_fin="2026-12-31", moneda_id=1, presupuesto=5000.0,
    )
    c2 = crm.campanas.crear_campana(
        1, 100, tipo_campana_id=1, nombre="Retargeting", fecha_inicio="2026-12-05",
        moneda_id=1, presupuesto=2000.0, estado="ACTIVA",
    )
    lead = crm.leads.crear_lead(1, 100, origen_id=1, estado_id=1, nombre="Juan", apellido="Pérez")

    # No permite asociar lead en BORRADOR
    with pytest.raises(AppError) as e_hab:
        crm.campanas.asociar_lead(1, c1["id"], lead["id"], tipo_atribucion="first_touch")
    assert e_hab.value.code == "campana_no_habilitada"

    # Activar campaña 1 y asociar lead como first_touch
    crm.campanas.cambiar_estado_campana(1, c1["id"], "ACTIVA")
    asoc = crm.campanas.asociar_lead(
        1, c1["id"], lead["id"], tipo_atribucion="first_touch", utm_source="meta", utm_medium="cpc"
    )
    assert asoc["tipo_atribucion"] == "first_touch"

    # Segundo first_touch del mismo lead en otra campaña -> 409 first_touch_duplicado
    with pytest.raises(AppError) as e_ft:
        crm.campanas.asociar_lead(1, c2["id"], lead["id"], tipo_atribucion="first_touch")
    assert e_ft.value.code == "first_touch_duplicado"

    # Gasto en moneda incompatible (USD vs COP) -> 422 moneda_incompatible
    with pytest.raises(AppError) as e_inc:
        crm.campanas.crear_gasto(
            1, 100, c1["id"], fecha="2026-12-10", concepto="Pauta", valor=100.0, moneda_id=2
        )
    assert e_inc.value.code == "moneda_incompatible"

    # Gasto válido en COP -> actualiza indicadores
    crm.campanas.crear_gasto(
        1, 100, c1["id"], fecha="2026-12-10", concepto="Meta Ads", valor=1200.0, moneda_id=1
    )
    c1_info = crm.campanas.obtener_campana(1, c1["id"])
    assert c1_info["indicadores"]["total_leads"] == 1
    assert c1_info["indicadores"]["gasto_acumulado"] == 1200.0
    assert c1_info["indicadores"]["presupuesto_disponible"] == 3800.0

    # Finalizar campaña -> bloquea nuevas ediciones y transiciones
    crm.campanas.cambiar_estado_campana(1, c1["id"], "FINALIZADA")
    with pytest.raises(AppError) as e_fin:
        crm.campanas.actualizar_campana(1, c1["id"], nombre="Editada")
    assert e_fin.value.code == "campana_finalizada"
    with pytest.raises(AppError) as e_tr:
        crm.campanas.cambiar_estado_campana(1, c1["id"], "ACTIVA")
    assert e_tr.value.code == "transicion_estado_invalida"


# =====================================================================
# 5. RBAC, Aislamiento por Sucursal y Streamable HTTP End-to-End
# =====================================================================


@pytest.mark.asyncio
async def test_crm_mcp_rbac_y_aislamiento_por_sucursal() -> None:
    db = build_crm_db()
    auth_svc = AuthService(db=db, jwt_secret=SECRET)
    store = SessionTokenStore()
    mcp = create_mcp_server(auth_svc, db=db, session_store=store, enable_write_tools=True)

    # 1. GESTOR_VENTAS-only NO tiene acceso a CRM
    await mcp.call_tool("auth_login", {"identificador": "vendedor", "password": "Secreta123!"})
    with pytest.raises(Exception, match="permiso_denegado"):
        await mcp.call_tool("crm_resumen", {})
    with pytest.raises(Exception, match="permiso_denegado"):
        await mcp.call_tool("crm_leads_listar", {})
    with pytest.raises(Exception, match="permiso_denegado"):
        await mcp.call_tool("crm_oportunidades_listar", {})

    # 2. ASESOR_COMERCIAL (Empresa 2, sucursal 20) SÍ tiene acceso a CRM en su empresa y sucursal
    await mcp.call_tool(
        "auth_login",
        {
            "identificador": "duplicado@tesserak.co",
            "password": "Secreta123!",
            "identificador_fiscal": "900999888-2",
        },
    )
    lead_e2 = _parse_tool_result(
        await mcp.call_tool(
            "crm_leads_crear",
            {
                "origen_id": 2,
                "estado_id": 3,
                "sucursal_id": 20,
                "nombre": "Carlos",
                "apellido": "Asesor",
            },
        )
    )
    assert lead_e2["empresa_id"] == 2
    assert lead_e2["sucursal_id"] == 20

    # ASESOR_COMERCIAL NO puede crear lead en sucursal no autorizada (10)
    with pytest.raises(Exception, match="sucursal_no_autorizada"):
        await mcp.call_tool(
            "crm_leads_crear",
            {
                "origen_id": 2,
                "estado_id": 3,
                "sucursal_id": 10,
                "nombre": "Bloqueado",
                "apellido": "Sucursal",
            },
        )


@pytest.mark.asyncio
async def test_http_streamable_crm_tools_end_to_end() -> None:
    db = build_crm_db()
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

            r_tools = await client.post(
                "/mcp",
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                headers=headers,
            )
            assert r_tools.status_code == 200
            tool_names = {t["name"] for t in r_tools.json()["result"]["tools"]}
            assert {
                "crm_resumen",
                "crm_catalogos_listar",
                "crm_catalogos_gestionar",
                "crm_leads_listar",
                "crm_leads_crear",
                "crm_leads_convertir",
                "crm_actividades_crear",
                "crm_oportunidades_crear",
                "crm_oportunidad_items_gestionar",
                "crm_cotizaciones_crear",
                "crm_oportunidades_convertir_venta",
                "crm_campanas_crear",
                "crm_campanas_leads_gestionar",
                "crm_campanas_gastos_gestionar",
            }.issubset(tool_names)

            # Crear lead vía Streamable HTTP
            r_lead = await client.post(
                "/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "crm_leads_crear",
                        "arguments": {
                            "origen_id": 1,
                            "estado_id": 1,
                            "nombre": "Sofía",
                            "apellido": "Martínez",
                            "temperatura": "CALIENTE",
                            "valor_estimado": 3500.0,
                        },
                    },
                },
                headers=headers,
            )
            assert r_lead.status_code == 200
            res = r_lead.json()["result"]
            assert res.get("isError") is not True
            lead = res.get("structuredContent") or json.loads(res["content"][0]["text"])
            assert lead["nombre"] == "Sofía"
            assert lead["valor_estimado"] == 3500.0
