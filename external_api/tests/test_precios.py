from collections.abc import Generator
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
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
from models.productos import UnidadMedida
from models.ventas import Articulo, GrupoImpuesto, Moneda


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
def precios_seed(db_session: Session) -> dict:
    now = datetime.now(UTC)

    db_session.add(
        Empresa(
            id=1,
            nombre_legal="ACME Pricing S.A.S.",
            razon_social="ACME Pricing S.A.S.",
            identificador_fiscal="900888999-1",
            activo=True,
            created_at=now,
            updated_at=now,
        )
    )
    db_session.add(Sucursal(id=10, empresa_id=1, nombre="Principal", activo=True, created_at=now, updated_at=now))
    db_session.add_all(
        [
            RolSistema(id=1, codigo="ADMINISTRADOR", nombre="Admin", es_sistema=True, activo=True, created_at=now, updated_at=now),
            RolSistema(id=2, codigo="GESTOR_VENTAS", nombre="Gestor Ventas", es_sistema=True, activo=True, created_at=now, updated_at=now),
            Moneda(id=1, codigo_iso="COP", nombre_moneda="Peso Colombiano", simbolo="$"),
            Moneda(id=2, codigo_iso="USD", nombre_moneda="Dólar Estadounidense", simbolo="US$"),
            UnidadMedida(id=1, nombre="UND", descripcion="Unidad"),
            GrupoImpuesto(id=1, empresa_id=1, nombre="IVA 19%", tarifa=Decimal("19.00"), activo=True),
            Articulo(
                id=501,
                empresa_id=1,
                codigo="SKU-CAMISA-M",
                nombre="Camisa Azul M",
                tipo_articulo_id=1,
                unidad_medida_id=1,
                categoria_id=1,
                grupo_impuesto_id=1,
                estado=True,
                created_at=now,
                updated_at=now,
            ),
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
    db_session.commit()
    return {"admin_key": str(admin_key), "seller_key": str(seller_key)}


def _auth(client: TestClient, user: str, key: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/token", json={"usuario": user, "key": key})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_listas_precios_crud_detalles_and_authorization(
    client: TestClient, precios_seed: dict
) -> None:
    admin_h = _auth(client, "admin", precios_seed["admin_key"])
    seller_h = _auth(client, "vendedor", precios_seed["seller_key"])

    # Gestor de ventas NO puede crear listas (403)
    denied = client.post(
        "/api/v1/listas-precios",
        headers=seller_h,
        json={
            "nombre": "No permitido",
            "moneda_codigo": "COP",
            "tipo_lista": "MINORISTA",
            "vigencia_desde": "2026-01-01",
        },
    )
    assert denied.status_code == 403

    # Fechas inválidas -> 400
    bad_dates = client.post(
        "/api/v1/listas-precios",
        headers=admin_h,
        json={
            "nombre": "Lista Inválida",
            "moneda_codigo": "COP",
            "tipo_lista": "GENERAL",
            "vigencia_desde": "2026-12-31",
            "vigencia_hasta": "2026-01-01",
        },
    )
    assert bad_dates.status_code == 400
    assert bad_dates.json()["error"]["code"] == "fechas_invalidas"

    # Crear lista activa vigente
    created = client.post(
        "/api/v1/listas-precios",
        headers=admin_h,
        json={
            "nombre": "Lista Shopify 2026",
            "moneda_codigo": "COP",
            "tipo_lista": "MINORISTA",
            "vigencia_desde": "2026-01-01",
            "vigencia_hasta": "2026-12-31",
        },
    )
    assert created.status_code == 201, created.text
    lp = created.json()
    assert lp["moneda_codigo"] == "COP"
    assert lp["moneda_simbolo"] == "$"
    lista_id = lp["id"]

    # Nombre duplicado -> 409
    dup = client.post(
        "/api/v1/listas-precios",
        headers=admin_h,
        json={
            "nombre": "lista shopify 2026",
            "moneda_codigo": "COP",
            "tipo_lista": "MINORISTA",
            "vigencia_desde": "2026-01-01",
        },
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "nombre_duplicado"

    # Agregar detalle por SKU (sin enviar unidad_medida_id -> hereda la del artículo)
    det = client.post(
        f"/api/v1/listas-precios/{lista_id}/detalles",
        headers=admin_h,
        json={
            "articulo_codigo": "sku-camisa-m",
            "precio": 100000,
            "cantidad_minima": 1,
        },
    )
    assert det.status_code == 201, det.text
    det_body = det.json()
    assert det_body["articulo_codigo"] == "SKU-CAMISA-M"
    assert det_body["unidad_medida_nombre"] == "UND"
    assert det_body["precio"] == 100000.0

    # Gestor de ventas SÍ puede leer listas y detalles
    assert client.get("/api/v1/listas-precios?vigentes_hoy=true", headers=seller_h).status_code == 200
    dets_list = client.get(
        f"/api/v1/listas-precios/{lista_id}/detalles",
        params={"articulo_codigo": "SKU-CAMISA-M"},
        headers=seller_h,
    )
    assert dets_list.status_code == 200
    assert dets_list.json()["total"] == 1

    # Actualizar y eliminar detalle y lista
    upd_det = client.patch(
        f"/api/v1/listas-precios/{lista_id}/detalles/{det_body['id']}",
        headers=admin_h,
        json={"precio": 95000},
    )
    assert upd_det.status_code == 200
    assert upd_det.json()["precio"] == 95000.0

    assert client.delete(f"/api/v1/listas-precios/{lista_id}/detalles/{det_body['id']}", headers=admin_h).status_code == 204
    assert client.delete(f"/api/v1/listas-precios/{lista_id}", headers=admin_h).status_code == 204
    assert client.get(f"/api/v1/listas-precios/{lista_id}", headers=admin_h).status_code == 404


def test_precios_vigentes_por_sku_con_escalas_volumen_iva_y_vigencia(
    client: TestClient, precios_seed: dict
) -> None:
    admin_h = _auth(client, "admin", precios_seed["admin_key"])
    seller_h = _auth(client, "vendedor", precios_seed["seller_key"])

    # Lista 1: Minorista COP vigente 2026 con dos escalas (1+ = 100.000, 10+ = 80.000)
    l1 = client.post(
        "/api/v1/listas-precios",
        headers=admin_h,
        json={
            "nombre": "Tienda Online COP",
            "moneda_codigo": "COP",
            "tipo_lista": "MINORISTA",
            "vigencia_desde": "2026-01-01",
            "vigencia_hasta": "2026-12-31",
        },
    ).json()["id"]

    client.post(
        f"/api/v1/listas-precios/{l1}/detalles",
        headers=admin_h,
        json={"articulo_codigo": "SKU-CAMISA-M", "precio": 100000, "cantidad_minima": 1},
    )
    client.post(
        f"/api/v1/listas-precios/{l1}/detalles",
        headers=admin_h,
        json={"articulo_codigo": "SKU-CAMISA-M", "precio": 80000, "cantidad_minima": 10},
    )

    # Lista 2: Vencida (2025) -> NO debe aparecer en consulta de 2026
    l2 = client.post(
        "/api/v1/listas-precios",
        headers=admin_h,
        json={
            "nombre": "Lista Vencida 2025",
            "moneda_codigo": "COP",
            "tipo_lista": "MINORISTA",
            "vigencia_desde": "2025-01-01",
            "vigencia_hasta": "2025-12-31",
        },
    ).json()["id"]
    client.post(
        f"/api/v1/listas-precios/{l2}/detalles",
        headers=admin_h,
        json={"articulo_codigo": "SKU-CAMISA-M", "precio": 50000, "cantidad_minima": 1},
    )

    # Consulta para cantidad=1 en 2026 -> precio 100000, con IVA 19% = 119000
    r1 = client.get(
        "/api/v1/listas-precios/vigentes/sku/sku-camisa-m",
        params={"cantidad": 1, "fecha": "2026-06-15", "moneda_codigo": "COP"},
        headers=seller_h,
    )
    assert r1.status_code == 200, r1.text
    b1 = r1.json()
    assert b1["articulo_codigo"] == "SKU-CAMISA-M"
    assert b1["tarifa_impuesto"] == 19.0
    assert len(b1["precios"]) == 1
    assert b1["precios"][0]["precio"] == 100000.0
    assert b1["precios"][0]["precio_con_impuesto"] == 119000.0
    assert b1["precios"][0]["cantidad_minima"] == 1.0

    # Consulta para cantidad=12 en 2026 -> escala mayorista 80000, con IVA 19% = 95200
    r12 = client.get(
        "/api/v1/listas-precios/vigentes/sku/SKU-CAMISA-M",
        params={"cantidad": 12, "fecha": "2026-06-15"},
        headers=seller_h,
    )
    assert r12.status_code == 200
    b12 = r12.json()
    assert len(b12["precios"]) == 1
    assert b12["precios"][0]["precio"] == 80000.0
    assert b12["precios"][0]["precio_con_impuesto"] == 95200.0
    assert b12["precios"][0]["cantidad_minima"] == 10.0
