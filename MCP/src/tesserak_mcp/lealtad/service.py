"""Fachada unificada del módulo de Lealtad del servidor MCP."""

from __future__ import annotations

from tesserak_mcp.auth.service import DatabaseProvider
from tesserak_mcp.lealtad.operacion_service import OperacionLealtadService
from tesserak_mcp.lealtad.programas_service import ProgramasLealtadService


class LealtadService:
    """Agrupa administración de planes/reglas y operación de miembros/cuentas."""

    def __init__(self, db: DatabaseProvider) -> None:
        self.programas = ProgramasLealtadService(db)
        self.operacion = OperacionLealtadService(db)
