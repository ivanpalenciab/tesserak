from collections.abc import Generator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi import Depends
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
from schemas.auth import TokenClaimsResponse
from services.authorization import (
    assert_empresa_access,
    assert_sucursal_access,
    assert_sucursales_access,
    get_current_user,
    reject_asesor_comercial,
    reject_gestor_ventas,
    require_admin,
    require_admin_or_branch_admin,
    require_compras_access,
    require_compras_delete,
    require_crm_access,
    require_module,
    require_operacion_write,
    require_roles,
    require_sucursal_query,
    require_terceros_cliente,
    require_terceros_full,
    require_ventas_access,
    require_ventas_delete,
    resolve_target_sucursal,
)
from services.exceptions import APIError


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

    # Rutas de prueba para validar cada dependencia de autorización de extremo a extremo
    @app.get("/_test/admin")
    def _admin_only(claims: TokenClaimsResponse = Depends(require_admin())) -> dict:
        return {"ok": True, "uid": claims.usuario_id}

    @app.get("/_test/admin-or-branch")
    def _admin_or_branch(
        claims: TokenClaimsResponse = Depends(require_admin_or_branch_admin()),
    ) -> dict:
        return {"ok": True, "uid": claims.usuario_id}

    @app.get("/_test/crm")
    def _crm(claims: TokenClaimsResponse = Depends(require_crm_access)) -> dict:
        return {"ok": True, "uid": claims.usuario_id}

    @app.get("/_test/ventas")
    def _ventas(claims: TokenClaimsResponse = Depends(require_ventas_access)) -> dict:
        return {"ok": True, "uid": claims.usuario_id}

    @app.delete("/_test/ventas")
    def _ventas_delete(claims: TokenClaimsResponse = Depends(require_ventas_delete)) -> dict:
        return {"ok": True, "uid": claims.usuario_id}

    @app.get("/_test/compras")
    def _compras(claims: TokenClaimsResponse = Depends(require_compras_access)) -> dict:
        return {"ok": True, "uid": claims.usuario_id}

    @app.delete("/_test/compras")
    def _compras_delete(claims: TokenClaimsResponse = Depends(require_compras_delete)) -> dict:
        return {"ok": True, "uid": claims.usuario_id}

    @app.post("/_test/terceros-cliente")
    def _terceros_cliente(
        claims: TokenClaimsResponse = Depends(require_terceros_cliente),
    ) -> dict:
        return {"ok": True, "solo_cliente": claims.is_only_terceros_cliente}

    @app.delete("/_test/terceros-full")
    def _terceros_full(claims: TokenClaimsResponse = Depends(require_terceros_full)) -> dict:
        return {"ok": True}

    @app.post("/_test/operacion")
    def _operacion(claims: TokenClaimsResponse = Depends(require_operacion_write)) -> dict:
        return {"ok": True}

    @app.get("/_test/no-gestor-ventas")
    def _no_gestor_ventas(
        claims: TokenClaimsResponse = Depends(reject_gestor_ventas()),
    ) -> dict:
        return {"ok": True}

    @app.get("/_test/no-asesor")
    def _no_asesor(claims: TokenClaimsResponse = Depends(reject_asesor_comercial())) -> dict:
        return {"ok": True}

    @app.get("/_test/roles-custom")
    def _roles_custom(
        claims: TokenClaimsResponse = Depends(require_roles("GESTOR_VENTAS", "GESTOR_COMPRAS")),
    ) -> dict:
        return {"ok": True}

    @app.get("/_test/mod-crm")
    def _mod_crm(claims: TokenClaimsResponse = Depends(require_module("CRM"))) -> dict:
        return {"ok": True}

    @app.get("/_test/mod-lealtad")
    def _mod_lealtad(claims: TokenClaimsResponse = Depends(require_module("LEALTAD"))) -> dict:
        return {"ok": True}

    @app.get("/_test/sucursal-query")
    def _sucursal_query(
        claims: TokenClaimsResponse = Depends(require_sucursal_query()),
    ) -> dict:
        return {"ok": True, "allowed": claims.allowed_sucursal_ids()}

    @app.get("/_test/current")
    def _current(claims: TokenClaimsResponse = Depends(get_current_user)) -> dict:
        return {"uid": claims.usuario_id, "empresa_id": claims.empresa_id}

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def auth_seed(db_session: Session) -> dict:
    now = datetime.now(UTC)

    empresa = Empresa(
        id=1,
        nombre_legal="ACME S.A.S.",
        razon_social="ACME S.A.S.",
        identificador_fiscal="900111222-1",
        activo=True,
        created_at=now,
        updated_at=now,
    )
    db_session.add(empresa)

    suc1 = Sucursal(id=10, empresa_id=1, nombre="Principal", activo=True, created_at=now, updated_at=now)
    suc2 = Sucursal(id=11, empresa_id=1, nombre="Norte", activo=True, created_at=now, updated_at=now)
    db_session.add_all([suc1, suc2])

    roles = [
        RolSistema(id=1, codigo="ADMINISTRADOR", nombre="Admin", es_sistema=True, activo=True, created_at=now, updated_at=now),
        RolSistema(id=2, codigo="ADMINISTRADOR_SUCURSAL", nombre="Admin Sucursal", es_sistema=True, activo=True, created_at=now, updated_at=now),
        RolSistema(id=3, codigo="GESTOR_VENTAS", nombre="Gestor Ventas", es_sistema=True, activo=True, created_at=now, updated_at=now),
        RolSistema(id=4, codigo="ASESOR_COMERCIAL", nombre="Asesor Comercial", es_sistema=True, activo=True, created_at=now, updated_at=now),
        RolSistema(id=5, codigo="GESTOR_COMPRAS", nombre="Gestor Compras", es_sistema=True, activo=True, created_at=now, updated_at=now),
        RolSistema(id=6, codigo="USUARIO", nombre="Usuario", es_sistema=True, activo=True, created_at=now, updated_at=now),
    ]
    db_session.add_all(roles)

    mod_crm = Modulo(id=1, codigo="CRM", nombre="CRM", orden=1, activo=True)
    mod_lealtad = Modulo(id=2, codigo="LEALTAD", nombre="Lealtad", orden=2, activo=True)
    db_session.add_all([mod_crm, mod_lealtad])
    db_session.add_all(
        [
            ModuloEmpresa(empresa_id=1, modulo_id=1, activo=True),
            ModuloEmpresa(empresa_id=1, modulo_id=2, activo=False),
        ]
    )

    users_spec = [
        (100, "admin", [1], [10]),
        (101, "branch_admin", [2], [10]),
        (102, "gestor_ventas", [3], [11]),
        (103, "asesor", [4], [11]),
        (104, "gestor_compras", [5], [10]),
        (105, "usuario_std", [6], [10]),
        (106, "multi_rol", [3, 4, 5], [10, 11]),
        (107, "sin_sucursal", [6], []),
    ]

    keys: dict[str, str] = {}
    for uid, username, role_ids, branch_ids in users_spec:
        k = uuid4()
        keys[username] = str(k)
        db_session.add(
            Usuario(
                id=uid,
                key=k,
                empresa_id=1,
                nombre_usuario=username,
                nombres=username,
                apellidos="Test",
                email=f"{username}@acme.com",
                password_hash="x",
                activo=True,
                created_at=now,
                updated_at=now,
            )
        )
        for rid in role_ids:
            db_session.add(UsuarioRol(usuario_id=uid, rol_id=rid, created_at=now))
        for idx, bid in enumerate(branch_ids):
            db_session.add(
                UsuarioSucursal(
                    usuario_id=uid,
                    sucursal_id=bid,
                    empresa_id=1,
                    es_principal=(idx == 0),
                    created_at=now,
                )
            )

    db_session.commit()
    return keys


