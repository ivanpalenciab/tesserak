from collections.abc import Generator
from datetime import UTC, datetime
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
from models.ventas import RolTercero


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
def terceros_seed(db_session: Session) -> dict:
    now = datetime.now(UTC)

    db_session.add(
        Empresa(
            id=1,
            nombre_legal="ACME Clients S.A.S.",
            razon_social="ACME Clients S.A.S.",
            identificador_fiscal="900123987-1",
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
            RolSistema(id=3, codigo="ASESOR_COMERCIAL", nombre="Asesor", es_sistema=True, activo=True, created_at=now, updated_at=now),
            RolTercero(id=1, codigo="CLIENTE", nombre_rol="Cliente", activo=True, es_sistema=True, created_at=now, updated_at=now),
            RolTercero(id=2, codigo="PROVEEDOR", nombre_rol="Proveedor", activo=True, es_sistema=True, created_at=now, updated_at=now),
            RolTercero(id=3, codigo="EMPLEADO", nombre_rol="Empleado", activo=True, es_sistema=True, created_at=now, updated_at=now),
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
            UsuarioSucursal(usuario_id=2, sucursal_id=10, empresa_id=1, es_principal=True, created_at=now),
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


def test_roles_tercero_crud_and_system_protection(
    client: TestClient, terceros_seed: dict
) -> None:
    admin_h = _auth(client, "admin", terceros_seed["admin_key"])
    seller_h = _auth(client, "vendedor", terceros_seed["seller_key"])

    # Listar roles funciona para cualquier usuario autenticado
    listed = client.get("/api/v1/terceros/roles", headers=seller_h)
    assert listed.status_code == 200
    assert len(listed.json()) == 3

    # Gestor ventas NO puede crear roles
    assert client.post(
        "/api/v1/terceros/roles",
        headers=seller_h,
        json={"codigo": "ALIADO", "nombre_rol": "Aliado"},
    ).status_code == 403

    # Admin crea, actualiza y elimina un rol personalizado
    created = client.post(
        "/api/v1/terceros/roles",
        headers=admin_h,
        json={"codigo": "aliado", "nombre_rol": "Aliado Comercial"},
    )
    assert created.status_code == 201
    rol_id = created.json()["id"]
    assert created.json()["codigo"] == "ALIADO"

    # No se puede eliminar un rol de sistema (CLIENTE = id 1)
    prot = client.delete("/api/v1/terceros/roles/1", headers=admin_h)
    assert prot.status_code == 409
    assert prot.json()["error"]["code"] == "rol_sistema_protegido"

    assert client.delete(f"/api/v1/terceros/roles/{rol_id}", headers=admin_h).status_code == 204


def test_terceros_crud_lookup_and_gestor_ventas_solo_cliente_rule(
    client: TestClient, terceros_seed: dict
) -> None:
    admin_h = _auth(client, "admin", terceros_seed["admin_key"])
    seller_h = _auth(client, "vendedor", terceros_seed["seller_key"])
    asesor_h = _auth(client, "asesor", terceros_seed["asesor_key"])

    # Asesor comercial NO puede crear terceros (403)
    assert client.post(
        "/api/v1/terceros",
        headers=asesor_h,
        json={
            "tipo_identificacion": "CC",
            "numero_identificacion": "999",
            "razon_social": "Test",
            "rol_codigos": ["CLIENTE"],
        },
    ).status_code == 403

    # Gestor ventas NO puede crear un PROVEEDOR -> 403 solo_rol_cliente
    r_prov_denied = client.post(
        "/api/v1/terceros",
        headers=seller_h,
        json={
            "tipo_identificacion": "NIT",
            "numero_identificacion": "900111222",
            "razon_social": "Proveedor S.A.",
            "naturaleza_juridica": "JURIDICA",
            "rol_codigos": ["PROVEEDOR"],
        },
    )
    assert r_prov_denied.status_code == 403
    assert r_prov_denied.json()["error"]["code"] == "solo_rol_cliente"

    # Gestor ventas SÍ puede crear un CLIENTE
    r_cli = client.post(
        "/api/v1/terceros",
        headers=seller_h,
        json={
            "tipo_identificacion": "CC",
            "numero_identificacion": "1020304050",
            "razon_social": "María Rojas",
            "email": "maria@correo.com",
            "rol_codigos": ["CLIENTE"],
        },
    )
    assert r_cli.status_code == 201, r_cli.text
    cli_id = r_cli.json()["id"]
    assert r_cli.json()["roles"][0]["codigo"] == "CLIENTE"

    # Identificación duplicada -> 409
    r_dup = client.post(
        "/api/v1/terceros",
        headers=admin_h,
        json={
            "tipo_identificacion": "CC",
            "numero_identificacion": "1020304050",
            "razon_social": "Duplicada",
            "rol_codigos": ["CLIENTE"],
        },
    )
    assert r_dup.status_code == 409
    assert r_dup.json()["error"]["code"] == "identificacion_duplicada"

    # Búsqueda directa por identificación y filtro por rol_codigo/email
    by_id = client.get("/api/v1/terceros/identificacion/1020304050", headers=asesor_h)
    assert by_id.status_code == 200
    assert by_id.json()["id"] == cli_id

    by_filter = client.get(
        "/api/v1/terceros",
        params={"rol_codigo": "CLIENTE", "email": "MARIA@CORREO.COM"},
        headers=asesor_h,
    )
    assert by_filter.status_code == 200
    assert by_filter.json()["total"] == 1

    # Admin crea un PROVEEDOR; Gestor ventas puede agregarle rol CLIENTE pero NO quitarle PROVEEDOR
    prov = client.post(
        "/api/v1/terceros",
        headers=admin_h,
        json={
            "tipo_identificacion": "NIT",
            "numero_identificacion": "900111222",
            "razon_social": "Proveedor S.A.",
            "naturaleza_juridica": "JURIDICA",
            "rol_codigos": ["PROVEEDOR"],
        },
    )
    assert prov.status_code == 201
    prov_id = prov.json()["id"]

    # Quitar PROVEEDOR con Gestor ventas -> 403 solo_rol_cliente
    bad_patch = client.patch(
        f"/api/v1/terceros/{prov_id}",
        headers=seller_h,
        json={"rol_codigos": ["CLIENTE"]},
    )
    assert bad_patch.status_code == 403
    assert bad_patch.json()["error"]["code"] == "solo_rol_cliente"

    # Mantener PROVEEDOR y agregar CLIENTE con Gestor ventas -> 200 OK
    ok_patch = client.patch(
        f"/api/v1/terceros/{prov_id}",
        headers=seller_h,
        json={"rol_codigos": ["PROVEEDOR", "CLIENTE"]},
    )
    assert ok_patch.status_code == 200
    assert {r["codigo"] for r in ok_patch.json()["roles"]} == {"PROVEEDOR", "CLIENTE"}

    # Gestor ventas NO puede eliminar terceros; Admin SÍ
    assert client.delete(f"/api/v1/terceros/{cli_id}", headers=seller_h).status_code == 403
    assert client.delete(f"/api/v1/terceros/{cli_id}", headers=admin_h).status_code == 204
    assert client.get(f"/api/v1/terceros/{cli_id}", headers=admin_h).status_code == 404
