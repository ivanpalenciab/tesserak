from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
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
    Modulo,
    ModuloEmpresa,
    RolSistema,
    Sucursal,
    Usuario,
    UsuarioRol,
    UsuarioSucursal,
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
def seeded_data(db_session: Session) -> dict:
    now = datetime.now(UTC)
    admin_key = uuid4()
    seller_key = uuid4()
    inactive_user_key = uuid4()
    deleted_user_key = uuid4()
    inactive_company_user_key = uuid4()

    empresa_activa = Empresa(
        id=1,
        nombre_legal="ACME Comercial S.A.S.",
        razon_social="ACME Comercial S.A.S.",
        identificador_fiscal="900123456-1",
        activo=True,
        created_at=now,
        updated_at=now,
    )
    empresa_inactiva = Empresa(
        id=2,
        nombre_legal="Empresa Suspendida S.A.S.",
        razon_social="Empresa Suspendida S.A.S.",
        identificador_fiscal="900999999-9",
        activo=False,
        created_at=now,
        updated_at=now,
    )
    db_session.add_all([empresa_activa, empresa_inactiva])

    sucursal_1 = Sucursal(
        id=10, empresa_id=1, nombre="Sede Principal", activo=True, created_at=now, updated_at=now
    )
    sucursal_2 = Sucursal(
        id=11, empresa_id=1, nombre="Sede Norte", activo=True, created_at=now, updated_at=now
    )
    sucursal_inactiva = Sucursal(
        id=12, empresa_id=1, nombre="Sede Cerrada", activo=False, created_at=now, updated_at=now
    )
    db_session.add_all([sucursal_1, sucursal_2, sucursal_inactiva])

    rol_admin = RolSistema(
        id=1,
        codigo="ADMINISTRADOR",
        nombre="Administrador",
        es_sistema=True,
        activo=True,
        created_at=now,
        updated_at=now,
    )
    rol_ventas = RolSistema(
        id=2,
        codigo="GESTOR_VENTAS",
        nombre="Gestor de Ventas",
        es_sistema=True,
        activo=True,
        created_at=now,
        updated_at=now,
    )
    db_session.add_all([rol_admin, rol_ventas])

    mod_crm = Modulo(id=1, codigo="CRM", nombre="CRM", orden=1, activo=True)
    mod_ventas = Modulo(id=2, codigo="VENTAS", nombre="Ventas", orden=2, activo=True)
    db_session.add_all([mod_crm, mod_ventas])
    db_session.add_all(
        [
            ModuloEmpresa(empresa_id=1, modulo_id=1, activo=True),
            ModuloEmpresa(empresa_id=1, modulo_id=2, activo=True),
        ]
    )

    usuario_admin = Usuario(
        id=100,
        key=admin_key,
        empresa_id=1,
        nombre_usuario="admin.acme",
        nombres="Laura",
        apellidos="Gómez",
        email="laura.gomez@acme.com",
        password_hash="hashed",
        activo=True,
        created_at=now,
        updated_at=now,
    )
    usuario_vendedor = Usuario(
        id=101,
        key=seller_key,
        empresa_id=1,
        nombre_usuario="vendedor.norte",
        nombres="Carlos",
        apellidos="Pérez",
        email="carlos@acme.com",
        password_hash="hashed",
        activo=True,
        created_at=now,
        updated_at=now,
    )
    usuario_inactivo = Usuario(
        id=102,
        key=inactive_user_key,
        empresa_id=1,
        nombre_usuario="inactivo",
        nombres="Ana",
        apellidos="Ruiz",
        email="ana@acme.com",
        password_hash="hashed",
        activo=False,
        created_at=now,
        updated_at=now,
    )
    usuario_borrado = Usuario(
        id=103,
        key=deleted_user_key,
        empresa_id=1,
        nombre_usuario="borrado",
        nombres="Luis",
        apellidos="Díaz",
        email="luis@acme.com",
        password_hash="hashed",
        activo=True,
        created_at=now,
        updated_at=now,
        deleted_at=now,
    )
    usuario_emp_inactiva = Usuario(
        id=104,
        key=inactive_company_user_key,
        empresa_id=2,
        nombre_usuario="user.suspendida",
        nombres="Pedro",
        apellidos="López",
        email="pedro@suspendida.com",
        password_hash="hashed",
        activo=True,
        created_at=now,
        updated_at=now,
    )
    db_session.add_all(
        [
            usuario_admin,
            usuario_vendedor,
            usuario_inactivo,
            usuario_borrado,
            usuario_emp_inactiva,
        ]
    )

    db_session.add_all(
        [
            UsuarioRol(usuario_id=100, rol_id=1, created_at=now),
            UsuarioRol(usuario_id=101, rol_id=2, created_at=now),
            UsuarioSucursal(
                usuario_id=100, sucursal_id=11, empresa_id=1, es_principal=True, created_at=now
            ),
            UsuarioSucursal(
                usuario_id=101, sucursal_id=11, empresa_id=1, es_principal=True, created_at=now
            ),
            UsuarioSucursal(
                usuario_id=101, sucursal_id=12, empresa_id=1, es_principal=False, created_at=now
            ),
        ]
    )
    db_session.commit()

    return {
        "admin_key": str(admin_key),
        "seller_key": str(seller_key),
        "inactive_user_key": str(inactive_user_key),
        "deleted_user_key": str(deleted_user_key),
        "inactive_company_user_key": str(inactive_company_user_key),
    }


