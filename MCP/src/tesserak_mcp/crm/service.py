"""Fachada unificada CRMService para el servidor MCP de Tesserak."""

from __future__ import annotations

from tesserak_mcp.auth.service import DatabaseProvider
from tesserak_mcp.crm.campanas_service import CRMCampanasService
from tesserak_mcp.crm.catalogos_service import CRMCatalogosService
from tesserak_mcp.crm.leads_service import CRMLeadsService
from tesserak_mcp.crm.oportunidades_service import CRMOportunidadesService
from tesserak_mcp.ventas.service import VentasService


class CRMService:
    """Agrupa catálogos/resumen, leads/actividades, oportunidades/cotizaciones y campañas."""

    def __init__(
        self,
        db: DatabaseProvider,
        ventas_service: VentasService | None = None,
    ) -> None:
        self.catalogos = CRMCatalogosService(db)
        self.leads = CRMLeadsService(db)
        self.oportunidades = CRMOportunidadesService(db, ventas_service=ventas_service)
        self.campanas = CRMCampanasService(db)
