from pydantic import BaseModel, ConfigDict, Field


class ErrorDetail(BaseModel):
    """Detalle individual de un error de validación de campo."""

    field: str = Field(
        ...,
        description="Nombre o ruta del campo que falló la validación.",
        examples=["key"],
    )
    message: str = Field(
        ...,
        description="Descripción legible del problema de validación.",
        examples=["Input should be a valid UUID"],
    )


class ErrorBody(BaseModel):
    """Cuerpo estructurado de error siguiendo la convención de Tesserak."""

    code: str = Field(
        ...,
        description="Código máquina del error para manejo programático.",
        examples=["credenciales_invalidas"],
    )
    message: str = Field(
        ...,
        description="Mensaje descriptivo en español orientado al integrador.",
        examples=["El usuario o la key proporcionados no son válidos."],
    )
    details: list[ErrorDetail] = Field(
        default_factory=list,
        description="Lista opcional de errores de validación por campo.",
    )


class ErrorResponse(BaseModel):
    """Sobre estándar de respuesta de error para toda la External API."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "error": {
                        "code": "credenciales_invalidas",
                        "message": "El usuario o la key proporcionados no son válidos.",
                        "details": [],
                    }
                }
            ]
        }
    )

    error: ErrorBody = Field(..., description="Objeto con el código, mensaje y detalles del error.")
