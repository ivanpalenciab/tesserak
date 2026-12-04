from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from schemas.ventas import NaturalezaJuridica, TipoIdentificacion


# =====================================================================
# Roles de Tercero (roles_tercero)
# =====================================================================


class CrearRolTerceroRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    codigo: str = Field(..., min_length=2, max_length=30)
    nombre_rol: str = Field(..., min_length=2, max_length=80)
    descripcion: str | None = Field(default=None, max_length=255)
    activo: bool = Field(default=True)


class ActualizarRolTerceroRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    codigo: str | None = Field(default=None, min_length=2, max_length=30)
    nombre_rol: str | None = Field(default=None, min_length=2, max_length=80)
    descripcion: str | None = Field(default=None, max_length=255)
    activo: bool | None = None


class RolTerceroResponse(BaseModel):
    id: int
    codigo: str
    nombre_rol: str
    descripcion: str | None = None
    activo: bool
    es_sistema: bool
    created_at: datetime | None = None
    updated_at: datetime | None = None


# =====================================================================
# Terceros (tercero_maestro)
# =====================================================================


class CrearTerceroRequest(BaseModel):
    """Crea un tercero (cliente, proveedor, empleado, etc.) en la empresa."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={
            "examples": [
                {
                    "tipo_identificacion": "CC",
                    "numero_identificacion": "1020304050",
                    "razon_social": "María Fernanda Rojas",
                    "naturaleza_juridica": "NATURAL",
                    "email": "maria.rojas@correo.com",
                    "telefono": "+57 3001234567",
                    "direccion": "Calle 100 # 15-20, Bogotá",
                    "rol_codigos": ["CLIENTE"],
                }
            ]
        },
    )

    tipo_identificacion: TipoIdentificacion = Field(...)
    numero_identificacion: str = Field(..., min_length=1, max_length=50)
    razon_social: str = Field(..., min_length=1, max_length=200)
    pais_id: int | None = Field(default=None, gt=0)
    naturaleza_juridica: NaturalezaJuridica = Field(default="NATURAL")
    email: str | None = Field(default=None, max_length=255)
    telefono: str | None = Field(default=None, max_length=50)
    direccion: str | None = Field(default=None, max_length=255)
    activo: bool = Field(default=True)
    rol_ids: list[int] | None = Field(
        default=None,
        min_length=1,
        description="IDs en `roles_tercero`. Opcional si se proporciona `rol_codigos`.",
    )
    rol_codigos: list[str] | None = Field(
        default=None,
        min_length=1,
        description="Códigos de rol (ej. `['CLIENTE']`, `['PROVEEDOR']`). Ideal para integraciones externas.",
    )

    @model_validator(mode="after")
    def validate_roles_provided(self) -> "CrearTerceroRequest":
        if not self.rol_ids and not self.rol_codigos:
            self.rol_codigos = ["CLIENTE"]
        return self


class ActualizarTerceroRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    tipo_identificacion: TipoIdentificacion | None = None
    numero_identificacion: str | None = Field(default=None, min_length=1, max_length=50)
    razon_social: str | None = Field(default=None, min_length=1, max_length=200)
    pais_id: int | None = Field(default=None, gt=0)
    limpiar_pais: bool = Field(default=False)
    naturaleza_juridica: NaturalezaJuridica | None = None
    email: str | None = Field(default=None, max_length=255)
    telefono: str | None = Field(default=None, max_length=50)
    direccion: str | None = Field(default=None, max_length=255)
    activo: bool | None = None
    rol_ids: list[int] | None = Field(default=None, min_length=1)
    rol_codigos: list[str] | None = Field(default=None, min_length=1)


class RolAsignadoResponse(BaseModel):
    tercero_rol_id: int
    rol_id: int
    codigo: str
    nombre_rol: str


class TerceroResponse(BaseModel):
    id: int
    empresa_id: int
    tipo_identificacion: str
    numero_identificacion: str
    razon_social: str
    pais_id: int | None = None
    naturaleza_juridica: str
    email: str | None = None
    telefono: str | None = None
    direccion: str | None = None
    activo: bool
    roles: list[RolAsignadoResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ListaTercerosResponse(BaseModel):
    data: list[TerceroResponse]
    page: int
    page_size: int
    total: int
