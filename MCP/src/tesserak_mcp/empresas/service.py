"""Servicio de Empresa, Sucursales y Métodos de Pago (paridad con backend/internal/empresas)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from psycopg.errors import ForeignKeyViolation, UniqueViolation

from tesserak_mcp.auth.service import DatabaseProvider
from tesserak_mcp.errors import (
    ERR_CIUDAD_INVALIDA,
    ERR_EMPRESA_NO_ENCONTRADA,
    ERR_IDENTIFICADOR_FISCAL_DUPLICADO,
    ERR_METODO_PAGO_DEFECTO,
    ERR_METODO_PAGO_DUPLICADO,
    ERR_METODO_PAGO_NO_ENCONTRADO,
    ERR_SUCURSAL_NO_ENCONTRADA,
    ERR_ULTIMA_SUCURSAL,
    err_validacion,
)


def _trim_opt(val: str | None) -> str | None:
    if val is None:
        return None
    s = val.strip()
    return s if s else None


def _norm_email_opt(val: str | None) -> str | None:
    if val is None:
        return None
    s = val.strip().lower()
    return s if s else None


def _fmt_ts(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        if val.tzinfo is None:
            val = val.replace(tzinfo=timezone.utc)
        return val.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return str(val)


def _row_to_empresa(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "nombre_legal": str(r.get("nombre_legal") or r.get("razon_social") or ""),
        "razon_social": str(r["razon_social"]),
        "identificador_fiscal": str(r["identificador_fiscal"]),
        "email": r.get("email"),
        "direccion": r.get("direccion"),
        "logo": r.get("logo"),
        "activo": bool(r["activo"]),
        "created_at": _fmt_ts(r.get("created_at")),
        "updated_at": _fmt_ts(r.get("updated_at")),
    }


def _row_to_sucursal(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "empresa_id": int(r["empresa_id"]),
        "ciudad_id": int(r["ciudad_id"]) if r.get("ciudad_id") is not None else None,
        "nombre": str(r["nombre"]),
        "direccion": r.get("direccion"),
        "activo": bool(r["activo"]),
        "created_at": _fmt_ts(r.get("created_at")),
        "updated_at": _fmt_ts(r.get("updated_at")),
    }


def _row_to_metodo_pago(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "empresa_id": int(r["empresa_id"]),
        "nombre": str(r["nombre"]),
        "descripcion": r.get("descripcion"),
        "es_defecto": bool(r.get("es_defecto", False)),
        "activo": bool(r["activo"]),
        "created_at": _fmt_ts(r.get("created_at")),
        "updated_at": _fmt_ts(r.get("updated_at")),
    }


class EmpresasService:
    """Gestión de la empresa autenticada, sus sucursales y sus métodos de pago."""

    def __init__(self, db: DatabaseProvider) -> None:
        self._db = db

    # =====================================================================
    # Empresa propia
    # =====================================================================

    def obtener_empresa(self, empresa_id: int) -> dict[str, Any]:
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, nombre_legal, razon_social, identificador_fiscal,
                           email, direccion, logo, activo, created_at, updated_at
                    FROM empresas
                    WHERE id = %s AND deleted_at IS NULL
                    LIMIT 1
                    """,
                    (empresa_id,),
                )
                row = cur.fetchone()
                if not row:
                    raise ERR_EMPRESA_NO_ENCONTRADA
                return _row_to_empresa(row)

    def actualizar_empresa(
        self,
        empresa_id: int,
        *,
        nombre_legal: str | None = None,
        razon_social: str | None = None,
        identificador_fiscal: str | None = None,
        email: str | None = None,
        direccion: str | None = None,
        logo: str | None = None,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        sets: list[str] = ["updated_at = %s"]
        params: list[Any] = [now]

        if nombre_legal is not None:
            nl = nombre_legal.strip()
            if not nl:
                raise err_validacion("nombre_legal no puede estar vacío")
            sets.append("nombre_legal = %s")
            params.append(nl)
        if razon_social is not None:
            rs = razon_social.strip()
            if not rs:
                raise err_validacion("razon_social no puede estar vacía")
            sets.append("razon_social = %s")
            params.append(rs)
        if identificador_fiscal is not None:
            nit = identificador_fiscal.strip()
            if not nit:
                raise err_validacion("identificador_fiscal no puede estar vacío")
            sets.append("identificador_fiscal = %s")
            params.append(nit)
        if email is not None:
            sets.append("email = %s")
            params.append(_norm_email_opt(email))
        if direccion is not None:
            sets.append("direccion = %s")
            params.append(_trim_opt(direccion))
        if logo is not None:
            sets.append("logo = %s")
            params.append(_trim_opt(logo))

        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        params.append(empresa_id)
                        cur.execute(
                            f"""
                            UPDATE empresas
                            SET {', '.join(sets)}
                            WHERE id = %s AND deleted_at IS NULL
                            """,
                            tuple(params),
                        )
                        if cur.rowcount == 0:
                            raise ERR_EMPRESA_NO_ENCONTRADA
                        cur.execute(
                            """
                            SELECT id, nombre_legal, razon_social, identificador_fiscal,
                                   email, direccion, logo, activo, created_at, updated_at
                            FROM empresas
                            WHERE id = %s AND deleted_at IS NULL
                            LIMIT 1
                            """,
                            (empresa_id,),
                        )
                        return _row_to_empresa(cur.fetchone())
        except UniqueViolation as exc:
            raise ERR_IDENTIFICADOR_FISCAL_DUPLICADO from exc

    # =====================================================================
    # Sucursales
    # =====================================================================

    def listar_sucursales(
        self,
        empresa_id: int,
        *,
        sucursal_ids_scope: list[int] | None = None,
    ) -> list[dict[str, Any]]:
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, empresa_id, ciudad_id, nombre, direccion, activo, created_at, updated_at
                    FROM sucursales
                    WHERE empresa_id = %s AND deleted_at IS NULL
                    ORDER BY id ASC
                    """,
                    (empresa_id,),
                )
                items = [_row_to_sucursal(r) for r in cur.fetchall()]
        if sucursal_ids_scope is not None:
            allowed = set(sucursal_ids_scope)
            items = [s for s in items if s["id"] in allowed]
        return items

    def crear_sucursal(
        self,
        empresa_id: int,
        *,
        nombre: str,
        direccion: str | None = None,
        ciudad_id: int | None = None,
        activo: bool = True,
    ) -> dict[str, Any]:
        nom = nombre.strip()
        if not nom or len(nom) > 150:
            raise err_validacion("nombre es obligatorio (máx 150 caracteres)")
        if ciudad_id is not None and ciudad_id <= 0:
            raise err_validacion("ciudad_id debe ser positivo")

        now = datetime.now(timezone.utc)
        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO sucursales
                                (empresa_id, ciudad_id, nombre, direccion, activo, created_at, updated_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s)
                            RETURNING id
                            """,
                            (empresa_id, ciudad_id, nom, _trim_opt(direccion), activo, now, now),
                        )
                        suc_id = int(cur.fetchone()["id"])

                        # Crear ubicación principal automática (paridad con Go CreateUbicacionDefault)
                        bod_nombre = f"Bodega Principal - {nom}"[:120]
                        cur.execute(
                            """
                            INSERT INTO inv_ubicaciones
                                (empresa_id, sucursal_id, codigo, nombre, descripcion, activo, created_at, updated_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            (
                                empresa_id,
                                suc_id,
                                f"BOD-{suc_id}",
                                bod_nombre,
                                "Ubicación principal creada automáticamente al registrar la sucursal",
                                True,
                                now,
                                now,
                            ),
                        )
                        cur.execute(
                            """
                            SELECT id, empresa_id, ciudad_id, nombre, direccion, activo, created_at, updated_at
                            FROM sucursales
                            WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
                            """,
                            (empresa_id, suc_id),
                        )
                        return _row_to_sucursal(cur.fetchone())
        except ForeignKeyViolation as exc:
            raise ERR_CIUDAD_INVALIDA from exc

    def actualizar_sucursal(
        self,
        empresa_id: int,
        sucursal_id: int,
        *,
        nombre: str | None = None,
        direccion: str | None = None,
        ciudad_id: int | None = None,
        activo: bool | None = None,
    ) -> dict[str, Any]:
        if sucursal_id <= 0:
            raise err_validacion("sucursal_id debe ser un entero positivo")
        now = datetime.now(timezone.utc)
        sets: list[str] = ["updated_at = %s"]
        params: list[Any] = [now]

        if nombre is not None:
            nom = nombre.strip()
            if not nom or len(nom) > 150:
                raise err_validacion("nombre inválido (1 a 150 caracteres)")
            sets.append("nombre = %s")
            params.append(nom)
        if direccion is not None:
            sets.append("direccion = %s")
            params.append(_trim_opt(direccion))
        if ciudad_id is not None:
            if ciudad_id <= 0:
                raise err_validacion("ciudad_id debe ser positivo")
            sets.append("ciudad_id = %s")
            params.append(ciudad_id)
        if activo is not None:
            sets.append("activo = %s")
            params.append(activo)

        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        params.extend([empresa_id, sucursal_id])
                        cur.execute(
                            f"""
                            UPDATE sucursales
                            SET {', '.join(sets)}
                            WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
                            """,
                            tuple(params),
                        )
                        if cur.rowcount == 0:
                            raise ERR_SUCURSAL_NO_ENCONTRADA
                        cur.execute(
                            """
                            SELECT id, empresa_id, ciudad_id, nombre, direccion, activo, created_at, updated_at
                            FROM sucursales
                            WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
                            """,
                            (empresa_id, sucursal_id),
                        )
                        return _row_to_sucursal(cur.fetchone())
        except ForeignKeyViolation as exc:
            raise ERR_CIUDAD_INVALIDA from exc

    def eliminar_sucursal(self, empresa_id: int, sucursal_id: int) -> None:
        if sucursal_id <= 0:
            raise err_validacion("sucursal_id debe ser un entero positivo")
        now = datetime.now(timezone.utc)
        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT id FROM sucursales
                        WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
                        """,
                        (empresa_id, sucursal_id),
                    )
                    if not cur.fetchone():
                        raise ERR_SUCURSAL_NO_ENCONTRADA
                    cur.execute(
                        """
                        SELECT COUNT(*) AS total FROM sucursales
                        WHERE empresa_id = %s AND deleted_at IS NULL
                        """,
                        (empresa_id,),
                    )
                    if int(cur.fetchone()["total"]) <= 1:
                        raise ERR_ULTIMA_SUCURSAL
                    cur.execute(
                        """
                        UPDATE sucursales
                        SET deleted_at = %s, updated_at = %s
                        WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
                        """,
                        (now, now, empresa_id, sucursal_id),
                    )

    # =====================================================================
    # Métodos de Pago
    # =====================================================================

    def listar_metodos_pago(
        self,
        empresa_id: int,
        *,
        activo: bool | None = None,
    ) -> list[dict[str, Any]]:
        conds = ["empresa_id = %s", "deleted_at IS NULL"]
        params: list[Any] = [empresa_id]
        if activo is not None:
            conds.append("activo = %s")
            params.append(activo)
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT id, empresa_id, nombre, descripcion, es_defecto, activo, created_at, updated_at
                    FROM metodos_pago
                    WHERE {' AND '.join(conds)}
                    ORDER BY es_defecto DESC, nombre ASC, id ASC
                    """,
                    tuple(params),
                )
                return [_row_to_metodo_pago(r) for r in cur.fetchall()]

    def crear_metodo_pago(
        self,
        empresa_id: int,
        *,
        nombre: str,
        descripcion: str | None = None,
        activo: bool = True,
    ) -> dict[str, Any]:
        nom = nombre.strip()
        if not nom or len(nom) > 100:
            raise err_validacion("nombre es obligatorio (máx 100 caracteres)")
        now = datetime.now(timezone.utc)
        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO metodos_pago
                                (empresa_id, nombre, descripcion, es_defecto, activo, created_at, updated_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s)
                            RETURNING id
                            """,
                            (empresa_id, nom, _trim_opt(descripcion), False, activo, now, now),
                        )
                        new_id = int(cur.fetchone()["id"])
                        cur.execute(
                            """
                            SELECT id, empresa_id, nombre, descripcion, es_defecto, activo, created_at, updated_at
                            FROM metodos_pago
                            WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
                            """,
                            (empresa_id, new_id),
                        )
                        return _row_to_metodo_pago(cur.fetchone())
        except UniqueViolation as exc:
            raise ERR_METODO_PAGO_DUPLICADO from exc

    def actualizar_metodo_pago(
        self,
        empresa_id: int,
        metodo_pago_id: int,
        *,
        nombre: str | None = None,
        descripcion: str | None = None,
        activo: bool | None = None,
    ) -> dict[str, Any]:
        if metodo_pago_id <= 0:
            raise err_validacion("metodo_pago_id debe ser un entero positivo")
        now = datetime.now(timezone.utc)
        sets: list[str] = ["updated_at = %s"]
        params: list[Any] = [now]
        if nombre is not None:
            nom = nombre.strip()
            if not nom or len(nom) > 100:
                raise err_validacion("nombre inválido (1 a 100 caracteres)")
            sets.append("nombre = %s")
            params.append(nom)
        if descripcion is not None:
            sets.append("descripcion = %s")
            params.append(_trim_opt(descripcion))
        if activo is not None:
            sets.append("activo = %s")
            params.append(activo)

        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        params.extend([empresa_id, metodo_pago_id])
                        cur.execute(
                            f"""
                            UPDATE metodos_pago
                            SET {', '.join(sets)}
                            WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
                            """,
                            tuple(params),
                        )
                        if cur.rowcount == 0:
                            raise ERR_METODO_PAGO_NO_ENCONTRADO
                        cur.execute(
                            """
                            SELECT id, empresa_id, nombre, descripcion, es_defecto, activo, created_at, updated_at
                            FROM metodos_pago
                            WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
                            """,
                            (empresa_id, metodo_pago_id),
                        )
                        return _row_to_metodo_pago(cur.fetchone())
        except UniqueViolation as exc:
            raise ERR_METODO_PAGO_DUPLICADO from exc

    def eliminar_metodo_pago(self, empresa_id: int, metodo_pago_id: int) -> None:
        if metodo_pago_id <= 0:
            raise err_validacion("metodo_pago_id debe ser un entero positivo")
        now = datetime.now(timezone.utc)
        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT id, es_defecto
                        FROM metodos_pago
                        WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
                        """,
                        (empresa_id, metodo_pago_id),
                    )
                    row = cur.fetchone()
                    if not row:
                        raise ERR_METODO_PAGO_NO_ENCONTRADO
                    if bool(row.get("es_defecto")):
                        raise ERR_METODO_PAGO_DEFECTO
                    cur.execute(
                        """
                        UPDATE metodos_pago
                        SET deleted_at = %s, updated_at = %s
                        WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
                        """,
                        (now, now, empresa_id, metodo_pago_id),
                    )
