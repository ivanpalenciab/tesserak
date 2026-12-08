"""Firma y verificación de JWT HS256 100% interoperable con backend/internal/auth/jwt.go."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

from tesserak_mcp.auth.claims import Claims


class TokenInvalidError(Exception):
    """Token JWT con formato, algoritmo o firma inválidos."""


class TokenExpiredError(Exception):
    """Token JWT expirado."""


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


_JWT_HEADER_B64 = _b64url_encode(b'{"alg":"HS256","typ":"JWT"}')


def sign_hs256(claims: Claims, secret: str) -> str:
    """Genera un JWT firmado con HMAC-SHA256 idéntico al generado por Go SignHS256."""
    payload_bytes = json.dumps(
        claims.to_jwt_payload(),
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    encoded_payload = _b64url_encode(payload_bytes)
    signing_input = f"{_JWT_HEADER_B64}.{encoded_payload}"

    signature = hmac.new(
        secret.encode("utf-8"),
        signing_input.encode("ascii"),
        hashlib.sha256,
    ).digest()
    encoded_sig = _b64url_encode(signature)
    return f"{signing_input}.{encoded_sig}"


def verify_hs256(token: str, secret: str, *, now: int | None = None) -> Claims:
    """Verifica firma HS256 y expiración de un JWT (paridad con Go VerifyHS256)."""
    parts = token.split(".")
    if len(parts) != 3:
        raise TokenInvalidError("token inválido")

    header_b64, payload_b64, sig_b64 = parts

    # Validar encabezado JSON y algoritmo HS256 (previene ataques alg=none)
    try:
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
    except Exception as exc:
        raise TokenInvalidError("token inválido") from exc
    if not isinstance(header, dict) or header.get("alg") != "HS256":
        raise TokenInvalidError("token inválido")

    signing_input = f"{header_b64}.{payload_b64}"
    expected_sig = _b64url_encode(
        hmac.new(
            secret.encode("utf-8"),
            signing_input.encode("ascii"),
            hashlib.sha256,
        ).digest()
    )
    if not hmac.compare_digest(sig_b64, expected_sig):
        raise TokenInvalidError("token inválido")

    try:
        raw_payload = _b64url_decode(payload_b64)
        payload = json.loads(raw_payload.decode("utf-8"))
        claims = Claims.from_jwt_payload(payload)
    except Exception as exc:
        raise TokenInvalidError("token inválido") from exc

    current_ts = int(time.time()) if now is None else now
    if current_ts > claims.exp:
        raise TokenExpiredError("token expirado")

    return claims
