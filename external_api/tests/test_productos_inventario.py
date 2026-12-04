from collections.abc import Generator
from datetime import UTC, datetime, timedelta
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
from models.productos import (
    CategoriaProducto,
    Marca,
    MetodoValoracion,
    ModalidadServicio,
    TipoArticulo,
    UnidadMedida,
)
from models.ventas import (
    GrupoImpuesto,
    InvTipoMovimiento,
    InvUbicacion,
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
def pi_seed(db_session: Session) -> dict:
    now = datetime.now(UTC)

    db_session.add(
        Empresa(
            id=1,
            nombre_legal="ACME Retail S.A.S.",
            razon_social="ACME Retail S.A.S.",
            identificador_fiscal="900777888-1",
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
        ]
    )
    db_session.add_all(
        [
            TipoArticulo(id=1, codigo="PRODUCTO", nombre="Producto"),
            TipoArticulo(id=2, codigo="SERVICIO", nombre="Servicio"),
            MetodoValoracion(id=1, codigo="PROMEDIO_PONDERADO", nombre="Costo promedio ponderado"),
            ModalidadServicio(id=1, codigo="UNIDAD", nombre="Por unidad"),
            UnidadMedida(id=1, nombre="UND", descripcion="Unidad"),
            CategoriaProducto(id=1, empresa_id=1, nombre="Ropa", activo=True, created_at=now, updated_at=now),
            Marca(id=1, empresa_id=1, nombre="ACME Brand", activo=True, created_at=now, updated_at=now),
            GrupoImpuesto(id=1, empresa_id=1, nombre="IVA 19%", tarifa=Decimal("19.00"), activo=True),
            TipoDocumento(id=2, codigo="INVENTARIO", nombre="Inventario", prefijo_defecto="INV", activo=True),
            InvTipoMovimiento(id=1, codigo="AJUSTE_POSITIVO", nombre="Ajuste positivo", naturaleza="ENTRADA", activo=True),
            InvTipoMovimiento(id=2, codigo="AJUSTE_NEGATIVO", nombre="Ajuste negativo", naturaleza="SALIDA", activo=True),
            InvTipoMovimiento(id=3, codigo="TRASLADO", nombre="Traslado", naturaleza="TRASLADO", activo=True),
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
            UsuarioSucursal(usuario_id=2, sucursal_id=11, empresa_id=1, es_principal=True, created_at=now),
        ]
    )
    db_session.commit()
    return {"admin_key": str(admin_key), "seller_key": str(seller_key)}


def _auth(client: TestClient, user: str, key: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/token", json={"usuario": user, "key": key})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_productos_crud_catalogos_sku_lookup_and_authorization(
    client: TestClient, pi_seed: dict
) -> None:
    admin_h = _auth(client, "admin", pi_seed["admin_key"])
    seller_h = _auth(client, "vendedor", pi_seed["seller_key"])

    # Catálogos auxiliares
    cats = client.get("/api/v1/productos/catalogos", headers=admin_h)
    assert cats.status_code == 200
    assert cats.json()["tipos_articulo"][0]["codigo"] == "PRODUCTO"
    assert cats.json()["grupos_impuesto"][0]["tarifa"] == 19.0

    # Gestor de ventas NO puede crear productos (403)
    denied = client.post(
        "/api/v1/productos",
        headers=seller_h,
        json={"codigo": "SKU-NO", "nombre": "No permitido"},
    )
    assert denied.status_code == 403

    # Admin crea producto usando defaults automáticos de catálogos
    created = client.post(
        "/api/v1/productos",
        headers=admin_h,
        json={
            "codigo": "SKU-CHAQUETA-L",
            "nombre": "Chaqueta Impermeable L",
            "marca_id": 1,
        },
    )
    assert created.status_code == 201, created.text
    prod = created.json()
    assert prod["codigo"] == "SKU-CHAQUETA-L"
    assert prod["tipo_articulo_codigo"] == "PRODUCTO"
    assert prod["tarifa_impuesto"] == 19.0
    assert prod["producto"]["control_inventario"] is True

    # Código duplicado -> 409
    dup = client.post(
        "/api/v1/productos",
        headers=admin_h,
        json={"codigo": "sku-chaqueta-l", "nombre": "Duplicado"},
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "codigo_duplicado"

    # Crear servicio
    srv = client.post(
        "/api/v1/productos",
        headers=admin_h,
        json={
            "codigo": "SRV-INSTALACION",
            "nombre": "Servicio de Instalación",
            "tipo_articulo_codigo": "SERVICIO",
        },
    )
    assert srv.status_code == 201
    assert srv.json()["tipo_articulo_codigo"] == "SERVICIO"
    assert srv.json()["servicio"]["modalidad_id"] == 1

    # Gestor de ventas SÍ puede consultar por SKU y listar
    by_sku = client.get("/api/v1/productos/sku/sku-chaqueta-l", headers=seller_h)
    assert by_sku.status_code == 200
    assert by_sku.json()["id"] == prod["id"]

    # Actualizar y sincronización incremental con updated_since
    upd = client.patch(
        f"/api/v1/productos/{prod['id']}",
        headers=admin_h,
        json={"nombre": "Chaqueta Impermeable L Pro", "limpiar_marca": True},
    )
    assert upd.status_code == 200
    assert upd.json()["nombre"] == "Chaqueta Impermeable L Pro"
    assert upd.json()["marca_id"] is None

    future_ts = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    empty_sync = client.get(
        "/api/v1/productos",
        params={"updated_since": future_ts},
        headers=admin_h,
    )
    assert empty_sync.status_code == 200
    assert empty_sync.json()["total"] == 0

    # Soft delete
    assert client.delete(f"/api/v1/productos/{prod['id']}", headers=admin_h).status_code == 204
    assert client.get(f"/api/v1/productos/{prod['id']}", headers=admin_h).status_code == 404


def test_inventario_movimientos_weighted_cost_transfer_and_sku_stock(
    client: TestClient, pi_seed: dict
) -> None:
    admin_h = _auth(client, "admin", pi_seed["admin_key"])
    seller_h = _auth(client, "vendedor", pi_seed["seller_key"])

    # Crear un producto inventariable y un servicio
    p_resp = client.post(
        "/api/v1/productos",
        headers=admin_h,
        json={"codigo": "SKU-ZAPATO-42", "nombre": "Zapato Deportivo 42"},
    )
    assert p_resp.status_code == 201
    s_resp = client.post(
        "/api/v1/productos",
        headers=admin_h,
        json={"codigo": "SRV-GARANTIA", "nombre": "Garantía Extendida", "tipo_articulo_codigo": "SERVICIO"},
    )
    assert s_resp.status_code == 201

    # 1. ENTRADA por SKU en Bodega Principal (100): 10 und @ 50000
    m1 = client.post(
        "/api/v1/inventario/movimientos",
        headers=admin_h,
        json={
            "tipo_movimiento_codigo": "AJUSTE_POSITIVO",
            "motivo": "Carga inicial",
            "detalles": [
                {
                    "articulo_codigo": "SKU-ZAPATO-42",
                    "ubicacion_destino_id": 100,
                    "cantidad": 10,
                    "costo_unitario": 50000,
                }
            ],
        },
    )
    assert m1.status_code == 201, m1.text
    assert m1.json()["consecutivo"] == "INV-000001"

    # 2. Segunda ENTRADA: 10 und @ 70000 -> costo promedio debe ser 60000
    m2 = client.post(
        "/api/v1/inventario/movimientos",
        headers=admin_h,
        json={
            "tipo_movimiento_codigo": "AJUSTE_POSITIVO",
            "motivo": "Reposición",
            "detalles": [
                {
                    "articulo_codigo": "SKU-ZAPATO-42",
                    "ubicacion_destino_id": 100,
                    "cantidad": 10,
                    "costo_unitario": 70000,
                }
            ],
        },
    )
    assert m2.status_code == 201

    # 3. TRASLADO de 6 unidades desde Bodega 100 (suc 10) hacia Bodega 101 (suc 11)
    m3 = client.post(
        "/api/v1/inventario/movimientos",
        headers=admin_h,
        json={
            "tipo_movimiento_codigo": "TRASLADO",
            "motivo": "Traslado a sede norte",
            "detalles": [
                {
                    "articulo_codigo": "SKU-ZAPATO-42",
                    "ubicacion_origen_id": 100,
                    "ubicacion_destino_id": 101,
                    "cantidad": 6,
                }
            ],
        },
    )
    assert m3.status_code == 201, m3.text

    # Consultar stock por SKU como ADMIN (ve ambas bodegas: 14 + 6 = 20)
    sku_admin = client.get("/api/v1/inventario/stock/sku/sku-zapato-42", headers=admin_h)
    assert sku_admin.status_code == 200
    body_admin = sku_admin.json()
    assert body_admin["stock_total"] == 20.0
    assert len(body_admin["ubicaciones"]) == 2
    assert body_admin["ubicaciones"][0]["costo_promedio"] == 60000.0

    # Consultar stock por SKU como GESTOR_VENTAS (solo sucursal 11 -> ve 6)
    sku_seller = client.get("/api/v1/inventario/stock/sku/SKU-ZAPATO-42", headers=seller_h)
    assert sku_seller.status_code == 200
    assert sku_seller.json()["stock_total"] == 6.0
    assert len(sku_seller.json()["ubicaciones"]) == 1
    assert sku_seller.json()["ubicaciones"][0]["ubicacion_id"] == 101

    # Listar productos con incluir_stock=true refleja stock en sucursales autorizadas
    prods_seller = client.get("/api/v1/productos?incluir_stock=true&q=ZAPATO", headers=seller_h)
    assert prods_seller.status_code == 200
    assert prods_seller.json()["data"][0]["stock_disponible"] == 6.0

    # SALIDA con stock insuficiente -> 409 stock_insuficiente
    m_fail = client.post(
        "/api/v1/inventario/movimientos",
        headers=admin_h,
        json={
            "tipo_movimiento_codigo": "AJUSTE_NEGATIVO",
            "motivo": "Merma excesiva",
            "detalles": [
                {
                    "articulo_codigo": "SKU-ZAPATO-42",
                    "ubicacion_origen_id": 101,
                    "cantidad": 99,
                }
            ],
        },
    )
    assert m_fail.status_code == 409
    assert m_fail.json()["error"]["code"] == "stock_insuficiente"

    # Movimiento sobre servicio (no inventariable) -> 422
    m_srv = client.post(
        "/api/v1/inventario/movimientos",
        headers=admin_h,
        json={
            "tipo_movimiento_codigo": "AJUSTE_POSITIVO",
            "motivo": "Intento sobre servicio",
            "detalles": [
                {
                    "articulo_codigo": "SRV-GARANTIA",
                    "ubicacion_destino_id": 100,
                    "cantidad": 1,
                }
            ],
        },
    )
    assert m_srv.status_code == 422
    assert m_srv.json()["error"]["code"] == "articulo_no_inventariable"

    # Listar movimientos y consultar detalle
    movs = client.get("/api/v1/inventario/movimientos", headers=admin_h)
    assert movs.status_code == 200
    assert movs.json()["total"] == 3
    det = client.get(f"/api/v1/inventario/movimientos/{m3.json()['id']}", headers=admin_h)
    assert det.status_code == 200
    assert len(det.json()["detalles"]) == 1
