"""Servicio de Inventario con paridad exacta frente a backend/internal/inventario."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from psycopg.errors import ForeignKeyViolation, UniqueViolation

from tesserak_mcp.auth.service import DatabaseProvider
from tesserak_mcp.errors import (
    ERR_CODIGO_UBICACION_DUPLICADO,
    ERR_DOCUMENTO_INV_NO_ENCONTRADO,
    ERR_FECHA_INVALIDA,
    ERR_FECHAS_INVALIDAS,
    ERR_REFERENCIA_INVALIDA,
    ERR_TIPO_MOV_INVALIDO,
    ERR_TRASLADO_MISMA_UBICACION,
    ERR_UBICACION_NO_ENCONTRADA,
    ERR_UBICACION_REQUERIDA,
    err_stock_insuficiente,
    err_validacion,
)
from tesserak_mcp.ventas.hooks import TIPO_DOC_INVENTARIO, generar_consecutivo_tx
from tesserak_mcp.ventas.models import round4

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100

NATURALEZA_ENTRADA = "ENTRADA"
NATURALEZA_SALIDA = "SALIDA"
NATURALEZA_TRASLADO = "TRASLADO"
ESTADO_APLICADO = "APLICADO"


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


def _trim_opt(val: str | None) -> str | None:
    if val is None:
        return None
    s = val.strip()
    return s if s else None


def _parse_timestamp(raw: str) -> datetime:
    s = raw.strip()
    if not s:
        raise ERR_FECHA_INVALIDA
    try:
        if len(s) == 10:
            d = date.fromisoformat(s)
            return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError as exc:
        raise ERR_FECHA_INVALIDA from exc


def _fmt_ts(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        if val.tzinfo is None:
            val = val.replace(tzinfo=timezone.utc)
        return val.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return str(val)


def _row_to_ubicacion(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": int(row["id"]),
        "empresa_id": int(row["empresa_id"]),
        "sucursal_id": int(row["sucursal_id"]),
        "codigo": str(row["codigo"]),
        "nombre": str(row["nombre"]),
        "descripcion": row.get("descripcion"),
        "activo": bool(row["activo"]),
        "created_at": _fmt_ts(row.get("created_at")),
        "updated_at": _fmt_ts(row.get("updated_at")),
    }
    if row.get("sucursal_nombre") is not None:
        out["sucursal"] = {
            "id": int(row["sucursal_id"]),
            "nombre": str(row["sucursal_nombre"]),
            "activo": bool(row.get("sucursal_activo", True)),
        }
    return out


def _row_to_stock(row: dict[str, Any]) -> dict[str, Any]:
    cantidad = float(row["cantidad"])
    costo_promedio = float(row["costo_promedio"])
    out: dict[str, Any] = {
        "id": int(row["id"]),
        "empresa_id": int(row["empresa_id"]),
        "articulo_id": int(row["articulo_id"]),
        "ubicacion_id": int(row["ubicacion_id"]),
        "cantidad": cantidad,
        "costo_promedio": costo_promedio,
        "valor_total": round4(cantidad * costo_promedio),
        "updated_at": _fmt_ts(row.get("updated_at")),
    }
    if row.get("articulo_codigo") is not None:
        out["articulo"] = {
            "id": int(row["articulo_id"]),
            "codigo": str(row["articulo_codigo"]),
            "nombre": str(row.get("articulo_nombre") or ""),
        }
    if row.get("ubicacion_codigo") is not None:
        out["ubicacion"] = {
            "id": int(row["ubicacion_id"]),
            "sucursal_id": int(row["ubicacion_sucursal_id"]),
            "codigo": str(row["ubicacion_codigo"]),
            "nombre": str(row.get("ubicacion_nombre") or ""),
        }
    return out


def _row_to_documento(
    row: dict[str, Any],
    detalles: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": int(row["id"]),
        "empresa_id": int(row["empresa_id"]),
        "sucursal_id": int(row["sucursal_id"]),
        "tipo_movimiento_id": int(row["tipo_movimiento_id"]),
        "consecutivo": str(row["consecutivo"]),
        "fecha": _fmt_ts(row.get("fecha")),
        "tercero_id": int(row["tercero_id"]) if row.get("tercero_id") is not None else None,
        "motivo": str(row["motivo"]),
        "observaciones": row.get("observaciones"),
        "documento_origen_tipo": row.get("documento_origen_tipo"),
        "documento_origen_id": (
            int(row["documento_origen_id"]) if row.get("documento_origen_id") is not None else None
        ),
        "usuario_id": int(row["usuario_id"]),
        "estado": str(row["estado"]),
        "created_at": _fmt_ts(row.get("created_at")),
        "updated_at": _fmt_ts(row.get("updated_at")),
    }
    if row.get("sucursal_nombre") is not None:
        out["sucursal"] = {
            "id": int(row["sucursal_id"]),
            "nombre": str(row["sucursal_nombre"]),
        }
    if row.get("tipo_mov_codigo") is not None:
        out["tipo_movimiento"] = {
            "id": int(row["tipo_movimiento_id"]),
            "codigo": str(row["tipo_mov_codigo"]),
            "nombre": str(row.get("tipo_mov_nombre") or ""),
            "naturaleza": str(row.get("tipo_mov_naturaleza") or ""),
        }
    if row.get("tercero_id") is not None and row.get("tercero_razon_social") is not None:
        out["tercero"] = {
            "id": int(row["tercero_id"]),
            "razon_social": str(row["tercero_razon_social"]),
        }
    if row.get("usuario_nombres") is not None:
        full_name = f"{row['usuario_nombres']} {row.get('usuario_apellidos') or ''}".strip()
        out["usuario"] = {
            "id": int(row["usuario_id"]),
            "nombre": full_name,
        }
    if detalles is not None:
        out["detalles"] = detalles
    return out


class InventarioService:
    """Servicio de sucursales, ubicaciones, stock materializado y Kardex atómico."""

    def __init__(self, db: DatabaseProvider) -> None:
        self._db = db

    # =====================================================================
    # Sucursales y tipos de movimiento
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
                    SELECT id, nombre, activo
                    FROM sucursales
                    WHERE empresa_id = %s AND deleted_at IS NULL AND activo = TRUE
                    ORDER BY nombre ASC, id ASC
                    """,
                    (empresa_id,),
                )
                rows = cur.fetchall()
        out = [
            {"id": int(r["id"]), "nombre": str(r["nombre"]), "activo": bool(r["activo"])}
            for r in rows
        ]
        if sucursal_ids_scope is not None:
            allowed = set(sucursal_ids_scope)
            out = [s for s in out if s["id"] in allowed]
        return out

    def listar_tipos_movimiento(self) -> list[dict[str, Any]]:
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, codigo, nombre, naturaleza, descripcion, activo
                    FROM inv_tipos_movimiento
                    WHERE activo = TRUE
                    ORDER BY id ASC
                    """
                )
                rows = cur.fetchall()
        return [
            {
                "id": int(r["id"]),
                "codigo": str(r["codigo"]),
                "nombre": str(r["nombre"]),
                "naturaleza": str(r["naturaleza"]),
                "descripcion": r.get("descripcion"),
                "activo": bool(r["activo"]),
            }
            for r in rows
        ]

    # =====================================================================
    # Ubicaciones (Bodegas)
    # =====================================================================

    def _find_ubicacion_row(self, cur: Any, empresa_id: int, ubicacion_id: int) -> dict[str, Any]:
        cur.execute(
            """
            SELECT u.id, u.empresa_id, u.sucursal_id, u.codigo, u.nombre,
                   u.descripcion, u.activo, u.created_at, u.updated_at,
                   s.nombre AS sucursal_nombre, s.activo AS sucursal_activo
            FROM inv_ubicaciones u
            LEFT JOIN sucursales s ON s.id = u.sucursal_id
            WHERE u.empresa_id = %s AND u.id = %s AND u.deleted_at IS NULL
            """,
            (empresa_id, ubicacion_id),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_UBICACION_NO_ENCONTRADA
        return row

    def obtener_ubicacion(self, empresa_id: int, ubicacion_id: int) -> dict[str, Any]:
        if ubicacion_id <= 0:
            raise err_validacion("ubicacion_id debe ser un entero positivo")
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                return _row_to_ubicacion(self._find_ubicacion_row(cur, empresa_id, ubicacion_id))

    def listar_ubicaciones(
        self,
        empresa_id: int,
        *,
        sucursal_id: int = 0,
        activo: bool | None = None,
        q: str = "",
        sucursal_ids_scope: list[int] | None = None,
    ) -> list[dict[str, Any]]:
        conds = ["u.empresa_id = %s", "u.deleted_at IS NULL"]
        params: list[Any] = [empresa_id]
        if sucursal_id > 0:
            conds.append("u.sucursal_id = %s")
            params.append(sucursal_id)
        if activo is not None:
            conds.append("u.activo = %s")
            params.append(activo)
        if q.strip():
            like = f"%{_escape_like(q.strip())}%"
            conds.append("(u.codigo ILIKE %s OR u.nombre ILIKE %s OR u.descripcion ILIKE %s)")
            params.extend([like, like, like])

        where = " AND ".join(conds)
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT u.id, u.empresa_id, u.sucursal_id, u.codigo, u.nombre,
                           u.descripcion, u.activo, u.created_at, u.updated_at,
                           s.nombre AS sucursal_nombre, s.activo AS sucursal_activo
                    FROM inv_ubicaciones u
                    LEFT JOIN sucursales s ON s.id = u.sucursal_id
                    WHERE {where}
                    ORDER BY u.nombre ASC, u.id ASC
                    """,
                    tuple(params),
                )
                rows = cur.fetchall()
        items = [_row_to_ubicacion(r) for r in rows]
        if sucursal_ids_scope is not None:
            allowed = set(sucursal_ids_scope)
            items = [u for u in items if u["sucursal_id"] in allowed]
        return items

    def crear_ubicacion(
        self,
        empresa_id: int,
        sucursal_default_id: int,
        *,
        codigo: str,
        nombre: str,
        sucursal_id: int | None = None,
        descripcion: str | None = None,
        activo: bool = True,
    ) -> dict[str, Any]:
        cod = codigo.strip().upper()
        nom = nombre.strip()
        if not cod or not nom:
            raise err_validacion("codigo y nombre son obligatorios")
        target_suc = sucursal_id if sucursal_id is not None else sucursal_default_id
        if target_suc <= 0:
            raise err_validacion("sucursal_id es obligatorio")

        now = datetime.now(timezone.utc)
        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO inv_ubicaciones
                                (empresa_id, sucursal_id, codigo, nombre, descripcion, activo, created_at, updated_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                            RETURNING id
                            """,
                            (empresa_id, target_suc, cod, nom, _trim_opt(descripcion), activo, now, now),
                        )
                        new_id = int(cur.fetchone()["id"])
                        return _row_to_ubicacion(self._find_ubicacion_row(cur, empresa_id, new_id))
        except UniqueViolation as exc:
            raise ERR_CODIGO_UBICACION_DUPLICADO from exc
        except ForeignKeyViolation as exc:
            raise ERR_REFERENCIA_INVALIDA from exc

    def actualizar_ubicacion(
        self,
        empresa_id: int,
        ubicacion_id: int,
        *,
        sucursal_id: int | None = None,
        codigo: str | None = None,
        nombre: str | None = None,
        descripcion: str | None = None,
        activo: bool | None = None,
    ) -> dict[str, Any]:
        if ubicacion_id <= 0:
            raise err_validacion("ubicacion_id debe ser un entero positivo")
        now = datetime.now(timezone.utc)
        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        self._find_ubicacion_row(cur, empresa_id, ubicacion_id)
                        sets: list[str] = []
                        params: list[Any] = []
                        if sucursal_id is not None:
                            if sucursal_id <= 0:
                                raise err_validacion("sucursal_id debe ser positivo")
                            sets.append("sucursal_id = %s")
                            params.append(sucursal_id)
                        if codigo is not None:
                            c = codigo.strip().upper()
                            if not c:
                                raise err_validacion("codigo no puede estar vacío")
                            sets.append("codigo = %s")
                            params.append(c)
                        if nombre is not None:
                            n = nombre.strip()
                            if not n:
                                raise err_validacion("nombre no puede estar vacío")
                            sets.append("nombre = %s")
                            params.append(n)
                        if descripcion is not None:
                            sets.append("descripcion = %s")
                            params.append(_trim_opt(descripcion))
                        if activo is not None:
                            sets.append("activo = %s")
                            params.append(activo)

                        if sets:
                            sets.append("updated_at = %s")
                            params.append(now)
                            params.extend([empresa_id, ubicacion_id])
                            cur.execute(
                                f"""
                                UPDATE inv_ubicaciones
                                SET {', '.join(sets)}
                                WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
                                """,
                                tuple(params),
                            )
                        return _row_to_ubicacion(self._find_ubicacion_row(cur, empresa_id, ubicacion_id))
        except UniqueViolation as exc:
            raise ERR_CODIGO_UBICACION_DUPLICADO from exc
        except ForeignKeyViolation as exc:
            raise ERR_REFERENCIA_INVALIDA from exc

    def eliminar_ubicacion(self, empresa_id: int, ubicacion_id: int) -> None:
        if ubicacion_id <= 0:
            raise err_validacion("ubicacion_id debe ser un entero positivo")
        now = datetime.now(timezone.utc)
        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE inv_ubicaciones
                        SET deleted_at = %s, updated_at = %s
                        WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
                        """,
                        (now, now, empresa_id, ubicacion_id),
                    )
                    if cur.rowcount == 0:
                        raise ERR_UBICACION_NO_ENCONTRADA

    # =====================================================================
    # Stock materializado
    # =====================================================================

    def listar_stock(
        self,
        empresa_id: int,
        *,
        ubicacion_id: int = 0,
        articulo_id: int = 0,
        solo_con_stock: bool | None = None,
        q: str = "",
        sucursal_ids_scope: list[int] | None = None,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> dict[str, Any]:
        page, page_size = _normalize_pagination(page, page_size)
        conds = ["st.empresa_id = %s"]
        params: list[Any] = [empresa_id]

        if ubicacion_id > 0:
            conds.append("st.ubicacion_id = %s")
            params.append(ubicacion_id)
        if sucursal_ids_scope is not None:
            if not sucursal_ids_scope:
                return {"data": [], "page": page, "page_size": page_size, "total": 0}
            conds.append("u.sucursal_id = ANY(%s)")
            params.append(list(sucursal_ids_scope))
        if articulo_id > 0:
            conds.append("st.articulo_id = %s")
            params.append(articulo_id)
        if solo_con_stock:
            conds.append("st.cantidad > 0")
        if q.strip():
            like = f"%{_escape_like(q.strip())}%"
            conds.append(
                "(a.codigo ILIKE %s OR a.nombre ILIKE %s OR u.codigo ILIKE %s OR u.nombre ILIKE %s)"
            )
            params.extend([like, like, like, like])

        where = " AND ".join(conds)
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT COUNT(*) AS total
                    FROM inv_stock st
                    JOIN articulos a ON a.id = st.articulo_id AND a.deleted_at IS NULL
                    JOIN inv_ubicaciones u ON u.id = st.ubicacion_id AND u.deleted_at IS NULL
                    WHERE {where}
                    """,
                    tuple(params),
                )
                total = int(cur.fetchone()["total"])

                cur.execute(
                    f"""
                    SELECT st.id, st.empresa_id, st.articulo_id, st.ubicacion_id,
                           st.cantidad, st.costo_promedio, st.updated_at,
                           a.codigo AS articulo_codigo, a.nombre AS articulo_nombre,
                           u.sucursal_id AS ubicacion_sucursal_id,
                           u.codigo AS ubicacion_codigo, u.nombre AS ubicacion_nombre
                    FROM inv_stock st
                    JOIN articulos a ON a.id = st.articulo_id AND a.deleted_at IS NULL
                    JOIN inv_ubicaciones u ON u.id = st.ubicacion_id AND u.deleted_at IS NULL
                    WHERE {where}
                    ORDER BY u.nombre ASC, a.nombre ASC
                    LIMIT %s OFFSET %s
                    """,
                    (*params, page_size, (page - 1) * page_size),
                )
                rows = cur.fetchall()
        return {
            "data": [_row_to_stock(r) for r in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    # =====================================================================
    # Movimientos de inventario (Kardex atómico)
    # =====================================================================

    def _find_documento_full(self, cur: Any, empresa_id: int, doc_id: int) -> dict[str, Any]:
        cur.execute(
            """
            SELECT d.id, d.empresa_id, d.sucursal_id, d.tipo_movimiento_id,
                   d.consecutivo, d.fecha, d.tercero_id, d.motivo, d.observaciones,
                   d.documento_origen_tipo, d.documento_origen_id, d.usuario_id,
                   d.estado, d.created_at, d.updated_at,
                   s.nombre AS sucursal_nombre,
                   tm.codigo AS tipo_mov_codigo, tm.nombre AS tipo_mov_nombre,
                   tm.naturaleza AS tipo_mov_naturaleza,
                   t.razon_social AS tercero_razon_social,
                   us.nombres AS usuario_nombres, us.apellidos AS usuario_apellidos
            FROM inv_documentos d
            LEFT JOIN sucursales s ON s.id = d.sucursal_id
            LEFT JOIN inv_tipos_movimiento tm ON tm.id = d.tipo_movimiento_id
            LEFT JOIN tercero_maestro t ON t.id = d.tercero_id
            LEFT JOIN usuarios us ON us.id = d.usuario_id
            WHERE d.empresa_id = %s AND d.id = %s
            """,
            (empresa_id, doc_id),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_DOCUMENTO_INV_NO_ENCONTRADO

        cur.execute(
            """
            SELECT m.id, m.documento_id, m.articulo_id, m.ubicacion_origen_id,
                   m.ubicacion_destino_id, m.cantidad, m.costo_unitario, m.created_at,
                   a.codigo AS articulo_codigo, a.nombre AS articulo_nombre,
                   uo.codigo AS origen_codigo, uo.nombre AS origen_nombre,
                   ud.codigo AS destino_codigo, ud.nombre AS destino_nombre
            FROM inv_movimientos_detalle m
            LEFT JOIN articulos a ON a.id = m.articulo_id
            LEFT JOIN inv_ubicaciones uo ON uo.id = m.ubicacion_origen_id
            LEFT JOIN inv_ubicaciones ud ON ud.id = m.ubicacion_destino_id
            WHERE m.documento_id = %s
            ORDER BY m.id ASC
            """,
            (doc_id,),
        )
        det_rows = cur.fetchall()
        detalles: list[dict[str, Any]] = []
        for dr in det_rows:
            item: dict[str, Any] = {
                "id": int(dr["id"]),
                "documento_id": int(dr["documento_id"]),
                "articulo_id": int(dr["articulo_id"]),
                "ubicacion_origen_id": (
                    int(dr["ubicacion_origen_id"]) if dr.get("ubicacion_origen_id") is not None else None
                ),
                "ubicacion_destino_id": (
                    int(dr["ubicacion_destino_id"]) if dr.get("ubicacion_destino_id") is not None else None
                ),
                "cantidad": float(dr["cantidad"]),
                "costo_unitario": float(dr["costo_unitario"]),
                "created_at": _fmt_ts(dr.get("created_at")),
            }
            if dr.get("articulo_codigo") is not None:
                item["articulo"] = {
                    "id": int(dr["articulo_id"]),
                    "codigo": str(dr["articulo_codigo"]),
                    "nombre": str(dr.get("articulo_nombre") or ""),
                }
            if dr.get("ubicacion_origen_id") is not None and dr.get("origen_codigo") is not None:
                item["ubicacion_origen"] = {
                    "id": int(dr["ubicacion_origen_id"]),
                    "codigo": str(dr["origen_codigo"]),
                    "nombre": str(dr.get("origen_nombre") or ""),
                }
            if dr.get("ubicacion_destino_id") is not None and dr.get("destino_codigo") is not None:
                item["ubicacion_destino"] = {
                    "id": int(dr["ubicacion_destino_id"]),
                    "codigo": str(dr["destino_codigo"]),
                    "nombre": str(dr.get("destino_nombre") or ""),
                }
            detalles.append(item)

        return _row_to_documento(row, detalles=detalles)

    def _aplicar_entrada(
        self,
        cur: Any,
        empresa_id: int,
        articulo_id: int,
        ubicacion_id: int,
        cantidad: float,
        costo_unitario: float,
    ) -> None:
        now = datetime.now(timezone.utc)
        cur.execute(
            """
            SELECT id, cantidad, costo_promedio
            FROM inv_stock
            WHERE empresa_id = %s AND articulo_id = %s AND ubicacion_id = %s
            FOR UPDATE
            """,
            (empresa_id, articulo_id, ubicacion_id),
        )
        stock = cur.fetchone()
        if not stock:
            cur.execute(
                """
                INSERT INTO inv_stock
                    (empresa_id, articulo_id, ubicacion_id, cantidad, costo_promedio, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    empresa_id,
                    articulo_id,
                    ubicacion_id,
                    round4(cantidad),
                    round4(costo_unitario),
                    now,
                ),
            )
            return

        prev_qty = float(stock["cantidad"])
        prev_cost = float(stock["costo_promedio"])
        nueva_cantidad = round4(prev_qty + cantidad)
        nuevo_costo = prev_cost
        if costo_unitario > 0 and nueva_cantidad > 0:
            valor_anterior = prev_qty * prev_cost
            valor_entrada = cantidad * costo_unitario
            nuevo_costo = round4((valor_anterior + valor_entrada) / nueva_cantidad)

        cur.execute(
            """
            UPDATE inv_stock
            SET cantidad = %s, costo_promedio = %s, updated_at = %s
            WHERE id = %s
            """,
            (nueva_cantidad, nuevo_costo, now, int(stock["id"])),
        )

    def _aplicar_salida(
        self,
        cur: Any,
        empresa_id: int,
        articulo_id: int,
        ubicacion_id: int,
        cantidad: float,
        costo_input: float | None,
    ) -> float:
        now = datetime.now(timezone.utc)
        cur.execute(
            """
            SELECT id, cantidad, costo_promedio
            FROM inv_stock
            WHERE empresa_id = %s AND articulo_id = %s AND ubicacion_id = %s
            FOR UPDATE
            """,
            (empresa_id, articulo_id, ubicacion_id),
        )
        stock = cur.fetchone()
        disponible = float(stock["cantidad"]) if stock else 0.0
        if disponible < cantidad:
            raise err_stock_insuficiente(articulo_id, ubicacion_id, disponible, cantidad)

        costo_aplicado = float(stock["costo_promedio"])
        if costo_input is not None and costo_input > 0:
            costo_aplicado = float(costo_input)

        nueva_cantidad = round4(disponible - cantidad)
        cur.execute(
            """
            UPDATE inv_stock
            SET cantidad = %s, updated_at = %s
            WHERE id = %s
            """,
            (nueva_cantidad, now, int(stock["id"])),
        )
        return costo_aplicado

    def crear_movimiento(
        self,
        empresa_id: int,
        sucursal_default_id: int,
        usuario_id: int,
        *,
        tipo_movimiento_id: int,
        motivo: str,
        detalles: list[dict[str, Any]],
        sucursal_id: int | None = None,
        fecha: str | None = None,
        tercero_id: int | None = None,
        observaciones: str | None = None,
        documento_origen_tipo: str | None = None,
        documento_origen_id: int | None = None,
    ) -> dict[str, Any]:
        motivo_clean = motivo.strip()
        if not motivo_clean:
            raise err_validacion("motivo es obligatorio")
        if tipo_movimiento_id <= 0:
            raise err_validacion("tipo_movimiento_id es obligatorio")
        if not detalles:
            raise err_validacion("debes enviar al menos un ítem en detalles")

        fecha_dt = _parse_timestamp(fecha) if (fecha and fecha.strip()) else datetime.now(timezone.utc)
        target_suc = sucursal_id if sucursal_id is not None else sucursal_default_id
        if target_suc <= 0:
            raise err_validacion("sucursal_id es obligatorio")

        now = datetime.now(timezone.utc)
        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            SELECT id, codigo, nombre, naturaleza
                            FROM inv_tipos_movimiento
                            WHERE id = %s AND activo = TRUE
                            """,
                            (tipo_movimiento_id,),
                        )
                        tipo = cur.fetchone()
                        if not tipo:
                            raise ERR_TIPO_MOV_INVALIDO
                        naturaleza = str(tipo["naturaleza"])

                        art_ids: set[int] = set()
                        ubic_ids: set[int] = set()
                        normalized_lines: list[dict[str, Any]] = []

                        for line in detalles:
                            art_id = int(line.get("articulo_id") or 0)
                            cantidad = float(line.get("cantidad") or 0)
                            if art_id <= 0 or cantidad <= 0:
                                raise err_validacion(
                                    "cada línea debe tener articulo_id > 0 y cantidad > 0"
                                )
                            orig_raw = line.get("ubicacion_origen_id")
                            dest_raw = line.get("ubicacion_destino_id")
                            orig_id = int(orig_raw) if orig_raw is not None else None
                            dest_id = int(dest_raw) if dest_raw is not None else None
                            costo_raw = line.get("costo_unitario")
                            costo_opt = float(costo_raw) if costo_raw is not None else None
                            if costo_opt is not None and costo_opt < 0:
                                raise err_validacion("costo_unitario debe ser >= 0")

                            art_ids.add(art_id)
                            if naturaleza == NATURALEZA_ENTRADA:
                                if dest_id is None or dest_id <= 0:
                                    raise ERR_UBICACION_REQUERIDA
                                ubic_ids.add(dest_id)
                            elif naturaleza == NATURALEZA_SALIDA:
                                if orig_id is None or orig_id <= 0:
                                    raise ERR_UBICACION_REQUERIDA
                                ubic_ids.add(orig_id)
                            elif naturaleza == NATURALEZA_TRASLADO:
                                if orig_id is None or orig_id <= 0 or dest_id is None or dest_id <= 0:
                                    raise ERR_UBICACION_REQUERIDA
                                if orig_id == dest_id:
                                    raise ERR_TRASLADO_MISMA_UBICACION
                                ubic_ids.add(orig_id)
                                ubic_ids.add(dest_id)

                            normalized_lines.append(
                                {
                                    "articulo_id": art_id,
                                    "ubicacion_origen_id": orig_id,
                                    "ubicacion_destino_id": dest_id,
                                    "cantidad": cantidad,
                                    "costo_unitario": costo_opt,
                                }
                            )

                        # Validar pertenencia multi-tenant
                        cur.execute(
                            """
                            SELECT COUNT(*) AS total FROM articulos
                            WHERE empresa_id = %s AND deleted_at IS NULL AND id = ANY(%s)
                            """,
                            (empresa_id, list(art_ids)),
                        )
                        if int(cur.fetchone()["total"]) != len(art_ids):
                            raise ERR_REFERENCIA_INVALIDA

                        cur.execute(
                            """
                            SELECT COUNT(*) AS total FROM inv_ubicaciones
                            WHERE empresa_id = %s AND deleted_at IS NULL AND activo = TRUE AND id = ANY(%s)
                            """,
                            (empresa_id, list(ubic_ids)),
                        )
                        if int(cur.fetchone()["total"]) != len(ubic_ids):
                            raise ERR_REFERENCIA_INVALIDA

                        if tercero_id is not None:
                            cur.execute(
                                """
                                SELECT 1 FROM tercero_maestro
                                WHERE empresa_id = %s AND deleted_at IS NULL AND id = %s
                                """,
                                (empresa_id, tercero_id),
                            )
                            if not cur.fetchone():
                                raise ERR_REFERENCIA_INVALIDA

                        consecutivo = generar_consecutivo_tx(
                            cur, empresa_id, TIPO_DOC_INVENTARIO, fecha_dt
                        )

                        cur.execute(
                            """
                            INSERT INTO inv_documentos
                                (empresa_id, sucursal_id, tipo_movimiento_id, consecutivo,
                                 fecha, tercero_id, motivo, observaciones,
                                 documento_origen_tipo, documento_origen_id,
                                 usuario_id, estado, created_at, updated_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            RETURNING id
                            """,
                            (
                                empresa_id,
                                target_suc,
                                int(tipo["id"]),
                                consecutivo,
                                fecha_dt,
                                tercero_id,
                                motivo_clean,
                                _trim_opt(observaciones),
                                _trim_opt(documento_origen_tipo),
                                documento_origen_id,
                                usuario_id,
                                ESTADO_APLICADO,
                                now,
                                now,
                            ),
                        )
                        doc_id = int(cur.fetchone()["id"])

                        for line in normalized_lines:
                            art_id = line["articulo_id"]
                            orig_id = line["ubicacion_origen_id"]
                            dest_id = line["ubicacion_destino_id"]
                            cantidad = line["cantidad"]
                            costo_opt = line["costo_unitario"]

                            if naturaleza == NATURALEZA_ENTRADA:
                                costo = costo_opt if costo_opt is not None else 0.0
                                self._aplicar_entrada(cur, empresa_id, art_id, dest_id, cantidad, costo)
                                cur.execute(
                                    """
                                    INSERT INTO inv_movimientos_detalle
                                        (documento_id, articulo_id, ubicacion_origen_id,
                                         ubicacion_destino_id, cantidad, costo_unitario, created_at)
                                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                                    """,
                                    (doc_id, art_id, None, dest_id, cantidad, costo, now),
                                )
                            elif naturaleza == NATURALEZA_SALIDA:
                                costo_aplicado = self._aplicar_salida(
                                    cur, empresa_id, art_id, orig_id, cantidad, costo_opt
                                )
                                cur.execute(
                                    """
                                    INSERT INTO inv_movimientos_detalle
                                        (documento_id, articulo_id, ubicacion_origen_id,
                                         ubicacion_destino_id, cantidad, costo_unitario, created_at)
                                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                                    """,
                                    (doc_id, art_id, orig_id, None, cantidad, costo_aplicado, now),
                                )
                            elif naturaleza == NATURALEZA_TRASLADO:
                                costo_origen = self._aplicar_salida(
                                    cur, empresa_id, art_id, orig_id, cantidad, costo_opt
                                )
                                self._aplicar_entrada(
                                    cur, empresa_id, art_id, dest_id, cantidad, costo_origen
                                )
                                cur.execute(
                                    """
                                    INSERT INTO inv_movimientos_detalle
                                        (documento_id, articulo_id, ubicacion_origen_id,
                                         ubicacion_destino_id, cantidad, costo_unitario, created_at)
                                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                                    """,
                                    (doc_id, art_id, orig_id, dest_id, cantidad, costo_origen, now),
                                )

                        return self._find_documento_full(cur, empresa_id, doc_id)
        except ForeignKeyViolation as exc:
            raise ERR_REFERENCIA_INVALIDA from exc

    def listar_movimientos(
        self,
        empresa_id: int,
        *,
        tipo_movimiento_id: int = 0,
        ubicacion_id: int = 0,
        articulo_id: int = 0,
        fecha_desde: str = "",
        fecha_hasta: str = "",
        q: str = "",
        sucursal_ids_scope: list[int] | None = None,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> dict[str, Any]:
        desde_dt = _parse_timestamp(fecha_desde) if fecha_desde.strip() else None
        hasta_dt = _parse_timestamp(fecha_hasta) if fecha_hasta.strip() else None
        if desde_dt is not None and hasta_dt is not None and hasta_dt < desde_dt:
            raise ERR_FECHAS_INVALIDAS

        page, page_size = _normalize_pagination(page, page_size)
        conds = ["d.empresa_id = %s"]
        params: list[Any] = [empresa_id]

        if tipo_movimiento_id > 0:
            conds.append("d.tipo_movimiento_id = %s")
            params.append(tipo_movimiento_id)
        if sucursal_ids_scope is not None:
            if not sucursal_ids_scope:
                return {"data": [], "page": page, "page_size": page_size, "total": 0}
            conds.append("d.sucursal_id = ANY(%s)")
            params.append(list(sucursal_ids_scope))
        if ubicacion_id > 0:
            conds.append(
                "EXISTS (SELECT 1 FROM inv_movimientos_detalle m "
                "WHERE m.documento_id = d.id AND (m.ubicacion_origen_id = %s OR m.ubicacion_destino_id = %s))"
            )
            params.extend([ubicacion_id, ubicacion_id])
        if articulo_id > 0:
            conds.append(
                "EXISTS (SELECT 1 FROM inv_movimientos_detalle m "
                "WHERE m.documento_id = d.id AND m.articulo_id = %s)"
            )
            params.append(articulo_id)
        if desde_dt is not None:
            conds.append("d.fecha >= %s")
            params.append(desde_dt)
        if hasta_dt is not None:
            conds.append("d.fecha < %s")
            params.append(hasta_dt + timedelta(days=1))
        if q.strip():
            like = f"%{_escape_like(q.strip())}%"
            conds.append("(d.consecutivo ILIKE %s OR d.motivo ILIKE %s OR d.observaciones ILIKE %s)")
            params.extend([like, like, like])

        where = " AND ".join(conds)
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT COUNT(*) AS total FROM inv_documentos d WHERE {where}",
                    tuple(params),
                )
                total = int(cur.fetchone()["total"])

                cur.execute(
                    f"""
                    SELECT d.id, d.empresa_id, d.sucursal_id, d.tipo_movimiento_id,
                           d.consecutivo, d.fecha, d.tercero_id, d.motivo, d.observaciones,
                           d.documento_origen_tipo, d.documento_origen_id, d.usuario_id,
                           d.estado, d.created_at, d.updated_at,
                           s.nombre AS sucursal_nombre,
                           tm.codigo AS tipo_mov_codigo, tm.nombre AS tipo_mov_nombre,
                           tm.naturaleza AS tipo_mov_naturaleza,
                           t.razon_social AS tercero_razon_social,
                           us.nombres AS usuario_nombres, us.apellidos AS usuario_apellidos
                    FROM inv_documentos d
                    LEFT JOIN sucursales s ON s.id = d.sucursal_id
                    LEFT JOIN inv_tipos_movimiento tm ON tm.id = d.tipo_movimiento_id
                    LEFT JOIN tercero_maestro t ON t.id = d.tercero_id
                    LEFT JOIN usuarios us ON us.id = d.usuario_id
                    WHERE {where}
                    ORDER BY d.fecha DESC, d.id DESC
                    LIMIT %s OFFSET %s
                    """,
                    (*params, page_size, (page - 1) * page_size),
                )
                rows = cur.fetchall()
        return {
            "data": [_row_to_documento(r) for r in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    def obtener_movimiento(self, empresa_id: int, documento_id: int) -> dict[str, Any]:
        if documento_id <= 0:
            raise err_validacion("documento_id debe ser un entero positivo")
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                return self._find_documento_full(cur, empresa_id, documento_id)
