"""Servicio y middleware de auditoría unificada para Tesserak External API.

Registra de forma inmutable (append-only) en `auditoria_eventos` todas las mutaciones
(POST, PATCH, PUT, DELETE) y rechazos de autenticación/autorización (401/403),
diferenciando claramente `origen` (`API_EXTERNA`, `WEBHOOK_SHOPIFY`, `WEBHOOK_WOOCOMMERCE`)
frente a los eventos de la plataforma interna (`PLATAFORMA_WEB`).
"""

from __future__ import annotations

import json
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from config.db import get_db
from config.settings import get_settings
from models.auditoria import AuditoriaEvento
from schemas.auditoria import AuditoriaEventoResponse, ListaAuditoriaResponse
from schemas.auth import TokenClaimsResponse
from services.security import verify_access_token
from services.ventas_service import _parse_timestamp
from services.versioning import extract_api_version, strip_api_version_prefix

logger = logging.getLogger(__name__)

MAX_CAPTURED_BODY_BYTES = 32 * 1024
MUTATION_METHODS = {"POST", "PATCH", "PUT", "DELETE"}
SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "contrasena",
    "key",
    "api_key",
    "token",
    "access_token",
    "refresh_token",
    "secret",
    "authorization",
    "jwt_secret",
    "nueva_password",
}


