from datetime import UTC, datetime

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from config.db import check_database_connection, get_db
from config.settings import Settings, get_settings
from schemas.auth import HealthResponse
from services.versioning import (
    CURRENT_API_VERSION,
    DEPRECATED_VERSIONS,
    SUPPORTED_API_VERSIONS,
)

router = APIRouter(tags=["Sistema"])


@router.get(
    "/health",
    response_model=HealthResponse,
    status_code=status.HTTP_200_OK,
    summary="Estado del servicio y base de datos",
    description=(
        "Endpoint público de monitoreo (*healthcheck*) que verifica que la API Externa "
        "esté respondiendo correctamente y que exista conectividad activa con PostgreSQL."
    ),
    responses={
        status.HTTP_200_OK: {
            "description": "El servicio y la conexión a PostgreSQL están operativos.",
            "model": HealthResponse,
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "description": "La API está activa pero no logra conectarse a PostgreSQL.",
            "model": HealthResponse,
        },
    },
)
def health_check(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HealthResponse | JSONResponse:
    now = datetime.now(UTC)
    try:
        check_database_connection(db)
        return HealthResponse(
            status="ok",
            service=settings.app_name,
            version=settings.app_version,
            database="connected",
            timestamp=now,
        )
    except SQLAlchemyError:
        payload = HealthResponse(
            status="degraded",
            service=settings.app_name,
            version=settings.app_version,
            database="error",
            timestamp=now,
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=payload.model_dump(mode="json"),
        )


@router.get(
    "/api/versions",
    status_code=status.HTTP_200_OK,
    summary="Versiones soportadas de la API Externa",
    description=(
        "Devuelve la versión actual, las versiones activas soportadas y el estado de deprecación "
        "(RFC 8594) para que los integradores puedan planificar migraciones entre versiones mayores."
    ),
)
def list_api_versions(settings: Settings = Depends(get_settings)) -> dict:
    return {
        "service": settings.app_name,
        "current_version": CURRENT_API_VERSION,
        "supported_versions": list(SUPPORTED_API_VERSIONS),
        "deprecated_versions": DEPRECATED_VERSIONS,
        "base_paths": {v: f"/api/{v}" for v in SUPPORTED_API_VERSIONS},
        "docs_url": "/docs",
    }
