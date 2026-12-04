from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from config.settings import get_settings
from routes import (
    auditoria_router,
    auth_router,
    health_router,
    inventario_router,
    precios_router,
    productos_router,
    terceros_router,
    ventas_router,
)
from schemas.errors import ErrorBody, ErrorDetail, ErrorResponse
from services.auditoria_service import install_audit_middleware
from services.exceptions import APIError

API_DESCRIPTION = """
API REST externa de **Tesserak** diseñada para integraciones seguras con sistemas de clientes
(ERP, e-commerce, CRM externos, automatizaciones y conectores propios).

---

## Flujo de Autenticación

La API utiliza autenticación basada en **credenciales de integración (`usuario` + `key`)**
para emitir un **Access Token JWT (`Bearer`)**:

1. **Obtén tus credenciales en Tesserak**:
   - `usuario`: tu `nombre_usuario` o `email` registrado en la plataforma.
   - `key`: clave única en formato **UUID v4** asignada al usuario (disponible en *Gestión de empresa*).
2. **Solicita un token** llamando a `POST /api/v1/auth/token`.
3. **Usa el token en tus peticiones** incluyendo la cabecera:
   ```http
   Authorization: Bearer <access_token>
   ```
4. **Prueba directamente en esta documentación**: haz clic en **Authorize** en la parte superior
   derecha, pega el `access_token` obtenido y ejecuta `GET /api/v1/auth/me` para comprobar tu sesión.

---

## Aislamiento Multi-Empresa (Multi-Tenant) y Autorización

El `empresa_id`, las `sucursal_ids` autorizadas y los `roles` se resuelven desde la base de datos
al emitir el token y quedan firmados dentro del JWT. Además, en cada petición protegida se verifica
en tiempo real que la empresa y el usuario continúen activos.

La autorización sigue exactamente las reglas de la API interna de Tesserak:
- **Unión aditiva de roles:** `ADMINISTRADOR`, `ADMINISTRADOR_SUCURSAL`, `GESTOR_VENTAS`, `ASESOR_COMERCIAL`, `GESTOR_COMPRAS` y `USUARIO`.
- **Alcance por sucursal (*fail-closed*):** `ADMINISTRADOR` opera sobre todas las sucursales activas de su empresa; los demás roles quedan restringidos a sus sucursales asignadas.
- **Módulos contratados:** las rutas de negocio pueden validar en tiempo real los módulos activos en `modulo_empresa`.
- **Introspección:** consulta `GET /api/v1/auth/permissions` para conocer la matriz de permisos efectivos del token actual.

---

## Formato Estándar de Errores

Todas las respuestas de error (`4xx` / `5xx`) siguen un sobre JSON uniforme:

```json
{
  "error": {
    "code": "codigo_de_error",
    "message": "Descripción legible para el integrador",
    "details": []
  }
}
```
"""

TAGS_METADATA = [
    {
        "name": "Autenticación",
        "description": (
            "Emisión y verificación de **Access Tokens JWT** mediante `usuario` y `key` (UUID v4). "
            "Todos los endpoints de negocio externos utilizan el token Bearer generado aquí."
        ),
    },
    {
        "name": "Ventas",
        "description": (
            "API canónica de ventas para integraciones propias (búsqueda por ID o SKU, "
            "resolución automática de clientes, idempotencia y descuento transaccional de inventario)."
        ),
    },
    {
        "name": "Integraciones E-Commerce",
        "description": (
            "Adaptadores nativos listos para recibir órdenes y webhooks de **Shopify** y **WooCommerce** "
            "sin necesidad de transformación intermedia."
        ),
    },
    {
        "name": "Productos",
        "description": (
            "Catálogo de productos y servicios por empresa, búsqueda por SKU, catálogos auxiliares "
            "y sincronización incremental (`updated_since`)."
        ),
    },
    {
        "name": "Inventario",
        "description": (
            "Consulta de stock por ubicación y por SKU, gestión de bodegas y registro transaccional "
            "de movimientos (`ENTRADA`, `SALIDA`, `TRASLADO`)."
        ),
    },
    {
        "name": "Listas de Precios",
        "description": (
            "Gestión de listas de precios y consulta de precios vigentes por SKU con escalas de volumen "
            "e impuesto incluido para sincronización con tiendas online y aplicaciones externas."
        ),
    },
    {
        "name": "Terceros",
        "description": (
            "Gestión de clientes, proveedores y demás terceros por empresa, búsqueda por identificación/email, "
            "sincronización incremental y control de roles (`CLIENTE` vs gestión completa)."
        ),
    },
    {
        "name": "Auditoría",
        "description": (
            "Consulta unificada de la tabla inmutable `auditoria_eventos` (exclusivo `ADMINISTRADOR`) "
            "para diferenciar cambios de `PLATAFORMA_WEB` vs. `API_EXTERNA`, `WEBHOOK_SHOPIFY` y `WEBHOOK_WOOCOMMERCE`."
        ),
    },
    {
        "name": "Sistema",
        "description": "Endpoints públicos de diagnóstico y verificación de disponibilidad del servicio.",
    },
]


def create_app() -> FastAPI:
    """Factory de la aplicación FastAPI (facilita pruebas y configuración por entorno)."""
    settings = get_settings()

    application = FastAPI(
        title=settings.app_name,
        summary="API externa de integración segura para clientes de Tesserak",
        description=API_DESCRIPTION,
        version=settings.app_version,
        openapi_tags=TAGS_METADATA,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        contact={
            "name": "Equipo de Integraciones Tesserak",
        },
        swagger_ui_parameters={
            "persistAuthorization": True,
            "displayRequestDuration": True,
            "docExpansion": "list",
            "filter": True,
            "tryItOutEnabled": True,
        },
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=settings.cors_origins_list != ["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.exception_handler(APIError)
    async def api_error_handler(_request: Request, exc: APIError) -> JSONResponse:
        body = ErrorResponse(
            error=ErrorBody(code=exc.code, message=exc.message, details=exc.details)
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=body.model_dump(mode="json"),
            headers=exc.headers,
        )

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        details = [
            ErrorDetail(
                field=".".join(str(part) for part in err.get("loc", ())),
                message=str(err.get("msg", "Valor inválido")),
            )
            for err in exc.errors()
        ]
        body = ErrorResponse(
            error=ErrorBody(
                code="validacion",
                message="Los datos enviados contienen errores de validación.",
                details=details,
            )
        )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=body.model_dump(mode="json"),
        )

    @application.exception_handler(SQLAlchemyError)
    async def sqlalchemy_error_handler(
        _request: Request, _exc: SQLAlchemyError
    ) -> JSONResponse:
        body = ErrorResponse(
            error=ErrorBody(
                code="base_datos_no_disponible",
                message="No fue posible completar la operación con la base de datos. Intenta nuevamente.",
                details=[],
            )
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=body.model_dump(mode="json"),
        )

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, _exc: Exception) -> JSONResponse:
        body = ErrorResponse(
            error=ErrorBody(
                code="error_interno",
                message="Ocurrió un error interno inesperado al procesar la solicitud.",
                details=[],
            )
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=body.model_dump(mode="json"),
        )

    application.include_router(health_router)
    application.include_router(auth_router)
    application.include_router(ventas_router)
    application.include_router(productos_router)
    application.include_router(inventario_router)
    application.include_router(precios_router)
    application.include_router(terceros_router)
    application.include_router(auditoria_router)

    install_audit_middleware(application)

    return application


app = create_app()
