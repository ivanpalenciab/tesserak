from collections.abc import Generator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from config.db import Base, get_db
from config.settings import Settings, get_settings
from main import create_app
from models.auditoria import AuditoriaEvento
from models.auth import Empresa, RolSistema, Sucursal, Usuario, UsuarioRol, UsuarioSucursal
from services.versioning import DEPRECATED_VERSIONS


def _version_test_settings() -> Settings:
    return Settings(
        APP_NAME="Tesserak External API",
        APP_VERSION="1.0.0",
        EXTERNAL_API_JWT_SECRET="test-secret-key-for-external-api-32-bytes",
        JWT_ALGORITHM="HS256",
        JWT_EXPIRE_MINUTES=60,
        JWT_ISSUER="tesserak-external-api",
        RATE_LIMIT_ENABLED=True,
        RATE_LIMIT_AUTH_PER_MINUTE=10,
        RATE_LIMIT_API_PER_MINUTE=2,
        RATE_LIMIT_WINDOW_SECONDS=60,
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
def versioned_client(db_session: Session) -> Generator[TestClient, None, None]:
    app = create_app()
    cfg = _version_test_settings()

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: cfg

    # Simular un futuro router v2 coexistiendo con v1
    v2_router = APIRouter(prefix="/api/v2")

    @v2_router.post("/demo")
    def _v2_demo(payload: dict) -> dict:
        return {"id": 99, "version": "v2", "echo": payload.get("name")}

    app.include_router(v2_router)

    with TestClient(app) as tc:
        yield tc


def test_api_versions_endpoint_and_v1_v2_coexistence(
    versioned_client: TestClient, db_session: Session
) -> None:
    now = datetime.now(UTC)
    k = uuid4()
    db_session.add_all(
        [
            Empresa(id=1, nombre_legal="ACME", razon_social="ACME", identificador_fiscal="9001", activo=True, created_at=now, updated_at=now),
            Sucursal(id=10, empresa_id=1, nombre="S1", activo=True, created_at=now, updated_at=now),
            RolSistema(id=1, codigo="ADMINISTRADOR", nombre="Admin", es_sistema=True, activo=True, created_at=now, updated_at=now),
            Usuario(id=1, key=k, empresa_id=1, nombre_usuario="admin", nombres="A", apellidos="B", email="a@acme.com", password_hash="x", activo=True, created_at=now, updated_at=now),
            UsuarioRol(usuario_id=1, rol_id=1, created_at=now),
            UsuarioSucursal(usuario_id=1, sucursal_id=10, empresa_id=1, es_principal=True, created_at=now),
        ]
    )
    db_session.commit()

    # 1. Metadata de versiones
    ver_resp = versioned_client.get("/api/versions")
    assert ver_resp.status_code == 200
    assert ver_resp.json()["current_version"] == "v1"
    assert ver_resp.json()["supported_versions"] == ["v1"]
    assert ver_resp.json()["base_paths"] == {"v1": "/api/v1"}

    # 2. v1 recibe X-API-Version: v1
    tok_resp = versioned_client.post("/api/v1/auth/token", json={"usuario": "admin", "key": str(k)})
    assert tok_resp.status_code == 200
    assert tok_resp.headers["X-API-Version"] == "v1"
    headers = {"Authorization": f"Bearer {tok_resp.json()['access_token']}"}

    # 3. v2 hereda automáticamente X-API-Version: v2, rate limiting y auditoría con api_version="v2"
    v2_r1 = versioned_client.post("/api/v2/demo", headers=headers, json={"name": "hola"})
    assert v2_r1.status_code == 200
    assert v2_r1.headers["X-API-Version"] == "v2"
    assert v2_r1.headers["X-RateLimit-Limit"] == "2"
    assert v2_r1.headers["X-RateLimit-Remaining"] == "1"

    audit_v2 = db_session.scalar(
        select(AuditoriaEvento).where(
            AuditoriaEvento.ruta == "/api/v2/demo",
            AuditoriaEvento.entidad_tipo == "demo",
        )
    )
    assert audit_v2 is not None
    assert audit_v2.entidad_id == 99
    assert audit_v2.detalle_json["api_version"] == "v2"

    # 4. Rate limiting funciona de forma consistente entre v1 y v2 para la misma empresa
    v1_me = versioned_client.get("/api/v1/auth/me", headers=headers)
    assert v1_me.status_code == 200
    assert v1_me.headers["X-API-Version"] == "v1"
    assert v1_me.headers["X-RateLimit-Remaining"] == "0"

    v2_blocked = versioned_client.post("/api/v2/demo", headers=headers, json={"name": "blocked"})
    assert v2_blocked.status_code == 429
    assert v2_blocked.headers["X-API-Version"] == "v2"


def test_rfc8594_deprecation_headers_when_configured(versioned_client: TestClient) -> None:
    DEPRECATED_VERSIONS["v2"] = {
        "deprecation": "true",
        "sunset": "Wed, 31 Dec 2027 23:59:59 GMT",
    }
    try:
        r = versioned_client.post("/api/v2/demo", json={"name": "sunset-check"})
        assert r.status_code == 200
        assert r.headers["X-API-Version"] == "v2"
        assert r.headers["Deprecation"] == "true"
        assert r.headers["Sunset"] == "Wed, 31 Dec 2027 23:59:59 GMT"
    finally:
        DEPRECATED_VERSIONS.pop("v2", None)
