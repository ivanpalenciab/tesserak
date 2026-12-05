"""Utilidades de versionado de la API Externa (URI `/api/v<n>/...` + cabeceras RFC 8594)."""

from __future__ import annotations

import re

CURRENT_API_VERSION = "v1"
SUPPORTED_API_VERSIONS: tuple[str, ...] = ("v1",)

# Registro opcional para versiones en retiro (RFC 8594):
# Ejemplo futuro: {"v1": {"deprecation": "true", "sunset": "Wed, 31 Dec 2027 23:59:59 GMT"}}
DEPRECATED_VERSIONS: dict[str, dict[str, str]] = {}

_API_VERSION_RE = re.compile(r"^/api/(v\d+)(?:/(.*))?$", re.IGNORECASE)


def extract_api_version(path: str) -> str | None:
    """Devuelve `'v1'`, `'v2'`, etc. si la ruta sigue `/api/v<n>/...`, o `None`."""
    match = _API_VERSION_RE.match(path)
    if not match:
        return None
    return match.group(1).lower()


def is_versioned_api_path(path: str) -> bool:
    """Indica si la ruta pertenece a una versión de la API (`/api/v<n>/...`)."""
    return extract_api_version(path) is not None


def strip_api_version_prefix(path: str) -> str:
    """Elimina `/api/v<n>` dejando la ruta relativa del recurso (ej. `/ventas/42`)."""
    match = _API_VERSION_RE.match(path)
    if not match:
        return path
    rest = match.group(2) or ""
    return f"/{rest}" if rest else "/"
