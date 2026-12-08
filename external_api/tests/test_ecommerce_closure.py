import base64
import hashlib
import hmac
import json
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from config.db import Base, get_db
from config.settings import Settings, get_settings
from main import create_app
from models.auth import (
    Empresa,
    RolSistema,
    Sucursal,
    Usuario,
    UsuarioRol,
    UsuarioSucursal,
)
from models.lealtad import (
    LealtadCuenta,
    LealtadMiembro,
    LealtadPrograma,
    LealtadProgramaEmpresa,
    LealtadRedencion,
    LealtadRegla,
    Pais,
)
from models.ventas import (
    Articulo,
    GrupoImpuesto,
    InvDocumento,
    InvStock,
    InvTipoMovimiento,
    InvUbicacion,
    Moneda,
    Producto,
    RolTercero,
    TerceroEmpresaRol,
    TerceroMaestro,
    TipoDocumento,
)

SHOPIFY_SECRET = "shopify-test-secret-123"
WC_SECRET = "woocommerce-test-secret-456"


def _sign_hmac(body_bytes: bytes, secret: str) -> str:
    return base64.b64encode(
        hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).digest()
    ).decode("ascii")


def _closure_settings() -> Settings:
    return Settings(
        APP_NAME="Tesserak External API",
        APP_VERSION="1.0.0",
        EXTERNAL_API_JWT_SECRET="test-secret-key-for-external-api-32-bytes",
        JWT_ALGORITHM="HS256",
        JWT_EXPIRE_MINUTES=60,
        JWT_ISSUER="tesserak-external-api",
        SHOPIFY_WEBHOOK_SECRET=SHOPIFY_SECRET,
        WOOCOMMERCE_WEBHOOK_SECRET=WC_SECRET,
    )


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(
        bind=engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    app = create_app()
    cfg = _closure_settings()

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: cfg

    with TestClient(app) as tc:
        yield tc


@pytest.fixture()
def ecom_seed(db_session: Session) -> dict:
    now = datetime.now(UTC)
    admin_key = uuid4()

    db_session.add_all(
        [
            Pais(id=1, nombre="Colombia", iso_alpha_2="CO"),
            Empresa(
                id=1,
                nombre_legal="ACME Ecom S.A.S.",
                razon_social="ACME Ecom S.A.S.",
                identificador_fiscal="900555111-1",
                activo=True,
                created_at=now,
                updated_at=now,
            ),
            Sucursal(id=10, empresa_id=1, nombre="Principal", activo=True, created_at=now, updated_at=now),
            InvUbicacion(id=100, empresa_id=1, sucursal_id=10, codigo="BOD-10", nombre="Bodega", activo=True, created_at=now, updated_at=now),
            RolSistema(id=1, codigo="ADMINISTRADOR", nombre="Admin", es_sistema=True, activo=True, created_at=now, updated_at=now),
            RolTercero(id=1, codigo="CLIENTE", nombre_rol="Cliente", activo=True, es_sistema=True, created_at=now, updated_at=now),
            Moneda(id=1, codigo_iso="COP", nombre_moneda="Peso Colombiano", simbolo="$"),
            TipoDocumento(id=1, codigo="VENTA", nombre="Ventas", prefijo_defecto="VEN", activo=True),
            TipoDocumento(id=2, codigo="INVENTARIO", nombre="Inventario", prefijo_defecto="INV", activo=True),
            InvTipoMovimiento(id=1, codigo="SALIDA_VENTA", nombre="Salida por venta", naturaleza="SALIDA", activo=True),
            InvTipoMovimiento(id=2, codigo="DEVOLUCION_CLIENTE", nombre="Devolución cliente", naturaleza="ENTRADA", activo=True),
            GrupoImpuesto(id=1, empresa_id=1, nombre="IVA 19%", tarifa=Decimal("19.00"), activo=True),
            Articulo(
                id=501,
                empresa_id=1,
                codigo="SKU-ECOM-1",
                nombre="Camisa Ecom",
                tipo_articulo_id=1,
                unidad_medida_id=1,
                categoria_id=1,
                grupo_impuesto_id=1,
                estado=True,
                created_at=now,
                updated_at=now,
            ),
            Producto(articulo_id=501, control_inventario=True, permite_compra=True, permite_venta=True),
            InvStock(empresa_id=1, articulo_id=501, ubicacion_id=100, cantidad=Decimal("10.0000"), costo_promedio=Decimal("40000"), updated_at=now),
            Usuario(id=1, key=admin_key, empresa_id=1, nombre_usuario="admin", nombres="Ana", apellidos="Admin", email="admin@acme.com", password_hash="x", activo=True, created_at=now, updated_at=now),
            UsuarioRol(usuario_id=1, rol_id=1, created_at=now),
            UsuarioSucursal(usuario_id=1, sucursal_id=10, empresa_id=1, es_principal=True, created_at=now),
            # Cliente miembro de lealtad
            TerceroMaestro(
                id=200,
                empresa_id=1,
                tipo_identificacion="CC",
                numero_identificacion="1020304050",
                razon_social="Laura Miembro",
                pais_id=1,
                naturaleza_juridica="NATURAL",
                email="laura@cliente.com",
                activo=True,
                created_at=now,
                updated_at=now,
            ),
            TerceroEmpresaRol(id=1, tercero_id=200, rol_id=1, created_at=now),
            # Programa de lealtad: 1 punto por cada 1000 COP, valor de redención 100 COP por punto
            LealtadPrograma(
                id=1,
                codigo="LEALTAD_TESSERAK",
                nombre="Lealtad Tesserak",
                alcance="GLOBAL",
                es_sistema=True,
                moneda_referencia_id=1,
                valor_punto_redencion=Decimal("100.0000"),
                dias_vencimiento=365,
                estado="ACTIVO",
            ),
            LealtadProgramaEmpresa(
                id=1,
                programa_id=1,
                empresa_id=1,
                permite_acumular=True,
                permite_redimir=True,
                es_programa_principal=True,
                activo=True,
            ),
            LealtadRegla(
                id=1,
                programa_id=1,
                empresa_id=None,
                tipo_regla="POR_MONTO",
                puntos_por_monto=Decimal("1.0000"),
                monto_base=Decimal("1000.0000"),
                compra_minima=Decimal("0.0000"),
                prioridad=1,
                fecha_inicio=now - timedelta(days=10),
                activo=True,
            ),
            LealtadMiembro(
                id=1,
                pais_id=1,
                tipo_identificacion="CC",
                numero_identificacion="1020304050",
                nombres="Laura",
                apellidos="Miembro",
                email="laura@cliente.com",
            ),
            LealtadCuenta(
                id=1,
                programa_id=1,
                miembro_id=1,
                saldo_puntos=500,
                estado="ACTIVA",
                updated_at=now,
            ),
        ]
    )
    db_session.commit()
    return {"admin_key": str(admin_key)}


def _auth(client: TestClient, key: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/token", json={"usuario": "admin", "key": key})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_shopify_and_woocommerce_hmac_validation_and_cancellation_restock(
    client: TestClient, db_session: Session, ecom_seed: dict
) -> None:
    headers = _auth(client, ecom_seed["admin_key"])

    shopify_paid = {
        "id": 90001,
        "name": "#90001",
        "currency": "COP",
        "financial_status": "paid",
        "line_items": [{"sku": "SKU-ECOM-1", "quantity": 2, "price": "50000"}],
    }
    raw_paid = json.dumps(shopify_paid).encode("utf-8")

    # Sin cabecera HMAC -> 401 firma_webhook_invalida
    r_no_sig = client.post(
        "/api/v1/ventas/integraciones/shopify",
        headers={**headers, "Content-Type": "application/json"},
        content=raw_paid,
    )
    assert r_no_sig.status_code == 401
    assert r_no_sig.json()["error"]["code"] == "firma_webhook_invalida"

    # Con firma HMAC inválida -> 401
    r_bad_sig = client.post(
        "/api/v1/ventas/integraciones/shopify",
        headers={**headers, "Content-Type": "application/json", "X-Shopify-Hmac-Sha256": "invalida=="},
        content=raw_paid,
    )
    assert r_bad_sig.status_code == 401

    # Con firma HMAC válida -> 201 Created y stock 10 -> 8
    r_ok = client.post(
        "/api/v1/ventas/integraciones/shopify",
        headers={
            **headers,
            "Content-Type": "application/json",
            "X-Shopify-Hmac-Sha256": _sign_hmac(raw_paid, SHOPIFY_SECRET),
        },
        content=raw_paid,
    )
    assert r_ok.status_code == 201, r_ok.text
    venta_id = r_ok.json()["id"]

    stock = db_session.scalar(select(InvStock).where(InvStock.articulo_id == 501))
    assert stock is not None and float(stock.cantidad) == 8.0

    # Webhook de reembolso/cancelación para la misma orden -> pasa a ANULADA y reingresa stock (8 -> 10)
    shopify_refunded = {**shopify_paid, "financial_status": "refunded"}
    raw_ref = json.dumps(shopify_refunded).encode("utf-8")
    r_ref = client.post(
        "/api/v1/ventas/integraciones/shopify",
        headers={
            **headers,
            "Content-Type": "application/json",
            "X-Shopify-Hmac-Sha256": _sign_hmac(raw_ref, SHOPIFY_SECRET),
        },
        content=raw_ref,
    )
    assert r_ref.status_code == 200, r_ref.text
    assert r_ref.json()["estado"] == "ANULADA"

    db_session.refresh(stock)
    assert float(stock.cantidad) == 10.0

    # Reintento duplicado de cancelación NO duplica el reingreso de stock (se mantiene en 10)
    r_ref2 = client.post(
        "/api/v1/ventas/integraciones/shopify",
        headers={
            **headers,
            "Content-Type": "application/json",
            "X-Shopify-Hmac-Sha256": _sign_hmac(raw_ref, SHOPIFY_SECRET),
        },
        content=raw_ref,
    )
    assert r_ref2.status_code == 200
    db_session.refresh(stock)
    assert float(stock.cantidad) == 10.0

    dev_doc = db_session.scalar(
        select(InvDocumento).where(
            InvDocumento.documento_origen_tipo == "VENTA_ANULACION",
            InvDocumento.documento_origen_id == venta_id,
        )
    )
    assert dev_doc is not None

    # Verificar firma HMAC de WooCommerce
    wc_order = {
        "id": 5555,
        "number": "5555",
        "status": "completed",
        "currency": "COP",
        "line_items": [{"sku": "SKU-ECOM-1", "quantity": 1, "price": 50000}],
    }
    raw_wc = json.dumps(wc_order).encode("utf-8")
    assert (
        client.post(
            "/api/v1/ventas/integraciones/woocommerce",
            headers={**headers, "Content-Type": "application/json", "X-WC-Webhook-Signature": "bad"},
            content=raw_wc,
        ).status_code
        == 401
    )
    r_wc_ok = client.post(
        "/api/v1/ventas/integraciones/woocommerce",
        headers={
            **headers,
            "Content-Type": "application/json",
            "X-WC-Webhook-Signature": _sign_hmac(raw_wc, WC_SECRET),
        },
        content=raw_wc,
    )
    assert r_wc_ok.status_code == 201


def test_loyalty_redemption_accumulation_and_reversal_on_sale_cancellation(
    client: TestClient, db_session: Session, ecom_seed: dict
) -> None:
    headers = _auth(client, ecom_seed["admin_key"])

    # Venta de 100.000 + IVA 19% = 119.000; redime 100 pts (= 10.000 COP) -> neto 109.000 -> acumula 109 pts
    resp = client.post(
        "/api/v1/ventas",
        headers=headers,
        json={
            "cliente_id": 200,
            "moneda_codigo": "COP",
            "estado": "PAGADA",
            "puntos_redimir": 100,
            "detalles": [{"articulo_codigo": "SKU-ECOM-1", "cantidad": 1, "precio_unitario": 100000}],
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["puntos_redimidos"] == 100
    assert body["descuento_lealtad"] == 10000.0
    assert body["total"] == 109000.0

    cuenta = db_session.get(LealtadCuenta, 1)
    assert cuenta is not None
    # 500 inicial - 100 redimidos + 109 acumulados = 509
    assert cuenta.saldo_puntos == 509

    # Anular la venta por PATCH -> reingresa stock (9 -> 10) y revierte lealtad (509 -> 500)
    annul = client.patch(
        f"/api/v1/ventas/{body['id']}",
        headers=headers,
        json={"estado": "ANULADA"},
    )
    assert annul.status_code == 200
    assert annul.json()["estado"] == "ANULADA"

    db_session.refresh(cuenta)
    assert cuenta.saldo_puntos == 500

    red = db_session.scalar(select(LealtadRedencion).where(LealtadRedencion.venta_id == body["id"]))
    assert red is not None and red.estado == "ANULADA"

    stock = db_session.scalar(select(InvStock).where(InvStock.articulo_id == 501))
    assert stock is not None and float(stock.cantidad) == 10.0