def _auth_header(client: TestClient, username: str, key: str) -> dict[str, str]:
    resp = client.post("/api/v1/auth/token", json={"usuario": username, "key": key})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_realtime_session_revocation_on_user_or_company_suspension(
    client: TestClient, db_session: Session, auth_seed: dict
) -> None:
    headers = _auth_header(client, "admin", auth_seed["admin"])
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200

    # Desactivar usuario después de emitir el JWT -> rechazo inmediato 403 usuario_inactivo
    usuario = db_session.get(Usuario, 100)
    assert usuario is not None
    usuario.activo = False
    db_session.commit()

    resp_user = client.get("/api/v1/auth/me", headers=headers)
    assert resp_user.status_code == 403
    assert resp_user.json()["error"]["code"] == "usuario_inactivo"

    # Reactivar usuario pero suspender empresa -> rechazo inmediato 403 empresa_inactiva
    usuario.activo = True
    empresa = db_session.get(Empresa, 1)
    assert empresa is not None
    empresa.activo = False
    db_session.commit()

    resp_company = client.get("/api/v1/auth/me", headers=headers)
    assert resp_company.status_code == 403
    assert resp_company.json()["error"]["code"] == "empresa_inactiva"

    # Reactivar empresa pero aplicar soft-delete al usuario -> 403 empresa_inactiva
    empresa.activo = True
    usuario.deleted_at = datetime.now(UTC)
    db_session.commit()

    resp_deleted = client.get("/_test/current", headers=headers)
    assert resp_deleted.status_code == 403
    assert resp_deleted.json()["error"]["code"] == "empresa_inactiva"


