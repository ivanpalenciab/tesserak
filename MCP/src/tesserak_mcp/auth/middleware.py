"""Middleware ASGI de CORS y autenticación Bearer JWT para Streamable HTTP."""

from __future__ import annotations

from collections.abc import Iterable

import anyio
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from tesserak_mcp.auth.context import reset_request_claims, set_request_claims
from tesserak_mcp.auth.service import AuthService
from tesserak_mcp.errors import AppError

DEFAULT_PUBLIC_PATHS = frozenset({"/health", "/auth/login", "/api/v1/auth/login"})


class BearerAuthCORSMiddleware:
    """Middleware ASGI puro (compatible con streaming/SSE) para CORS y Bearer JWT.

    - Aplica cabeceras CORS equivalentes al backend Go (incluyendo Mcp-Session-Id).
    - Permite rutas públicas (/health, /auth/login, /api/v1/auth/login).
    - En rutas protegidas (por ejemplo /mcp), valida `Authorization: Bearer <jwt>`
      con HS256 y verifica en tiempo real en PostgreSQL que empresa y usuario
      sigan activos antes de pasar la petición al servidor MCP.
    """

    def __init__(
        self,
        app: ASGIApp,
        auth_service: AuthService,
        *,
        allow_origins_raw: str = "http://localhost:4200,http://localhost:4300",
        public_paths: Iterable[str] = DEFAULT_PUBLIC_PATHS,
    ) -> None:
        self.app = app
        self.auth_service = auth_service
        self.allowed_origins = [
            part.strip() for part in allow_origins_raw.split(",") if part.strip()
        ]
        self.public_paths = frozenset(p.rstrip("/") or "/" for p in public_paths)

    def _cors_headers(self, origin: str | None) -> dict[str, str]:
        origin_clean = (origin or "").strip()
        matched = ""
        for allowed in self.allowed_origins:
            if allowed == "*":
                matched = "*"
                break
            if origin_clean and allowed.casefold() == origin_clean.casefold():
                matched = origin_clean
                break
        if not matched and self.allowed_origins:
            matched = self.allowed_origins[0]

        headers: dict[str, str] = {
            "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
            "Access-Control-Allow-Headers": "Authorization, Content-Type, Accept, Mcp-Session-Id, Last-Event-ID",
            "Access-Control-Expose-Headers": "Mcp-Session-Id",
        }
        if matched:
            headers["Access-Control-Allow-Origin"] = matched
            headers["Vary"] = "Origin"
        return headers

    def _is_public_path(self, path: str) -> bool:
        normalized = path.rstrip("/") or "/"
        return normalized in self.public_paths

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        cors_headers = self._cors_headers(headers.get("origin"))

        if scope["method"] == "OPTIONS":
            response = Response(status_code=204, headers=cors_headers)
            await response(scope, receive, send)
            return

        path = scope.get("path", "/")
        claims_token = None

        if not self._is_public_path(path):
            auth_header = headers.get("authorization")
            try:
                claims = await anyio.to_thread.run_sync(
                    self.auth_service.authenticate_authorization_header,
                    auth_header,
                )
            except AppError as err:
                response = JSONResponse(
                    status_code=err.status,
                    content=err.to_payload(),
                    headers=cors_headers,
                )
                await response(scope, receive, send)
                return
            except Exception:
                response = JSONResponse(
                    status_code=500,
                    content={
                        "error": {
                            "code": "internal_error",
                            "message": "error interno del servidor",
                        }
                    },
                    headers=cors_headers,
                )
                await response(scope, receive, send)
                return

            claims_token = set_request_claims(claims)

        async def send_with_cors(message: Message) -> None:
            if message["type"] == "http.response.start":
                mutable = MutableHeaders(scope=message)
                for key, value in cors_headers.items():
                    if key not in mutable:
                        mutable[key] = value
            await send(message)

        try:
            await self.app(scope, receive, send_with_cors)
        finally:
            if claims_token is not None:
                reset_request_claims(claims_token)
