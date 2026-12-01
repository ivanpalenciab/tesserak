from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TokenRequest(BaseModel):
    """Credenciales requeridas para solicitar un Access Token JWT en la API Externa."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={
            "examples": [
                {
                    "usuario": "admin.acme",
                    "key": "550e8400-e29b-41d4-a716-446655440000",
                }
            ]
        },
    )

    usuario: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description=(
            "Nombre de usuario (`nombre_usuario`) o correo electrónico (`email`) registrado "
            "en la tabla `usuarios` de Tesserak. No distingue entre mayúsculas y minúsculas."
        ),
        examples=["admin.acme"],
    )
    key: UUID = Field(
        ...,
        description=(
            "Clave única de integración (`usuarios.key`, formato UUID v4) asignada al usuario "
            "en Tesserak. Puede consultarse o regenerarse desde **Gestión de empresa**."
        ),
        examples=["550e8400-e29b-41d4-a716-446655440000"],
    )

    @field_validator("usuario")
    @classmethod
    def validate_usuario_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("El campo 'usuario' no puede estar vacío.")
        return value.strip()


class UsuarioTokenInfo(BaseModel):
    """Resumen del usuario autenticado y su alcance multi-empresa dentro de la API."""

    id: int = Field(..., description="Identificador interno del usuario en Tesserak.", examples=[42])
    empresa_id: int = Field(
        ...,
        description="Identificador de la empresa (tenant) a la que pertenece el usuario.",
        examples=[7],
    )
    empresa_nombre: str = Field(
        ...,
        description="Nombre legal de la empresa asociada al usuario.",
        examples=["ACME Comercial S.A.S."],
    )
    sucursal_id: int | None = Field(
        default=None,
        description="ID de la sucursal principal o predeterminada del usuario.",
        examples=[12],
    )
    sucursal_ids: list[int] = Field(
        default_factory=list,
        description=(
            "Lista de IDs de sucursales activas a las que el usuario tiene acceso. "
            "Si el usuario tiene rol `ADMINISTRADOR`, incluye todas las sucursales activas de su empresa."
        ),
        examples=[[12, 15]],
    )
    roles: list[str] = Field(
        default_factory=list,
        description="Códigos de roles de sistema asignados al usuario en `roles_sistema`.",
        examples=[["ADMINISTRADOR"]],
    )
    modulos_activos: list[str] = Field(
        default_factory=list,
        description="Códigos de módulos contratados y activos para la empresa.",
        examples=[["CRM", "VENTAS", "INVENTARIO", "LEALTAD"]],
    )
    nombre_usuario: str = Field(
        ..., description="Nombre de usuario único dentro de la empresa.", examples=["admin.acme"]
    )
    nombres: str = Field(..., description="Nombres del usuario.", examples=["Laura"])
    apellidos: str = Field(..., description="Apellidos del usuario.", examples=["Gómez"])
    email: str = Field(
        ..., description="Correo electrónico del usuario.", examples=["laura.gomez@acme.com"]
    )


class TokenResponse(BaseModel):
    """Respuesta exitosa con el Access Token JWT listo para consumir endpoints protegidos."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiI0MiIsImVtcHJlc2FfaWQiOjd9.signature",
                    "token_type": "Bearer",
                    "expires_in": 3600,
                    "expires_at": "2026-11-29T19:00:00+00:00",
                    "usuario": {
                        "id": 42,
                        "empresa_id": 7,
                        "empresa_nombre": "ACME Comercial S.A.S.",
                        "sucursal_id": 12,
                        "sucursal_ids": [12, 15],
                        "roles": ["ADMINISTRADOR"],
                        "modulos_activos": ["CRM", "VENTAS", "INVENTARIO", "LEALTAD"],
                        "nombre_usuario": "admin.acme",
                        "nombres": "Laura",
                        "apellidos": "Gómez",
                        "email": "laura.gomez@acme.com",
                    },
                }
            ]
        }
    )

    access_token: str = Field(
        ...,
        description=(
            "Token JWT firmado con HS256. Debe enviarse en el encabezado HTTP "
            "`Authorization: Bearer <access_token>` en todas las solicitudes protegidas."
        ),
    )
    token_type: str = Field(
        default="Bearer",
        description="Esquema de autorización a utilizar en la cabecera `Authorization`.",
        examples=["Bearer"],
    )
    expires_in: int = Field(
        ...,
        description="Tiempo de vigencia del token en segundos desde su emisión.",
        examples=[3600],
    )
    expires_at: datetime = Field(
        ...,
        description="Fecha y hora exacta de expiración del token en formato ISO-8601 (UTC).",
    )
    usuario: UsuarioTokenInfo = Field(
        ...,
        description="Información del usuario autenticado, su empresa, sucursales y roles.",
    )


class TokenClaimsResponse(BaseModel):
    """Información decodificada y validada del JWT activo en la petición actual."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "usuario_id": 42,
                    "empresa_id": 7,
                    "sucursal_id": 12,
                    "sucursal_ids": [12, 15],
                    "roles": ["ADMINISTRADOR"],
                    "nombre_usuario": "admin.acme",
                    "email": "laura.gomez@acme.com",
                    "scope": "external_api",
                    "issuer": "tesserak-external-api",
                    "issued_at": "2026-11-29T18:00:00+00:00",
                    "expires_at": "2026-11-29T19:00:00+00:00",
                }
            ]
        }
    )

    usuario_id: int = Field(..., description="ID del usuario autenticado.", examples=[42])
    empresa_id: int = Field(..., description="ID de la empresa (tenant).", examples=[7])
    sucursal_id: int | None = Field(
        default=None, description="ID de la sucursal principal del usuario.", examples=[12]
    )
    sucursal_ids: list[int] = Field(
        default_factory=list,
        description="IDs de las sucursales autorizadas para el token.",
        examples=[[12, 15]],
    )
    roles: list[str] = Field(
        default_factory=list,
        description="Roles de sistema contenidos en el token.",
        examples=[["ADMINISTRADOR"]],
    )
    nombre_usuario: str = Field(..., description="Nombre de usuario.", examples=["admin.acme"])
    email: str = Field(..., description="Correo electrónico del usuario.", examples=["laura.gomez@acme.com"])
    scope: str = Field(..., description="Ámbito del token.", examples=["external_api"])
    issuer: str = Field(..., description="Emisor del token (`iss`).", examples=["tesserak-external-api"])
    issued_at: datetime = Field(..., description="Fecha y hora de emisión del token (UTC).")
    expires_at: datetime = Field(..., description="Fecha y hora de expiración del token (UTC).")


class HealthResponse(BaseModel):
    """Estado operativo del servicio y de la conexión con PostgreSQL."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "status": "ok",
                    "service": "Tesserak External API",
                    "version": "1.0.0",
                    "database": "connected",
                    "timestamp": "2026-11-29T18:00:00+00:00",
                }
            ]
        }
    )

    status: str = Field(..., description="Estado general del servicio (`ok` o `degraded`).", examples=["ok"])
    service: str = Field(..., description="Nombre del servicio.", examples=["Tesserak External API"])
    version: str = Field(..., description="Versión desplegada de la API.", examples=["1.0.0"])
    database: str = Field(
        ..., description="Estado de conectividad con PostgreSQL (`connected` o `error`).", examples=["connected"]
    )
    timestamp: datetime = Field(..., description="Marca de tiempo UTC de la verificación.")
