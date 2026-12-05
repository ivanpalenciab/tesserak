from routes.health import router as health_router
from routes.v1 import v1_router

__all__ = [
    "health_router",
    "v1_router",
]
