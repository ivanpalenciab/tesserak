"""Servicio de Consecutivos con paridad exacta frente a backend/internal/consecutivos."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from psycopg.errors import ForeignKeyViolation, UniqueViolation

from tesserak_mcp.auth.service import DatabaseProvider
from tesserak_mcp.errors import (
    ERR_REFERENCIA_INVALIDA,
    ERR_SECUENCIA_DUPLICADA,
    ERR_SECUENCIA_NO_ENCONTRADA,
    ERR_TIPO_DOCUMENTO_DUPLICADO,
    err_validacion,
)
from tesserak_mcp.ventas.hooks import calcular_clave_periodo, formatear_consecutivo

FRECUENCIAS_VALIDAS = frozenset({"NUNCA", "ANUAL", "MENSUAL"})


def _trim_opt(val: str | None) -> str | None:
    if val is None:
        return None
    s = val.strip()
    return s if s else None


def _fmt_ts(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        if val.tzinfo is None:
            val = val.replace(tzinfo=timezone.utc)
        return val.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return str(val)


def _row_to_tipo(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "codigo": str(r["codigo"]),
        "nombre": str(r.get("nombre") or r["codigo"]),
        "descripcion": r.get("descripcion"),
        "prefijo_defecto": str(r["prefijo_defecto"]),
        "activo": bool(r.get("activo", True)),
        "created_at": _fmt_ts(r.get("created_at")),
        "updated_at": _fmt_ts(r.get("updated_at")),
    }


def _row_to_secuencia(r: dict[str, Any], now: datetime) -> dict[str, Any]:
    frecuencia = str(r["frecuencia_reinicio"])
    clave_actual = calcular_clave_periodo(frecuencia, now)
    sig = int(r["siguiente_numero"])
    clave_reg = r.get("clave_periodo")
    if clave_actual is not None and clave_reg != clave_actual:
        sig_preview = 1
    else:
        sig_preview = sig
    relleno = int(r["longitud_relleno"])
    prefijo = str(r["prefijo"])

    out: dict[str, Any] = {
        "id": int(r["id"]),
        "empresa_id": int(r["empresa_id"]),
        "tipo_documento_id": int(r["tipo_documento_id"]),
        "tipo_documento_codigo": str(r.get("tipo_codigo") or ""),
        "tipo_documento_nombre": str(r.get("tipo_nombre") or ""),
        "prefijo": prefijo,
        "siguiente_numero": sig,
        "longitud_relleno": relleno,
        "frecuencia_reinicio": frecuencia,
        "clave_periodo": clave_reg,
        "activo": bool(r["activo"]),
        "vista_previa": formatear_consecutivo(prefijo, clave_actual, relleno, sig_preview),
        "created_at": _fmt_ts(r.get("created_at")),
        "updated_at": _fmt_ts(r.get("updated_at")),
    }
    return out


class ConsecutivosService:
    """Administración de tipos de documento y secuencias de numeración por empresa."""

    def __init__(self, db: DatabaseProvider) -> None:
        self._db = db

    def listar_tipos(self) -> list[dict[str, Any]]:
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, codigo, nombre, descripcion, prefijo_defecto, activo, created_at, updated_at
                    FROM tipos_documento
                    ORDER BY id ASC
                    """
                )
                return [_row_to_tipo(r) for r in cur.fetchall()]

    def crear_tipo(
        self,
        *,
        codigo: str,
        nombre: str,
        prefijo_defecto: str,
        descripcion: str | None = None,
        activo: bool = True,
    ) -> dict[str, Any]:
        cod = codigo.strip().upper()
        nom = nombre.strip()
        pref = prefijo_defecto.strip().upper()
        if not cod or len(cod) > 30:
            raise err_validacion("codigo es obligatorio (máx 30 caracteres)")
        if not nom or len(nom) > 100:
            raise err_validacion("nombre es obligatorio (máx 100 caracteres)")
        if not pref or len(pref) > 20:
            raise err_validacion("prefijo_defecto es obligatorio (máx 20 caracteres)")

        now = datetime.now(timezone.utc)
        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO tipos_documento
                                (codigo, nombre, descripcion, prefijo_defecto, activo, created_at, updated_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s)
                            RETURNING id
                            """,
                            (cod, nom, _trim_opt(descripcion), pref, activo, now, now),
                        )
                        new_id = int(cur.fetchone()["id"])
                        cur.execute(
                            """
                            SELECT id, codigo, nombre, descripcion, prefijo_defecto, activo, created_at, updated_at
                            FROM tipos_documento
                            WHERE id = %s
                            """,
                            (new_id,),
                        )
                        return _row_to_tipo(cur.fetchone())
        except UniqueViolation as exc:
            raise ERR_TIPO_DOCUMENTO_DUPLICADO from exc

    def _find_secuencia_row(self, cur: Any, empresa_id: int, seq_id: int) -> dict[str, Any]:
        cur.execute(
            """
            SELECT s.id, s.empresa_id, s.tipo_documento_id, s.prefijo,
                   s.siguiente_numero, s.longitud_relleno, s.frecuencia_reinicio,
                   s.clave_periodo, s.activo, s.created_at, s.updated_at,
                   td.codigo AS tipo_codigo, td.nombre AS tipo_nombre
            FROM secuencias_documento s
            LEFT JOIN tipos_documento td ON td.id = s.tipo_documento_id
            WHERE s.empresa_id = %s AND s.id = %s
            """,
            (empresa_id, seq_id),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_SECUENCIA_NO_ENCONTRADA
        return row

    def listar_secuencias(self, empresa_id: int) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc)
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT s.id, s.empresa_id, s.tipo_documento_id, s.prefijo,
                           s.siguiente_numero, s.longitud_relleno, s.frecuencia_reinicio,
                           s.clave_periodo, s.activo, s.created_at, s.updated_at,
                           td.codigo AS tipo_codigo, td.nombre AS tipo_nombre
                    FROM secuencias_documento s
                    LEFT JOIN tipos_documento td ON td.id = s.tipo_documento_id
                    WHERE s.empresa_id = %s
                    ORDER BY s.tipo_documento_id ASC, s.id ASC
                    """,
                    (empresa_id,),
                )
                return [_row_to_secuencia(r, now) for r in cur.fetchall()]

    def crear_secuencia(
        self,
        empresa_id: int,
        *,
        tipo_documento_id: int,
        prefijo: str,
        siguiente_numero: int = 1,
        longitud_relleno: int = 6,
        frecuencia_reinicio: str = "NUNCA",
        activo: bool = True,
    ) -> dict[str, Any]:
        if tipo_documento_id <= 0:
            raise err_validacion("tipo_documento_id es obligatorio")
        pref = prefijo.strip().upper()
        if not pref or len(pref) > 20:
            raise err_validacion("prefijo es obligatorio (máx 20 caracteres)")
        if siguiente_numero < 1:
            raise err_validacion("siguiente_numero debe ser >= 1")
        if not (1 <= longitud_relleno <= 12):
            raise err_validacion("longitud_relleno debe estar entre 1 y 12")
        frec = (frecuencia_reinicio or "NUNCA").strip().upper()
        if frec not in FRECUENCIAS_VALIDAS:
            raise err_validacion(
                f"frecuencia_reinicio inválida; permitidas: {', '.join(sorted(FRECUENCIAS_VALIDAS))}"
            )

        now = datetime.now(timezone.utc)
        clave = calcular_clave_periodo(frec, now)
        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO secuencias_documento
                                (empresa_id, tipo_documento_id, prefijo, siguiente_numero,
                                 longitud_relleno, frecuencia_reinicio, clave_periodo,
                                 activo, created_at, updated_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            RETURNING id
                            """,
                            (
                                empresa_id,
                                tipo_documento_id,
                                pref,
                                siguiente_numero,
                                longitud_relleno,
                                frec,
                                clave,
                                activo,
                                now,
                                now,
                            ),
                        )
                        new_id = int(cur.fetchone()["id"])
                        row = self._find_secuencia_row(cur, empresa_id, new_id)
                        return _row_to_secuencia(row, now)
        except UniqueViolation as exc:
            raise ERR_SECUENCIA_DUPLICADA from exc
        except ForeignKeyViolation as exc:
            raise ERR_REFERENCIA_INVALIDA from exc

    def actualizar_secuencia(
        self,
        empresa_id: int,
        secuencia_id: int,
        *,
        prefijo: str | None = None,
        siguiente_numero: int | None = None,
        longitud_relleno: int | None = None,
        frecuencia_reinicio: str | None = None,
        activo: bool | None = None,
    ) -> dict[str, Any]:
        if secuencia_id <= 0:
            raise err_validacion("secuencia_id debe ser un entero positivo")
        now = datetime.now(timezone.utc)
        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    actual = self._find_secuencia_row(cur, empresa_id, secuencia_id)
                    sets: list[str] = ["updated_at = %s"]
                    params: list[Any] = [now]

                    if prefijo is not None:
                        pref = prefijo.strip().upper()
                        if not pref or len(pref) > 20:
                            raise err_validacion("prefijo inválido (1 a 20 caracteres)")
                        sets.append("prefijo = %s")
                        params.append(pref)
                    if siguiente_numero is not None:
                        if siguiente_numero < 1:
                            raise err_validacion("siguiente_numero debe ser >= 1")
                        sets.append("siguiente_numero = %s")
                        params.append(siguiente_numero)
                    if longitud_relleno is not None:
                        if not (1 <= longitud_relleno <= 12):
                            raise err_validacion("longitud_relleno debe estar entre 1 y 12")
                        sets.append("longitud_relleno = %s")
                        params.append(longitud_relleno)
                    if frecuencia_reinicio is not None:
                        frec = frecuencia_reinicio.strip().upper()
                        if frec not in FRECUENCIAS_VALIDAS:
                            raise err_validacion("frecuencia_reinicio inválida")
                        sets.append("frecuencia_reinicio = %s")
                        params.append(frec)
                        if frec != str(actual["frecuencia_reinicio"]):
                            sets.append("clave_periodo = %s")
                            params.append(calcular_clave_periodo(frec, now))
                    if activo is not None:
                        sets.append("activo = %s")
                        params.append(activo)

                    params.extend([empresa_id, secuencia_id])
                    cur.execute(
                        f"""
                        UPDATE secuencias_documento
                        SET {', '.join(sets)}
                        WHERE empresa_id = %s AND id = %s
                        """,
                        tuple(params),
                    )
                    updated = self._find_secuencia_row(cur, empresa_id, secuencia_id)
                    return _row_to_secuencia(updated, now)
