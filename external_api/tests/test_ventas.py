from collections.abc import Generator
from datetime import UTC, datetime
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
    TerceroMaestro,
    TipoDocumento,
    Venta,
)


def _test_settings() -> Settings:
    return Settings(
        APP_NAME="Tesserak External API",
        APP_VERSION="1.0.0",
        EXTERNAL_API_JWT_SECRET="test-secret-key-for-external-api-32-bytes",
        JWT_ALGORITHM="HS256",
        JWT_EXPIRE_MINUTES=60,
        JWT_ISSUER="tesserak-external-api",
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
    test_cfg = _test_settings()

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: test_cfg

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def ventas_seed(db_session: Session) -> dict:
    now = datetime.now(UTC)

    db_session.add(
        Empresa(
            id=1,
            nombre_legal="ACME Store S.A.S.",
            razon_social="ACME Store S.A.S.",
            identificador_fiscal="900555666-1",
            activo=True,
            created_at=now,
            updated_at=now,
        )
    )
    db_session.add_all(
        [
            Sucursal(id=10, empresa_id=1, nombre="Sede Principal", activo=True, created_at=now, updated_at=now),
            Sucursal(id=11, empresa_id=1, nombre="Sede Norte", activo=True, created_at=now, updated_at=now),
        ]
    )
    db_session.add_all(
        [
            InvUbicacion(id=100, empresa_id=1, sucursal_id=10, codigo="BOD-10", nombre="Bodega Principal", activo=True, created_at=now, updated_at=now),
            InvUbicacion(id=101, empresa_id=1, sucursal_id=11, codigo="BOD-11", nombre="Bodega Norte", activo=True, created_at=now, updated_at=now),
        ]
    )
    db_session.add_all(
        [
            RolSistema(id=1, codigo="ADMINISTRADOR", nombre="Admin", es_sistema=True, activo=True, created_at=now, updated_at=now),
            RolSistema(id=2, codigo="GESTOR_VENTAS", nombre="Gestor Ventas", es_sistema=True, activo=True, created_at=now, updated_at=now),
            RolSistema(id=3, codigo="ASESOR_COMERCIAL", nombre="Asesor", es_sistema=True, activo=True, created_at=now, updated_at=now),
        ]
    )
    db_session.add_all(
        [
            RolTercero(id=1, codigo="CLIENTE", nombre_rol="Cliente", activo=True, es_sistema=True, created_at=now, updated_at=now),
            Moneda(id=1, codigo_iso="COP", nombre_moneda="Peso Colombiano", simbolo="$"),
            Moneda(id=2, codigo_iso="USD", nombre_moneda="Dólar Estadounidense", simbolo="$"),
            TipoDocumento(id=1, codigo="VENTA", nombre="Ventas", prefijo_defecto="VEN", activo=True),
            TipoDocumento(id=2, codigo="INVENTARIO", nombre="Inventario", prefijo_defecto="INV", activo=True),
            InvTipoMovimiento(id=1, codigo="SALIDA_VENTA", nombre="Salida por venta", naturaleza="SALIDA", activo=True),
        ]
    )
    db_session.add_all(
        [
            GrupoImpuesto(id=1, empresa_id=1, nombre="IVA 19%", tarifa=Decimal("19.00"), activo=True),
            GrupoImpuesto(id=2, empresa_id=1, nombre="Exento 0%", tarifa=Decimal("0.00"), activo=True),
        ]
    )
    db_session.add_all(
        [
            Articulo(
                id=501,
                empresa_id=1,
                codigo="SKU-CAMISA-M",
                nombre="Camisa Azul M",
                grupo_impuesto_id=1,
                estado=True,
                created_at=now,
                updated_at=now,
            ),
            Articulo(
                id=502,
                empresa_id=1,
                codigo="SRV-ENVIO",
                nombre="Servicio de Envío",
                grupo_impuesto_id=2,
                estado=True,
                created_at=now,
                updated_at=now,
            ),
        ]
    )
    # 501 controla inventario; 502 es servicio (no está en tabla productos -> no descuenta stock)
    db_session.add(Producto(articulo_id=501, control_inventario=True, permite_compra=True, permite_venta=True))
    db_session.add_all(
        [
            InvStock(empresa_id=1, articulo_id=501, ubicacion_id=100, cantidad=Decimal("10.0000"), costo_promedio=Decimal("40000.0000"), updated_at=now),
            InvStock(empresa_id=1, articulo_id=501, ubicacion_id=101, cantidad=Decimal("5.0000"), costo_promedio=Decimal("40000.0000"), updated_at=now),
        ]
    )

    admin_key, seller_key, asesor_key = uuid4(), uuid4(), uuid4()
    db_session.add_all(
        [
            Usuario(id=1, key=admin_key, empresa_id=1, nombre_usuario="admin", nombres="Ana", apellidos="Admin", email="admin@acme.com", password_hash="x", activo=True, created_at=now, updated_at=now),
            Usuario(id=2, key=seller_key, empresa_id=1, nombre_usuario="vendedor", nombres="Carlos", apellidos="Ventas", email="ventas@acme.com", password_hash="x", activo=True, created_at=now, updated_at=now),
            Usuario(id=3, key=asesor_key, empresa_id=1, nombre_usuario="asesor", nombres="Luisa", apellidos="CRM", email="crm@acme.com", password_hash="x", activo=True, created_at=now, updated_at=now),
        ]
    )
    db_session.add_all(
        [
            UsuarioRol(usuario_id=1, rol_id=1, created_at=now),
            UsuarioRol(usuario_id=2, rol_id=2, created_at=now),
            UsuarioRol(usuario_id=3, rol_id=3, created_at=now),
            UsuarioSucursal(usuario_id=1, sucursal_id=10, empresa_id=1, es_principal=True, created_at=now),
            UsuarioSucursal(usuario_id=2, sucursal_id=11, empresa_id=1, es_principal=True, created_at=now),
            UsuarioSucursal(usuario_id=3, sucursal_id=10, empresa_id=1, es_principal=True, created_at=now),
        ]
    )
    db_session.commit()
    return {
        "admin_key": str(admin_key),
        "seller_key": str(seller_key),
        "asesor_key": str(asesor_key),
    }


def _auth(client: TestClient, user: str, key: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/token", json={"usuario": user, "key": key})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_create_canonical_sale_by_sku_auto_iva_stock_and_consumidor_final(
    client: TestClient, db_session: Session, ventas_seed: dict
) -> None:
    headers = _auth(client, "admin", ventas_seed["admin_key"])

    resp = client.post(
        "/api/v1/ventas",
        headers=headers,
        json={
            "moneda_codigo": "COP",
            "estado": "PAGADA",
            "fecha_venta": "2026-12-04T15:30:00Z",
            "canal_origen": "POS_PROPIO",
            "referencia_externa": "ORD-001",
            "observaciones": "Venta mostrador",
            "detalles": [
                {"articulo_codigo": "sku-camisa-m", "cantidad": 2, "precio_unitario": 100000},
                {"articulo_codigo": "SRV-ENVIO", "cantidad": 1, "precio_unitario": 15000},
            ],
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["consecutivo"] == "VEN-000001"
    assert body["moneda_codigo"] == "COP"
    assert body["cliente_nombre"] == "Consumidor Final"
    assert body["canal_origen"] == "POS_PROPIO"
    assert body["referencia_externa"] == "ORD-001"
    assert body["observaciones"] == "Venta mostrador"
    # 2 * 100000 = 200000 (IVA 19% = 38000) + 15000 (IVA 0%) = subtotal 215000, iva 38000, total 253000
    assert body["subtotal"] == 215000.0
    assert body["total_iva"] == 38000.0
    assert body["total"] == 253000.0
    assert len(body["detalles"]) == 2

    # Verificar descuento de stock (10 -> 8) y creación del documento SALIDA_VENTA
    stock = db_session.scalar(
        select(InvStock).where(InvStock.articulo_id == 501, InvStock.ubicacion_id == 100)
    )
    assert stock is not None
    assert float(stock.cantidad) == 8.0

    inv_doc = db_session.scalar(
        select(InvDocumento).where(
            InvDocumento.documento_origen_tipo == "VENTA",
            InvDocumento.documento_origen_id == body["id"],
        )
    )
    assert inv_doc is not None
    assert inv_doc.consecutivo == "INV-000001"


def test_idempotency_prevents_duplicate_sales_and_double_stock_deduction(
    client: TestClient, db_session: Session, ventas_seed: dict
) -> None:
    headers = _auth(client, "admin", ventas_seed["admin_key"])
    headers["Idempotency-Key"] = "KEY-RETRY-99"

    payload = {
        "detalles": [{"articulo_id": 501, "cantidad": 3, "precio_unitario": 50000}],
    }
    first = client.post("/api/v1/ventas", headers=headers, json=payload)
    assert first.status_code == 201
    assert "X-Idempotent-Replay" not in first.headers

    second = client.post("/api/v1/ventas", headers=headers, json=payload)
    assert second.status_code == 200
    assert second.headers.get("X-Idempotent-Replay") == "true"
    assert second.json()["id"] == first.json()["id"]

    # Stock debe haberse descontado una sola vez (10 -> 7)
    stock = db_session.scalar(
        select(InvStock).where(InvStock.articulo_id == 501, InvStock.ubicacion_id == 100)
    )
    assert stock is not None
    assert float(stock.cantidad) == 7.0


def test_insufficient_stock_rolls_back_entire_sale(
    client: TestClient, db_session: Session, ventas_seed: dict
) -> None:
    headers = _auth(client, "admin", ventas_seed["admin_key"])

    resp = client.post(
        "/api/v1/ventas",
        headers=headers,
        json={
            "estado": "REGISTRADA",
            "detalles": [{"articulo_codigo": "SKU-CAMISA-M", "cantidad": 99, "precio_unitario": 50000}],
        },
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "stock_insuficiente"

    # Ninguna venta debió guardarse
    ventas_count = len(db_session.scalars(select(Venta)).all())
    assert ventas_count == 0


def test_shopify_order_adapter_and_idempotent_webhook_retry(
    client: TestClient, db_session: Session, ventas_seed: dict
) -> None:
    headers = _auth(client, "admin", ventas_seed["admin_key"])
    shopify_payload = {
        "id": 5678901234,
        "name": "#1045",
        "currency": "COP",
        "financial_status": "paid",
        "created_at": "2026-12-04T15:30:00Z",
        "email": "andres@tienda.com",
        "note": "Entregar en recepción",
        "source_name": "web",  # campo extra real de Shopify (debe ignorarse)
        "customer": {
            "id": 887766,
            "email": "andres@tienda.com",
            "first_name": "Andrés",
            "last_name": "Castro",
            "phone": "+57 3105551234",
        },
        "line_items": [
            {
                "sku": "SKU-CAMISA-M",
                "title": "Camisa Azul Talla M",
                "quantity": 2,
                "price": "85000.00",
                "tax_lines": [{"title": "IVA", "price": "32300.00"}],
                "variant_id": 123456,  # campo extra real de Shopify
            }
        ],
    }

    r1 = client.post("/api/v1/ventas/integraciones/shopify", headers=headers, json=shopify_payload)
    assert r1.status_code == 201, r1.text
    body = r1.json()
    assert body["estado"] == "PAGADA"
    assert body["canal_origen"] == "SHOPIFY"
    assert body["referencia_externa"] == "shopify:5678901234"
    assert body["cliente_nombre"] == "Andrés Castro"
    assert body["subtotal"] == 170000.0
    assert body["total_iva"] == 32300.0
    assert body["total"] == 202300.0

    # Reintento del webhook -> 200 OK idempotente sin duplicar ni descontar stock de nuevo
    r2 = client.post("/api/v1/ventas/integraciones/shopify", headers=headers, json=shopify_payload)
    assert r2.status_code == 200
    assert r2.headers.get("X-Idempotent-Replay") == "true"
    assert r2.json()["id"] == body["id"]

    stock = db_session.scalar(
        select(InvStock).where(InvStock.articulo_id == 501, InvStock.ubicacion_id == 100)
    )
    assert stock is not None
    assert float(stock.cantidad) == 8.0


def test_woocommerce_order_adapter_and_billing_customer_creation(
    client: TestClient, db_session: Session, ventas_seed: dict
) -> None:
    headers = _auth(client, "admin", ventas_seed["admin_key"])
    wc_payload = {
        "id": 1045,
        "number": "1045",
        "status": "completed",
        "currency": "USD",
        "date_created_gmt": "2026-12-04T16:00:00",
        "customer_note": "Llamar antes de llegar",
        "payment_method": "stripe",  # campo extra real de WooCommerce
        "billing": {
            "first_name": "Sofía",
            "last_name": "Méndez",
            "address_1": "Carrera 7 # 45-10",
            "city": "Bogotá",
            "email": "sofia.mendez@correo.com",
            "phone": "+57 3150009988",
        },
        "meta_data": [{"key": "_billing_cedula", "value": "1020304050"}],
        "line_items": [
            {
                "sku": "SKU-CAMISA-M",
                "name": "Camisa Azul M",
                "quantity": 1,
                "price": 25.0,
                "subtotal": "25.00",
                "total_tax": "4.75",
            }
        ],
    }

    r1 = client.post("/api/v1/ventas/integraciones/woocommerce", headers=headers, json=wc_payload)
    assert r1.status_code == 201, r1.text
    body = r1.json()
    assert body["estado"] == "PAGADA"
    assert body["moneda_codigo"] == "USD"
    assert body["canal_origen"] == "WOOCOMMERCE"
    assert body["referencia_externa"] == "woocommerce:1045"
    assert body["cliente_nombre"] == "Sofía Méndez"
    assert "1020304050" in body["cliente_identificacion"]
    assert body["subtotal"] == 25.0
    assert body["total_iva"] == 4.75
    assert body["total"] == 29.75

    # Cliente creado en tercero_maestro
    tercero = db_session.scalar(
        select(TerceroMaestro).where(TerceroMaestro.numero_identificacion == "1020304050")
    )
    assert tercero is not None

    # Reintento del webhook -> 200 OK idempotente
    r2 = client.post("/api/v1/ventas/integraciones/woocommerce", headers=headers, json=wc_payload)
    assert r2.status_code == 200
    assert r2.headers.get("X-Idempotent-Replay") == "true"
    assert r2.json()["id"] == body["id"]


def test_list_update_draft_to_paid_and_authorization_rules(
    client: TestClient, db_session: Session, ventas_seed: dict
) -> None:
    admin_h = _auth(client, "admin", ventas_seed["admin_key"])
    seller_h = _auth(client, "vendedor", ventas_seed["seller_key"])
    asesor_h = _auth(client, "asesor", ventas_seed["asesor_key"])

    # Asesor comercial NO puede acceder a ventas
    assert client.get("/api/v1/ventas", headers=asesor_h).status_code == 403

    # Gestor ventas (sucursal 11) intenta crear en sucursal 10 -> 403 sucursal_no_autorizada
    resp_wrong_branch = client.post(
        "/api/v1/ventas",
        headers=seller_h,
        json={
            "sucursal_id": 10,
            "detalles": [{"articulo_id": 501, "cantidad": 1, "precio_unitario": 50000}],
        },
    )
    assert resp_wrong_branch.status_code == 403
    assert resp_wrong_branch.json()["error"]["code"] == "sucursal_no_autorizada"

    # Gestor ventas crea BORRADOR en su sucursal (11): no descuenta stock todavía
    draft = client.post(
        "/api/v1/ventas",
        headers=seller_h,
        json={
            "estado": "BORRADOR",
            "detalles": [{"articulo_id": 501, "cantidad": 2, "precio_unitario": 50000}],
        },
    )
    assert draft.status_code == 201
    venta_id = draft.json()["id"]

    stock_b11 = db_session.scalar(
        select(InvStock).where(InvStock.articulo_id == 501, InvStock.ubicacion_id == 101)
    )
    assert stock_b11 is not None and float(stock_b11.cantidad) == 5.0

    # Actualizar BORRADOR -> PAGADA dispara salida de inventario (5 -> 3)
    patched = client.patch(
        f"/api/v1/ventas/{venta_id}",
        headers=seller_h,
        json={"estado": "PAGADA"},
    )
    assert patched.status_code == 200
    assert patched.json()["estado"] == "PAGADA"
    db_session.refresh(stock_b11)
    assert float(stock_b11.cantidad) == 3.0

    # Gestor ventas NO puede eliminar ventas -> 403
    assert client.delete(f"/api/v1/ventas/{venta_id}", headers=seller_h).status_code == 403

    # Admin SÍ puede listar, ver y eliminar
    listed = client.get("/api/v1/ventas?estado=PAGADA", headers=admin_h)
    assert listed.status_code == 200
    assert listed.json()["total"] == 1

    deleted = client.delete(f"/api/v1/ventas/{venta_id}", headers=admin_h)
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/ventas/{venta_id}", headers=admin_h).status_code == 404
