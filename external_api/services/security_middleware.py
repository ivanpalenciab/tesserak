"""Middleware de seguridad HTTP y Rate Limiting para Tesserak External API.

Provee tres capas de protección perimetral sin dependencias externas adicionales:
1. **Rate Limiting por ventana deslizante** (thread-safe):
   - Límite estricto por IP en `POST /api/v1/auth/token` (mitigación de fuerza bruta).
   - Límite aislado por `empresa_id` (o IP si no hay token válido) en el resto de `/api/v1/*`.
   - Devuelve cabeceras estándar `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`
     y `Retry-After` + HTTP `429 Too Many Requests` cuando se excede el cupo.
2. **Protección de tamaño máximo de cuerpo (`413`)** según `MAX_REQUEST_BODY_BYTES`.
3. **Cabeceras de seguridad HTTP (OWASP):** `X-Content-Type-Options`, `X-Frame-Options`,
   `Referrer-Policy`, `Permissions-Policy`, `X-XSS-Protection`, `Cache-Control: no-store`
   en rutas de autenticación y `Strict-Transport-Security` en producción.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse, Response

from config.settings import Settings, get_settings
from schemas.errors import ErrorBody, ErrorResponse
from services.security import verify_access_token
from services.versioning import (
    DEPRECATED_VERSIONS,
    extract_api_version,
    strip_api_version_prefix,
)


class SlidingWindowRateLimiter:
    """Limitador en memoria por ventana deslizante seguro para concurrencia."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def check(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: int,
    ) -> tuple[bool, int, int, int]:
        """Evalúa si la petición está dentro del límite.

        Retorna `(allowed, remaining, reset_epoch_seconds, retry_after_seconds)`.
        """
        now_mono = time.monotonic()
        now_wall = time.time()
        cutoff = now_mono - window_seconds

        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = deque()
                self._buckets[key] = bucket

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= limit:
                oldest = bucket[0]
                retry_after = max(1, math.ceil(window_seconds - (now_mono - oldest)))
                reset_epoch = int(now_wall + retry_after)
                return False, 0, reset_epoch, retry_after

            bucket.append(now_mono)
            remaining = max(0, limit - len(bucket))
            oldest = bucket[0]
            reset_in = max(1, math.ceil(window_seconds - (now_mono - oldest)))
            reset_epoch = int(now_wall + reset_in)
            return True, remaining, reset_epoch, 0


def _extract_client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _apply_security_headers(
    response: Response,
    *,
    path: str,
    cfg: Settings,
    api_version: str | None = None,
) -> None:
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
    response.headers.setdefault("X-XSS-Protection", "0")

    rel_path = strip_api_version_prefix(path)
    if api_version is not None:
        response.headers.setdefault("X-API-Version", api_version)
        dep_info = DEPRECATED_VERSIONS.get(api_version)
        if dep_info:
            if "deprecation" in dep_info:
                response.headers.setdefault("Deprecation", dep_info["deprecation"])
            if "sunset" in dep_info:
                response.headers.setdefault("Sunset", dep_info["sunset"])

    if rel_path.startswith("/auth"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"

    if cfg.app_env.strip().lower() == "production":
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )


def install_security_middleware(app: FastAPI) -> SlidingWindowRateLimiter:
    """Registra el middleware de cabeceras de seguridad, tamaño de payload y rate limiting."""
    limiter = SlidingWindowRateLimiter()

    @app.middleware("http")
    async def security_and_rate_limit_middleware(request: Request, call_next: Any) -> Response:
        settings_provider = app.dependency_overrides.get(get_settings, get_settings)
        cfg: Settings = settings_provider()
        path = request.url.path
        method = request.method.upper()
        api_version = extract_api_version(path)
        rel_path = strip_api_version_prefix(path)

        # 1. Validación de tamaño máximo de payload (413)
        if method in {"POST", "PATCH", "PUT"}:
            content_length = request.headers.get("Content-Length")
            if content_length and content_length.isdigit():
                if int(content_length) > cfg.max_request_body_bytes:
                    body = ErrorResponse(
                        error=ErrorBody(
                            code="payload_demasiado_grande",
                            message=(
                                f"El tamaño de la solicitud excede el límite permitido "
                                f"de {cfg.max_request_body_bytes} bytes."
                            ),
                            details=[],
                        )
                    )
                    resp = JSONResponse(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        content=body.model_dump(mode="json"),
                    )
                    _apply_security_headers(resp, path=path, cfg=cfg, api_version=api_version)
                    return resp

        # 2. Rate limiting sobre cualquier /api/v<n>/* (excluye OPTIONS, /health, /docs, /redoc)
        rate_headers: dict[str, str] = {}
        if cfg.rate_limit_enabled and api_version is not None and method != "OPTIONS":
            client_ip = _extract_client_ip(request)
            if rel_path == "/auth/token" and method == "POST":
                bucket_key = f"auth:ip:{client_ip}"
                limit = cfg.rate_limit_auth_per_minute
            else:
                limit = cfg.rate_limit_api_per_minute
                bucket_key = f"api:ip:{client_ip}"
                auth_header = request.headers.get("Authorization") or ""
                if auth_header.lower().startswith("bearer "):
                    raw_token = auth_header[7:].strip()
                    if raw_token:
                        try:
                            claims = verify_access_token(raw_token, settings=cfg)
                            bucket_key = f"api:empresa:{claims.empresa_id}"
                        except Exception:
                            pass

            allowed, remaining, reset_epoch, retry_after = limiter.check(
                bucket_key,
                limit=limit,
                window_seconds=cfg.rate_limit_window_seconds,
            )
            rate_headers = {
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": str(remaining),
                "X-RateLimit-Reset": str(reset_epoch),
            }

            if not allowed:
                body = ErrorResponse(
                    error=ErrorBody(
                        code="limite_peticiones_excedido",
                        message=(
                            f"Has excedido el límite de {limit} peticiones cada "
                            f"{cfg.rate_limit_window_seconds} segundos. Intenta nuevamente en {retry_after}s."
                        ),
                        details=[],
                    )
                )
                resp = JSONResponse(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    content=body.model_dump(mode="json"),
                    headers={**rate_headers, "Retry-After": str(retry_after)},
                )
                _apply_security_headers(resp, path=path, cfg=cfg, api_version=api_version)
                return resp

        response = await call_next(request)
        for header_name, header_val in rate_headers.items():
            response.headers[header_name] = header_val
        _apply_security_headers(response, path=path, cfg=cfg, api_version=api_version)
        return response

    return limiter
