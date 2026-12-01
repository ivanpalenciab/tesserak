from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from config.settings import get_settings
from routes import auth_router, health_router
from schemas.errors import ErrorBody, ErrorDetail, ErrorResponse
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

## Aislamiento Multi-Empresa (Multi-Tenant)

El `empresa_id`, las `sucursal_ids` autorizadas y los `roles` se resuelven desde la base de datos
al emitir el token y quedan firmados dentro del JWT. Los endpoints protegidos siempre operan
acotados al alcance del usuario autenticado.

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

    return application


app = create_app()