def test_admin_and_branch_admin_permissions(client: TestClient, auth_seed: dict) -> None:
    admin_h = _auth_header(client, "admin", auth_seed["admin"])
    branch_h = _auth_header(client, "branch_admin", auth_seed["branch_admin"])
    std_h = _auth_header(client, "usuario_std", auth_seed["usuario_std"])

    # Solo ADMINISTRADOR
    assert client.get("/_test/admin", headers=admin_h).status_code == 200
    resp_branch_admin = client.get("/_test/admin", headers=branch_h)
    assert resp_branch_admin.status_code == 403
    assert resp_branch_admin.json()["error"]["code"] == "solo_administrador"

    # ADMINISTRADOR o ADMINISTRADOR_SUCURSAL
    assert client.get("/_test/admin-or-branch", headers=admin_h).status_code == 200
    assert client.get("/_test/admin-or-branch", headers=branch_h).status_code == 200
    resp_std = client.get("/_test/admin-or-branch", headers=std_h)
    assert resp_std.status_code == 403
    assert resp_std.json()["error"]["code"] == "permiso_denegado"

    # Acceso operativo completo para los tres
    for h in (admin_h, branch_h, std_h):
        assert client.post("/_test/operacion", headers=h).status_code == 200
        assert client.delete("/_test/ventas", headers=h).status_code == 200
        assert client.delete("/_test/compras", headers=h).status_code == 200
        assert client.delete("/_test/terceros-full", headers=h).status_code == 200


def test_gestor_ventas_restrictions(client: TestClient, auth_seed: dict) -> None:
    h = _auth_header(client, "gestor_ventas", auth_seed["gestor_ventas"])

    # Permitido: ventas (sin eliminar) y terceros solo como cliente
    assert client.get("/_test/ventas", headers=h).status_code == 200
    terc = client.post("/_test/terceros-cliente", headers=h)
    assert terc.status_code == 200
    assert terc.json()["solo_cliente"] is True
    assert client.get("/_test/roles-custom", headers=h).status_code == 200

    # Denegado: eliminar ventas, CRM, compras, operación, terceros full, admin y reject_gestor_ventas
    assert client.delete("/_test/ventas", headers=h).status_code == 403
    assert client.get("/_test/crm", headers=h).status_code == 403
    assert client.get("/_test/compras", headers=h).status_code == 403
    assert client.post("/_test/operacion", headers=h).status_code == 403
    assert client.delete("/_test/terceros-full", headers=h).status_code == 403
    assert client.get("/_test/admin", headers=h).status_code == 403
    assert client.get("/_test/no-gestor-ventas", headers=h).status_code == 403


def test_asesor_comercial_and_gestor_compras_restrictions(
    client: TestClient, auth_seed: dict
) -> None:
    asesor_h = _auth_header(client, "asesor", auth_seed["asesor"])
    compras_h = _auth_header(client, "gestor_compras", auth_seed["gestor_compras"])

    # Asesor comercial: solo CRM
    assert client.get("/_test/crm", headers=asesor_h).status_code == 200
    assert client.get("/_test/ventas", headers=asesor_h).status_code == 403
    assert client.get("/_test/compras", headers=asesor_h).status_code == 403
    assert client.post("/_test/operacion", headers=asesor_h).status_code == 403
    assert client.get("/_test/no-asesor", headers=asesor_h).status_code == 403

    # Gestor compras: solo compras (sin eliminar)
    assert client.get("/_test/compras", headers=compras_h).status_code == 200
    assert client.delete("/_test/compras", headers=compras_h).status_code == 403
    assert client.get("/_test/ventas", headers=compras_h).status_code == 403
    assert client.get("/_test/crm", headers=compras_h).status_code == 403
    assert client.post("/_test/operacion", headers=compras_h).status_code == 403


def test_additive_multi_role_union(client: TestClient, auth_seed: dict) -> None:
    # Usuario con GESTOR_VENTAS + ASESOR_COMERCIAL + GESTOR_COMPRAS
    h = _auth_header(client, "multi_rol", auth_seed["multi_rol"])

    assert client.get("/_test/ventas", headers=h).status_code == 200
    assert client.get("/_test/crm", headers=h).status_code == 200
    assert client.get("/_test/compras", headers=h).status_code == 200
    assert client.post("/_test/terceros-cliente", headers=h).status_code == 200

    # Sigue sin poder eliminar ni gestionar operación/usuarios/admin
    assert client.delete("/_test/ventas", headers=h).status_code == 403
    assert client.delete("/_test/compras", headers=h).status_code == 403
    assert client.post("/_test/operacion", headers=h).status_code == 403
    assert client.get("/_test/admin-or-branch", headers=h).status_code == 403


def test_module_subscription_guard(client: TestClient, auth_seed: dict) -> None:
    h = _auth_header(client, "admin", auth_seed["admin"])

    # CRM está activo para empresa 1
    assert client.get("/_test/mod-crm", headers=h).status_code == 200

    # LEALTAD está inactivo para empresa 1
    resp = client.get("/_test/mod-lealtad", headers=h)
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "modulo_no_activo"


