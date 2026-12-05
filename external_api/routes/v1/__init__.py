"""Agrupador de rutas para la versión v1 (`/api/v1`) de Tesserak External API.

Para introducir una nueva versión mayor (ej. `v2`), basta con crear `routes/v2/`
con su propio `v2_router = APIRouter(prefix="/api/v2")` y montarlo en `main.py`
sin modificar los contratos de `v1`.
"""

from fastapi import APIRouter

from routes.auditoria import router as auditoria_router
from routes.auth import router as auth_router
from routes.inventario import router as inventario_router
from routes.precios import router as precios_router
from routes.productos import router as productos_router
from routes.terceros import router as terceros_router
from routes.ventas import router as ventas_router

v1_router = APIRouter(prefix="/api/v1")
v1_router.include_router(auth_router)
v1_router.include_router(ventas_router)
v1_router.include_router(productos_router)
v1_router.include_router(inventario_router)
v1_router.include_router(precios_router)
v1_router.include_router(terceros_router)
v1_router.include_router(auditoria_router)

__all__ = ["v1_router"]
