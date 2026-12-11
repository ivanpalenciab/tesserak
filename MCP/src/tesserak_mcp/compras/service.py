"""Servicio de Compras con paridad exacta frente a backend/internal/compras."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from psycopg.errors import CheckViolation, ForeignKeyViolation, UniqueViolation

from tesserak_mcp.auth.service import DatabaseProvider
from tesserak_mcp.errors import (
    ERR_ARTICULOS_INVALIDOS,
    ERR_COMPRA_CONSECUTIVO_DUPLICADO,
    ERR_COMPRA_FECHAS_INVALIDAS,
    ERR_COMPRA_NO_ENCONTRADA,
    ERR_FECHA_INVALIDA,
    ERR_REFERENCIA_INVALIDA,
    ERR_TIPO_MOV_INVALIDO,
    err_validacion,
)
from tesserak_mcp.ventas.hooks import TIPO_DOC_INVENTARIO, generar_consecutivo_tx
from tesserak_mcp.ventas.models import round4

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100

TIPO_DOC_COMPRA = "COMPRA"

ESTADO_BORRADOR = "BORRADOR"
ESTADO_REGISTRADA = "REGISTRADA"
ESTADO_PAGADA = "PAGADA"
ESTADO_ANULADA = "ANULADA"
ESTADOS_COMPRA_VALIDOS = frozenset({
    ESTADO_BORRADOR,
    ESTADO_REGISTRADA,
    ESTADO_PAGADA,
    ESTADO_ANULADA,
})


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


def _parse_timestamp_opt(raw: str | None) -> datetime | None:
    if raw is None or not raw.strip():
        return None
    return _parse_timestamp(raw)


def _fmt_ts(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        if val.tzinfo is None:
            val = val.replace(tzinfo=timezone.utc)
        return val.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return str(val)


def _build_detalles(
    inputs: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], float, float, float]:
    if not inputs:
        raise err_validacion("debes enviar al menos un ítem en detalles")
    detalles: list[dict[str, Any]] = []
    subtotal = 0.0
    total_iva = 0.0
    total = 0.0

    for item in inputs:
        art_id = int(item.get("articulo_id") or 0)
        cantidad = float(item.get("cantidad") or 0)
        if art_id <= 0 or cantidad <= 0:
            raise err_validacion("cada línea debe tener articulo_id > 0 y cantidad > 0")
        if item.get("costo_unitario") is None:
            raise err_validacion("costo_unitario es obligatorio en cada línea")
        costo = float(item["costo_unitario"])
        if costo < 0:
            raise err_validacion("costo_unitario debe ser >= 0")
        impuesto_raw = item.get("impuesto")
        impuesto = float(impuesto_raw) if impuesto_raw is not None else 0.0
        if impuesto < 0:
            raise err_validacion("impuesto debe ser >= 0")

        sub = round4(cantidad * costo)
        imp = round4(impuesto)
        tot = round4(sub + imp)
        detalles.append(
            {
                "articulo_id": art_id,
                "descripcion": _trim_opt(item.get("descripcion")),
                "cantidad": cantidad,
                "costo_unitario": costo,
                "subtotal": sub,
                "impuesto": imp,
                "total": tot,
            }
        )
        subtotal = round4(subtotal + sub)
        total_iva = round4(total_iva + imp)
        total = round4(total + tot)

    return detalles, subtotal, total_iva, total


def _row_to_compra(
    row: dict[str, Any],
    detalles: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": int(row["id"]),
        "empresa_id": int(row["empresa_id"]),
        "sucursal_id": int(row["sucursal_id"]),
        "sucursal_nombre": str(row.get("sucursal_nombre") or ""),
        "tercero_empresa_rol_id": (
            int(row["tercero_empresa_rol_id"])
            if row.get("tercero_empresa_rol_id") is not None
            else None
        ),
        "proveedor_nombre": row.get("proveedor_nombre"),
        "consecutivo": str(row["consecutivo"]),
        "numero_factura_proveedor": row.get("numero_factura_proveedor"),
        "moneda_id": int(row["moneda_id"]) if row.get("moneda_id") is not None else None,
        "moneda_codigo": str(row.get("moneda_codigo") or "").strip(),
        "moneda_simbolo": str(row.get("moneda_simbolo") or ""),
        "estado": str(row["estado"]),
        "fecha_compra": _fmt_ts(row.get("fecha_compra")),
        "fecha_vencimiento": _fmt_ts(row.get("fecha_vencimiento")),
        "subtotal": float(row["subtotal"]),
        "total_iva": float(row["total_iva"]),
        "total": float(row["total"]),
        "observaciones": row.get("observaciones"),
        "usuario_id": int(row["usuario_id"]),
        "usuario_nombre": (
            f"{row.get('usuario_nombres') or ''} {row.get('usuario_apellidos') or ''}".strip()
        ),
        "created_at": _fmt_ts(row.get("created_at")),
        "updated_at": _fmt_ts(row.get("updated_at")),
    }
    if detalles is not None:
        out["detalles"] = detalles
    return out


# =====================================================================
# Hook de Inventario: ENTRADA_COMPRA idempotente (paridad con Go)
# =====================================================================


def _resolver_ubicacion_destino_tx(cur: Any, empresa_id: int, sucursal_id: int) -> int:
    cur.execute(
        """
        SELECT id
        FROM inv_ubicaciones
        WHERE empresa_id = %s AND sucursal_id = %s AND activo = TRUE AND deleted_at IS NULL
        ORDER BY id ASC
        LIMIT 1
        """,
        (empresa_id, sucursal_id),
    )
    row = cur.fetchone()
    if row:
        return int(row["id"])

    cur.execute(
        """
        SELECT id
        FROM inv_ubicaciones
        WHERE empresa_id = %s AND activo = TRUE AND deleted_at IS NULL
        ORDER BY id ASC
        LIMIT 1
        """,
        (empresa_id,),
    )
    row = cur.fetchone()
    if row:
        return int(row["id"])

    now = datetime.now(timezone.utc)
    cur.execute(
        """
        INSERT INTO inv_ubicaciones
            (empresa_id, sucursal_id, codigo, nombre, descripcion, activo, created_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            empresa_id,
            sucursal_id,
            f"BOD-{sucursal_id}",
            "Bodega Principal",
            "Ubicación principal creada automáticamente",
            True,
            now,
            now,
        ),
    )
    return int(cur.fetchone()["id"])


