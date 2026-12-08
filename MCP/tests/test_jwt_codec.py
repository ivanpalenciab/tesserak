"""Pruebas de firma, verificación e interoperabilidad JWT HS256 con el backend Go."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

import pytest

from tesserak_mcp.auth.claims import Claims
from tesserak_mcp.auth.jwt_codec import (
    TokenExpiredError,
    TokenInvalidError,
    sign_hs256,
    verify_hs256,
)

SECRET = "tesserak-test-secret-key"


def _go_style_sign(payload_dict: dict, secret: str) -> str:
    """Replica exactamente Go SignHS256 (backend/internal/auth/jwt.go)."""
    header = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').rstrip(b"=").decode("ascii")
    payload = (
        base64.urlsafe_b64encode(json.dumps(payload_dict, separators=(",", ":")).encode("utf-8"))
        .rstrip(b"=")
        .decode("ascii")
    )
    signing_input = f"{header}.{payload}"
    sig = (
        base64.urlsafe_b64encode(
            hmac.new(secret.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256).digest()
        )
        .rstrip(b"=")
        .decode("ascii")
    )
    return f"{signing_input}.{sig}"


def test_sign_and_verify_roundtrip() -> None:
    now = int(time.time())
    claims = Claims(
        sub=42,
        empresa_id=7,
        sucursal_id=10,
        sucursal_ids=[10, 11],
        roles=["ADMINISTRADOR"],
        es_administrador=True,
        email="admin@empresa.com",
        iat=now,
        exp=now + 3600,
    )

    token = sign_hs256(claims, SECRET)
    decoded = verify_hs256(token, SECRET, now=now)

    assert decoded.sub == 42
    assert decoded.empresa_id == 7
    assert decoded.sucursal_id == 10
    assert decoded.sucursal_ids == [10, 11]
    assert decoded.roles == ["ADMINISTRADOR"]
    assert decoded.es_administrador is True
    assert decoded.es_admin_sucursal is False
    assert decoded.email == "admin@empresa.com"
    assert decoded.iat == now
    assert decoded.exp == now + 3600


def test_interoperabilidad_con_token_generado_por_backend_go() -> None:
    now = 1_750_000_000
    go_payload = {
        "sub": 15,
        "empresa_id": 3,
        "sucursal_id": 9,
        "sucursal_ids": [9, 12],
        "roles": ["GESTOR_VENTAS", "ASESOR_COMERCIAL"],
        "es_gestor_ventas": True,
        "es_asesor_comercial": True,
        "email": "comercial@tesserak.co",
        "iat": now,
        "exp": now + 43200,
    }
    go_token = _go_style_sign(go_payload, SECRET)

    # Python debe verificar sin problemas un token firmado por Go
    claims = verify_hs256(go_token, SECRET, now=now + 100)
    assert claims.sub == 15
    assert claims.empresa_id == 3
    assert claims.sucursal_id == 9
    assert claims.sucursal_ids == [9, 12]
    assert claims.is_gestor_ventas() is True
    assert claims.is_asesor_comercial() is True
    assert claims.is_admin() is False

    # Y Python debe firmar exactamente el mismo token byte a byte
    py_token = sign_hs256(claims, SECRET)
    assert py_token == go_token


def test_verify_boundary_expiration_matches_go() -> None:
    claims = Claims(sub=1, empresa_id=1, email="a@b.co", iat=1000, exp=2000)
    token = sign_hs256(claims, SECRET)

    # En Go: time.Now().UTC().Unix() > c.Exp -> exp es válido exactamente en exp, expirado en exp+1
    assert verify_hs256(token, SECRET, now=2000).sub == 1
    with pytest.raises(TokenExpiredError):
        verify_hs256(token, SECRET, now=2001)


def test_verify_rejects_invalid_secret_or_tampering() -> None:
    now = int(time.time())
    claims = Claims(sub=1, empresa_id=1, email="a@b.co", iat=now, exp=now + 60)
    token = sign_hs256(claims, SECRET)

    with pytest.raises(TokenInvalidError):
        verify_hs256(token, "otro-secreto", now=now)

    parts = token.split(".")
    tampered_payload = (
        base64.urlsafe_b64encode(
            json.dumps({"sub": 999, "empresa_id": 1, "iat": now, "exp": now + 60}).encode()
        )
        .rstrip(b"=")
        .decode("ascii")
    )
    with pytest.raises(TokenInvalidError):
        verify_hs256(f"{parts[0]}.{tampered_payload}.{parts[2]}", SECRET, now=now)

    with pytest.raises(TokenInvalidError):
        verify_hs256("solo.dos", SECRET, now=now)


def test_verify_rejects_alg_none() -> None:
    now = int(time.time())
    header = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}').rstrip(b"=").decode("ascii")
    payload = (
        base64.urlsafe_b64encode(
            json.dumps({"sub": 1, "empresa_id": 1, "iat": now, "exp": now + 60}).encode()
        )
        .rstrip(b"=")
        .decode("ascii")
    )
    signing_input = f"{header}.{payload}"
    sig = (
        base64.urlsafe_b64encode(
            hmac.new(SECRET.encode(), signing_input.encode(), hashlib.sha256).digest()
        )
        .rstrip(b"=")
        .decode("ascii")
    )
    with pytest.raises(TokenInvalidError):
        verify_hs256(f"{signing_input}.{sig}", SECRET, now=now)
