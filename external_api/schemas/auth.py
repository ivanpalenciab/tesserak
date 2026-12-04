from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

ROL_ADMINISTRADOR = "ADMINISTRADOR"
ROL_ADMIN_SUCURSAL = "ADMINISTRADOR_SUCURSAL"
ROL_GESTOR_VENTAS = "GESTOR_VENTAS"
ROL_ASESOR_COMERCIAL = "ASESOR_COMERCIAL"
ROL_GESTOR_COMPRAS = "GESTOR_COMPRAS"
ROL_USUARIO = "USUARIO"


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
                    "es_administrador": True,
                    "es_admin_sucursal": False,
                    "es_gestor_ventas": False,
                    "es_asesor_comercial": False,
                    "es_gestor_compras": False,
                    "modulos_activos": ["CRM", "VENTAS", "INVENTARIO", "LEALTAD"],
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
    es_administrador: bool = Field(
        default=False,
        description="Indica si el usuario posee el rol de sistema `ADMINISTRADOR`.",
    )
    es_admin_sucursal: bool = Field(
        default=False,
        description="Indica si el usuario posee el rol de sistema `ADMINISTRADOR_SUCURSAL`.",
    )
    es_gestor_ventas: bool = Field(
        default=False,
        description="Indica si el usuario posee el rol de sistema `GESTOR_VENTAS`.",
    )
    es_asesor_comercial: bool = Field(
        default=False,
        description="Indica si el usuario posee el rol de sistema `ASESOR_COMERCIAL`.",
    )
    es_gestor_compras: bool = Field(
        default=False,
        description="Indica si el usuario posee el rol de sistema `GESTOR_COMPRAS`.",
    )
    modulos_activos: list[str] = Field(
        default_factory=list,
        description="Códigos de módulos contratados y activos para la empresa al emitir el token.",
        examples=[["CRM", "VENTAS"]],
    )
    nombre_usuario: str = Field(..., description="Nombre de usuario.", examples=["admin.acme"])
    email: str = Field(..., description="Correo electrónico del usuario.", examples=["laura.gomez@acme.com"])
    scope: str = Field(..., description="Ámbito del token.", examples=["external_api"])
    issuer: str = Field(..., description="Emisor del token (`iss`).", examples=["tesserak-external-api"])
    issued_at: datetime = Field(..., description="Fecha y hora de emisión del token (UTC).")
    expires_at: datetime = Field(..., description="Fecha y hora de expiración del token (UTC).")

    # ------------------------------------------------------------------
    # Reglas de autorización (paridad con backend/internal/auth/jwt.go)
    # ------------------------------------------------------------------

    def has_role(self, codigo: str) -> bool:
        """Indica si el token contiene el código de rol indicado (sin distinguir mayúsculas)."""
        target = codigo.strip().upper()
        return any(r.strip().upper() == target for r in self.roles)

    @property
    def is_admin(self) -> bool:
        """Indica si el usuario posee el rol de sistema ADMINISTRADOR."""
        return self.es_administrador or self.has_role(ROL_ADMINISTRADOR)

    @property
    def is_admin_sucursal(self) -> bool:
        """Indica si el usuario posee el rol ADMINISTRADOR_SUCURSAL."""
        return self.es_admin_sucursal or self.has_role(ROL_ADMIN_SUCURSAL)

    @property
    def is_gestor_ventas(self) -> bool:
        """Indica si el usuario posee el rol GESTOR_VENTAS."""
        return self.es_gestor_ventas or self.has_role(ROL_GESTOR_VENTAS)

    @property
    def is_asesor_comercial(self) -> bool:
        """Indica si el usuario posee el rol ASESOR_COMERCIAL."""
        return self.es_asesor_comercial or self.has_role(ROL_ASESOR_COMERCIAL)

    @property
    def is_gestor_compras(self) -> bool:
        """Indica si el usuario posee el rol GESTOR_COMPRAS."""
        return self.es_gestor_compras or self.has_role(ROL_GESTOR_COMPRAS)

    @property
    def can_manage_users(self) -> bool:
        """Indica si puede administrar usuarios (ADMINISTRADOR o ADMINISTRADOR_SUCURSAL)."""
        return self.is_admin or self.is_admin_sucursal

    @property
    def has_full_operational_access(self) -> bool:
        """Acceso operativo completo (ADMINISTRADOR, ADMINISTRADOR_SUCURSAL, USUARIO o sin roles restringidos)."""
        if self.is_admin or self.is_admin_sucursal or self.has_role(ROL_USUARIO):
            return True
        return not (self.is_gestor_ventas or self.is_asesor_comercial or self.is_gestor_compras)

    @property
    def can_access_compras(self) -> bool:
        """Puede consultar, crear y modificar compras (unión aditiva)."""
        return self.has_full_operational_access or self.is_gestor_compras

    @property
    def can_delete_compras(self) -> bool:
        """Puede eliminar compras."""
        return self.has_full_operational_access

    @property
    def can_access_crm(self) -> bool:
        """Puede operar el módulo CRM (unión aditiva)."""
        return self.has_full_operational_access or self.is_asesor_comercial

    @property
    def can_access_ventas(self) -> bool:
        """Puede consultar, crear y modificar ventas (unión aditiva)."""
        return self.has_full_operational_access or self.is_gestor_ventas

    @property
    def can_delete_ventas(self) -> bool:
        """Puede eliminar ventas."""
        return self.has_full_operational_access

    @property
    def can_manage_terceros_full(self) -> bool:
        """Puede gestionar todos los roles de terceros y eliminar terceros."""
        return self.has_full_operational_access

    @property
    def can_manage_terceros_cliente(self) -> bool:
        """Puede crear/modificar terceros (al menos con el rol CLIENTE)."""
        return self.has_full_operational_access or self.is_gestor_ventas

    @property
    def is_only_terceros_cliente(self) -> bool:
        """Indica si en Terceros está limitado al rol CLIENTE."""
        return not self.can_manage_terceros_full and self.can_manage_terceros_cliente

    @property
    def can_manage_operacion(self) -> bool:
        """Puede escribir en Compras, Inventario, Productos, Precios y operación de Lealtad."""
        return self.has_full_operational_access

    @property
    def is_only_gestor_ventas(self) -> bool:
        """Restringido al rol GESTOR_VENTAS sin acceso operativo completo."""
        return self.is_gestor_ventas and not self.has_full_operational_access

    @property
    def is_only_asesor_comercial(self) -> bool:
        """Restringido al rol ASESOR_COMERCIAL sin privilegios de administración."""
        return self.is_asesor_comercial and not self.can_manage_users

    def has_sucursal(self, sucursal_id: int) -> bool:
        """Indica si el usuario tiene acceso a la sucursal indicada."""
        if sucursal_id <= 0:
            return False
        if self.is_admin:
            return True
        if sucursal_id in self.sucursal_ids:
            return True
        return self.sucursal_id is not None and self.sucursal_id > 0 and self.sucursal_id == sucursal_id

    def allowed_sucursal_ids(self) -> list[int] | None:
        """IDs de sucursales accesibles.

        - `None` para ADMINISTRADOR (acceso a todas las sucursales de su empresa).
        - Lista de IDs asignados para usuarios no administradores.
        - `[-1]` (fail-closed) si un usuario no administrador no tiene sucursales asignadas.
        """
        if self.is_admin:
            return None
        if self.sucursal_ids:
            return list(self.sucursal_ids)
        if self.sucursal_id is not None and self.sucursal_id > 0:
            return [self.sucursal_id]
        return [-1]


