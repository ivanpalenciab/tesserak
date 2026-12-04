from routes.auditoria import router as auditoria_router
from routes.auth import router as auth_router
from routes.health import router as health_router
from routes.inventario import router as inventario_router
from routes.precios import router as precios_router
from routes.productos import router as productos_router
from routes.terceros import router as terceros_router
from routes.ventas import router as ventas_router

__all__ = [
    "auditoria_router",
    "auth_router",
    "health_router",
    "ventas_router",
    "productos_router",
    "inventario_router",
    "precios_router",
    "terceros_router",
]