def test_branch_scope_and_fail_closed_policy(client: TestClient, auth_seed: dict) -> None:
    admin_h = _auth_header(client, "admin", auth_seed["admin"])
    branch_h = _auth_header(client, "branch_admin", auth_seed["branch_admin"])
    no_branch_h = _auth_header(client, "sin_sucursal", auth_seed["sin_sucursal"])

    # Admin: allowed_sucursal_ids() == None (acceso total en su empresa)
    r_admin = client.get("/_test/sucursal-query?sucursal_id=11", headers=admin_h)
    assert r_admin.status_code == 200
    assert r_admin.json()["allowed"] is None

    # Admin sucursal solo tiene sucursal 10
    assert client.get("/_test/sucursal-query?sucursal_id=10", headers=branch_h).status_code == 200
    r_denied = client.get("/_test/sucursal-query?sucursal_id=11", headers=branch_h)
    assert r_denied.status_code == 403
    assert r_denied.json()["error"]["code"] == "sucursal_no_autorizada"

    # Usuario sin sucursales asignadas: política fail-closed -> allowed == [-1] y rechaza cualquier sucursal
    r_none = client.get("/_test/sucursal-query", headers=no_branch_h)
    assert r_none.status_code == 200
    assert r_none.json()["allowed"] == [-1]
    assert client.get("/_test/sucursal-query?sucursal_id=10", headers=no_branch_h).status_code == 403


def test_tenant_and_branch_helper_functions() -> None:
    now = datetime.now(UTC)
    claims = TokenClaimsResponse(
        usuario_id=101,
        empresa_id=1,
        sucursal_id=10,
        sucursal_ids=[10],
        roles=["ADMINISTRADOR_SUCURSAL"],
        es_admin_sucursal=True,
        nombre_usuario="branch_admin",
        email="branch@acme.com",
        scope="external_api",
        issuer="tesserak-external-api",
        issued_at=now,
        expires_at=now,
    )

    assert_empresa_access(claims, 1)
    with pytest.raises(APIError) as exc_emp:
        assert_empresa_access(claims, 2)
    assert exc_emp.value.status_code == 403
    assert exc_emp.value.code == "empresa_no_autorizada"

    assert_sucursal_access(claims, 10)
    assert_sucursales_access(claims, [10])
    assert resolve_target_sucursal(claims, None) == 10
    assert resolve_target_sucursal(claims, 10) == 10

    with pytest.raises(APIError) as exc_suc:
        assert_sucursal_access(claims, 99)
    assert exc_suc.value.status_code == 403
    assert exc_suc.value.code == "sucursal_no_autorizada"

    with pytest.raises(APIError) as exc_res:
        resolve_target_sucursal(claims, 99)
    assert exc_res.value.code == "sucursal_no_autorizada"


def test_permissions_introspection_endpoint(client: TestClient, auth_seed: dict) -> None:
    admin_h = _auth_header(client, "admin", auth_seed["admin"])
    resp_admin = client.get("/api/v1/auth/permissions", headers=admin_h)
    assert resp_admin.status_code == 200
    body_admin = resp_admin.json()
    assert body_admin["usuario_id"] == 100
    assert body_admin["empresa_id"] == 1
    assert body_admin["roles"] == ["ADMINISTRADOR"]
    assert body_admin["modulos_activos"] == ["CRM"]
    assert body_admin["sucursales"]["acceso_todas_sucursales"] is True
    assert body_admin["permisos"]["es_administrador"] is True
    assert body_admin["permisos"]["puede_administrar_consecutivos"] is True
    assert body_admin["permisos"]["puede_administrar_lealtad"] is True

    ventas_h = _auth_header(client, "gestor_ventas", auth_seed["gestor_ventas"])
    resp_ventas = client.get("/api/v1/auth/permissions", headers=ventas_h)
    assert resp_ventas.status_code == 200
    body_ventas = resp_ventas.json()
    assert body_ventas["sucursales"]["acceso_todas_sucursales"] is False
    assert body_ventas["sucursales"]["sucursal_ids_autorizadas"] == [11]
    assert body_ventas["permisos"]["puede_acceder_ventas"] is True
    assert body_ventas["permisos"]["puede_eliminar_ventas"] is False
    assert body_ventas["permisos"]["puede_gestionar_terceros_cliente"] is True
    assert body_ventas["permisos"]["solo_terceros_cliente"] is True
    assert body_ventas["permisos"]["puede_acceder_crm"] is False
    assert body_ventas["permisos"]["puede_acceder_compras"] is False
    assert body_ventas["permisos"]["puede_gestionar_operacion"] is False