def sanitize_payload(value: Any) -> Any:
    """Enmascara recursivamente campos sensibles (OWASP Logging) antes de persistir en JSONB."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            if str(k).strip().lower() in SENSITIVE_KEYS:
                out[k] = "[REDACTED]"
            else:
                out[k] = sanitize_payload(v)
        return out
    if isinstance(value, list):
        return [sanitize_payload(item) for item in value]
    return value


def _infer_origen(path: str, req_json: Any) -> tuple[str, str | None]:
    lower = path.lower()
    if "/integraciones/shopify" in lower:
        return "WEBHOOK_SHOPIFY", "SHOPIFY"
    if "/integraciones/woocommerce" in lower:
        return "WEBHOOK_WOOCOMMERCE", "WOOCOMMERCE"
    canal = None
    if isinstance(req_json, dict) and isinstance(req_json.get("canal_origen"), str):
        canal = req_json["canal_origen"].strip().upper()[:60] or None
    return "API_EXTERNA", canal


def _infer_accion(method: str, path: str, status_code: int) -> str:
    rel_path = strip_api_version_prefix(path)
    if rel_path.startswith("/auth"):
        return "AUTH"
    if status_code in (401, 403):
        return "REQUEST_ERROR"
    return {
        "POST": "CREATE",
        "PATCH": "UPDATE",
        "PUT": "UPDATE",
        "DELETE": "DELETE",
    }.get(method, "REQUEST_ERROR")


def _infer_entidad_tipo(path: str) -> str:
    trimmed = strip_api_version_prefix(path).strip("/")
    parts = [p for p in trimmed.split("/") if p]
    if not parts:
        return "sistema"
    return parts[0].lower()[:60]


def _extract_entidad_id(path: str, resp_json: Any) -> int | None:
    # 1. Intentar desde el JSON de respuesta (`id`)
    if isinstance(resp_json, dict) and isinstance(resp_json.get("id"), int) and resp_json["id"] > 0:
        return int(resp_json["id"])
    # 2. Intentar último segmento numérico del path (ej. /api/v1/ventas/42)
    for segment in reversed(path.strip("/").split("/")):
        if segment.isdigit():
            val = int(segment)
            if val > 0:
                return val
    return None


def _extract_referencia_externa(req_json: Any, resp_json: Any) -> str | None:
    if isinstance(resp_json, dict) and isinstance(resp_json.get("referencia_externa"), str):
        return resp_json["referencia_externa"].strip()[:120] or None
    if isinstance(req_json, dict) and isinstance(req_json.get("referencia_externa"), str):
        return req_json["referencia_externa"].strip()[:120] or None
    return None


def _truncate(val: str | None, max_len: int) -> str | None:
    if not val:
        return None
    cleaned = val.strip()
    return cleaned[:max_len] if cleaned else None


def install_audit_middleware(app: FastAPI) -> None:
    """Registra el middleware HTTP de auditoría unificada sobre la aplicación FastAPI."""

    @app.middleware("http")
    async def audit_middleware(request: Request, call_next: Any) -> Response:
        request_id = (request.headers.get("X-Request-ID") or "").strip()[:64] or str(uuid4())
        path = request.url.path
        method = request.method.upper()
        api_version = extract_api_version(path)

        if api_version is None or method == "OPTIONS":
            response = await call_next(request)
            response.headers["X-Request-ID"] = request_id
            return response

        is_mutation = method in MUTATION_METHODS
        req_json: Any = None
        if is_mutation:
            body_bytes = await request.body()
            if body_bytes and len(body_bytes) <= MAX_CAPTURED_BODY_BYTES:
                try:
                    req_json = json.loads(body_bytes.decode("utf-8"))
                except Exception:
                    req_json = None

        start = time.perf_counter()
        response = await call_next(request)
        duracion_ms = max(0, int((time.perf_counter() - start) * 1000))
        response.headers["X-Request-ID"] = request_id

        status_code = response.status_code
        if not is_mutation and status_code not in (401, 403):
            return response

        # Capturar cuerpo de respuesta (para extraer id, error_code, consecutivo) y reconstruirlo
        resp_chunks: list[bytes] = []
        async for chunk in response.body_iterator:
            resp_chunks.append(chunk)
        resp_body = b"".join(resp_chunks)

        rebuilt_response = Response(
            content=resp_body,
            status_code=response.status_code,
            headers=dict(response.headers),
            media_type=response.media_type,
        )

        resp_json: Any = None
        if resp_body and len(resp_body) <= MAX_CAPTURED_BODY_BYTES:
            try:
                resp_json = json.loads(resp_body.decode("utf-8"))
            except Exception:
                resp_json = None

        # Extraer contexto del usuario autenticado (JWT Bearer o respuesta de /auth/token)
        empresa_id: int | None = None
        sucursal_id: int | None = None
        usuario_id: int | None = None

        auth_header = request.headers.get("Authorization") or ""
        if auth_header.lower().startswith("bearer "):
            raw_token = auth_header[7:].strip()
            if raw_token:
                settings_provider = app.dependency_overrides.get(get_settings, get_settings)
                try:
                    claims = verify_access_token(raw_token, settings=settings_provider())
                    empresa_id = claims.empresa_id
                    sucursal_id = claims.sucursal_id
                    usuario_id = claims.usuario_id
                except Exception:
                    pass

        if empresa_id is None and isinstance(resp_json, dict) and isinstance(resp_json.get("usuario"), dict):
            u_info = resp_json["usuario"]
            if isinstance(u_info.get("empresa_id"), int):
                empresa_id = u_info["empresa_id"]
            if isinstance(u_info.get("sucursal_id"), int):
                sucursal_id = u_info["sucursal_id"]
            if isinstance(u_info.get("id"), int):
                usuario_id = u_info["id"]

        error_code: str | None = None
        if isinstance(resp_json, dict) and isinstance(resp_json.get("error"), dict):
            code_val = resp_json["error"].get("code")
            if isinstance(code_val, str) and code_val.strip():
                error_code = code_val.strip()[:80]

        detalle: dict[str, Any] = {"api_version": api_version}
        if req_json is not None:
            detalle["request"] = sanitize_payload(req_json)
        resp_meta: dict[str, Any] = {}
        if isinstance(resp_json, dict):
            for field in ("consecutivo", "estado", "codigo"):
                if field in resp_json and resp_json[field] is not None:
                    resp_meta[field] = resp_json[field]
        if rebuilt_response.headers.get("X-Idempotent-Replay") == "true":
            resp_meta["idempotent_replay"] = True
        if resp_meta:
            detalle["response"] = resp_meta

        origen, canal_detalle = _infer_origen(path, req_json)
        forwarded_for = request.headers.get("X-Forwarded-For")
        ip_raw = (
            forwarded_for.split(",")[0].strip()
            if forwarded_for
            else (request.client.host if request.client else None)
        )

        event = AuditoriaEvento(
            empresa_id=empresa_id,
            sucursal_id=sucursal_id,
            usuario_id=usuario_id,
            origen=origen,
            canal_detalle=canal_detalle,
            accion=_infer_accion(method, path, status_code),
            entidad_tipo=_infer_entidad_tipo(path),
            entidad_id=_extract_entidad_id(path, resp_json),
            referencia_externa=_extract_referencia_externa(req_json, resp_json),
            idempotency_key=_truncate(request.headers.get("Idempotency-Key"), 120),
            request_id=request_id,
            metodo_http=method,
            ruta=path[:255],
            status_code=status_code,
            exitoso=(200 <= status_code < 400),
            error_code=error_code,
            duracion_ms=duracion_ms,
            ip_origen=_truncate(ip_raw, 64),
            user_agent=_truncate(request.headers.get("User-Agent"), 255),
            detalle_json=detalle,
            created_at=datetime.now(UTC),
        )

        # Persistir en una sesión independiente para no perder evidencia ante rollbacks
        db_provider = app.dependency_overrides.get(get_db, get_db)
        db_gen = db_provider()
        try:
            db: Session = next(db_gen)
            db.add(event)
            db.commit()
        except Exception as exc:
            logger.warning("auditoria: no se pudo guardar evento (%s %s): %s", method, path, exc)
            try:
                db.rollback()  # type: ignore[possibly-undefined]
            except Exception:
                pass
        finally:
            try:
                db_gen.close()
            except Exception:
                pass

        return rebuilt_response


def list_auditoria_eventos(
    db: Session,
    claims: TokenClaimsResponse,
    *,
    origen: str | None = None,
    entidad_tipo: str | None = None,
    entidad_id: int | None = None,
    accion: str | None = None,
    usuario_id: int | None = None,
    exitoso: bool | None = None,
    request_id: str | None = None,
    referencia_externa: str | None = None,
    fecha_desde: str | None = None,
    fecha_hasta: str | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> ListaAuditoriaResponse:
    stmt = select(AuditoriaEvento).where(AuditoriaEvento.empresa_id == claims.empresa_id)

    if origen:
        stmt = stmt.where(AuditoriaEvento.origen == origen.strip().upper())
    if entidad_tipo:
        stmt = stmt.where(func.lower(AuditoriaEvento.entidad_tipo) == entidad_tipo.strip().lower())
    if entidad_id is not None:
        stmt = stmt.where(AuditoriaEvento.entidad_id == entidad_id)
    if accion:
        stmt = stmt.where(AuditoriaEvento.accion == accion.strip().upper())
    if usuario_id is not None:
        stmt = stmt.where(AuditoriaEvento.usuario_id == usuario_id)
    if exitoso is not None:
        stmt = stmt.where(AuditoriaEvento.exitoso.is_(exitoso))
    if request_id and request_id.strip():
        stmt = stmt.where(AuditoriaEvento.request_id == request_id.strip())
    if referencia_externa and referencia_externa.strip():
        stmt = stmt.where(AuditoriaEvento.referencia_externa == referencia_externa.strip())
    if fecha_desde:
        stmt = stmt.where(AuditoriaEvento.created_at >= _parse_timestamp(fecha_desde))
    if fecha_hasta:
        stmt = stmt.where(
            AuditoriaEvento.created_at < _parse_timestamp(fecha_hasta) + timedelta(days=1)
        )
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                AuditoriaEvento.ruta.ilike(like),
                AuditoriaEvento.referencia_externa.ilike(like),
                AuditoriaEvento.error_code.ilike(like),
                AuditoriaEvento.request_id.ilike(like),
            )
        )

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(AuditoriaEvento.created_at.desc(), AuditoriaEvento.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    data = [
        AuditoriaEventoResponse(
            id=r.id,
            empresa_id=r.empresa_id,
            sucursal_id=r.sucursal_id,
            usuario_id=r.usuario_id,
            origen=r.origen,
            canal_detalle=r.canal_detalle,
            accion=r.accion,
            entidad_tipo=r.entidad_tipo,
            entidad_id=r.entidad_id,
            referencia_externa=r.referencia_externa,
            idempotency_key=r.idempotency_key,
            request_id=r.request_id,
            metodo_http=r.metodo_http,
            ruta=r.ruta,
            status_code=r.status_code,
            exitoso=r.exitoso,
            error_code=r.error_code,
            duracion_ms=r.duracion_ms,
            ip_origen=r.ip_origen,
            user_agent=r.user_agent,
            detalle_json=r.detalle_json or {},
            created_at=r.created_at,
        )
        for r in rows
    ]
    return ListaAuditoriaResponse(data=data, page=page, page_size=page_size, total=total)
