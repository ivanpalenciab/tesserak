"""Pruebas unitarias de AuthService verificando todas las reglas del backend Go."""

from __future__ import annotations

import pytest

from tesserak_mcp.auth.jwt_codec import verify_hs256
from tesserak_mcp.auth.service import TOKEN_TTL_SECONDS, AuthService, LoginRequest
from tesserak_mcp.errors import AppError

from tests.fake_db import build_sample_db

SECRET = "test-jwt-secret"


def test_login_admin_por_email_y_sucursales_completas() -> None:
    db = build_sample_db()
    svc = AuthService(db=db, jwt_secret=SECRET)

    resp = svc.login(LoginRequest(identificador="  ADMIN@DEMO.CO ", password="Secreta123!"))

    assert resp.token_type == "Bearer"
    assert resp.expires_in == TOKEN_TTL_SECONDS
    assert resp.usuario.id == 100
    assert resp.usuario.empresa_id == 1
    assert resp.usuario.es_administrador is True
    # Admin obtiene TODAS las sucursales activas (11 principal primero, luego 10; excluye 12 inactiva)
    assert resp.usuario.sucursal_id == 11
    assert resp.usuario.sucursal_ids == [11, 10]
    # Solo módulos activos contratados por la empresa 1 (CRM y VENTAS; COMPRAS está inactivo)
    assert resp.usuario.modulos_activos == ["CRM", "VENTAS"]
    # Se actualizó ultimo_login_at
    assert db.usuarios[0]["ultimo_login_at"] is not None

    claims = verify_hs256(resp.access_token, SECRET)
    assert claims.sub == 100
    assert claims.empresa_id == 1
    assert claims.is_admin() is True
    assert claims.sucursal_ids == [11, 10]


def test_login_por_nombre_usuario_y_retrocompatibilidad_email() -> None:
    db = build_sample_db()
    svc = AuthService(db=db, jwt_secret=SECRET)

    resp_user = svc.login(LoginRequest(identificador="VENDEDOR", password="Secreta123!"))
    assert resp_user.usuario.id == 101
    assert resp_user.usuario.es_gestor_ventas is True
    assert resp_user.usuario.sucursal_ids == [10]

    resp_legacy = svc.login(LoginRequest(email="admin@demo.co", password="Secreta123!"))
    assert resp_legacy.usuario.id == 100


def test_login_desambiguacion_multi_empresa_por_nit() -> None:
    db = build_sample_db()
    svc = AuthService(db=db, jwt_secret=SECRET)

    # Sin identificador_fiscal debe devolver 409 empresa_requerida
    with pytest.raises(AppError) as exc_info:
        svc.login(LoginRequest(identificador="duplicado@tesserak.co", password="Secreta123!"))
    assert exc_info.value.status == 409
    assert exc_info.value.code == "empresa_requerida"

    # Con identificador_fiscal selecciona exactamente la empresa 2
    resp = svc.login(
        LoginRequest(
            identificador="duplicado@tesserak.co",
            password="Secreta123!",
            identificador_fiscal="900999888-2",
        )
    )
    assert resp.usuario.id == 201
    assert resp.usuario.empresa_id == 2
    assert resp.usuario.es_asesor_comercial is True
    assert resp.usuario.sucursal_ids == [20]
    assert resp.usuario.modulos_activos == ["CRM"]


def test_login_validaciones_y_credenciales_invalidas() -> None:
    db = build_sample_db()
    svc = AuthService(db=db, jwt_secret=SECRET)

    with pytest.raises(AppError) as e_empty:
        svc.login(LoginRequest(identificador="   ", password="Secreta123!"))
    assert e_empty.value.status == 400
    assert e_empty.value.code == "validacion"

    with pytest.raises(AppError) as e_long_pw:
        svc.login(LoginRequest(identificador="admin", password="x" * 73))
    assert e_long_pw.value.status == 400
    assert e_long_pw.value.code == "validacion"

    with pytest.raises(AppError) as e_wrong_pw:
        svc.login(LoginRequest(identificador="admin", password="WrongPassword!"))
    assert e_wrong_pw.value.status == 401
    assert e_wrong_pw.value.code == "credenciales_invalidas"

    with pytest.raises(AppError) as e_not_found:
        svc.login(LoginRequest(identificador="noexiste@demo.co", password="Secreta123!"))
    assert e_not_found.value.status == 401
    assert e_not_found.value.code == "credenciales_invalidas"


def test_login_rechaza_usuario_o_empresa_inactivos() -> None:
    db = build_sample_db()
    svc = AuthService(db=db, jwt_secret=SECRET)

    db.usuarios[0]["activo"] = False
    with pytest.raises(AppError) as e_user:
        svc.login(LoginRequest(identificador="admin", password="Secreta123!"))
    assert e_user.value.status == 403
    assert e_user.value.code == "usuario_inactivo"

    db.usuarios[0]["activo"] = True
    db.empresas[0]["activo"] = False
    with pytest.raises(AppError) as e_emp:
        svc.login(LoginRequest(identificador="admin", password="Secreta123!"))
    assert e_emp.value.status == 403
    assert e_emp.value.code == "empresa_inactiva"


def test_validacion_sesion_activa_en_tiempo_real() -> None:
    db = build_sample_db()
    svc = AuthService(db=db, jwt_secret=SECRET)

    resp = svc.login(LoginRequest(identificador="admin", password="Secreta123!"))
    token = resp.access_token

    # Token válido mientras empresa y usuario estén activos
    claims = svc.authenticate_token(token)
    assert claims.sub == 100

    # Suspender usuario -> revocación inmediata en el siguiente request
    db.usuarios[0]["activo"] = False
    with pytest.raises(AppError) as e_user:
        svc.authenticate_token(token)
    assert e_user.value.status == 403
    assert e_user.value.code == "usuario_inactivo"

    # Reactivar usuario y suspender empresa -> revocación inmediata
    db.usuarios[0]["activo"] = True
    db.empresas[0]["activo"] = False
    with pytest.raises(AppError) as e_emp:
        svc.authenticate_token(token)
    assert e_emp.value.status == 403
    assert e_emp.value.code == "empresa_inactiva"
