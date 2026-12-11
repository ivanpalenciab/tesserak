"""Servicio de Usuarios con paridad exacta frente a backend/internal/usuarios."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

import bcrypt
from psycopg.errors import UniqueViolation

from tesserak_mcp.auth.claims import Claims, ROL_ADMINISTRADOR
from tesserak_mcp.auth.service import DatabaseProvider
from tesserak_mcp.errors import (
    ERR_EMAIL_DUPLICADO,
    ERR_PASSWORD_ACTUAL_INCORRECTA,
    ERR_PASSWORD_ACTUAL_REQUERIDA,
    ERR_ROL_SISTEMA_NO_ENCONTRADO,
    ERR_SOLO_ADMIN_O_SUCURSAL,
    ERR_SOLO_ADMINISTRADOR,
    ERR_SUCURSAL_NO_AUTORIZADA,
    ERR_SUCURSAL_NO_ENCONTRADA,
    ERR_SUCURSAL_OTRA_EMPRESA,
    ERR_SUCURSAL_REQUERIDA,
    ERR_USERNAME_DUPLICADO,
    ERR_USUARIO_NO_ENCONTRADO,
    err_validacion,
)

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100
ROL_USUARIO_STD = "USUARIO"


def _normalize_pagination(page: int, page_size: int) -> tuple[int, int]:
    if page < 1:
        page = 1
    if page_size < 1:
        page_size = DEFAULT_PAGE_SIZE
    if page_size > MAX_PAGE_SIZE:
        page_size = MAX_PAGE_SIZE
    return page, page_size


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _fmt_ts(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        if val.tzinfo is None:
            val = val.replace(tzinfo=timezone.utc)
        return val.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return str(val)


def _hash_password(password: str) -> str:
    if not password or len(password) > 72:
        raise err_validacion("la contraseña debe tener entre 1 y 72 caracteres")
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def _verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def _normalizar_ids(principal: int | None, lista: list[int] | None) -> list[int]:
    seen: set[int] = set()
    out: list[int] = []
    if principal is not None and principal > 0:
        seen.add(principal)
        out.append(principal)
    if lista:
        for x in lista:
            xi = int(x)
            if xi > 0 and xi not in seen:
                seen.add(xi)
                out.append(xi)
    return out


def _tiene_rol_admin(roles: list[dict[str, Any]]) -> bool:
    return any(str(r["codigo"]).upper() == ROL_ADMINISTRADOR for r in roles)


def _combinar_principal_y_resto(asignadas: list[int], todas: list[int]) -> list[int]:
    seen: set[int] = set()
    out: list[int] = []
    if asignadas and asignadas[0] in todas:
        seen.add(asignadas[0])
        out.append(asignadas[0])
    for sid in todas:
        if sid not in seen:
            seen.add(sid)
            out.append(sid)
    return out


def _to_usuario_resp(
    u: dict[str, Any],
    sucursal_ids: list[int],
    roles: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "id": int(u["id"]),
        "key": str(u["key"]),
        "empresa_id": int(u["empresa_id"]),
        "sucursal_id": sucursal_ids[0] if sucursal_ids else None,
        "sucursal_ids": sucursal_ids,
        "nombre_usuario": str(u["nombre_usuario"]),
        "nombres": str(u["nombres"]),
        "apellidos": str(u["apellidos"]),
        "email": str(u["email"]),
        "activo": bool(u["activo"]),
        "roles": [
            {
                "id": int(r["id"]),
                "codigo": str(r["codigo"]),
                "nombre": str(r.get("nombre") or r["codigo"]),
            }
            for r in roles
        ],
        "ultimo_login_at": _fmt_ts(u.get("ultimo_login_at")),
        "created_at": _fmt_ts(u.get("created_at")),
        "updated_at": _fmt_ts(u.get("updated_at")),
    }


class UsuariosService:
    """CRUD completo de usuarios, roles de sistema, sucursales asignadas y perfil propio."""

    def __init__(self, db: DatabaseProvider) -> None:
        self._db = db

    # =====================================================================
    # Helpers internos
    # =====================================================================

    def _roles_por_usuario(self, cur: Any, usuario_id: int) -> list[dict[str, Any]]:
        cur.execute(
            """
            SELECT rs.id, rs.codigo, rs.nombre
            FROM roles_sistema rs
            JOIN usuario_roles ur ON ur.rol_id = rs.id
            WHERE ur.usuario_id = %s AND rs.activo = TRUE
            ORDER BY rs.id ASC
            """,
            (usuario_id,),
        )
        return list(cur.fetchall())

    def _sucursales_por_usuario(self, cur: Any, usuario_id: int) -> list[int]:
        cur.execute(
            """
            SELECT us.sucursal_id
            FROM usuario_sucursales us
            JOIN sucursales s ON s.id = us.sucursal_id AND s.deleted_at IS NULL AND s.activo = TRUE
            WHERE us.usuario_id = %s
            ORDER BY us.es_principal DESC, us.sucursal_id ASC
            """,
            (usuario_id,),
        )
        return [int(r["sucursal_id"]) for r in cur.fetchall()]

    def _sucursales_activas_empresa(self, cur: Any, empresa_id: int) -> list[dict[str, Any]]:
        cur.execute(
            """
            SELECT id, nombre
            FROM sucursales
            WHERE empresa_id = %s AND deleted_at IS NULL AND activo = TRUE
            ORDER BY id ASC
            """,
            (empresa_id,),
        )
        return [{"id": int(r["id"]), "nombre": str(r["nombre"])} for r in cur.fetchall()]

    def _resolver_sucursales_visibles(
        self, cur: Any, empresa_id: int, usuario_id: int, roles: list[dict[str, Any]]
    ) -> list[int]:
        asignadas = self._sucursales_por_usuario(cur, usuario_id)
        if not _tiene_rol_admin(roles):
            return asignadas
        todas = [s["id"] for s in self._sucursales_activas_empresa(cur, empresa_id)]
        return _combinar_principal_y_resto(asignadas, todas)

    def _find_usuario(self, cur: Any, usuario_id: int) -> dict[str, Any]:
        cur.execute(
            """
            SELECT id, key, empresa_id, nombre_usuario, nombres, apellidos,
                   email, password_hash, activo, ultimo_login_at, created_at, updated_at
            FROM usuarios
            WHERE id = %s AND deleted_at IS NULL
            LIMIT 1
            """,
            (usuario_id,),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_USUARIO_NO_ENCONTRADO
        return row

    def _buscar_roles_por_ids(self, cur: Any, rol_ids: list[int]) -> list[dict[str, Any]]:
        cur.execute(
            """
            SELECT id, codigo, nombre
            FROM roles_sistema
            WHERE id = ANY(%s) AND activo = TRUE
            ORDER BY id ASC
            """,
            (rol_ids,),
        )
        rows = list(cur.fetchall())
        if len(rows) != len(set(rol_ids)):
            raise ERR_ROL_SISTEMA_NO_ENCONTRADO
        return rows

    def _buscar_rol_por_codigo(self, cur: Any, codigo: str) -> dict[str, Any]:
        cur.execute(
            """
            SELECT id, codigo, nombre
            FROM roles_sistema
            WHERE upper(codigo) = %s AND activo = TRUE
            LIMIT 1
            """,
            (codigo.upper(),),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_ROL_SISTEMA_NO_ENCONTRADO
        return row

    def _validar_sucursales_empresa(self, cur: Any, empresa_id: int, sucursal_ids: list[int]) -> None:
        if not sucursal_ids:
            return
        cur.execute(
            """
            SELECT id, empresa_id
            FROM sucursales
            WHERE id = ANY(%s) AND deleted_at IS NULL
            """,
            (sucursal_ids,),
        )
        rows = cur.fetchall()
        emp_map = {int(r["id"]): int(r["empresa_id"]) for r in rows}
        if len(emp_map) != len(set(sucursal_ids)):
            raise ERR_SUCURSAL_NO_ENCONTRADA
        for sid in sucursal_ids:
            if emp_map[sid] != empresa_id:
                raise ERR_SUCURSAL_OTRA_EMPRESA

    def _reemplazar_sucursales(
        self, cur: Any, usuario_id: int, empresa_id: int, sucursal_ids: list[int]
    ) -> None:
        cur.execute("DELETE FROM usuario_sucursales WHERE usuario_id = %s", (usuario_id,))
        for idx, sid in enumerate(sucursal_ids):
            cur.execute(
                """
                INSERT INTO usuario_sucursales (usuario_id, sucursal_id, empresa_id, es_principal)
                VALUES (%s, %s, %s, %s)
                """,
                (usuario_id, sid, empresa_id, idx == 0),
            )

    def _reemplazar_roles(self, cur: Any, usuario_id: int, rol_ids: list[int]) -> None:
        cur.execute("DELETE FROM usuario_roles WHERE usuario_id = %s", (usuario_id,))
        for rid in rol_ids:
            cur.execute(
                "INSERT INTO usuario_roles (usuario_id, rol_id) VALUES (%s, %s)",
                (usuario_id, rid),
            )

    @staticmethod
    def _map_unique_error(exc: UniqueViolation) -> Exception:
        msg = str(exc).lower()
        if "email" in msg:
            return ERR_EMAIL_DUPLICADO
        if "nombre_usuario" in msg or "username" in msg:
            return ERR_USERNAME_DUPLICADO
        return ERR_EMAIL_DUPLICADO

    # =====================================================================
    # Catálogos y Lectura
    # =====================================================================

    def listar_roles(self, caller: Claims) -> list[dict[str, Any]]:
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, codigo, nombre, descripcion
                    FROM roles_sistema
                    WHERE activo = TRUE
                    ORDER BY id ASC
                    """
                )
                rows = cur.fetchall()
        solo_suc = not caller.is_admin()
        out = []
        for r in rows:
            if solo_suc and str(r["codigo"]).upper() == ROL_ADMINISTRADOR:
                continue
            out.append(
                {
                    "id": int(r["id"]),
                    "codigo": str(r["codigo"]),
                    "nombre": str(r.get("nombre") or r["codigo"]),
                    "descripcion": r.get("descripcion"),
                }
            )
        return out

    def listar_sucursales_caller(self, caller: Claims) -> list[dict[str, Any]]:
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                if caller.is_admin():
                    return self._sucursales_activas_empresa(cur, caller.empresa_id)
                ids = self._sucursales_por_usuario(cur, caller.sub)
                if not ids:
                    return []
                cur.execute(
                    """
                    SELECT id, nombre
                    FROM sucursales
                    WHERE empresa_id = %s AND id = ANY(%s) AND deleted_at IS NULL AND activo = TRUE
                    ORDER BY id ASC
                    """,
                    (caller.empresa_id, ids),
                )
                return [{"id": int(r["id"]), "nombre": str(r["nombre"])} for r in cur.fetchall()]

    def obtener(self, caller: Claims, usuario_id: int) -> dict[str, Any]:
        if usuario_id <= 0:
            raise err_validacion("usuario_id debe ser un entero positivo")
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                u = self._find_usuario(cur, usuario_id)
                if int(u["empresa_id"]) != caller.empresa_id:
                    raise ERR_USUARIO_NO_ENCONTRADO
                roles = self._roles_por_usuario(cur, usuario_id)
                sids = self._resolver_sucursales_visibles(cur, int(u["empresa_id"]), usuario_id, roles)
                if not caller.is_admin() and usuario_id != caller.sub:
                    caller_sucs = set(self._sucursales_por_usuario(cur, caller.sub))
                    if not caller_sucs.intersection(sids):
                        raise ERR_SUCURSAL_NO_AUTORIZADA
                return _to_usuario_resp(u, sids, roles)

    def listar(
        self,
        caller: Claims,
        *,
        sucursal_id: int = 0,
        activo: bool | None = None,
        q: str = "",
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> dict[str, Any]:
        page, page_size = _normalize_pagination(page, page_size)
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                conds = ["u.empresa_id = %s", "u.deleted_at IS NULL"]
                params: list[Any] = [caller.empresa_id]

                if not caller.is_admin():
                    caller_sucs = self._sucursales_por_usuario(cur, caller.sub)
                    if not caller_sucs:
                        return {"data": [], "page": page, "page_size": page_size, "total": 0}
                    conds.append(
                        "EXISTS (SELECT 1 FROM usuario_sucursales us "
                        "WHERE us.usuario_id = u.id AND us.sucursal_id = ANY(%s))"
                    )
                    params.append(caller_sucs)

                if sucursal_id > 0:
                    conds.append(
                        "EXISTS (SELECT 1 FROM usuario_sucursales us "
                        "WHERE us.usuario_id = u.id AND us.sucursal_id = %s)"
                    )
                    params.append(sucursal_id)
                if activo is not None:
                    conds.append("u.activo = %s")
                    params.append(activo)
                if q.strip():
                    like = f"%{_escape_like(q.strip())}%"
                    conds.append(
                        "(u.nombre_usuario ILIKE %s OR u.nombres ILIKE %s "
                        "OR u.apellidos ILIKE %s OR u.email ILIKE %s)"
                    )
                    params.extend([like, like, like, like])

                where = " AND ".join(conds)
                cur.execute(f"SELECT COUNT(*) AS total FROM usuarios u WHERE {where}", tuple(params))
                total = int(cur.fetchone()["total"])

                cur.execute(
                    f"""
                    SELECT u.id, u.key, u.empresa_id, u.nombre_usuario, u.nombres,
                           u.apellidos, u.email, u.activo, u.ultimo_login_at,
                           u.created_at, u.updated_at
                    FROM usuarios u
                    WHERE {where}
                    ORDER BY u.id DESC
                    LIMIT %s OFFSET %s
                    """,
                    (*params, page_size, (page - 1) * page_size),
                )
                rows = cur.fetchall()
                data = []
                for u in rows:
                    uid = int(u["id"])
                    roles = self._roles_por_usuario(cur, uid)
                    sids = self._resolver_sucursales_visibles(cur, int(u["empresa_id"]), uid, roles)
                    data.append(_to_usuario_resp(u, sids, roles))

        return {"data": data, "page": page, "page_size": page_size, "total": total}

    # =====================================================================
    # Escritura (Crear, Actualizar, Eliminar, Perfil y Regenerar Key)
    # =====================================================================

    def crear(
        self,
        caller: Claims,
        *,
        nombre_usuario: str,
        nombres: str,
        apellidos: str,
        email: str,
        password: str,
        rol_id: int | None = None,
        rol_ids: list[int] | None = None,
        sucursal_id: int | None = None,
        sucursal_ids: list[int] | None = None,
        activo: bool = True,
    ) -> dict[str, Any]:
        if not caller.can_manage_users():
            raise ERR_SOLO_ADMIN_O_SUCURSAL

        nu = nombre_usuario.strip()
        nom = nombres.strip()
        ap = apellidos.strip()
        em = email.strip().lower()
        if not nu or not nom or not ap or not em:
            raise err_validacion("nombre_usuario, nombres, apellidos y email son obligatorios")

        pw_hash = _hash_password(password)
        key_val = str(uuid.uuid4())
        sids = _normalizar_ids(sucursal_id, sucursal_ids)
        rids_req = _normalizar_ids(rol_id, rol_ids)
        now = datetime.now(timezone.utc)

        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        self._validar_sucursales_empresa(cur, caller.empresa_id, sids)

                        if rids_req:
                            roles_asignar = self._buscar_roles_por_ids(cur, rids_req)
                        else:
                            roles_asignar = [self._buscar_rol_por_codigo(cur, ROL_USUARIO_STD)]

                        es_admin_nuevo = _tiene_rol_admin(roles_asignar)
                        rol_ids_finales = [int(r["id"]) for r in roles_asignar]

                        if not caller.is_admin():
                            if es_admin_nuevo:
                                raise ERR_SOLO_ADMINISTRADOR
                            caller_sucs = self._sucursales_por_usuario(cur, caller.sub)
                            if not sids and len(caller_sucs) == 1:
                                sids = list(caller_sucs)
                            if not sids:
                                raise ERR_SUCURSAL_REQUERIDA
                            if not set(sids).issubset(set(caller_sucs)):
                                raise ERR_SUCURSAL_NO_AUTORIZADA

                        if es_admin_nuevo:
                            if not sids:
                                sids = [
                                    s["id"]
                                    for s in self._sucursales_activas_empresa(cur, caller.empresa_id)
                                ]
                        elif not sids:
                            raise ERR_SUCURSAL_REQUERIDA

                        cur.execute(
                            """
                            INSERT INTO usuarios
                                (key, empresa_id, nombre_usuario, nombres, apellidos,
                                 email, password_hash, activo, created_at, updated_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            RETURNING id
                            """,
                            (key_val, caller.empresa_id, nu, nom, ap, em, pw_hash, activo, now, now),
                        )
                        new_id = int(cur.fetchone()["id"])
                        self._reemplazar_sucursales(cur, new_id, caller.empresa_id, sids)
                        self._reemplazar_roles(cur, new_id, rol_ids_finales)

                        u = self._find_usuario(cur, new_id)
                        return _to_usuario_resp(u, sids, roles_asignar)
        except UniqueViolation as exc:
            raise self._map_unique_error(exc) from exc

    def actualizar(
        self,
        caller: Claims,
        usuario_id: int,
        *,
        nombre_usuario: str | None = None,
        nombres: str | None = None,
        apellidos: str | None = None,
        email: str | None = None,
        password: str | None = None,
        activo: bool | None = None,
        rol_id: int | None = None,
        rol_ids: list[int] | None = None,
        sucursal_id: int | None = None,
        sucursal_ids: list[int] | None = None,
    ) -> dict[str, Any]:
        if not caller.can_manage_users():
            raise ERR_SOLO_ADMIN_O_SUCURSAL
        if usuario_id <= 0:
            raise err_validacion("usuario_id debe ser un entero positivo")

        now = datetime.now(timezone.utc)
        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        u = self._find_usuario(cur, usuario_id)
                        if int(u["empresa_id"]) != caller.empresa_id:
                            raise ERR_USUARIO_NO_ENCONTRADO

                        roles_actuales = self._roles_por_usuario(cur, usuario_id)
                        es_admin_final = _tiene_rol_admin(roles_actuales)
                        es_admin_suc_caller = not caller.is_admin()
                        caller_sucs: list[int] = []

                        if es_admin_suc_caller:
                            if es_admin_final:
                                raise ERR_SOLO_ADMINISTRADOR
                            caller_sucs = self._sucursales_por_usuario(cur, caller.sub)
                            target_sucs = self._sucursales_por_usuario(cur, usuario_id)
                            if not set(target_sucs).intersection(set(caller_sucs)):
                                raise ERR_SUCURSAL_NO_AUTORIZADA

                        if rol_ids is not None or rol_id is not None:
                            rids_req = _normalizar_ids(rol_id, rol_ids)
                            nuevos_roles = self._buscar_roles_por_ids(cur, rids_req)
                            if es_admin_suc_caller and _tiene_rol_admin(nuevos_roles):
                                raise ERR_SOLO_ADMINISTRADOR
                            self._reemplazar_roles(cur, usuario_id, [int(r["id"]) for r in nuevos_roles])
                            es_admin_final = _tiene_rol_admin(nuevos_roles)

                        if sucursal_ids is not None or sucursal_id is not None:
                            nuevas_sucs = _normalizar_ids(sucursal_id, sucursal_ids)
                            if not es_admin_final and not nuevas_sucs:
                                raise ERR_SUCURSAL_REQUERIDA
                            if es_admin_suc_caller and not set(nuevas_sucs).issubset(set(caller_sucs)):
                                raise ERR_SUCURSAL_NO_AUTORIZADA
                            self._validar_sucursales_empresa(cur, caller.empresa_id, nuevas_sucs)
                            self._reemplazar_sucursales(cur, usuario_id, caller.empresa_id, nuevas_sucs)
                        elif not es_admin_final:
                            if not self._sucursales_por_usuario(cur, usuario_id):
                                raise ERR_SUCURSAL_REQUERIDA

                        sets: list[str] = ["updated_at = %s"]
                        params: list[Any] = [now]
                        if nombre_usuario is not None:
                            sets.append("nombre_usuario = %s")
                            params.append(nombre_usuario.strip())
                        if nombres is not None:
                            sets.append("nombres = %s")
                            params.append(nombres.strip())
                        if apellidos is not None:
                            sets.append("apellidos = %s")
                            params.append(apellidos.strip())
                        if email is not None:
                            sets.append("email = %s")
                            params.append(email.strip().lower())
                        if password is not None:
                            sets.append("password_hash = %s")
                            params.append(_hash_password(password))
                        if activo is not None:
                            sets.append("activo = %s")
                            params.append(activo)

                        params.append(usuario_id)
                        cur.execute(
                            f"UPDATE usuarios SET {', '.join(sets)} WHERE id = %s AND deleted_at IS NULL",
                            tuple(params),
                        )

                        res_u = self._find_usuario(cur, usuario_id)
                        roles_fin = self._roles_por_usuario(cur, usuario_id)
                        sids_fin = self._resolver_sucursales_visibles(
                            cur, caller.empresa_id, usuario_id, roles_fin
                        )
                        return _to_usuario_resp(res_u, sids_fin, roles_fin)
        except UniqueViolation as exc:
            raise self._map_unique_error(exc) from exc

    def eliminar(self, caller: Claims, usuario_id: int) -> None:
        if not caller.can_manage_users():
            raise ERR_SOLO_ADMIN_O_SUCURSAL
        if usuario_id <= 0:
            raise err_validacion("usuario_id debe ser un entero positivo")
        now = datetime.now(timezone.utc)
        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    u = self._find_usuario(cur, usuario_id)
                    if int(u["empresa_id"]) != caller.empresa_id:
                        raise ERR_USUARIO_NO_ENCONTRADO
                    if not caller.is_admin():
                        roles = self._roles_por_usuario(cur, usuario_id)
                        if _tiene_rol_admin(roles):
                            raise ERR_SOLO_ADMINISTRADOR
                        caller_sucs = self._sucursales_por_usuario(cur, caller.sub)
                        target_sucs = self._sucursales_por_usuario(cur, usuario_id)
                        if not set(target_sucs).intersection(set(caller_sucs)):
                            raise ERR_SUCURSAL_NO_AUTORIZADA
                    cur.execute(
                        "UPDATE usuarios SET deleted_at = %s, updated_at = %s WHERE id = %s AND deleted_at IS NULL",
                        (now, now, usuario_id),
                    )

    def actualizar_mi_perfil(
        self,
        caller: Claims,
        *,
        nombre_usuario: str | None = None,
        nombres: str | None = None,
        apellidos: str | None = None,
        email: str | None = None,
        password_actual: str | None = None,
        password_nueva: str | None = None,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        u = self._find_usuario(cur, caller.sub)
                        if int(u["empresa_id"]) != caller.empresa_id:
                            raise ERR_USUARIO_NO_ENCONTRADO

                        sets: list[str] = ["updated_at = %s"]
                        params: list[Any] = [now]
                        if nombre_usuario is not None:
                            sets.append("nombre_usuario = %s")
                            params.append(nombre_usuario.strip())
                        if nombres is not None:
                            sets.append("nombres = %s")
                            params.append(nombres.strip())
                        if apellidos is not None:
                            sets.append("apellidos = %s")
                            params.append(apellidos.strip())
                        if email is not None:
                            sets.append("email = %s")
                            params.append(email.strip().lower())
                        if password_nueva is not None:
                            if not password_actual:
                                raise ERR_PASSWORD_ACTUAL_REQUERIDA
                            if not _verify_password(password_actual, str(u["password_hash"])):
                                raise ERR_PASSWORD_ACTUAL_INCORRECTA
                            sets.append("password_hash = %s")
                            params.append(_hash_password(password_nueva))

                        params.append(caller.sub)
                        cur.execute(
                            f"UPDATE usuarios SET {', '.join(sets)} WHERE id = %s AND deleted_at IS NULL",
                            tuple(params),
                        )
                        res_u = self._find_usuario(cur, caller.sub)
                        roles = self._roles_por_usuario(cur, caller.sub)
                        sids = self._resolver_sucursales_visibles(
                            cur, caller.empresa_id, caller.sub, roles
                        )
                        return _to_usuario_resp(res_u, sids, roles)
        except UniqueViolation as exc:
            raise self._map_unique_error(exc) from exc

    def regenerar_key(self, caller: Claims, usuario_id: int) -> dict[str, Any]:
        if usuario_id <= 0:
            raise err_validacion("usuario_id debe ser un entero positivo")
        nueva_key = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    u = self._find_usuario(cur, usuario_id)
                    if int(u["empresa_id"]) != caller.empresa_id:
                        raise ERR_USUARIO_NO_ENCONTRADO
                    if caller.sub != usuario_id and not caller.is_admin():
                        raise ERR_SOLO_ADMINISTRADOR
                    cur.execute(
                        "UPDATE usuarios SET key = %s, updated_at = %s WHERE id = %s AND deleted_at IS NULL",
                        (nueva_key, now, usuario_id),
                    )
                    res_u = self._find_usuario(cur, usuario_id)
                    roles = self._roles_por_usuario(cur, usuario_id)
                    sids = self._resolver_sucursales_visibles(
                        cur, caller.empresa_id, usuario_id, roles
                    )
                    return _to_usuario_resp(res_u, sids, roles)