def test_issue_token_with_username_and_key_for_admin(client: TestClient, seeded_data: dict) -> None:
    response = client.post(
        "/api/v1/auth/token",
        json={"usuario": "admin.acme", "key": seeded_data["admin_key"]},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "Bearer"
    assert body["expires_in"] == 3600
    assert body["access_token"]
    assert body["usuario"]["id"] == 100
    assert body["usuario"]["empresa_id"] == 1
    assert body["usuario"]["empresa_nombre"] == "ACME Comercial S.A.S."
    # Admin tiene acceso a todas las sucursales activas (11 principal primero, luego 10; excluye 12 inactiva)
    assert body["usuario"]["sucursal_id"] == 11
    assert body["usuario"]["sucursal_ids"] == [11, 10]
    assert body["usuario"]["roles"] == ["ADMINISTRADOR"]
    assert body["usuario"]["modulos_activos"] == ["CRM", "VENTAS"]


def test_issue_token_with_email_case_insensitive_for_non_admin(
    client: TestClient, seeded_data: dict
) -> None:
    response = client.post(
        "/api/v1/auth/token",
        json={"usuario": "CARLOS@ACME.COM", "key": seeded_data["seller_key"]},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["usuario"]["id"] == 101
    # No-admin solo recibe sus sucursales activas asignadas (11; excluye 12 inactiva)
    assert body["usuario"]["sucursal_ids"] == [11]
    assert body["usuario"]["roles"] == ["GESTOR_VENTAS"]


def test_issue_token_rejects_mismatched_username_or_key(
    client: TestClient, seeded_data: dict
) -> None:
    resp_wrong_user = client.post(
        "/api/v1/auth/token",
        json={"usuario": "otro.usuario", "key": seeded_data["admin_key"]},
    )
    assert resp_wrong_user.status_code == 401
    assert resp_wrong_user.json()["error"]["code"] == "credenciales_invalidas"

    resp_wrong_key = client.post(
        "/api/v1/auth/token",
        json={"usuario": "admin.acme", "key": str(uuid4())},
    )
    assert resp_wrong_key.status_code == 401
    assert resp_wrong_key.json()["error"]["code"] == "credenciales_invalidas"


def test_issue_token_rejects_deleted_and_inactive_accounts(
    client: TestClient, seeded_data: dict
) -> None:
    resp_deleted = client.post(
        "/api/v1/auth/token",
        json={"usuario": "borrado", "key": seeded_data["deleted_user_key"]},
    )
    assert resp_deleted.status_code == 401
    assert resp_deleted.json()["error"]["code"] == "credenciales_invalidas"

    resp_inactive_user = client.post(
        "/api/v1/auth/token",
        json={"usuario": "inactivo", "key": seeded_data["inactive_user_key"]},
    )
    assert resp_inactive_user.status_code == 403
    assert resp_inactive_user.json()["error"]["code"] == "usuario_inactivo"

    resp_inactive_company = client.post(
        "/api/v1/auth/token",
        json={"usuario": "user.suspendida", "key": seeded_data["inactive_company_user_key"]},
    )
    assert resp_inactive_company.status_code == 403
    assert resp_inactive_company.json()["error"]["code"] == "empresa_inactiva"


def test_issue_token_validation_error_format(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/token",
        json={"usuario": "admin.acme", "key": "no-es-un-uuid"},
    )
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validacion"
    assert len(body["error"]["details"]) >= 1
    assert body["error"]["details"][0]["field"] == "body.key"


def test_me_endpoint_validates_bearer_token(client: TestClient, seeded_data: dict) -> None:
    token_resp = client.post(
        "/api/v1/auth/token",
        json={"usuario": "admin.acme", "key": seeded_data["admin_key"]},
    )
    access_token = token_resp.json()["access_token"]

    me_resp = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert me_resp.status_code == 200
    claims = me_resp.json()
    assert claims["usuario_id"] == 100
    assert claims["empresa_id"] == 1
    assert claims["nombre_usuario"] == "admin.acme"
    assert claims["scope"] == "external_api"


def test_me_endpoint_rejects_missing_invalid_and_expired_tokens(client: TestClient) -> None:
    resp_missing = client.get("/api/v1/auth/me")
    assert resp_missing.status_code == 401
    assert resp_missing.json()["error"]["code"] == "token_requerido"

    resp_invalid = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer token.falso.invalido"},
    )
    assert resp_invalid.status_code == 401
    assert resp_invalid.json()["error"]["code"] == "token_invalido"

    cfg = _test_settings()
    expired_token = jwt.encode(
        {
            "sub": "100",
            "usuario_id": 100,
            "empresa_id": 1,
            "scope": "external_api",
            "token_type": "access",
            "iss": cfg.jwt_issuer,
            "iat": int((datetime.now(UTC) - timedelta(hours=2)).timestamp()),
            "exp": int((datetime.now(UTC) - timedelta(hours=1)).timestamp()),
        },
        cfg.jwt_secret,
        algorithm=cfg.jwt_algorithm,
    )
    resp_expired = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert resp_expired.status_code == 401
    assert resp_expired.json()["error"]["code"] == "token_expirado"


def test_health_and_openapi_documentation(client: TestClient) -> None:
    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    assert health_resp.json()["status"] == "ok"
    assert health_resp.json()["database"] == "connected"

    openapi_resp = client.get("/openapi.json")
    assert openapi_resp.status_code == 200
    spec = openapi_resp.json()
    assert spec["info"]["title"] == "Tesserak External API"
    assert "/api/v1/auth/token" in spec["paths"]
    assert "/api/v1/auth/me" in spec["paths"]
    assert "/health" in spec["paths"]
    assert "BearerAuth" in spec["components"]["securitySchemes"]

    assert client.get("/docs").status_code == 200
    assert client.get("/redoc").status_code == 200