def _aplicar_entrada_stock_tx(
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
        nuevo_costo = round4((prev_qty * prev_cost + cantidad * costo_unitario) / nueva_cantidad)

    cur.execute(
        """
        UPDATE inv_stock
        SET cantidad = %s, costo_promedio = %s, updated_at = %s
        WHERE id = %s
        """,
        (nueva_cantidad, nuevo_costo, now, int(stock["id"])),
    )


def registrar_entrada_compra_tx(
    cur: Any,
    *,
    empresa_id: int,
    sucursal_id: int,
    usuario_id: int,
    compra_id: int,
    consecutivo: str,
    fecha: datetime,
    observaciones: str | None,
    detalles: list[dict[str, Any]],
) -> None:
    """Crea ENTRADA_COMPRA en inventario y actualiza inv_stock de forma idempotente."""
    if not detalles:
        return

    art_ids = list({int(d["articulo_id"]) for d in detalles})
    cur.execute(
        """
        SELECT a.id
        FROM articulos a
        JOIN tipos_articulo ta ON ta.id = a.tipo_articulo_id
        LEFT JOIN productos pr ON pr.articulo_id = a.id
        WHERE a.empresa_id = %s
          AND a.deleted_at IS NULL
          AND a.id = ANY(%s)
          AND ta.codigo = 'PRODUCTO'
          AND COALESCE(pr.control_inventario, TRUE) = TRUE
        """,
        (empresa_id, art_ids),
    )
    inv_set = {int(r["id"]) for r in cur.fetchall()}
    lineas_inv = [d for d in detalles if int(d["articulo_id"]) in inv_set]
    if not lineas_inv:
        return

    cur.execute(
        """
        SELECT COUNT(*) AS total
        FROM inv_documentos
        WHERE empresa_id = %s
          AND documento_origen_tipo = %s
          AND documento_origen_id = %s
        """,
        (empresa_id, "COMPRA", compra_id),
    )
    if int(cur.fetchone()["total"]) > 0:
        return

    cur.execute(
        """
        SELECT id
        FROM inv_tipos_movimiento
        WHERE codigo = %s AND activo = TRUE
        LIMIT 1
        """,
        ("ENTRADA_COMPRA",),
    )
    tipo = cur.fetchone()
    if not tipo:
        raise ERR_TIPO_MOV_INVALIDO

    ubicacion_id = _resolver_ubicacion_destino_tx(cur, empresa_id, sucursal_id)
    consecutivo_inv = generar_consecutivo_tx(cur, empresa_id, TIPO_DOC_INVENTARIO, fecha)

    now = datetime.now(timezone.utc)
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
            sucursal_id,
            int(tipo["id"]),
            consecutivo_inv,
            fecha,
            None,
            f"Ingreso automático por compra {consecutivo}",
            observaciones,
            "COMPRA",
            compra_id,
            usuario_id,
            "APLICADO",
            now,
            now,
        ),
    )
    doc_id = int(cur.fetchone()["id"])

    for line in lineas_inv:
        art_id = int(line["articulo_id"])
        cantidad = float(line["cantidad"])
        costo_u = float(line["costo_unitario"])
        _aplicar_entrada_stock_tx(cur, empresa_id, art_id, ubicacion_id, cantidad, costo_u)
        cur.execute(
            """
            INSERT INTO inv_movimientos_detalle
                (documento_id, articulo_id, ubicacion_origen_id,
                 ubicacion_destino_id, cantidad, costo_unitario, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (doc_id, art_id, None, ubicacion_id, cantidad, costo_u, now),
        )


# =====================================================================
# Servicio principal de Compras
# =====================================================================


class ComprasService:
    """CRUD transaccional de compras con entrada automática a inventario y consecutivos."""

    def __init__(self, db: DatabaseProvider) -> None:
        self._db = db

    def _verificar_articulos_empresa(
        self, cur: Any, empresa_id: int, articulo_ids: list[int]
    ) -> None:
        uniq = list(set(articulo_ids))
        if not uniq:
            return
        cur.execute(
            """
            SELECT COUNT(*) AS total
            FROM articulos
            WHERE empresa_id = %s AND deleted_at IS NULL AND id = ANY(%s)
            """,
            (empresa_id, uniq),
        )
        if int(cur.fetchone()["total"]) != len(uniq):
            raise ERR_ARTICULOS_INVALIDOS

    def _find_compra_full(self, cur: Any, empresa_id: int, compra_id: int) -> dict[str, Any]:
        cur.execute(
            """
            SELECT c.id, c.empresa_id, c.sucursal_id, c.tercero_empresa_rol_id,
                   c.proveedor_nombre, c.consecutivo, c.numero_factura_proveedor,
                   c.moneda_id, c.estado, c.fecha_compra, c.fecha_vencimiento,
                   c.subtotal, c.total_iva, c.total, c.observaciones, c.usuario_id,
                   c.created_at, c.updated_at,
                   s.nombre AS sucursal_nombre,
                   m.codigo_iso AS moneda_codigo, m.simbolo AS moneda_simbolo,
                   u.nombres AS usuario_nombres, u.apellidos AS usuario_apellidos
            FROM com_compras c
            LEFT JOIN sucursales s ON s.id = c.sucursal_id
            LEFT JOIN monedas m ON m.id = c.moneda_id
            LEFT JOIN usuarios u ON u.id = c.usuario_id
            WHERE c.empresa_id = %s AND c.id = %s AND c.deleted_at IS NULL
            """,
            (empresa_id, compra_id),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_COMPRA_NO_ENCONTRADA

        cur.execute(
            """
            SELECT d.id, d.compra_id, d.articulo_id, d.descripcion,
                   d.cantidad, d.costo_unitario, d.subtotal, d.impuesto, d.total,
                   a.codigo AS articulo_codigo, a.nombre AS articulo_nombre
            FROM com_compras_detalle d
            LEFT JOIN articulos a ON a.id = d.articulo_id
            WHERE d.compra_id = %s
            ORDER BY d.id ASC
            """,
            (compra_id,),
        )
        detalles = [
            {
                "id": int(dr["id"]),
                "compra_id": int(dr["compra_id"]),
                "articulo_id": int(dr["articulo_id"]),
                "articulo_codigo": str(dr.get("articulo_codigo") or ""),
                "articulo_nombre": str(dr.get("articulo_nombre") or ""),
                "descripcion": dr.get("descripcion"),
                "cantidad": float(dr["cantidad"]),
                "costo_unitario": float(dr["costo_unitario"]),
                "subtotal": float(dr["subtotal"]),
                "impuesto": float(dr["impuesto"]),
                "total": float(dr["total"]),
            }
            for dr in cur.fetchall()
        ]
        return _row_to_compra(row, detalles=detalles)

    def listar(
        self,
        empresa_id: int,
        *,
        sucursal_id: int = 0,
        sucursal_ids_scope: list[int] | None = None,
        estado: str = "",
        moneda_id: int = 0,
        fecha_desde: str = "",
        fecha_hasta: str = "",
        q: str = "",
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> dict[str, Any]:
        desde_dt = _parse_timestamp(fecha_desde) if fecha_desde.strip() else None
        hasta_dt = _parse_timestamp(fecha_hasta) if fecha_hasta.strip() else None
        if desde_dt is not None and hasta_dt is not None and hasta_dt < desde_dt:
            raise ERR_COMPRA_FECHAS_INVALIDAS

        est_clean = estado.strip().upper()
        if est_clean and est_clean not in ESTADOS_COMPRA_VALIDOS:
            raise err_validacion(
                f"estado inválido; debe ser uno de: {', '.join(sorted(ESTADOS_COMPRA_VALIDOS))}"
            )

        page, page_size = _normalize_pagination(page, page_size)
        conds = ["c.empresa_id = %s", "c.deleted_at IS NULL"]
        params: list[Any] = [empresa_id]

        if sucursal_id > 0:
            conds.append("c.sucursal_id = %s")
            params.append(sucursal_id)
        if sucursal_ids_scope is not None:
            if not sucursal_ids_scope:
                return {"data": [], "page": page, "page_size": page_size, "total": 0}
            conds.append("c.sucursal_id = ANY(%s)")
            params.append(list(sucursal_ids_scope))
        if est_clean:
            conds.append("c.estado = %s")
            params.append(est_clean)
        if moneda_id > 0:
            conds.append("c.moneda_id = %s")
            params.append(moneda_id)
        if desde_dt is not None:
            conds.append("c.fecha_compra >= %s")
            params.append(desde_dt)
        if hasta_dt is not None:
            conds.append("c.fecha_compra < %s")
            params.append(hasta_dt + timedelta(days=1))
        if q.strip():
            like = f"%{_escape_like(q.strip())}%"
            conds.append(
                "(c.consecutivo ILIKE %s OR c.numero_factura_proveedor ILIKE %s "
                "OR c.proveedor_nombre ILIKE %s OR c.observaciones ILIKE %s)"
            )
            params.extend([like, like, like, like])

        where = " AND ".join(conds)
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT COUNT(*) AS total FROM com_compras c WHERE {where}",
                    tuple(params),
                )
                total = int(cur.fetchone()["total"])

                cur.execute(
                    f"""
                    SELECT c.id, c.empresa_id, c.sucursal_id, c.tercero_empresa_rol_id,
                           c.proveedor_nombre, c.consecutivo, c.numero_factura_proveedor,
                           c.moneda_id, c.estado, c.fecha_compra, c.fecha_vencimiento,
                           c.subtotal, c.total_iva, c.total, c.observaciones, c.usuario_id,
                           c.created_at, c.updated_at,
                           s.nombre AS sucursal_nombre,
                           m.codigo_iso AS moneda_codigo, m.simbolo AS moneda_simbolo,
                           u.nombres AS usuario_nombres, u.apellidos AS usuario_apellidos
                    FROM com_compras c
                    LEFT JOIN sucursales s ON s.id = c.sucursal_id
                    LEFT JOIN monedas m ON m.id = c.moneda_id
                    LEFT JOIN usuarios u ON u.id = c.usuario_id
                    WHERE {where}
                    ORDER BY c.fecha_compra DESC, c.id DESC
                    LIMIT %s OFFSET %s
                    """,
                    (*params, page_size, (page - 1) * page_size),
                )
                rows = cur.fetchall()
        return {
            "data": [_row_to_compra(r) for r in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    def obtener(self, empresa_id: int, compra_id: int) -> dict[str, Any]:
        if compra_id <= 0:
            raise err_validacion("compra_id debe ser un entero positivo")
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                return self._find_compra_full(cur, empresa_id, compra_id)

    def crear(
        self,
        empresa_id: int,
        sucursal_default_id: int,
        usuario_id: int,
        *,
        fecha_compra: str,
        detalles: list[dict[str, Any]],
        sucursal_id: int | None = None,
        tercero_empresa_rol_id: int | None = None,
        proveedor_nombre: str | None = None,
        consecutivo: str = "",
        numero_factura_proveedor: str | None = None,
        moneda_id: int | None = None,
        estado: str | None = None,
        fecha_vencimiento: str | None = None,
        observaciones: str | None = None,
    ) -> dict[str, Any]:
        fc = _parse_timestamp(fecha_compra)
        fv = _parse_timestamp_opt(fecha_vencimiento)
        if fv is not None and fv < fc:
            raise ERR_COMPRA_FECHAS_INVALIDAS

        target_suc = sucursal_id if sucursal_id is not None else sucursal_default_id
        if target_suc <= 0:
            raise err_validacion("sucursal_id es obligatorio")

        est = (estado or ESTADO_REGISTRADA).strip().upper()
        if est not in ESTADOS_COMPRA_VALIDOS:
            raise err_validacion(
                f"estado inválido; debe ser uno de: {', '.join(sorted(ESTADOS_COMPRA_VALIDOS))}"
            )

        detalles_calc, subtotal, total_iva, total = _build_detalles(detalles)
        art_ids = [d["articulo_id"] for d in detalles_calc]
        now = datetime.now(timezone.utc)

        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        self._verificar_articulos_empresa(cur, empresa_id, art_ids)

                        cons = consecutivo.strip()
                        if not cons:
                            cons = generar_consecutivo_tx(cur, empresa_id, TIPO_DOC_COMPRA, fc)

                        cur.execute(
                            """
                            INSERT INTO com_compras
                                (empresa_id, sucursal_id, tercero_empresa_rol_id, proveedor_nombre,
                                 consecutivo, numero_factura_proveedor, moneda_id, estado,
                                 fecha_compra, fecha_vencimiento, subtotal, total_iva, total,
                                 observaciones, usuario_id, created_at, updated_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            RETURNING id
                            """,
                            (
                                empresa_id,
                                target_suc,
                                tercero_empresa_rol_id,
                                _trim_opt(proveedor_nombre),
                                cons,
                                _trim_opt(numero_factura_proveedor),
                                moneda_id,
                                est,
                                fc,
                                fv,
                                subtotal,
                                total_iva,
                                total,
                                _trim_opt(observaciones),
                                usuario_id,
                                now,
                                now,
                            ),
                        )
                        compra_id = int(cur.fetchone()["id"])

                        for d in detalles_calc:
                            cur.execute(
                                """
                                INSERT INTO com_compras_detalle
                                    (compra_id, articulo_id, descripcion, cantidad,
                                     costo_unitario, subtotal, impuesto, total)
                                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                                """,
                                (
                                    compra_id,
                                    d["articulo_id"],
                                    d["descripcion"],
                                    d["cantidad"],
                                    d["costo_unitario"],
                                    d["subtotal"],
                                    d["impuesto"],
                                    d["total"],
                                ),
                            )

                        if est in (ESTADO_REGISTRADA, ESTADO_PAGADA):
                            registrar_entrada_compra_tx(
                                cur,
                                empresa_id=empresa_id,
                                sucursal_id=target_suc,
                                usuario_id=usuario_id,
                                compra_id=compra_id,
                                consecutivo=cons,
                                fecha=fc,
                                observaciones=_trim_opt(observaciones),
                                detalles=detalles_calc,
                            )

                        return self._find_compra_full(cur, empresa_id, compra_id)
        except UniqueViolation as exc:
            raise ERR_COMPRA_CONSECUTIVO_DUPLICADO from exc
        except ForeignKeyViolation as exc:
            raise ERR_REFERENCIA_INVALIDA from exc
        except CheckViolation as exc:
            raise ERR_COMPRA_FECHAS_INVALIDAS from exc

    def actualizar(
        self,
        empresa_id: int,
        compra_id: int,
        *,
        sucursal_id: int | None = None,
        tercero_empresa_rol_id: int | None = None,
        proveedor_nombre: str | None = None,
        consecutivo: str | None = None,
        numero_factura_proveedor: str | None = None,
        moneda_id: int | None = None,
        estado: str | None = None,
        fecha_compra: str | None = None,
        fecha_vencimiento: str | None = None,
        limpiar_fecha_vencimiento: bool = False,
        observaciones: str | None = None,
        detalles: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if compra_id <= 0:
            raise err_validacion("compra_id debe ser un entero positivo")

        parsed_fc = _parse_timestamp(fecha_compra) if fecha_compra is not None else None
        parsed_fv = (
            _parse_timestamp_opt(fecha_vencimiento)
            if (not limpiar_fecha_vencimiento and fecha_vencimiento is not None)
            else None
        )

        now = datetime.now(timezone.utc)
        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        actual = self._find_compra_full(cur, empresa_id, compra_id)
                        eff_fc = _parse_timestamp(actual["fecha_compra"])
                        eff_fv = (
                            _parse_timestamp(actual["fecha_vencimiento"])
                            if actual.get("fecha_vencimiento")
                            else None
                        )

                        sets: list[str] = []
                        params: list[Any] = []

                        if sucursal_id is not None:
                            if sucursal_id <= 0:
                                raise err_validacion("sucursal_id debe ser positivo")
                            sets.append("sucursal_id = %s")
                            params.append(sucursal_id)
                        if tercero_empresa_rol_id is not None:
                            sets.append("tercero_empresa_rol_id = %s")
                            params.append(tercero_empresa_rol_id)
                        if proveedor_nombre is not None:
                            sets.append("proveedor_nombre = %s")
                            params.append(_trim_opt(proveedor_nombre))
                        if consecutivo is not None:
                            c = consecutivo.strip()
                            if not c:
                                raise err_validacion("consecutivo no puede estar vacío")
                            sets.append("consecutivo = %s")
                            params.append(c)
                        if numero_factura_proveedor is not None:
                            sets.append("numero_factura_proveedor = %s")
                            params.append(_trim_opt(numero_factura_proveedor))
                        if moneda_id is not None:
                            sets.append("moneda_id = %s")
                            params.append(moneda_id)
                        if estado is not None:
                            est = estado.strip().upper()
                            if est not in ESTADOS_COMPRA_VALIDOS:
                                raise err_validacion(
                                    f"estado inválido; debe ser uno de: {', '.join(sorted(ESTADOS_COMPRA_VALIDOS))}"
                                )
                            sets.append("estado = %s")
                            params.append(est)
                        if parsed_fc is not None:
                            eff_fc = parsed_fc
                            sets.append("fecha_compra = %s")
                            params.append(parsed_fc)
                        if limpiar_fecha_vencimiento:
                            eff_fv = None
                            sets.append("fecha_vencimiento = %s")
                            params.append(None)
                        elif fecha_vencimiento is not None:
                            eff_fv = parsed_fv
                            sets.append("fecha_vencimiento = %s")
                            params.append(parsed_fv)

                        if eff_fv is not None and eff_fv < eff_fc:
                            raise ERR_COMPRA_FECHAS_INVALIDAS

                        if observaciones is not None:
                            sets.append("observaciones = %s")
                            params.append(_trim_opt(observaciones))

                        if detalles is not None:
                            detalles_calc, subtotal, total_iva, total = _build_detalles(detalles)
                            art_ids = [d["articulo_id"] for d in detalles_calc]
                            self._verificar_articulos_empresa(cur, empresa_id, art_ids)

                            cur.execute(
                                "DELETE FROM com_compras_detalle WHERE compra_id = %s",
                                (compra_id,),
                            )
                            for d in detalles_calc:
                                cur.execute(
                                    """
                                    INSERT INTO com_compras_detalle
                                        (compra_id, articulo_id, descripcion, cantidad,
                                         costo_unitario, subtotal, impuesto, total)
                                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                                    """,
                                    (
                                        compra_id,
                                        d["articulo_id"],
                                        d["descripcion"],
                                        d["cantidad"],
                                        d["costo_unitario"],
                                        d["subtotal"],
                                        d["impuesto"],
                                        d["total"],
                                    ),
                                )
                            sets.extend(["subtotal = %s", "total_iva = %s", "total = %s"])
                            params.extend([subtotal, total_iva, total])

                        if sets:
                            sets.append("updated_at = %s")
                            params.append(now)
                            params.extend([empresa_id, compra_id])
                            cur.execute(
                                f"""
                                UPDATE com_compras
                                SET {', '.join(sets)}
                                WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
                                """,
                                tuple(params),
                            )

                        actualizada = self._find_compra_full(cur, empresa_id, compra_id)
                        if actualizada["estado"] in (ESTADO_REGISTRADA, ESTADO_PAGADA):
                            registrar_entrada_compra_tx(
                                cur,
                                empresa_id=empresa_id,
                                sucursal_id=actualizada["sucursal_id"],
                                usuario_id=actualizada["usuario_id"],
                                compra_id=actualizada["id"],
                                consecutivo=actualizada["consecutivo"],
                                fecha=_parse_timestamp(actualizada["fecha_compra"]),
                                observaciones=actualizada.get("observaciones"),
                                detalles=actualizada.get("detalles") or [],
                            )
                        return actualizada
        except UniqueViolation as exc:
            raise ERR_COMPRA_CONSECUTIVO_DUPLICADO from exc
        except ForeignKeyViolation as exc:
            raise ERR_REFERENCIA_INVALIDA from exc
        except CheckViolation as exc:
            raise ERR_COMPRA_FECHAS_INVALIDAS from exc

    def eliminar(self, empresa_id: int, compra_id: int) -> None:
        if compra_id <= 0:
            raise err_validacion("compra_id debe ser un entero positivo")
        now = datetime.now(timezone.utc)
        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE com_compras
                        SET deleted_at = %s, updated_at = %s
                        WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
                        """,
                        (now, now, empresa_id, compra_id),
                    )
                    if cur.rowcount == 0:
                        raise ERR_COMPRA_NO_ENCONTRADA