class AlcanceSucursales(BaseModel):
    """Alcance territorial (sucursales) autorizado para el token actual."""

    acceso_todas_sucursales: bool = Field(
        ...,
        description="Si es `true` (`ADMINISTRADOR`), el usuario puede operar sobre todas las sucursales activas de su empresa.",
    )
    sucursal_principal_id: int | None = Field(
        default=None,
        description="Sucursal principal o predeterminada del usuario.",
    )
    sucursal_ids_autorizadas: list[int] = Field(
        default_factory=list,
        description="IDs de sucursales activas autorizadas para el usuario.",
    )


class PermisosDetalle(BaseModel):
    """Matriz de capacidades efectivas calculadas a partir de los roles del usuario."""

    es_administrador: bool
    es_admin_sucursal: bool
    es_gestor_ventas: bool
    es_asesor_comercial: bool
    es_gestor_compras: bool
    puede_gestionar_usuarios: bool
    acceso_operativo_completo: bool
    puede_acceder_crm: bool
    puede_acceder_ventas: bool
    puede_eliminar_ventas: bool
    puede_acceder_compras: bool
    puede_eliminar_compras: bool
    puede_gestionar_terceros_completo: bool
    puede_gestionar_terceros_cliente: bool
    solo_terceros_cliente: bool
    puede_gestionar_operacion: bool
    puede_administrar_consecutivos: bool
    puede_administrar_lealtad: bool
    puede_administrar_sucursales: bool


class PermisosEfectivosResponse(BaseModel):
    """Resumen completo de la autorización efectiva del usuario autenticado."""

    usuario_id: int = Field(..., description="ID del usuario autenticado.", examples=[42])
    empresa_id: int = Field(..., description="ID de la empresa (tenant).", examples=[7])
    roles: list[str] = Field(
        default_factory=list,
        description="Códigos de roles de sistema activos del usuario.",
        examples=[["ADMINISTRADOR"]],
    )
    modulos_activos: list[str] = Field(
        default_factory=list,
        description="Módulos contratados y activos en tiempo real para la empresa.",
        examples=[["CRM", "VENTAS", "INVENTARIO", "LEALTAD"]],
    )
    sucursales: AlcanceSucursales = Field(
        ..., description="Alcance de sucursales autorizado para el usuario."
    )
    permisos: PermisosDetalle = Field(
        ..., description="Capacidades efectivas evaluadas con las reglas de negocio de Tesserak."
    )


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
