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
from models.auditoria import AuditoriaEvento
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
    InvStock,
    InvTipoMovimiento,
    InvUbicacion,
    Moneda,
    Producto,
    RolTercero,
    TipoDocumento,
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
def audit_seed(db_session: Session) -> dict:
    now = datetime.now(UTC)

    db_session.add(
        Empresa(
            id=1,
            nombre_legal="ACME Audit S.A.S.",
            razon_social="ACME Audit S.A.S.",
            identificador_fiscal="900444555-1",
            activo=True,
            created_at=now,
            updated_at=now,
        )
    )
    db_session.add(Sucursal(id=10, empresa_id=1, nombre="Principal", activo=True, created_at=now, updated_at=now))
    db_session.add(InvUbicacion(id=100, empresa_id=1, sucursal_id=10, codigo="BOD-10", nombre="Bodega", activo=True, created_at=now, updated_at=now))
    db_session.add_all(
        [
            RolSistema(id=1, codigo="ADMINISTRADOR", nombre="Admin", es_sistema=True, activo=True, created_at=now, updated_at=now),
            RolSistema(id=2, codigo="GESTOR_VENTAS", nombre="Gestor Ventas", es_sistema=True, activo=True, created_at=now, updated_at=now),
            RolTercero(id=1, codigo="CLIENTE", nombre_rol="Cliente", activo=True, es_sistema=True, created_at=now, updated_at=now),
            Moneda(id=1, codigo_iso="COP", nombre_moneda="Peso Colombiano", simbolo="$"),
            TipoDocumento(id=1, codigo="VENTA", nombre="Ventas", prefijo_defecto="VEN", activo=True),
            TipoDocumento(id=2, codigo="INVENTARIO", nombre="Inventario", prefijo_defecto="INV", activo=True),
            InvTipoMovimiento(id=1, codigo="SALIDA_VENTA", nombre="Salida", naturaleza="SALIDA", activo=True),
            GrupoImpuesto(id=1, empresa_id=1, nombre="IVA 19%", tarifa=Decimal("19.00"), activo=True),
            Articulo(
                id=501,
                empresa_id=1,
                codigo="SKU-AUDIT-1",
                nombre="Producto Auditado",
                tipo_articulo_id=1,
                unidad_medida_id=1,
                categoria_id=1,
                grupo_impuesto_id=1,
                estado=True,
                created_at=now,
                updated_at=now,
            ),
            Producto(articulo_id=501, control_inventario=True, permite_compra=True, permite_venta=True),
            InvStock(empresa_id=1, articulo_id=501, ubicacion_id=100, cantidad=Decimal("5.0000"), costo_promedio=Decimal("10000"), updated_at=now),
        ]
    )

    admin_key, seller_key = uuid4(), uuid4()
    db_session.add_all(
        [
            Usuario(id=1, key=admin_key, empresa_id=1, nombre_usuario="admin", nombres="Ana", apellidos="Admin", email="admin@acme.com", password_hash="x", activo=True, created_at=now, updated_at=now),
            Usuario(id=2, key=seller_key, empresa_id=1, nombre_usuario="vendedor", nombres="Carlos", apellidos="Ventas", email="ventas@acme.com", password_hash="x", activo=True, created_at=now, updated_at=now),
        ]
    )
    db_session.add_all(
        [
            UsuarioRol(usuario_id=1, rol_id=1, created_at=now),
            UsuarioRol(usuario_id=2, rol_id=2, created_at=now),
            UsuarioSucursal(usuario_id=1, sucursal_id=10, empresa_id=1, es_principal=True, created_at=now),
            UsuarioSucursal(usuario_id=2, sucursal_id=10, empresa_id=1, es_principal=True, created_at=now),
        ]
    )
    # Simular un evento previo creado desde la plataforma interna (Go)
    db_session.add(
        AuditoriaEvento(
            empresa_id=1,
            sucursal_id=10,
            usuario_id=1,
            origen="PLATAFORMA_WEB",
            canal_detalle="WEB_APP",
            accion="CREATE",
            entidad_tipo="productos",
            entidad_id=501,
            request_id="web-req-001",
            metodo_http="POST",
            ruta="/api/v1/productos",
            status_code=201,
            exitoso=True,
            duracion_ms=12,
            detalle_json={"response": {"codigo": "SKU-AUDIT-1"}},
            created_at=now,
        )
    )
    db_session.commit()
    return {"admin_key": str(admin_key), "seller_key": str(seller_key)}


