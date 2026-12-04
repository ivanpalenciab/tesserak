from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import jwt
from fastapi import Depends, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from config.settings import Settings, get_settings
from schemas.auth import (
    ROL_ADMIN_SUCURSAL,
    ROL_ADMINISTRADOR,
    ROL_ASESOR_COMERCIAL,
    ROL_GESTOR_COMPRAS,
    ROL_GESTOR_VENTAS,
    TokenClaimsResponse,
)
from services.exceptions import APIError

bearer_scheme = HTTPBearer(
    scheme_name="BearerAuth",
    bearerFormat="JWT",
    auto_error=False,
    description=(
        "Autenticación mediante **JWT Bearer Token**. "
        "Obtén el `access_token` en `POST /api/v1/auth/token` y pégalo aquí "
        "(Swagger UI agregará automáticamente el prefijo `Bearer `)."
    ),
)


def _compute_role_flags(roles: list[str]) -> dict[str, bool]:
    normalized = {r.strip().upper() for r in roles}
    return {
        "es_administrador": ROL_ADMINISTRADOR in normalized,
        "es_admin_sucursal": ROL_ADMIN_SUCURSAL in normalized,
        "es_gestor_ventas": ROL_GESTOR_VENTAS in normalized,
        "es_asesor_comercial": ROL_ASESOR_COMERCIAL in normalized,
        "es_gestor_compras": ROL_GESTOR_COMPRAS in normalized,
    }


def create_access_token(
    *,
    usuario_id: int,
    empresa_id: int,
    sucursal_id: int | None,
    sucursal_ids: list[int],
    roles: list[str],
    nombre_usuario: str,
    email: str,
    modulos_activos: list[str] | None = None,
    settings: Settings | None = None,
) -> tuple[str, int, datetime]:
    """Genera un Access Token JWT firmado con HS256 y devuelve (token, expires_in_seconds, expires_at)."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    expires_delta = timedelta(minutes=cfg.jwt_expire_minutes)
    expires_at = now + expires_delta
    role_flags = _compute_role_flags(roles)

    payload: dict[str, Any] = {
        "sub": str(usuario_id),
        "usuario_id": usuario_id,
        "empresa_id": empresa_id,
        "sucursal_id": sucursal_id,
        "sucursal_ids": sucursal_ids,
        "roles": roles,
        **role_flags,
        "modulos_activos": list(modulos_activos or []),
        "nombre_usuario": nombre_usuario,
        "email": email,
        "scope": "external_api",
        "token_type": "access",
        "iss": cfg.jwt_issuer,
        "jti": str(uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }

    encoded_jwt = jwt.encode(payload, cfg.jwt_secret, algorithm=cfg.jwt_algorithm)
    return encoded_jwt, int(expires_delta.total_seconds()), expires_at


def verify_access_token(token: str, settings: Settings | None = None) -> TokenClaimsResponse:
    """Valida firma, vigencia y emisor de un JWT y retorna sus claims tipados."""
    cfg = settings or get_settings()
    try:
        payload = jwt.decode(
            token,
            cfg.jwt_secret,
            algorithms=[cfg.jwt_algorithm],
            issuer=cfg.jwt_issuer,
            options={"require": ["sub", "exp", "iat", "iss", "empresa_id"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise APIError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="token_expirado",
            message="El access token ha expirado. Solicita uno nuevo en POST /api/v1/auth/token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise APIError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="token_invalido",
            message="El access token proporcionado no es válido o fue alterado.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    if payload.get("scope") != "external_api" or payload.get("token_type") != "access":
        raise APIError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="token_invalido",
            message="El token no corresponde a un access token de la API Externa.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    roles = list(payload.get("roles", []))
    computed_flags = _compute_role_flags(roles)

    return TokenClaimsResponse(
        usuario_id=int(payload.get("usuario_id", payload["sub"])),
        empresa_id=int(payload["empresa_id"]),
        sucursal_id=payload.get("sucursal_id"),
        sucursal_ids=[int(sid) for sid in payload.get("sucursal_ids", [])],
        roles=roles,
        es_administrador=bool(payload.get("es_administrador", computed_flags["es_administrador"])),
        es_admin_sucursal=bool(
            payload.get("es_admin_sucursal", computed_flags["es_admin_sucursal"])
        ),
        es_gestor_ventas=bool(payload.get("es_gestor_ventas", computed_flags["es_gestor_ventas"])),
        es_asesor_comercial=bool(
            payload.get("es_asesor_comercial", computed_flags["es_asesor_comercial"])
        ),
        es_gestor_compras=bool(
            payload.get("es_gestor_compras", computed_flags["es_gestor_compras"])
        ),
        modulos_activos=list(payload.get("modulos_activos", [])),
        nombre_usuario=str(payload.get("nombre_usuario", "")),
        email=str(payload.get("email", "")),
        scope=str(payload["scope"]),
        issuer=str(payload["iss"]),
        issued_at=datetime.fromtimestamp(int(payload["iat"]), tz=UTC),
        expires_at=datetime.fromtimestamp(int(payload["exp"]), tz=UTC),
    )


def get_current_token_claims(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> TokenClaimsResponse:
    """Dependencia reutilizable para proteger cualquier endpoint externo con Bearer JWT."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise APIError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="token_requerido",
            message="Se requiere un encabezado Authorization con formato 'Bearer <access_token>'.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return verify_access_token(credentials.credentials, settings=settings)
