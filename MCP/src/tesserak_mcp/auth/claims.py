"""Claims JWT y reglas de autorización RBAC/sucursales equivalentes a backend/internal/auth/jwt.go."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Códigos de roles de sistema (idénticos a backend/internal/auth/jwt.go)
ROL_ADMINISTRADOR = "ADMINISTRADOR"
ROL_ADMIN_SUCURSAL = "ADMINISTRADOR_SUCURSAL"
ROL_GESTOR_VENTAS = "GESTOR_VENTAS"
ROL_ASESOR_COMERCIAL = "ASESOR_COMERCIAL"
ROL_GESTOR_COMPRAS = "GESTOR_COMPRAS"
ROL_USUARIO = "USUARIO"


@dataclass
class Claims:
    """Información firmada dentro del JWT de Tesserak."""

    sub: int
    empresa_id: int
    sucursal_id: int = 0
    sucursal_ids: list[int] = field(default_factory=list)
    roles: list[str] = field(default_factory=list)
    es_administrador: bool = False
    es_admin_sucursal: bool = False
    es_gestor_ventas: bool = False
    es_asesor_comercial: bool = False
    es_gestor_compras: bool = False
    email: str = ""
    iat: int = 0
    exp: int = 0

    def has_role(self, codigo: str) -> bool:
        """Indica si el token contiene el código de rol indicado (case-insensitive)."""
        target = codigo.casefold()
        return any(r.casefold() == target for r in self.roles)

    def is_admin(self) -> bool:
        """Indica si el token autenticado posee el rol de sistema ADMINISTRADOR."""
        return self.es_administrador or self.has_role(ROL_ADMINISTRADOR)

    def is_admin_sucursal(self) -> bool:
        """Indica si el token posee el rol ADMINISTRADOR_SUCURSAL."""
        return self.es_admin_sucursal or self.has_role(ROL_ADMIN_SUCURSAL)

    def can_manage_users(self) -> bool:
        """Indica si el usuario puede administrar usuarios (ADMINISTRADOR o ADMINISTRADOR_SUCURSAL)."""
        return self.is_admin() or self.is_admin_sucursal()

    def is_gestor_ventas(self) -> bool:
        """Indica si el token posee el rol GESTOR_VENTAS."""
        return self.es_gestor_ventas or self.has_role(ROL_GESTOR_VENTAS)

    def is_asesor_comercial(self) -> bool:
        """Indica si el token posee el rol ASESOR_COMERCIAL."""
        return self.es_asesor_comercial or self.has_role(ROL_ASESOR_COMERCIAL)

    def is_gestor_compras(self) -> bool:
        """Indica si el token posee el rol GESTOR_COMPRAS."""
        return self.es_gestor_compras or self.has_role(ROL_GESTOR_COMPRAS)

    def has_full_operational_access(self) -> bool:
        """Indica si el usuario tiene acceso operativo completo.

        ADMINISTRADOR, ADMINISTRADOR_SUCURSAL, USUARIO estándar o token sin roles restringidos.
        """
        if self.is_admin() or self.is_admin_sucursal() or self.has_role(ROL_USUARIO):
            return True
        return (
            not self.is_gestor_ventas()
            and not self.is_asesor_comercial()
            and not self.is_gestor_compras()
        )

    def can_access_compras(self) -> bool:
        """Indica si el usuario puede consultar, crear y modificar compras."""
        return self.has_full_operational_access() or self.is_gestor_compras()

    def can_delete_compras(self) -> bool:
        """Indica si el usuario puede eliminar compras."""
        return self.has_full_operational_access()

    def can_access_crm(self) -> bool:
        """Indica si el usuario puede operar el módulo CRM (unión aditiva de roles)."""
        return self.has_full_operational_access() or self.is_asesor_comercial()

    def can_access_ventas(self) -> bool:
        """Indica si el usuario puede consultar, crear y modificar ventas."""
        return self.has_full_operational_access() or self.is_gestor_ventas()

    def can_delete_ventas(self) -> bool:
        """Indica si el usuario puede eliminar ventas."""
        return self.has_full_operational_access()

    def can_manage_terceros_full(self) -> bool:
        """Indica si el usuario puede gestionar todos los roles de terceros y eliminar."""
        return self.has_full_operational_access()

    def can_manage_terceros_cliente(self) -> bool:
        """Indica si el usuario puede crear/modificar terceros (al menos como CLIENTE)."""
        return self.has_full_operational_access() or self.is_gestor_ventas()

    def is_only_terceros_cliente(self) -> bool:
        """Indica si el usuario en Terceros está limitado al rol CLIENTE."""
        return not self.can_manage_terceros_full() and self.can_manage_terceros_cliente()

    def can_manage_operacion(self) -> bool:
        """Indica si el usuario puede escribir en Compras, Inventario, Productos y Precios."""
        return self.has_full_operational_access()

    def is_only_gestor_ventas(self) -> bool:
        """Indica si el usuario está restringido al rol GESTOR_VENTAS."""
        return self.is_gestor_ventas() and not self.has_full_operational_access()

    def is_only_asesor_comercial(self) -> bool:
        """Indica si el usuario está restringido al rol ASESOR_COMERCIAL (sin gestión de usuarios)."""
        return self.is_asesor_comercial() and not self.can_manage_users()

    def has_sucursal(self, sucursal_id: int) -> bool:
        """Indica si el usuario autenticado tiene acceso a la sucursal indicada."""
        if sucursal_id <= 0:
            return False
        if self.is_admin():
            return True
        if sucursal_id in self.sucursal_ids:
            return True
        return self.sucursal_id > 0 and self.sucursal_id == sucursal_id

    def allowed_sucursal_ids(self) -> list[int] | None:
        """Devuelve los IDs de sucursales a los que el usuario tiene acceso.

        - None para ADMINISTRADOR (acceso a todas las sucursales de la empresa).
        - Lista de IDs asignados para usuarios no administradores.
        - [-1] fail-closed si un no administrador no tiene ninguna sucursal asignada.
        """
        if self.is_admin():
            return None
        if self.sucursal_ids:
            return list(self.sucursal_ids)
        if self.sucursal_id > 0:
            return [self.sucursal_id]
        return [-1]

    def to_jwt_payload(self) -> dict[str, Any]:
        """Serializa los claims con el mismo esquema JSON (y omitempty) que Go."""
        payload: dict[str, Any] = {
            "sub": self.sub,
            "empresa_id": self.empresa_id,
            "sucursal_id": self.sucursal_id,
        }
        if self.sucursal_ids:
            payload["sucursal_ids"] = list(self.sucursal_ids)
        if self.roles:
            payload["roles"] = list(self.roles)
        if self.es_administrador:
            payload["es_administrador"] = True
        if self.es_admin_sucursal:
            payload["es_admin_sucursal"] = True
        if self.es_gestor_ventas:
            payload["es_gestor_ventas"] = True
        if self.es_asesor_comercial:
            payload["es_asesor_comercial"] = True
        if self.es_gestor_compras:
            payload["es_gestor_compras"] = True
        payload["email"] = self.email
        payload["iat"] = self.iat
        payload["exp"] = self.exp
        return payload

    @classmethod
    def from_jwt_payload(cls, data: dict[str, Any]) -> Claims:
        """Deserializa un payload JSON de JWT (generado por Go o Python) a Claims."""
        if not isinstance(data, dict):
            raise ValueError("payload de JWT debe ser un objeto JSON")

        raw_sucursales = data.get("sucursal_ids") or []
        raw_roles = data.get("roles") or []
        if not isinstance(raw_sucursales, list) or not isinstance(raw_roles, list):
            raise ValueError("sucursal_ids y roles deben ser listas")

        return cls(
            sub=int(data.get("sub", 0)),
            empresa_id=int(data.get("empresa_id", 0)),
            sucursal_id=int(data.get("sucursal_id", 0)),
            sucursal_ids=[int(x) for x in raw_sucursales],
            roles=[str(r) for r in raw_roles],
            es_administrador=bool(data.get("es_administrador", False)),
            es_admin_sucursal=bool(data.get("es_admin_sucursal", False)),
            es_gestor_ventas=bool(data.get("es_gestor_ventas", False)),
            es_asesor_comercial=bool(data.get("es_asesor_comercial", False)),
            es_gestor_compras=bool(data.get("es_gestor_compras", False)),
            email=str(data.get("email", "")),
            iat=int(data.get("iat", 0)),
            exp=int(data.get("exp", 0)),
        )