def test_audit_middleware_records_external_shopify_errors_and_sanitizes_secrets(
    client: TestClient, db_session: Session, audit_seed: dict
) -> None:
    # 1. Autenticación -> debe registrar evento AUTH con `key` enmascarado ([REDACTED])
    tok_resp = client.post(
        "/api/v1/auth/token",
        json={"usuario": "admin", "key": audit_seed["admin_key"]},
    )
    assert tok_resp.status_code == 200
    assert "X-Request-ID" in tok_resp.headers
    admin_h = {"Authorization": f"Bearer {tok_resp.json()['access_token']}"}

    auth_ev = db_session.scalar(
        select(AuditoriaEvento).where(
            AuditoriaEvento.accion == "AUTH",
            AuditoriaEvento.ruta == "/api/v1/auth/token",
        )
    )
    assert auth_ev is not None
    assert auth_ev.origen == "API_EXTERNA"
    assert auth_ev.empresa_id == 1
    assert auth_ev.detalle_json["request"]["key"] == "[REDACTED]"

    # 2. Venta vía Shopify -> origen debe ser WEBHOOK_SHOPIFY con referencia_externa
    shp = client.post(
        "/api/v1/ventas/integraciones/shopify",
        headers=admin_h,
        json={
            "id": 777888,
            "name": "#777",
            "currency": "COP",
            "financial_status": "paid",
            "line_items": [{"sku": "SKU-AUDIT-1", "quantity": 2, "price": "50000"}],
        },
    )
    assert shp.status_code == 201, shp.text
    venta_id = shp.json()["id"]

    # 3. Venta fallida por stock insuficiente (409) -> debe persistirse igual en auditoria_eventos
    fail_sale = client.post(
        "/api/v1/ventas",
        headers=admin_h,
        json={"detalles": [{"articulo_codigo": "SKU-AUDIT-1", "cantidad": 99, "precio_unitario": 50000}]},
    )
    assert fail_sale.status_code == 409

    # 4. Consultar línea de tiempo unificada en GET /api/v1/auditoria
    # Vendedor (no admin) queda bloqueado (403 solo_administrador)
    seller_tok = client.post(
        "/api/v1/auth/token",
        json={"usuario": "vendedor", "key": audit_seed["seller_key"]},
    ).json()["access_token"]
    denied = client.get("/api/v1/auditoria", headers={"Authorization": f"Bearer {seller_tok}"})
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "solo_administrador"

    # Admin diferencia claramente PLATAFORMA_WEB vs WEBHOOK_SHOPIFY vs API_EXTERNA
    web_only = client.get("/api/v1/auditoria?origen=PLATAFORMA_WEB", headers=admin_h)
    assert web_only.status_code == 200
    assert web_only.json()["total"] == 1
    assert web_only.json()["data"][0]["request_id"] == "web-req-001"

    shp_only = client.get("/api/v1/auditoria?origen=WEBHOOK_SHOPIFY", headers=admin_h)
    assert shp_only.status_code == 200
    assert shp_only.json()["total"] == 1
    assert shp_only.json()["data"][0]["entidad_id"] == venta_id
    assert shp_only.json()["data"][0]["referencia_externa"] == "shopify:777888"

    failed_only = client.get("/api/v1/auditoria?exitoso=false", headers=admin_h)
    assert failed_only.status_code == 200
    error_codes = {item["error_code"] for item in failed_only.json()["data"]}
    assert "stock_insuficiente" in error_codes
    assert "solo_administrador" in error_codes
