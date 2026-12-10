"""Servicio de Listas de Precios y Detalles con paridad frente a backend/internal/precios."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from psycopg.errors import CheckViolation, ForeignKeyViolation, UniqueViolation

from tesserak_mcp.auth.service import DatabaseProvider
from tesserak_mcp.errors import (
    ERR_ARTICULOS_INVALIDOS,
    ERR_DETALLE_PRECIO_NO_ENCONTRADO,
    ERR_FECHA_INVALIDA,
    ERR_LISTA_PRECIO_DUPLICADA,
    ERR_LISTA_PRECIO_NO_ENCONTRADA,
    ERR_REFERENCIA_INVALIDA,
    ERR_VIGENCIA_INVALIDA,
    err_validacion,
)

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100
TIPOS_LISTA_VALIDOS = frozenset({"GENERAL", "MAYORISTA", "MINORISTA", "ESPECIAL"})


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


def _parse_date(raw: str) -> date:
    s = raw.strip()
    if not s:
        raise ERR_FECHA_INVALIDA
    try:
        return date.fromisoformat(s[:10]) if len(s) == 10 else datetime.fromisoformat(s.replace("Z", "+00:00")).date()
    except ValueError as exc:
        raise ERR_FECHA_INVALIDA from exc


def _parse_date_opt(raw: str | None) -> date | None:
    if raw is None or not raw.strip():
        return None
    return _parse_date(raw)


def _fmt_date(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date().isoformat()
    if isinstance(val, date):
        return val.isoformat()
    return str(val)[:10]


def _fmt_ts(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        if val.tzinfo is None:
            val = val.replace(tzinfo=timezone.utc)
        return val.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return str(val)


def _row_to_lista(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": int(row["id"]),
        "empresa_id": int(row["empresa_id"]),
        "nombre": str(row["nombre"]),
        "moneda_id": int(row["moneda_id"]),
        "tipo_lista": str(row["tipo_lista"]),
        "vigencia_desde": _fmt_date(row.get("vigencia_desde")),
        "vigencia_hasta": _fmt_date(row.get("vigencia_hasta")),
        "estado": bool(row["estado"]),
        "created_at": _fmt_ts(row.get("created_at")),
        "updated_at": _fmt_ts(row.get("updated_at")),
    }
    if row.get("moneda_codigo_iso") is not None:
        out["moneda"] = {
            "id": int(row["moneda_id"]),
            "codigo_iso": str(row["moneda_codigo_iso"]),
            "nombre_moneda": str(row.get("moneda_nombre") or ""),
            "simbolo": str(row.get("moneda_simbolo") or ""),
        }
    return out


def _row_to_detalle(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": int(row["id"]),
        "lista_precio_id": int(row["lista_precio_id"]),
        "articulo_id": int(row["articulo_id"]),
        "precio": float(row["precio"]),
        "unidad_medida_id": int(row["unidad_medida_id"]),
        "cantidad_minima": float(row["cantidad_minima"]),
        "vigencia_desde": _fmt_date(row.get("vigencia_desde")),
        "vigencia_hasta": _fmt_date(row.get("vigencia_hasta")),
        "created_at": _fmt_ts(row.get("created_at")),
        "updated_at": _fmt_ts(row.get("updated_at")),
    }
    if row.get("articulo_codigo") is not None:
        out["articulo"] = {
            "id": int(row["articulo_id"]),
            "codigo": str(row["articulo_codigo"]),
            "nombre": str(row.get("articulo_nombre") or ""),
        }
    if row.get("unidad_nombre") is not None:
        out["unidad_medida"] = {
            "id": int(row["unidad_medida_id"]),
            "nombre": str(row["unidad_nombre"]),
            "descripcion": row.get("unidad_descripcion"),
        }
    return out


class PreciosService:
    """CRUD completo de listas de precios y detalles multi-empresa."""

    def __init__(self, db: DatabaseProvider) -> None:
        self._db = db

    # =====================================================================
    # Listas de precios
    # =====================================================================

    def _find_lista_row(self, cur: Any, empresa_id: int, lista_id: int) -> dict[str, Any]:
        cur.execute(
            """
            SELECT lp.id, lp.empresa_id, lp.nombre, lp.moneda_id, lp.tipo_lista,
                   lp.vigencia_desde, lp.vigencia_hasta, lp.estado,
                   lp.created_at, lp.updated_at,
                   m.codigo_iso AS moneda_codigo_iso,
                   m.nombre_moneda AS moneda_nombre,
                   m.simbolo AS moneda_simbolo
            FROM listas_precios lp
            LEFT JOIN monedas m ON m.id = lp.moneda_id
            WHERE lp.empresa_id = %s AND lp.id = %s AND lp.deleted_at IS NULL
            """,
            (empresa_id, lista_id),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_LISTA_PRECIO_NO_ENCONTRADA
        return row

    def listar_listas(
        self,
        empresa_id: int,
        *,
        tipo_lista: str = "",
        moneda_id: int = 0,
        estado: bool | None = None,
        q: str = "",
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> dict[str, Any]:
        page, page_size = _normalize_pagination(page, page_size)
        conds = ["lp.empresa_id = %s", "lp.deleted_at IS NULL"]
        params: list[Any] = [empresa_id]

        if tipo_lista.strip():
            conds.append("lp.tipo_lista = %s")
            params.append(tipo_lista.strip().upper())
        if moneda_id > 0:
            conds.append("lp.moneda_id = %s")
            params.append(moneda_id)
        if estado is not None:
            conds.append("lp.estado = %s")
            params.append(estado)
        if q.strip():
            like = f"%{_escape_like(q.strip())}%"
            conds.append("lp.nombre ILIKE %s")
            params.append(like)

        where = " AND ".join(conds)
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT COUNT(*) AS total FROM listas_precios lp WHERE {where}",
                    tuple(params),
                )
                total = int(cur.fetchone()["total"])
                cur.execute(
                    f"""
                    SELECT lp.id, lp.empresa_id, lp.nombre, lp.moneda_id, lp.tipo_lista,
                           lp.vigencia_desde, lp.vigencia_hasta, lp.estado,
                           lp.created_at, lp.updated_at,
                           m.codigo_iso AS moneda_codigo_iso,
                           m.nombre_moneda AS moneda_nombre,
                           m.simbolo AS moneda_simbolo
                    FROM listas_precios lp
                    LEFT JOIN monedas m ON m.id = lp.moneda_id
                    WHERE {where}
                    ORDER BY lp.nombre ASC, lp.id DESC
                    LIMIT %s OFFSET %s
                    """,
                    (*params, page_size, (page - 1) * page_size),
                )
                rows = cur.fetchall()
        return {
            "data": [_row_to_lista(r) for r in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    def obtener_lista(self, empresa_id: int, lista_id: int) -> dict[str, Any]:
        if lista_id <= 0:
            raise err_validacion("lista_id debe ser un entero positivo")
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                return _row_to_lista(self._find_lista_row(cur, empresa_id, lista_id))

    def crear_lista(
        self,
        empresa_id: int,
        *,
        nombre: str,
        moneda_id: int,
        tipo_lista: str,
        vigencia_desde: str,
        vigencia_hasta: str | None = None,
        estado: bool = True,
    ) -> dict[str, Any]:
        nombre_clean = nombre.strip()
        if not nombre_clean:
            raise err_validacion("nombre es obligatorio")
        if moneda_id <= 0:
            raise err_validacion("moneda_id es obligatorio")
        tipo_clean = tipo_lista.strip().upper()
        if tipo_clean not in TIPOS_LISTA_VALIDOS:
            raise err_validacion(
                f"tipo_lista debe ser uno de: {', '.join(sorted(TIPOS_LISTA_VALIDOS))}"
            )
        desde = _parse_date(vigencia_desde)
        hasta = _parse_date_opt(vigencia_hasta)
        if hasta is not None and hasta < desde:
            raise ERR_VIGENCIA_INVALIDA

        now = datetime.now(timezone.utc)
        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO listas_precios
                                (empresa_id, nombre, moneda_id, tipo_lista,
                                 vigencia_desde, vigencia_hasta, estado, created_at, updated_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                            RETURNING id
                            """,
                            (
                                empresa_id,
                                nombre_clean,
                                moneda_id,
                                tipo_clean,
                                desde,
                                hasta,
                                estado,
                                now,
                                now,
                            ),
                        )
                        new_id = int(cur.fetchone()["id"])
                        return _row_to_lista(self._find_lista_row(cur, empresa_id, new_id))
        except UniqueViolation as exc:
            raise ERR_LISTA_PRECIO_DUPLICADA from exc
        except ForeignKeyViolation as exc:
            raise ERR_REFERENCIA_INVALIDA from exc
        except CheckViolation as exc:
            raise ERR_VIGENCIA_INVALIDA from exc

    def actualizar_lista(
        self,
        empresa_id: int,
        lista_id: int,
        *,
        nombre: str | None = None,
        moneda_id: int | None = None,
        tipo_lista: str | None = None,
        vigencia_desde: str | None = None,
        vigencia_hasta: str | None = None,
        limpiar_vigencia_hasta: bool = False,
        estado: bool | None = None,
    ) -> dict[str, Any]:
        if lista_id <= 0:
            raise err_validacion("lista_id debe ser un entero positivo")
        now = datetime.now(timezone.utc)
        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        actual = self._find_lista_row(cur, empresa_id, lista_id)
                        eff_desde = actual["vigencia_desde"]
                        if isinstance(eff_desde, datetime):
                            eff_desde = eff_desde.date()
                        elif isinstance(eff_desde, str):
                            eff_desde = _parse_date(eff_desde)

                        eff_hasta = actual.get("vigencia_hasta")
                        if isinstance(eff_hasta, datetime):
                            eff_hasta = eff_hasta.date()
                        elif isinstance(eff_hasta, str):
                            eff_hasta = _parse_date(eff_hasta)

                        sets: list[str] = []
                        params: list[Any] = []

                        if nombre is not None:
                            n = nombre.strip()
                            if not n:
                                raise err_validacion("nombre no puede estar vacío")
                            sets.append("nombre = %s")
                            params.append(n)
                        if moneda_id is not None:
                            if moneda_id <= 0:
                                raise err_validacion("moneda_id debe ser positivo")
                            sets.append("moneda_id = %s")
                            params.append(moneda_id)
                        if tipo_lista is not None:
                            tl = tipo_lista.strip().upper()
                            if tl not in TIPOS_LISTA_VALIDOS:
                                raise err_validacion(
                                    f"tipo_lista debe ser uno de: {', '.join(sorted(TIPOS_LISTA_VALIDOS))}"
                                )
                            sets.append("tipo_lista = %s")
                            params.append(tl)
                        if vigencia_desde is not None:
                            d = _parse_date(vigencia_desde)
                            eff_desde = d
                            sets.append("vigencia_desde = %s")
                            params.append(d)
                        if limpiar_vigencia_hasta:
                            eff_hasta = None
                            sets.append("vigencia_hasta = %s")
                            params.append(None)
                        elif vigencia_hasta is not None:
                            h = _parse_date_opt(vigencia_hasta)
                            eff_hasta = h
                            sets.append("vigencia_hasta = %s")
                            params.append(h)

                        if eff_hasta is not None and eff_desde is not None and eff_hasta < eff_desde:
                            raise ERR_VIGENCIA_INVALIDA

                        if estado is not None:
                            sets.append("estado = %s")
                            params.append(estado)

                        if sets:
                            sets.append("updated_at = %s")
                            params.append(now)
                            params.extend([empresa_id, lista_id])
                            cur.execute(
                                f"""
                                UPDATE listas_precios
                                SET {', '.join(sets)}
                                WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
                                """,
                                tuple(params),
                            )
                        return _row_to_lista(self._find_lista_row(cur, empresa_id, lista_id))
        except UniqueViolation as exc:
            raise ERR_LISTA_PRECIO_DUPLICADA from exc
        except ForeignKeyViolation as exc:
            raise ERR_REFERENCIA_INVALIDA from exc
        except CheckViolation as exc:
            raise ERR_VIGENCIA_INVALIDA from exc

    def eliminar_lista(self, empresa_id: int, lista_id: int) -> None:
        if lista_id <= 0:
            raise err_validacion("lista_id debe ser un entero positivo")
        now = datetime.now(timezone.utc)
        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE listas_precios
                        SET deleted_at = %s, updated_at = %s
                        WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
                        """,
                        (now, now, empresa_id, lista_id),
                    )
                    if cur.rowcount == 0:
                        raise ERR_LISTA_PRECIO_NO_ENCONTRADA

    # =====================================================================
    # Detalles de lista de precios
    # =====================================================================

    def _find_detalle_row(self, cur: Any, lista_id: int, detalle_id: int) -> dict[str, Any]:
        cur.execute(
            """
            SELECT d.id, d.lista_precio_id, d.articulo_id, d.precio,
                   d.unidad_medida_id, d.cantidad_minima,
                   d.vigencia_desde, d.vigencia_hasta,
                   d.created_at, d.updated_at,
                   a.codigo AS articulo_codigo, a.nombre AS articulo_nombre,
                   u.nombre AS unidad_nombre, u.descripcion AS unidad_descripcion
            FROM lista_precios_detalle d
            LEFT JOIN articulos a ON a.id = d.articulo_id
            LEFT JOIN unidades_medida u ON u.id = d.unidad_medida_id
            WHERE d.lista_precio_id = %s AND d.id = %s
            """,
            (lista_id, detalle_id),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_DETALLE_PRECIO_NO_ENCONTRADO
        return row

    def _verificar_articulo_empresa(self, cur: Any, empresa_id: int, articulo_id: int) -> None:
        cur.execute(
            """
            SELECT 1 FROM articulos
            WHERE id = %s AND empresa_id = %s AND deleted_at IS NULL
            """,
            (articulo_id, empresa_id),
        )
        if not cur.fetchone():
            raise ERR_ARTICULOS_INVALIDOS

    def listar_detalles(
        self,
        empresa_id: int,
        lista_id: int,
        *,
        articulo_id: int = 0,
        unidad_medida_id: int = 0,
        q: str = "",
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> dict[str, Any]:
        if lista_id <= 0:
            raise err_validacion("lista_id debe ser un entero positivo")
        page, page_size = _normalize_pagination(page, page_size)

        with self._db.connection() as conn:
            with conn.cursor() as cur:
                self._find_lista_row(cur, empresa_id, lista_id)

                conds = ["d.lista_precio_id = %s"]
                params: list[Any] = [lista_id]
                if articulo_id > 0:
                    conds.append("d.articulo_id = %s")
                    params.append(articulo_id)
                if unidad_medida_id > 0:
                    conds.append("d.unidad_medida_id = %s")
                    params.append(unidad_medida_id)
                if q.strip():
                    like = f"%{_escape_like(q.strip())}%"
                    conds.append("(a.codigo ILIKE %s OR a.nombre ILIKE %s)")
                    params.extend([like, like])

                where = " AND ".join(conds)
                cur.execute(
                    f"""
                    SELECT COUNT(*) AS total
                    FROM lista_precios_detalle d
                    LEFT JOIN articulos a ON a.id = d.articulo_id
                    WHERE {where}
                    """,
                    tuple(params),
                )
                total = int(cur.fetchone()["total"])

                cur.execute(
                    f"""
                    SELECT d.id, d.lista_precio_id, d.articulo_id, d.precio,
                           d.unidad_medida_id, d.cantidad_minima,
                           d.vigencia_desde, d.vigencia_hasta,
                           d.created_at, d.updated_at,
                           a.codigo AS articulo_codigo, a.nombre AS articulo_nombre,
                           u.nombre AS unidad_nombre, u.descripcion AS unidad_descripcion
                    FROM lista_precios_detalle d
                    LEFT JOIN articulos a ON a.id = d.articulo_id
                    LEFT JOIN unidades_medida u ON u.id = d.unidad_medida_id
                    WHERE {where}
                    ORDER BY d.articulo_id ASC, d.cantidad_minima ASC, d.id DESC
                    LIMIT %s OFFSET %s
                    """,
                    (*params, page_size, (page - 1) * page_size),
                )
                rows = cur.fetchall()
        return {
            "data": [_row_to_detalle(r) for r in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    def obtener_detalle(self, empresa_id: int, lista_id: int, detalle_id: int) -> dict[str, Any]:
        if lista_id <= 0 or detalle_id <= 0:
            raise err_validacion("lista_id y detalle_id deben ser enteros positivos")
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                self._find_lista_row(cur, empresa_id, lista_id)
                return _row_to_detalle(self._find_detalle_row(cur, lista_id, detalle_id))

    def crear_detalle(
        self,
        empresa_id: int,
        lista_id: int,
        *,
        articulo_id: int,
        precio: float,
        unidad_medida_id: int,
        cantidad_minima: float = 1.0,
        vigencia_desde: str | None = None,
        vigencia_hasta: str | None = None,
    ) -> dict[str, Any]:
        if lista_id <= 0:
            raise err_validacion("lista_id debe ser un entero positivo")
        if articulo_id <= 0 or unidad_medida_id <= 0:
            raise err_validacion("articulo_id y unidad_medida_id son obligatorios")
        if precio < 0:
            raise err_validacion("precio debe ser mayor o igual a 0")
        if cantidad_minima <= 0:
            raise err_validacion("cantidad_minima debe ser mayor que 0")

        desde = _parse_date_opt(vigencia_desde)
        hasta = _parse_date_opt(vigencia_hasta)
        if desde is not None and hasta is not None and hasta < desde:
            raise ERR_VIGENCIA_INVALIDA

        now = datetime.now(timezone.utc)
        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        self._find_lista_row(cur, empresa_id, lista_id)
                        self._verificar_articulo_empresa(cur, empresa_id, articulo_id)
                        cur.execute(
                            """
                            INSERT INTO lista_precios_detalle
                                (lista_precio_id, articulo_id, precio, unidad_medida_id,
                                 cantidad_minima, vigencia_desde, vigencia_hasta, created_at, updated_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                            RETURNING id
                            """,
                            (
                                lista_id,
                                articulo_id,
                                precio,
                                unidad_medida_id,
                                cantidad_minima,
                                desde,
                                hasta,
                                now,
                                now,
                            ),
                        )
                        new_id = int(cur.fetchone()["id"])
                        return _row_to_detalle(self._find_detalle_row(cur, lista_id, new_id))
        except ForeignKeyViolation as exc:
            raise ERR_REFERENCIA_INVALIDA from exc
        except CheckViolation as exc:
            raise ERR_VIGENCIA_INVALIDA from exc

    def actualizar_detalle(
        self,
        empresa_id: int,
        lista_id: int,
        detalle_id: int,
        *,
        articulo_id: int | None = None,
        precio: float | None = None,
        unidad_medida_id: int | None = None,
        cantidad_minima: float | None = None,
        vigencia_desde: str | None = None,
        vigencia_hasta: str | None = None,
        limpiar_vigencia_desde: bool = False,
        limpiar_vigencia_hasta: bool = False,
    ) -> dict[str, Any]:
        if lista_id <= 0 or detalle_id <= 0:
            raise err_validacion("lista_id y detalle_id deben ser enteros positivos")
        now = datetime.now(timezone.utc)
        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        self._find_lista_row(cur, empresa_id, lista_id)
                        actual = self._find_detalle_row(cur, lista_id, detalle_id)

                        eff_desde = actual.get("vigencia_desde")
                        if isinstance(eff_desde, datetime):
                            eff_desde = eff_desde.date()
                        elif isinstance(eff_desde, str):
                            eff_desde = _parse_date(eff_desde)

                        eff_hasta = actual.get("vigencia_hasta")
                        if isinstance(eff_hasta, datetime):
                            eff_hasta = eff_hasta.date()
                        elif isinstance(eff_hasta, str):
                            eff_hasta = _parse_date(eff_hasta)

                        sets: list[str] = []
                        params: list[Any] = []

                        if articulo_id is not None:
                            self._verificar_articulo_empresa(cur, empresa_id, articulo_id)
                            sets.append("articulo_id = %s")
                            params.append(articulo_id)
                        if precio is not None:
                            if precio < 0:
                                raise err_validacion("precio debe ser mayor o igual a 0")
                            sets.append("precio = %s")
                            params.append(precio)
                        if unidad_medida_id is not None:
                            if unidad_medida_id <= 0:
                                raise err_validacion("unidad_medida_id debe ser positivo")
                            sets.append("unidad_medida_id = %s")
                            params.append(unidad_medida_id)
                        if cantidad_minima is not None:
                            if cantidad_minima <= 0:
                                raise err_validacion("cantidad_minima debe ser mayor que 0")
                            sets.append("cantidad_minima = %s")
                            params.append(cantidad_minima)
                        if limpiar_vigencia_desde:
                            eff_desde = None
                            sets.append("vigencia_desde = %s")
                            params.append(None)
                        elif vigencia_desde is not None:
                            eff_desde = _parse_date_opt(vigencia_desde)
                            sets.append("vigencia_desde = %s")
                            params.append(eff_desde)
                        if limpiar_vigencia_hasta:
                            eff_hasta = None
                            sets.append("vigencia_hasta = %s")
                            params.append(None)
                        elif vigencia_hasta is not None:
                            eff_hasta = _parse_date_opt(vigencia_hasta)
                            sets.append("vigencia_hasta = %s")
                            params.append(eff_hasta)

                        if eff_desde is not None and eff_hasta is not None and eff_hasta < eff_desde:
                            raise ERR_VIGENCIA_INVALIDA

                        if sets:
                            sets.append("updated_at = %s")
                            params.append(now)
                            params.extend([lista_id, detalle_id])
                            cur.execute(
                                f"""
                                UPDATE lista_precios_detalle
                                SET {', '.join(sets)}
                                WHERE lista_precio_id = %s AND id = %s
                                """,
                                tuple(params),
                            )
                        return _row_to_detalle(self._find_detalle_row(cur, lista_id, detalle_id))
        except ForeignKeyViolation as exc:
            raise ERR_REFERENCIA_INVALIDA from exc
        except CheckViolation as exc:
            raise ERR_VIGENCIA_INVALIDA from exc

    def eliminar_detalle(self, empresa_id: int, lista_id: int, detalle_id: int) -> None:
        if lista_id <= 0 or detalle_id <= 0:
            raise err_validacion("lista_id y detalle_id deben ser enteros positivos")
        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    self._find_lista_row(cur, empresa_id, lista_id)
                    cur.execute(
                        "DELETE FROM lista_precios_detalle WHERE lista_precio_id = %s AND id = %s",
                        (lista_id, detalle_id),
                    )
                    if cur.rowcount == 0:
                        raise ERR_DETALLE_PRECIO_NO_ENCONTRADO
