"""Servicio de autenticación con paridad completa respecto a backend/internal/auth/service.go."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

import bcrypt

from tesserak_mcp.auth.claims import (
    ROL_ADMIN_SUCURSAL,
    ROL_ADMINISTRADOR,
    ROL_ASESOR_COMERCIAL,
    ROL_GESTOR_COMPRAS,
    ROL_GESTOR_VENTAS,
    Claims,
)
from tesserak_mcp.auth.jwt_codec import (
    TokenExpiredError,
    TokenInvalidError,
    sign_hs256,
    verify_hs256,
)
from tesserak_mcp.errors import (
    ERR_CREDENCIALES_INVALIDAS,
    ERR_EMPRESA_INACTIVA,
    ERR_EMPRESA_REQUERIDA,
    ERR_IDENTIFICADOR_FISCAL_LARGO,
    ERR_IDENTIFICADOR_LARGO,
    ERR_IDENTIFICADOR_VACIO,
    ERR_NO_AUTENTICADO,
    ERR_PASSWORD_INVALIDA,
    ERR_USUARIO_INACTIVO,
)

TOKEN_TTL_SECONDS = 12 * 3600  # 12 horas (idéntico a backend/internal/auth/service.go)


class DatabaseProvider(Protocol):
    """Protocolo mínimo de acceso a BD para facilitar pruebas unitarias y desacoplamiento."""

    def connection(self) -> Any: ...


@dataclass
class LoginRequest:
    """Solicitud de inicio de sesión (acepta identificador o email por retrocompatibilidad)."""

    identificador: str = ""
    password: str = ""
    identificador_fiscal: str | None = None
    email: str = ""


@dataclass
class UsuarioAutenticado:
    """Información del usuario autenticado (esquema JSON idéntico al backend Go)."""

    id: int
    key: str
    empresa_id: int
    sucursal_id: int
    sucursal_ids: list[int]
    roles: list[str]
    es_administrador: bool
    es_admin_sucursal: bool
    es_gestor_ventas: bool
    es_asesor_comercial: bool
    es_gestor_compras: bool
    nombre_usuario: str
    nombres: str
    apellidos: str
    email: str
    modulos_activos: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if not data["modulos_activos"]:
            data.pop("modulos_activos", None)
        return data


@dataclass
class LoginResponse:
    """Respuesta de autenticación (esquema JSON idéntico a POST /api/v1/auth/login)."""

    access_token: str
    token_type: str
    expires_in: int
    usuario: UsuarioAutenticado

    def to_dict(self) -> dict[str, Any]:
        return {
            "access_token": self.access_token,
            "token_type": self.token_type,
            "expires_in": self.expires_in,
            "usuario": self.usuario.to_dict(),
        }


class AuthService:
    """Implementa login, emisión/verificación JWT HS256 y validación en tiempo real en PostgreSQL."""

    def __init__(self, db: DatabaseProvider | None, jwt_secret: str) -> None:
        self._db = db
        self._jwt_secret = jwt_secret

    @property
    def jwt_secret(self) -> str:
        return self._jwt_secret

    def login(self, req: LoginRequest) -> LoginResponse:
        """Autentica un usuario de empresa aplicando exactamente las reglas del backend Go."""
        identificador = (req.identificador or "").strip().lower()
        if not identificador:
            identificador = (req.email or "").strip().lower()
        if not identificador:
            raise ERR_IDENTIFICADOR_VACIO
        if len(identificador) > 255:
            raise ERR_IDENTIFICADOR_LARGO

        if not req.password or len(req.password) > 72:
            raise ERR_PASSWORD_INVALIDA
        password_bytes = req.password.encode("utf-8")
        if len(password_bytes) > 72:
            raise ERR_PASSWORD_INVALIDA

        nit: str | None = None
        if req.identificador_fiscal is not None:
            cleaned_nit = req.identificador_fiscal.strip()
            if len(cleaned_nit) > 50:
                raise ERR_IDENTIFICADOR_FISCAL_LARGO
            if cleaned_nit:
                nit = cleaned_nit

        if self._db is None:
            raise RuntimeError("AuthService requiere una conexión a base de datos para login")

        with self._db.connection() as conn:
            with conn.cursor() as cur:
                # 1. Buscar usuario por email o nombre_usuario (case-insensitive, soft-delete)
                if nit is not None:
                    cur.execute(
                        """
                        SELECT u.id, u.key::text AS key, u.empresa_id, u.nombre_usuario,
                               u.nombres, u.apellidos, u.email, u.password_hash, u.activo
                        FROM usuarios u
                        JOIN empresas e ON e.id = u.empresa_id AND e.deleted_at IS NULL
                        WHERE u.deleted_at IS NULL
                          AND (lower(u.email) = %s OR lower(u.nombre_usuario) = %s)
                          AND e.identificador_fiscal = %s
                        LIMIT 2
                        """,
                        (identificador, identificador, nit),
                    )
                else:
                    cur.execute(
                        """
                        SELECT u.id, u.key::text AS key, u.empresa_id, u.nombre_usuario,
                               u.nombres, u.apellidos, u.email, u.password_hash, u.activo
                        FROM usuarios u
                        WHERE u.deleted_at IS NULL
                          AND (lower(u.email) = %s OR lower(u.nombre_usuario) = %s)
                        LIMIT 2
                        """,
                        (identificador, identificador),
                    )
                encontrados = cur.fetchall()

                if not encontrados:
                    raise ERR_CREDENCIALES_INVALIDAS
                if len(encontrados) > 1:
                    raise ERR_EMPRESA_REQUERIDA

                u = encontrados[0]

                # 2. Verificar contraseña con bcrypt
                stored_hash = str(u["password_hash"] or "")
                if not _verify_bcrypt(password_bytes, stored_hash):
                    raise ERR_CREDENCIALES_INVALIDAS

                # 3. Validar que el usuario esté activo
                if not u["activo"]:
                    raise ERR_USUARIO_INACTIVO

                # 4. Validar que la empresa esté activa y no eliminada
                cur.execute(
                    """
                    SELECT activo
                    FROM empresas
                    WHERE id = %s AND deleted_at IS NULL
                    LIMIT 1
                    """,
                    (u["empresa_id"],),
                )
                emp = cur.fetchone()
                if not emp or not emp["activo"]:
                    raise ERR_EMPRESA_INACTIVA

                # 5. Consultar roles de sistema activos asignados al usuario
                cur.execute(
                    """
                    SELECT rs.codigo
                    FROM usuario_roles ur
                    JOIN roles_sistema rs ON rs.id = ur.rol_id AND rs.activo = TRUE
                    WHERE ur.usuario_id = %s
                    ORDER BY rs.id ASC
                    """,
                    (u["id"],),
                )
                roles = [str(row["codigo"]) for row in cur.fetchall()]

                es_admin = any(r.casefold() == ROL_ADMINISTRADOR.casefold() for r in roles)
                es_admin_sucursal = any(r.casefold() == ROL_ADMIN_SUCURSAL.casefold() for r in roles)
                es_gestor_ventas = any(r.casefold() == ROL_GESTOR_VENTAS.casefold() for r in roles)
                es_asesor_comercial = any(
                    r.casefold() == ROL_ASESOR_COMERCIAL.casefold() for r in roles
                )
                es_gestor_compras = any(r.casefold() == ROL_GESTOR_COMPRAS.casefold() for r in roles)

                # 6. Resolver sucursales accesibles:
                #    - ADMINISTRADOR: todas las sucursales activas de su empresa
                #    - Otros roles: solo las sucursales activas asignadas en usuario_sucursales
                if es_admin:
                    cur.execute(
                        """
                        SELECT s.id
                        FROM sucursales s
                        LEFT JOIN usuario_sucursales us
                          ON us.sucursal_id = s.id AND us.usuario_id = %s
                        WHERE s.empresa_id = %s AND s.activo = TRUE AND s.deleted_at IS NULL
                        ORDER BY COALESCE(us.es_principal, FALSE) DESC, s.id ASC
                        """,
                        (u["id"], u["empresa_id"]),
                    )
                else:
                    cur.execute(
                        """
                        SELECT us.sucursal_id AS id
                        FROM usuario_sucursales us
                        JOIN sucursales s
                          ON s.id = us.sucursal_id AND s.activo = TRUE AND s.deleted_at IS NULL
                        WHERE us.usuario_id = %s
                        ORDER BY us.es_principal DESC, us.sucursal_id ASC
                        """,
                        (u["id"],),
                    )
                sucursal_ids = [int(row["id"]) for row in cur.fetchall()]
                sucursal_principal = sucursal_ids[0] if sucursal_ids else 0

                # 7. Actualizar ultimo_login_at (best-effort como en Go)
                now = datetime.now(timezone.utc)
                try:
                    cur.execute(
                        "UPDATE usuarios SET ultimo_login_at = %s WHERE id = %s",
                        (now, u["id"]),
                    )
                    conn.commit()
                except Exception:
                    try:
                        conn.rollback()
                    except Exception:
                        pass

                # 8. Consultar módulos activos contratados por la empresa
                modulos_activos: list[str] = []
                try:
                    cur.execute(
                        """
                        SELECT m.codigo
                        FROM modulo_empresa me
                        JOIN modulos m ON m.id = me.modulo_id AND m.activo = TRUE
                        WHERE me.empresa_id = %s AND me.activo = TRUE
                        ORDER BY m.orden ASC, m.id ASC
                        """,
                        (u["empresa_id"],),
                    )
                    modulos_activos = [str(row["codigo"]) for row in cur.fetchall()]
                except Exception:
                    modulos_activos = []

        iat = int(now.timestamp())
        exp = int((now + timedelta(seconds=TOKEN_TTL_SECONDS)).timestamp())

        claims = Claims(
            sub=int(u["id"]),
            empresa_id=int(u["empresa_id"]),
            sucursal_id=sucursal_principal,
            sucursal_ids=sucursal_ids,
            roles=roles,
            es_administrador=es_admin,
            es_admin_sucursal=es_admin_sucursal,
            es_gestor_ventas=es_gestor_ventas,
            es_asesor_comercial=es_asesor_comercial,
            es_gestor_compras=es_gestor_compras,
            email=str(u["email"]),
            iat=iat,
            exp=exp,
        )
        token = sign_hs256(claims, self._jwt_secret)

        usuario = UsuarioAutenticado(
            id=int(u["id"]),
            key=str(u["key"] or ""),
            empresa_id=int(u["empresa_id"]),
            sucursal_id=sucursal_principal,
            sucursal_ids=sucursal_ids,
            roles=roles,
            es_administrador=es_admin,
            es_admin_sucursal=es_admin_sucursal,
            es_gestor_ventas=es_gestor_ventas,
            es_asesor_comercial=es_asesor_comercial,
            es_gestor_compras=es_gestor_compras,
            nombre_usuario=str(u["nombre_usuario"]),
            nombres=str(u["nombres"]),
            apellidos=str(u["apellidos"]),
            email=str(u["email"]),
            modulos_activos=modulos_activos,
        )
        return LoginResponse(
            access_token=token,
            token_type="Bearer",
            expires_in=TOKEN_TTL_SECONDS,
            usuario=usuario,
        )

    def validate_active_session(self, claims: Claims) -> None:
        """Valida en tiempo real en BD que empresa y usuario sigan activos y no eliminados."""
        if self._db is None:
            return

        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT e.activo AS empresa_activa, u.activo AS usuario_activo
                    FROM empresas e
                    JOIN usuarios u ON u.empresa_id = e.id
                    WHERE e.id = %s AND e.deleted_at IS NULL
                      AND u.id = %s AND u.deleted_at IS NULL
                    LIMIT 1
                    """,
                    (claims.empresa_id, claims.sub),
                )
                estado = cur.fetchone()

        if not estado or not estado["empresa_activa"]:
            raise ERR_EMPRESA_INACTIVA
        if not estado["usuario_activo"]:
            raise ERR_USUARIO_INACTIVO

    def authenticate_token(self, token: str) -> Claims:
        """Verifica firma/expiración del JWT y valida en BD que la sesión siga activa."""
        cleaned = (token or "").strip()
        if not cleaned:
            raise ERR_NO_AUTENTICADO

        try:
            claims = verify_hs256(cleaned, self._jwt_secret)
        except (TokenInvalidError, TokenExpiredError) as exc:
            raise ERR_NO_AUTENTICADO from exc

        if claims.empresa_id <= 0 or claims.sub <= 0:
            raise ERR_NO_AUTENTICADO

        self.validate_active_session(claims)
        return claims

    def authenticate_authorization_header(self, header_value: str | None) -> Claims:
        """Extrae y autentica un header HTTP `Authorization: Bearer <jwt>`."""
        header = (header_value or "").strip()
        if not header.lower().startswith("bearer "):
            raise ERR_NO_AUTENTICADO
        token = header[7:].strip()
        if not token:
            raise ERR_NO_AUTENTICADO
        return self.authenticate_token(token)

    def get_active_modules(self, empresa_id: int) -> list[str]:
        """Consulta los módulos activos contratados por la empresa en modulo_empresa."""
        if self._db is None:
            return []
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT m.codigo
                    FROM modulo_empresa me
                    JOIN modulos m ON m.id = me.modulo_id AND m.activo = TRUE
                    WHERE me.empresa_id = %s AND me.activo = TRUE
                    ORDER BY m.orden ASC, m.id ASC
                    """,
                    (empresa_id,),
                )
                return [str(row["codigo"]) for row in cur.fetchall()]

    def get_user_summary(self, claims: Claims) -> dict[str, Any]:
        """Devuelve el perfil actualizado y capacidades RBAC del usuario autenticado."""
        base: dict[str, Any] = {
            "id": claims.sub,
            "empresa_id": claims.empresa_id,
            "sucursal_id": claims.sucursal_id,
            "sucursal_ids": claims.sucursal_ids,
            "allowed_sucursal_ids": claims.allowed_sucursal_ids(),
            "roles": claims.roles,
            "email": claims.email,
            "permisos": {
                "es_administrador": claims.is_admin(),
                "es_admin_sucursal": claims.is_admin_sucursal(),
                "can_manage_users": claims.can_manage_users(),
                "has_full_operational_access": claims.has_full_operational_access(),
                "can_access_compras": claims.can_access_compras(),
                "can_delete_compras": claims.can_delete_compras(),
                "can_access_crm": claims.can_access_crm(),
                "can_access_ventas": claims.can_access_ventas(),
                "can_delete_ventas": claims.can_delete_ventas(),
                "can_manage_terceros_full": claims.can_manage_terceros_full(),
                "can_manage_terceros_cliente": claims.can_manage_terceros_cliente(),
                "can_manage_operacion": claims.can_manage_operacion(),
            },
        }
        if self._db is not None:
            with self._db.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT u.key::text AS key, u.nombre_usuario, u.nombres, u.apellidos,
                               e.razon_social AS empresa_razon_social,
                               e.identificador_fiscal AS empresa_identificador_fiscal
                        FROM usuarios u
                        JOIN empresas e ON e.id = u.empresa_id
                        WHERE u.id = %s AND u.empresa_id = %s
                          AND u.deleted_at IS NULL AND e.deleted_at IS NULL
                        LIMIT 1
                        """,
                        (claims.sub, claims.empresa_id),
                    )
                    row = cur.fetchone()
                    if row:
                        base.update(
                            {
                                "key": row["key"],
                                "nombre_usuario": row["nombre_usuario"],
                                "nombres": row["nombres"],
                                "apellidos": row["apellidos"],
                                "empresa_razon_social": row["empresa_razon_social"],
                                "empresa_identificador_fiscal": row["empresa_identificador_fiscal"],
                            }
                        )
            base["modulos_activos"] = self.get_active_modules(claims.empresa_id)
        return base


def _verify_bcrypt(password_bytes: bytes, stored_hash: str) -> bool:
    if not stored_hash:
        return False
    try:
        return bcrypt.checkpw(password_bytes, stored_hash.encode("utf-8"))
    except ValueError:
        return False
