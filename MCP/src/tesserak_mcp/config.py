"""Carga de configuración desde variables de entorno y archivos .env locales."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

DEFAULT_JWT_SECRET = "tesserak-dev-secret-cambiar-en-produccion"
DEFAULT_CORS_ORIGIN = "http://localhost:4200,http://localhost:4300"


@dataclass(frozen=True)
class Config:
    """Configuración del servidor MCP de Tesserak."""

    database_url: str
    jwt_secret: str = DEFAULT_JWT_SECRET
    mcp_transport: str = "streamable-http"
    mcp_host: str = "0.0.0.0"
    mcp_port: int = 8090
    mcp_cors_origin: str = DEFAULT_CORS_ORIGIN
    mcp_access_token: str | None = None
    enable_write_tools: bool = False
    db_pool_min_size: int = 1
    db_pool_max_size: int = 10

    @classmethod
    def load(cls, env_paths: tuple[Path, ...] | None = None) -> Config:
        """Carga .env sin sobrescribir variables ya definidas en el entorno."""
        if env_paths is None:
            mcp_root = Path(__file__).resolve().parents[2]
            repo_root = mcp_root.parent
            candidates = (
                Path.cwd() / ".env",
                mcp_root / ".env",
                repo_root / "backend" / ".env",
            )
        else:
            candidates = env_paths

        for path in candidates:
            if path.is_file():
                # override=False garantiza prioridad de variables de entorno existentes
                load_dotenv(dotenv_path=path, override=False)

        database_url = os.getenv("DATABASE_URL", "").strip()
        if not database_url:
            raise ValueError(
                "la variable de entorno DATABASE_URL es obligatoria "
                "(ej: postgres://tesserak:tesserak@localhost:5432/tesserak?sslmode=disable)"
            )

        jwt_secret = _get_env("JWT_SECRET", DEFAULT_JWT_SECRET)
        transport = _get_env("MCP_TRANSPORT", "streamable-http").lower()
        if transport not in ("streamable-http", "stdio"):
            raise ValueError(
                f"MCP_TRANSPORT inválido: {transport!r}. Valores permitidos: 'streamable-http', 'stdio'"
            )

        access_token = os.getenv("MCP_ACCESS_TOKEN", "").strip() or None
        enable_write = _get_env("MCP_ENABLE_WRITE_TOOLS", "false").lower() in {
            "1",
            "true",
            "yes",
            "si",
            "sí",
            "on",
        }

        return cls(
            database_url=database_url,
            jwt_secret=jwt_secret,
            mcp_transport=transport,
            mcp_host=_get_env("MCP_HOST", "0.0.0.0"),
            mcp_port=int(_get_env("MCP_PORT", "8090")),
            mcp_cors_origin=_get_env("MCP_CORS_ORIGIN", DEFAULT_CORS_ORIGIN),
            mcp_access_token=access_token,
            enable_write_tools=enable_write,
            db_pool_min_size=int(_get_env("DB_POOL_MIN_SIZE", "1")),
            db_pool_max_size=int(_get_env("DB_POOL_MAX_SIZE", "10")),
        )


def _get_env(key: str, default: str) -> str:
    value = os.getenv(key)
    if value is not None and value.strip() != "":
        return value.strip()
    return default
