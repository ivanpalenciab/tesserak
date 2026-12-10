"""Servicio CRUD completo de Terceros y Roles de Tercero (paridad con backend/internal/terceros)."""

from __future__ import annotations

from typing import Any

from psycopg import errors as pg_errors

from tesserak_mcp.auth.service import DatabaseProvider
from tesserak_mcp.crm.models import escape_like, format_iso, normalizar_paginacion, trim_opt, utc_now
from tesserak_mcp.errors import (
    ERR_IDENTIFICACION_DUPLICADA,
    ERR_REFERENCIA_INVALIDA,
    ERR_ROL_TERCERO_NO_ENCONTRADO,
    ERR_ROL_TERCERO_SISTEMA,
    ERR_ROLES_TERCERO_INVALIDOS,
    ERR_SOLO_ROL_CLIENTE,
    ERR_TERCERO_NO_ENCONTRADO,
    AppError,
    err_validacion,
)

TIPOS_IDENTIFICACION = frozenset({"NIT", "CC", "CE", "PASAPORTE", "RUT", "DNI", "OTRO"})
NATURALEZAS_JURIDICAS = frozenset({"NATURAL", "JURIDICA"})


class TercerosService:
    """CRUD completo de tercero_maestro, tercero_empresa_roles y roles_tercero."""

    def __init__(self, db: DatabaseProvider) -> None:
        self._db = db

    # =====================================================================
    # Roles de tercero (catálogo global)
    # =====================================================================

    def listar_roles(
        self,
        *,
        activo: bool | None = None,
        q: str = "",
    ) -> dict[str, Any]:
        where = ["deleted_at IS NULL"]
        params: list[Any] = []
        if activo is not None:
            where.append("activo = %s")
            params.append(bool(activo))
        if q.strip():
            like = f"%{escape_like(q.strip())}%"
            where.append("(codigo ILIKE %s OR nombre_rol ILIKE %s OR descripcion ILIKE %s)")
            params.extend([like, like, like])

        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT id, codigo, nombre_rol, descripcion, activo, es_sistema,
                           created_at, updated_at
                    FROM roles_tercero
                    WHERE {' AND '.join(where)}
                    ORDER BY es_sistema DESC, id ASC
                    """,
                    tuple(params),
                )
                rows = cur.fetchall()
        return {"data": [_fmt_rol(r) for r in rows]}

    def obtener_rol(self, rol_id: int) -> dict[str, Any]:
        if rol_id <= 0:
            raise err_validacion("rol_id debe ser un entero positivo")
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, codigo, nombre_rol, descripcion, activo, es_sistema,
                           created_at, updated_at
                    FROM roles_tercero
                    WHERE id = %s AND deleted_at IS NULL
                    LIMIT 1
                    """,
                    (rol_id,),
                )
                row = cur.fetchone()
                if not row:
                    raise ERR_ROL_TERCERO_NO_ENCONTRADO
                return _fmt_rol(row)

    def crear_rol(
        self,
        *,
        codigo: str,
        nombre_rol: str,
        descripcion: str | None = None,
        activo: bool = True,
    ) -> dict[str, Any]:
        cod = (codigo or "").strip().upper()
        nom = (nombre_rol or "").strip()
        if not cod or len(cod) > 30:
            raise err_validacion("codigo es obligatorio (máx 30 caracteres)")
        if not nom or len(nom) > 80:
            raise err_validacion("nombre_rol es obligatorio (máx 80 caracteres)")
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO roles_tercero (codigo, nombre_rol, descripcion, activo, es_sistema)
                        VALUES (%s, %s, %s, %s, FALSE)
                        RETURNING id, codigo, nombre_rol, descripcion, activo, es_sistema,
                                  created_at, updated_at
                        """,
                        (cod, nom, trim_opt(descripcion), bool(activo)),
                    )
                    res = _fmt_rol(cur.fetchone())
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise _map_tercero_error(exc) from exc

    def actualizar_rol(
        self,
        rol_id: int,
        *,
        codigo: str | None = None,
        nombre_rol: str | None = None,
        descripcion: str | None = None,
        activo: bool | None = None,
    ) -> dict[str, Any]:
        if rol_id <= 0:
            raise err_validacion("rol_id debe ser un entero positivo")
        cambios: dict[str, Any] = {"updated_at": utc_now()}
        if codigo is not None:
            c = codigo.strip().upper()
            if not c or len(c) > 30:
                raise err_validacion("codigo debe tener entre 1 y 30 caracteres")
            cambios["codigo"] = c
        if nombre_rol is not None:
            n = nombre_rol.strip()
            if not n or len(n) > 80:
                raise err_validacion("nombre_rol debe tener entre 1 y 80 caracteres")
            cambios["nombre_rol"] = n
        if descripcion is not None:
            cambios["descripcion"] = trim_opt(descripcion)
        if activo is not None:
            cambios["activo"] = bool(activo)

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    set_sql = ", ".join(f"{k} = %s" for k in cambios)
                    cur.execute(
                        f"UPDATE roles_tercero SET {set_sql} WHERE id = %s AND deleted_at IS NULL "
                        "RETURNING id, codigo, nombre_rol, descripcion, activo, es_sistema, created_at, updated_at",
                        tuple([*cambios.values(), rol_id]),
                    )
                    row = cur.fetchone()
                    if not row:
                        raise ERR_ROL_TERCERO_NO_ENCONTRADO
                    res = _fmt_rol(row)
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise _map_tercero_error(exc) from exc

    def eliminar_rol(self, rol_id: int) -> None:
        if rol_id <= 0:
            raise err_validacion("rol_id debe ser un entero positivo")
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT id, es_sistema FROM roles_tercero WHERE id = %s AND deleted_at IS NULL LIMIT 1",
                        (rol_id,),
                    )
                    row = cur.fetchone()
                    if not row:
                        raise ERR_ROL_TERCERO_NO_ENCONTRADO
                    if row["es_sistema"]:
                        raise ERR_ROL_TERCERO_SISTEMA
                    now = utc_now()
                    cur.execute(
                        "UPDATE roles_tercero SET deleted_at = %s, updated_at = %s WHERE id = %s",
                        (now, now, rol_id),
                    )
                conn.commit()
            except Exception as exc:
                conn.rollback()
                raise _map_tercero_error(exc) from exc

    # =====================================================================
    # Terceros (aislados por empresa_id)
    # =====================================================================

    def listar_terceros(
        self,
        empresa_id: int,
        *,
        rol_id: int = 0,
        rol_codigo: str = "",
        tipo_identificacion: str = "",
        naturaleza_juridica: str = "",
        activo: bool | None = None,
        q: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        page, page_size = normalizar_paginacion(page, page_size)
        tipo_clean = tipo_identificacion.strip().upper() if tipo_identificacion else ""
        if tipo_clean and tipo_clean not in TIPOS_IDENTIFICACION:
            raise err_validacion(f"tipo_identificacion inválido: {tipo_identificacion!r}")
        nat_clean = naturaleza_juridica.strip().upper() if naturaleza_juridica else ""
        if nat_clean and nat_clean not in NATURALEZAS_JURIDICAS:
            raise err_validacion(f"naturaleza_juridica inválida: {naturaleza_juridica!r}")

        where = ["t.empresa_id = %s", "t.deleted_at IS NULL"]
        params: list[Any] = [empresa_id]
        if tipo_clean:
            where.append("t.tipo_identificacion = %s")
            params.append(tipo_clean)
        if nat_clean:
            where.append("t.naturaleza_juridica = %s")
            params.append(nat_clean)
        if activo is not None:
            where.append("t.activo = %s")
            params.append(bool(activo))
        if rol_id > 0:
            where.append(
                "EXISTS (SELECT 1 FROM tercero_empresa_roles ter WHERE ter.tercero_id = t.id AND ter.rol_id = %s)"
            )
            params.append(rol_id)
        if rol_codigo.strip():
            where.append(
                "EXISTS (SELECT 1 FROM tercero_empresa_roles ter "
                "JOIN roles_tercero r ON r.id = ter.rol_id "
                "WHERE ter.tercero_id = t.id AND upper(r.codigo) = %s AND r.deleted_at IS NULL)"
            )
            params.append(rol_codigo.strip().upper())
        if q.strip():
            like = f"%{escape_like(q.strip())}%"
            where.append(
                "(t.razon_social ILIKE %s OR t.numero_identificacion ILIKE %s "
                "OR t.email ILIKE %s OR t.telefono ILIKE %s)"
            )
            params.extend([like, like, like, like])

        where_sql = " AND ".join(where)
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT COUNT(*) AS total FROM tercero_maestro t WHERE {where_sql}",
                    tuple(params),
                )
                total = int(cur.fetchone()["total"])

                offset = (page - 1) * page_size
                cur.execute(
                    f"""
                    SELECT t.*
                    FROM tercero_maestro t
                    WHERE {where_sql}
                    ORDER BY t.razon_social ASC, t.id DESC
                    LIMIT %s OFFSET %s
                    """,
                    tuple([*params, page_size, offset]),
                )
                rows = cur.fetchall()
                roles_map = self._roles_por_terceros(cur, [int(r["id"]) for r in rows])

        return {
            "data": [_fmt_tercero(r, roles_map.get(int(r["id"]), [])) for r in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    def obtener_tercero(self, empresa_id: int, tercero_id: int) -> dict[str, Any]:
        if tercero_id <= 0:
            raise err_validacion("tercero_id debe ser un entero positivo")
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                return self._find_tercero_by_id_cur(cur, empresa_id, tercero_id)

    def crear_tercero(
        self,
        empresa_id: int,
        *,
        tipo_identificacion: str,
        numero_identificacion: str,
        razon_social: str,
        naturaleza_juridica: str,
        rol_ids: list[int],
        pais_id: int | None = None,
        email: str | None = None,
        telefono: str | None = None,
        direccion: str | None = None,
        activo: bool = True,
        solo_cliente: bool = False,
    ) -> dict[str, Any]:
        tipo_id = (tipo_identificacion or "").strip().upper()
        num_id = (numero_identificacion or "").strip()
        razon = (razon_social or "").strip()
        nat = (naturaleza_juridica or "").strip().upper()
        if tipo_id not in TIPOS_IDENTIFICACION:
            raise err_validacion(f"tipo_identificacion inválido: {tipo_identificacion!r}")
        if not num_id or len(num_id) > 50:
            raise err_validacion("numero_identificacion es obligatorio (máx 50 caracteres)")
        if not razon or len(razon) > 200:
            raise err_validacion("razon_social es obligatoria (máx 200 caracteres)")
        if nat not in NATURALEZAS_JURIDICAS:
            raise err_validacion(f"naturaleza_juridica inválida: {naturaleza_juridica!r}")
        uniq_roles = list(dict.fromkeys(int(r) for r in rol_ids if int(r) > 0))
        if not uniq_roles:
            raise err_validacion("debe asignar al menos un rol en rol_ids")

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    if not self._roles_activos_existen(cur, uniq_roles):
                        raise ERR_ROLES_TERCERO_INVALIDOS
                    if solo_cliente:
                        cli_rol = self._find_rol_id_by_codigo(cur, "CLIENTE")
                        if len(uniq_roles) != 1 or uniq_roles[0] != cli_rol:
                            raise ERR_SOLO_ROL_CLIENTE

                    cur.execute(
                        """
                        INSERT INTO tercero_maestro (
                            empresa_id, tipo_identificacion, numero_identificacion,
                            razon_social, pais_id, naturaleza_juridica,
                            email, telefono, direccion, activo
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id
                        """,
                        (
                            empresa_id,
                            tipo_id,
                            num_id,
                            razon,
                            pais_id,
                            nat,
                            trim_opt(email),
                            trim_opt(telefono),
                            trim_opt(direccion),
                            bool(activo),
                        ),
                    )
                    tid = int(cur.fetchone()["id"])
                    self._replace_tercero_roles(cur, tid, uniq_roles)
                    res = self._find_tercero_by_id_cur(cur, empresa_id, tid)
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise _map_tercero_error(exc) from exc

    def actualizar_tercero(
        self,
        empresa_id: int,
        tercero_id: int,
        *,
        tipo_identificacion: str | None = None,
        numero_identificacion: str | None = None,
        razon_social: str | None = None,
        pais_id: int | None = None,
        limpiar_pais: bool = False,
        naturaleza_juridica: str | None = None,
        email: str | None = None,
        telefono: str | None = None,
        direccion: str | None = None,
        activo: bool | None = None,
        rol_ids: list[int] | None = None,
        solo_cliente: bool = False,
    ) -> dict[str, Any]:
        if tercero_id <= 0:
            raise err_validacion("tercero_id debe ser un entero positivo")

        cambios: dict[str, Any] = {"updated_at": utc_now()}
        if tipo_identificacion is not None:
            t = tipo_identificacion.strip().upper()
            if t not in TIPOS_IDENTIFICACION:
                raise err_validacion(f"tipo_identificacion inválido: {tipo_identificacion!r}")
            cambios["tipo_identificacion"] = t
        if numero_identificacion is not None:
            n = numero_identificacion.strip()
            if not n or len(n) > 50:
                raise err_validacion("numero_identificacion inválido")
            cambios["numero_identificacion"] = n
        if razon_social is not None:
            r = razon_social.strip()
            if not r or len(r) > 200:
                raise err_validacion("razon_social inválida")
            cambios["razon_social"] = r
        if limpiar_pais:
            cambios["pais_id"] = None
        elif pais_id is not None:
            cambios["pais_id"] = pais_id
        if naturaleza_juridica is not None:
            nat = naturaleza_juridica.strip().upper()
            if nat not in NATURALEZAS_JURIDICAS:
                raise err_validacion(f"naturaleza_juridica inválida: {naturaleza_juridica!r}")
            cambios["naturaleza_juridica"] = nat
        if email is not None:
            cambios["email"] = trim_opt(email)
        if telefono is not None:
            cambios["telefono"] = trim_opt(telefono)
        if direccion is not None:
            cambios["direccion"] = trim_opt(direccion)
        if activo is not None:
            cambios["activo"] = bool(activo)

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    existente = self._find_tercero_by_id_cur(cur, empresa_id, tercero_id)

                    set_sql = ", ".join(f"{k} = %s" for k in cambios)
                    cur.execute(
                        f"UPDATE tercero_maestro SET {set_sql} "
                        "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL",
                        tuple([*cambios.values(), empresa_id, tercero_id]),
                    )

                    if rol_ids is not None:
                        uniq_roles = list(dict.fromkeys(int(x) for x in rol_ids if int(x) > 0))
                        if not uniq_roles or not self._roles_activos_existen(cur, uniq_roles):
                            raise ERR_ROLES_TERCERO_INVALIDOS
                        if solo_cliente:
                            cli_rol = self._find_rol_id_by_codigo(cur, "CLIENTE")
                            actuales_no_cli = {
                                int(r["id"]) for r in existente["roles"] if int(r["id"]) != cli_rol
                            }
                            nuevos_no_cli = {rid for rid in uniq_roles if rid != cli_rol}
                            if actuales_no_cli != nuevos_no_cli:
                                raise ERR_SOLO_ROL_CLIENTE
                        self._replace_tercero_roles(cur, tercero_id, uniq_roles)

                    res = self._find_tercero_by_id_cur(cur, empresa_id, tercero_id)
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise _map_tercero_error(exc) from exc

    def eliminar_tercero(self, empresa_id: int, tercero_id: int) -> None:
        if tercero_id <= 0:
            raise err_validacion("tercero_id debe ser un entero positivo")
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    now = utc_now()
                    cur.execute(
                        "UPDATE tercero_maestro SET deleted_at = %s, updated_at = %s "
                        "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL",
                        (now, now, empresa_id, tercero_id),
                    )
                    if cur.rowcount == 0:
                        raise ERR_TERCERO_NO_ENCONTRADO
                conn.commit()
            except Exception as exc:
                conn.rollback()
                raise _map_tercero_error(exc) from exc

    # =====================================================================
    # Helpers internos
    # =====================================================================

    @staticmethod
    def _roles_activos_existen(cur: Any, rol_ids: list[int]) -> bool:
        cur.execute(
            "SELECT COUNT(*) AS total FROM roles_tercero "
            "WHERE id = ANY(%s) AND activo = TRUE AND deleted_at IS NULL",
            (rol_ids,),
        )
        return int(cur.fetchone()["total"]) == len(rol_ids)

    @staticmethod
    def _find_rol_id_by_codigo(cur: Any, codigo: str) -> int:
        cur.execute(
            "SELECT id FROM roles_tercero WHERE upper(codigo) = %s AND deleted_at IS NULL LIMIT 1",
            (codigo.upper(),),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_ROLES_TERCERO_INVALIDOS
        return int(row["id"])

    @staticmethod
    def _replace_tercero_roles(cur: Any, tercero_id: int, rol_ids: list[int]) -> None:
        cur.execute("DELETE FROM tercero_empresa_roles WHERE tercero_id = %s", (tercero_id,))
        for rid in rol_ids:
            cur.execute(
                "INSERT INTO tercero_empresa_roles (tercero_id, rol_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                (tercero_id, rid),
            )

    @staticmethod
    def _roles_por_terceros(cur: Any, tercero_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
        if not tercero_ids:
            return {}
        cur.execute(
            """
            SELECT ter.tercero_id, r.id, r.codigo, r.nombre_rol
            FROM tercero_empresa_roles ter
            JOIN roles_tercero r ON r.id = ter.rol_id AND r.deleted_at IS NULL
            WHERE ter.tercero_id = ANY(%s)
            ORDER BY r.id ASC
            """,
            (tercero_ids,),
        )
        out: dict[int, list[dict[str, Any]]] = {}
        for row in cur.fetchall():
            tid = int(row["tercero_id"])
            out.setdefault(tid, []).append(
                {
                    "id": int(row["id"]),
                    "codigo": str(row["codigo"]),
                    "nombre_rol": str(row["nombre_rol"]),
                }
            )
        return out

    def _find_tercero_by_id_cur(self, cur: Any, empresa_id: int, tercero_id: int) -> dict[str, Any]:
        cur.execute(
            "SELECT * FROM tercero_maestro WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL LIMIT 1",
            (empresa_id, tercero_id),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_TERCERO_NO_ENCONTRADO
        roles = self._roles_por_terceros(cur, [tercero_id]).get(tercero_id, [])
        return _fmt_tercero(row, roles)


def _fmt_rol(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "codigo": str(r["codigo"]),
        "nombre_rol": str(r["nombre_rol"]),
        "descripcion": r.get("descripcion"),
        "activo": bool(r["activo"]),
        "es_sistema": bool(r["es_sistema"]),
        "created_at": format_iso(r.get("created_at")),
        "updated_at": format_iso(r.get("updated_at")),
    }


def _fmt_tercero(r: dict[str, Any], roles: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "empresa_id": int(r["empresa_id"]),
        "tipo_identificacion": str(r["tipo_identificacion"]),
        "numero_identificacion": str(r["numero_identificacion"]),
        "razon_social": str(r["razon_social"]),
        "pais_id": int(r["pais_id"]) if r.get("pais_id") is not None else None,
        "naturaleza_juridica": str(r["naturaleza_juridica"]),
        "email": r.get("email"),
        "telefono": r.get("telefono"),
        "direccion": r.get("direccion"),
        "activo": bool(r["activo"]),
        "roles": roles,
        "created_at": format_iso(r.get("created_at")),
        "updated_at": format_iso(r.get("updated_at")),
    }


def _map_tercero_error(exc: Exception) -> Exception:
    if isinstance(exc, AppError):
        return exc
    if isinstance(exc, pg_errors.UniqueViolation):
        return ERR_IDENTIFICACION_DUPLICADA
    if isinstance(exc, pg_errors.ForeignKeyViolation):
        return ERR_REFERENCIA_INVALIDA
    return exc
