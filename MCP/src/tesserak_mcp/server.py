"""Punto de entrada del servidor MCP de Tesserak (Streamable HTTP y stdio)."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from typing import Any

import anyio
import uvicorn
from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp

from tesserak_mcp import __version__
from tesserak_mcp.auth.context import SessionTokenStore
from tesserak_mcp.auth.middleware import BearerAuthCORSMiddleware
from tesserak_mcp.auth.service import AuthService, DatabaseProvider, LoginRequest
from tesserak_mcp.compras.service import ComprasService
from tesserak_mcp.config import Config
from tesserak_mcp.consecutivos.service import ConsecutivosService
from tesserak_mcp.crm.service import CRMService
from tesserak_mcp.db import Database
from tesserak_mcp.empresas.service import EmpresasService
from tesserak_mcp.errors import AppError
from tesserak_mcp.inventario.service import InventarioService
from tesserak_mcp.lealtad.service import LealtadService
from tesserak_mcp.precios.service import PreciosService
from tesserak_mcp.productos.service import ProductosService
from tesserak_mcp.terceros.service import TercerosService
from tesserak_mcp.tools.auth_tools import register_auth_tools
from tesserak_mcp.tools.compras_tools import register_compras_tools
from tesserak_mcp.tools.consecutivos_tools import register_consecutivos_tools
from tesserak_mcp.tools.crm_tools import register_crm_tools
from tesserak_mcp.tools.empresas_tools import register_empresas_tools
from tesserak_mcp.tools.inventario_tools import register_inventario_tools
from tesserak_mcp.tools.lealtad_tools import register_lealtad_tools
from tesserak_mcp.tools.precios_tools import register_precios_tools
from tesserak_mcp.tools.productos_tools import register_productos_tools
from tesserak_mcp.tools.terceros_tools import register_terceros_tools
from tesserak_mcp.tools.usuarios_tools import register_usuarios_tools
from tesserak_mcp.tools.ventas_tools import register_ventas_tools
from tesserak_mcp.usuarios.service import UsuariosService
from tesserak_mcp.ventas.service import VentasService

logger = logging.getLogger("tesserak_mcp")


def create_mcp_server(
    auth_service: AuthService,
    *,
    db: DatabaseProvider | None = None,
    session_store: SessionTokenStore | None = None,
    ventas_service: VentasService | None = None,
    crm_service: CRMService | None = None,
    terceros_service: TercerosService | None = None,
    productos_service: ProductosService | None = None,
    precios_service: PreciosService | None = None,
    inventario_service: InventarioService | None = None,
    compras_service: ComprasService | None = None,
    lealtad_service: LealtadService | None = None,
    empresas_service: EmpresasService | None = None,
    usuarios_service: UsuariosService | None = None,
    consecutivos_service: ConsecutivosService | None = None,
    enable_write_tools: bool = False,
) -> MCPServer:
    """Construye la instancia MCPServer con rutas HTTP de salud/login y herramientas MCP.

    Por defecto ``enable_write_tools=False`` expone únicamente herramientas de lectura
    (y las de sesión de autenticación), manteniendo todos los CRUD de escritura listos
    para habilitarse cuando ``MCP_ENABLE_WRITE_TOOLS=true`` o ``--enable-write-tools``.
    """
    mcp = MCPServer(
        name="Tesserak MCP",
        title="Tesserak MCP Server",
        description=(
            "Servidor MCP de Tesserak con autenticación multi-empresa, roles aditivos "
            "y aislamiento por sucursal compatibles con el backend Go."
        ),
        version=__version__,
    )

    register_auth_tools(mcp, auth_service, session_store=session_store)

    resolved_ventas_svc = ventas_service or (VentasService(db) if db is not None else None)
    if resolved_ventas_svc is not None:
        register_ventas_tools(
            mcp,
            auth_service,
            resolved_ventas_svc,
            session_store=session_store,
            enable_write_tools=enable_write_tools,
        )

    resolved_crm_svc = crm_service or (
        CRMService(db, ventas_service=resolved_ventas_svc) if db is not None else None
    )
    if resolved_crm_svc is not None:
        register_crm_tools(
            mcp,
            auth_service,
            resolved_crm_svc,
            session_store=session_store,
            enable_write_tools=enable_write_tools,
        )

    resolved_terceros_svc = terceros_service or (TercerosService(db) if db is not None else None)
    if resolved_terceros_svc is not None:
        register_terceros_tools(
            mcp,
            auth_service,
            resolved_terceros_svc,
            session_store=session_store,
            enable_write_tools=enable_write_tools,
        )

    resolved_productos_svc = productos_service or (
        ProductosService(db) if db is not None else None
    )
    if resolved_productos_svc is not None:
        register_productos_tools(
            mcp,
            auth_service,
            resolved_productos_svc,
            session_store=session_store,
            enable_write_tools=enable_write_tools,
        )

    resolved_precios_svc = precios_service or (PreciosService(db) if db is not None else None)
    if resolved_precios_svc is not None:
        register_precios_tools(
            mcp,
            auth_service,
            resolved_precios_svc,
            session_store=session_store,
            enable_write_tools=enable_write_tools,
        )

    resolved_inventario_svc = inventario_service or (
        InventarioService(db) if db is not None else None
    )
    if resolved_inventario_svc is not None:
        register_inventario_tools(
            mcp,
            auth_service,
            resolved_inventario_svc,
            session_store=session_store,
            enable_write_tools=enable_write_tools,
        )

    resolved_compras_svc = compras_service or (ComprasService(db) if db is not None else None)
    if resolved_compras_svc is not None:
        register_compras_tools(
            mcp,
            auth_service,
            resolved_compras_svc,
            session_store=session_store,
            enable_write_tools=enable_write_tools,
        )

    resolved_lealtad_svc = lealtad_service or (LealtadService(db) if db is not None else None)
    if resolved_lealtad_svc is not None:
        register_lealtad_tools(
            mcp,
            auth_service,
            resolved_lealtad_svc,
            session_store=session_store,
            enable_write_tools=enable_write_tools,
        )

    resolved_empresas_svc = empresas_service or (EmpresasService(db) if db is not None else None)
    if resolved_empresas_svc is not None:
        register_empresas_tools(
            mcp,
            auth_service,
            resolved_empresas_svc,
            session_store=session_store,
            enable_write_tools=enable_write_tools,
        )

    resolved_usuarios_svc = usuarios_service or (UsuariosService(db) if db is not None else None)
    if resolved_usuarios_svc is not None:
        register_usuarios_tools(
            mcp,
            auth_service,
            resolved_usuarios_svc,
            session_store=session_store,
            enable_write_tools=enable_write_tools,
        )

    resolved_consecutivos_svc = consecutivos_service or (
        ConsecutivosService(db) if db is not None else None
    )
    if resolved_consecutivos_svc is not None:
        register_consecutivos_tools(
            mcp,
            auth_service,
            resolved_consecutivos_svc,
            session_store=session_store,
            enable_write_tools=enable_write_tools,
        )

    @mcp.custom_route("/health", methods=["GET"])
    async def health(_request: Request) -> JSONResponse:
        if db is not None and hasattr(db, "ping"):
            ok = await anyio.to_thread.run_sync(db.ping)
            if not ok:
                return JSONResponse({"status": "db_down"}, status_code=503)
        return JSONResponse({"status": "ok"}, status_code=200)

    async def handle_login(request: Request) -> JSONResponse:
        try:
            body: Any = await request.json()
        except (json.JSONDecodeError, ValueError):
            return JSONResponse(
                status_code=400,
                content={
                    "error": {
                        "code": "validacion",
                        "message": "cuerpo JSON inválido",
                    }
                },
            )
        if not isinstance(body, dict):
            return JSONResponse(
                status_code=400,
                content={
                    "error": {
                        "code": "validacion",
                        "message": "el cuerpo de la solicitud debe ser un objeto JSON",
                    }
                },
            )

        raw_nit = body.get("identificador_fiscal")
        if raw_nit is not None and not isinstance(raw_nit, str):
            return JSONResponse(
                status_code=400,
                content={
                    "error": {
                        "code": "validacion",
                        "message": "identificador_fiscal debe ser una cadena de texto",
                    }
                },
            )

        req = LoginRequest(
            identificador=str(body.get("identificador") or ""),
            email=str(body.get("email") or ""),
            password=str(body.get("password") or ""),
            identificador_fiscal=raw_nit,
        )
        try:
            resp = await anyio.to_thread.run_sync(auth_service.login, req)
        except AppError as err:
            return JSONResponse(status_code=err.status, content=err.to_payload())
        except Exception:
            logger.exception("Error inesperado durante POST /auth/login")
            return JSONResponse(
                status_code=500,
                content={
                    "error": {
                        "code": "internal_error",
                        "message": "error interno del servidor",
                    }
                },
            )
        return JSONResponse(status_code=200, content=resp.to_dict())

    @mcp.custom_route("/auth/login", methods=["POST"])
    async def auth_login_route(request: Request) -> JSONResponse:
        return await handle_login(request)

    @mcp.custom_route("/api/v1/auth/login", methods=["POST"])
    async def auth_login_v1_route(request: Request) -> JSONResponse:
        return await handle_login(request)

    return mcp


def create_http_app(
    mcp: MCPServer,
    auth_service: AuthService,
    *,
    cors_origin: str = "http://localhost:4200,http://localhost:4300",
    host: str = "0.0.0.0",
    stateless_http: bool = False,
    json_response: bool = False,
) -> ASGIApp:
    """Construye la aplicación ASGI Streamable HTTP protegida con Bearer JWT y CORS."""
    base_app = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=stateless_http,
        json_response=json_response,
        host=host,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    return BearerAuthCORSMiddleware(
        base_app,
        auth_service=auth_service,
        allow_origins_raw=cors_origin,
    )


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Servidor MCP de Tesserak")
    parser.add_argument(
        "--transport",
        choices=("streamable-http", "stdio"),
        default=None,
        help="Transporte MCP a ejecutar (por defecto toma MCP_TRANSPORT del entorno).",
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Host de escucha en modo streamable-http (por defecto MCP_HOST).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Puerto de escucha en modo streamable-http (por defecto MCP_PORT).",
    )
    parser.add_argument(
        "--enable-write-tools",
        action="store_true",
        default=False,
        help=(
            "Habilita las herramientas de escritura (crear/actualizar/eliminar). "
            "Por defecto el servidor arranca en modo solo lectura (MCP_ENABLE_WRITE_TOOLS=false)."
        ),
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """Arranca el servidor MCP en modo Streamable HTTP o stdio."""
    args = _parse_args(argv)
    cfg = Config.load()

    transport = args.transport or cfg.mcp_transport
    host = args.host or cfg.mcp_host
    port = args.port or cfg.mcp_port
    enable_write_tools = bool(args.enable_write_tools or cfg.enable_write_tools)
    modo_label = "lectura y escritura" if enable_write_tools else "solo lectura"

    # En modo stdio los logs SIEMPRE deben ir a stderr para no corromper JSON-RPC en stdout
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    db = Database(
        cfg.database_url,
        min_size=cfg.db_pool_min_size,
        max_size=cfg.db_pool_max_size,
    )
    auth_service = AuthService(db=db, jwt_secret=cfg.jwt_secret)

    try:
        if transport == "stdio":
            session_store = SessionTokenStore(initial_token=cfg.mcp_access_token)
            mcp = create_mcp_server(
                auth_service,
                db=db,
                session_store=session_store,
                enable_write_tools=enable_write_tools,
            )
            logger.info("Iniciando Tesserak MCP en modo stdio (%s)", modo_label)
            mcp.run(transport="stdio")
        else:
            # En HTTP no se comparte SessionTokenStore global: cada request usa su Bearer JWT
            mcp = create_mcp_server(
                auth_service,
                db=db,
                session_store=None,
                enable_write_tools=enable_write_tools,
            )
            app = create_http_app(
                mcp,
                auth_service,
                cors_origin=cfg.mcp_cors_origin,
                host=host,
            )
            logger.info(
                "Iniciando Tesserak MCP en Streamable HTTP http://%s:%d/mcp (%s)",
                host,
                port,
                modo_label,
            )
            uvicorn.run(app, host=host, port=port)
    finally:
        db.close()


if __name__ == "__main__":
    main()
