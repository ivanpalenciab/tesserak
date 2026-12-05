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
from models.auth import Empresa, RolSistema, Sucursal, Usuario, UsuarioRol, UsuarioSucursal
from services.security import create_access_token


def _strict_settings(*, app_env: str = "production") -> Settings:
    return Settings(
        APP_NAME="Tesserak External API",
        APP_VERSION="1.0.0",
        APP_ENV=app_env,
        EXTERNAL_API_JWT_SECRET="test-secret-key-for-external-api-32-bytes",
        JWT_ALGORITHM="HS256",
        JWT_EXPIRE_MINUTES=60,
        JWT_ISSUER="tesserak-external-api",
        RATE_LIMIT_ENABLED=True,
        RATE_LIMIT_AUTH_PER_MINUTE=2,
        RATE_LIMIT_API_PER_MINUTE=3,
        RATE_LIMIT_WINDOW_SECONDS=60,
        MAX_REQUEST_BODY_BYTES=2048,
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
def seeded_companies(db_session: Session) -> dict:
    now = datetime.now(UTC)
    k1, k2 = uuid4(), uuid4()
    db_session.add_all(
        [
            Empresa(id=1, nombre_legal="Emp 1", razon_social="Emp 1", identificador_fiscal="9001", activo=True, created_at=now, updated_at=now),
            Empresa(id=2, nombre_legal="Emp 2", razon_social="Emp 2", identificador_fiscal="9002", activo=True, created_at=now, updated_at=now),
            Sucursal(id=10, empresa_id=1, nombre="S1", activo=True, created_at=now, updated_at=now),
            Sucursal(id=20, empresa_id=2, nombre="S2", activo=True, created_at=now, updated_at=now),
            RolSistema(id=1, codigo="ADMINISTRADOR", nombre="Admin", es_sistema=True, activo=True, created_at=now, updated_at=now),
            Usuario(id=1, key=k1, empresa_id=1, nombre_usuario="u1", nombres="U", apellidos="1", email="u1@e1.com", password_hash="x", activo=True, created_at=now, updated_at=now),
            Usuario(id=2, key=k2, empresa_id=2, nombre_usuario="u2", nombres="U", apellidos="2", email="u2@e2.com", password_hash="x", activo=True, created_at=now, updated_at=now),
            UsuarioRol(usuario_id=1, rol_id=1, created_at=now),
            UsuarioRol(usuario_id=2, rol_id=1, created_at=now),
            UsuarioSucursal(usuario_id=1, sucursal_id=10, empresa_id=1, es_principal=True, created_at=now),
            UsuarioSucursal(usuario_id=2, sucursal_id=20, empresa_id=2, es_principal=True, created_at=now),
        ]
    )
    db_session.commit()
    return {"k1": str(k1), "k2": str(k2)}


@pytest.fixture()
def strict_client(db_session: Session) -> Generator[TestClient, None, None]:
    app = create_app()
    cfg = _strict_settings(app_env="production")

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: cfg

    with TestClient(app) as tc:
        yield tc


def test_security_headers_and_hsts_in_production(
    strict_client: TestClient, seeded_companies: dict
) -> None:
    health = strict_client.get("/health")
    assert health.status_code == 200
    assert health.headers["X-Content-Type-Options"] == "nosniff"
    assert health.headers["X-Frame-Options"] == "DENY"
    assert health.headers["Referrer-Policy"] == "no-referrer"
    assert "geolocation=()" in health.headers["Permissions-Policy"]
    assert health.headers["X-XSS-Protection"] == "0"
    assert "max-age=31536000" in health.headers["Strict-Transport-Security"]

    auth_resp = strict_client.post(
        "/api/v1/auth/token",
        json={"usuario": "u1", "key": seeded_companies["k1"]},
    )
    assert auth_resp.status_code == 200
    assert auth_resp.headers["Cache-Control"] == "no-store"
    assert auth_resp.headers["Pragma"] == "no-cache"


def test_auth_endpoint_rate_limiting_returns_429_with_retry_after(
    strict_client: TestClient, seeded_companies: dict
) -> None:
    payload = {"usuario": "u1", "key": seeded_companies["k1"]}

    r1 = strict_client.post("/api/v1/auth/token", json=payload)
    assert r1.status_code == 200
    assert r1.headers["X-RateLimit-Limit"] == "2"
    assert r1.headers["X-RateLimit-Remaining"] == "1"

    r2 = strict_client.post("/api/v1/auth/token", json=payload)
    assert r2.status_code == 200
    assert r2.headers["X-RateLimit-Remaining"] == "0"

    r3 = strict_client.post("/api/v1/auth/token", json=payload)
    assert r3.status_code == 429
    assert r3.json()["error"]["code"] == "limite_peticiones_excedido"
    assert int(r3.headers["Retry-After"]) >= 1
    assert r3.headers["X-Content-Type-Options"] == "nosniff"


def test_api_rate_limiting_is_isolated_per_empresa(
    strict_client: TestClient, seeded_companies: dict
) -> None:
    cfg = _strict_settings()
    tok1, _, _ = create_access_token(
        usuario_id=1,
        empresa_id=1,
        sucursal_id=10,
        sucursal_ids=[10],
        roles=["ADMINISTRADOR"],
        nombre_usuario="u1",
        email="u1@e1.com",
        settings=cfg,
    )
    tok2, _, _ = create_access_token(
        usuario_id=2,
        empresa_id=2,
        sucursal_id=20,
        sucursal_ids=[20],
        roles=["ADMINISTRADOR"],
        nombre_usuario="u2",
        email="u2@e2.com",
        settings=cfg,
    )

    h1 = {"Authorization": f"Bearer {tok1}"}
    h2 = {"Authorization": f"Bearer {tok2}"}

    # Empresa 1 consume su cuota de 3 peticiones
    for _ in range(3):
        assert strict_client.get("/api/v1/auth/me", headers=h1).status_code == 200

    # 4ta petición de Empresa 1 -> 429
    r_blocked = strict_client.get("/api/v1/auth/me", headers=h1)
    assert r_blocked.status_code == 429
    assert r_blocked.json()["error"]["code"] == "limite_peticiones_excedido"

    # Empresa 2 sigue teniendo su propia cuota intacta -> 200 OK
    r_emp2 = strict_client.get("/api/v1/auth/me", headers=h2)
    assert r_emp2.status_code == 200
    assert r_emp2.headers["X-RateLimit-Remaining"] == "2"


def test_oversized_payload_returns_413(strict_client: TestClient) -> None:
    huge_payload = {"usuario": "x" * 3000, "key": str(uuid4())}
    resp = strict_client.post("/api/v1/auth/token", json=huge_payload)
    assert resp.status_code == 413
    assert resp.json()["error"]["code"] == "payload_demasiado_grande"
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
