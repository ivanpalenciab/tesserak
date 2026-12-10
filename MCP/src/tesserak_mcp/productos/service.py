"""Servicio CRUD completo de Productos, Servicios y Catálogos (paridad con backend/internal/productos)."""

from __future__ import annotations

from typing import Any

from psycopg import errors as pg_errors

from tesserak_mcp.auth.service import DatabaseProvider
from tesserak_mcp.crm.models import (
    escape_like,
    format_iso,
    normalizar_paginacion,
    to_float,
    trim_opt,
    utc_now,
)
from tesserak_mcp.errors import (
    ERR_ARTICULO_NO_ENCONTRADO,
    ERR_CATALOGO_PRODUCTO_NO_ENCONTRADO,
    ERR_CODIGO_ARTICULO_DUPLICADO,
    ERR_METODO_VALORACION_REQUERIDO,
    ERR_MODALIDAD_SERVICIO_REQUERIDA,
    ERR_REFERENCIA_INVALIDA,
    ERR_TIPO_ARTICULO_INVALIDO,
    AppError,
    err_validacion,
)


class ProductosService:
    """CRUD completo de artículos (supertipo -> productos/servicios) y catálogos."""

    def __init__(self, db: DatabaseProvider) -> None:
        self._db = db

    # =====================================================================
    # Catálogos de productos
    # =====================================================================

    def listar_catalogos(
        self,
        empresa_id: int,
        *,
        tipo: str = "todos",
        solo_activos: bool | None = None,
    ) -> dict[str, Any]:
        t = (tipo or "todos").strip().lower()
        valid = {
            "todos",
            "tipos_articulo",
            "metodos_valoracion",
            "modalidades_servicio",
            "unidades_medida",
            "categorias",
            "marcas",
            "grupos_impuesto",
        }
        if t not in valid:
            raise err_validacion(f"tipo inválido: {tipo!r}. Permitidos: {sorted(valid)}")

        out: dict[str, Any] = {}
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                if t in ("todos", "tipos_articulo"):
                    cur.execute("SELECT id, codigo, nombre FROM tipos_articulo ORDER BY id ASC")
                    out["tipos_articulo"] = [
                        {"id": int(r["id"]), "codigo": str(r["codigo"]), "nombre": str(r["nombre"])}
                        for r in cur.fetchall()
                    ]
                if t in ("todos", "metodos_valoracion"):
                    cur.execute("SELECT id, codigo, nombre FROM metodos_valoracion ORDER BY id ASC")
                    out["metodos_valoracion"] = [
                        {"id": int(r["id"]), "codigo": str(r["codigo"]), "nombre": str(r["nombre"])}
                        for r in cur.fetchall()
                    ]
                if t in ("todos", "modalidades_servicio"):
                    cur.execute("SELECT id, codigo, nombre FROM modalidades_servicio ORDER BY id ASC")
                    out["modalidades_servicio"] = [
                        {"id": int(r["id"]), "codigo": str(r["codigo"]), "nombre": str(r["nombre"])}
                        for r in cur.fetchall()
                    ]
                if t in ("todos", "unidades_medida"):
                    cur.execute("SELECT id, nombre, descripcion FROM unidades_medida ORDER BY id ASC")
                    out["unidades_medida"] = [
                        {"id": int(r["id"]), "nombre": str(r["nombre"]), "descripcion": r.get("descripcion")}
                        for r in cur.fetchall()
                    ]
                if t in ("todos", "categorias"):
                    where = ["empresa_id = %s", "deleted_at IS NULL"]
                    params: list[Any] = [empresa_id]
                    if solo_activos is not None:
                        where.append("activo = %s")
                        params.append(bool(solo_activos))
                    cur.execute(
                        f"SELECT id, empresa_id, nombre, activo, created_at, updated_at "
                        f"FROM categorias_producto WHERE {' AND '.join(where)} ORDER BY nombre ASC, id ASC",
                        tuple(params),
                    )
                    out["categorias"] = [_fmt_simple_cat(r) for r in cur.fetchall()]
                if t in ("todos", "marcas"):
                    where = ["empresa_id = %s", "deleted_at IS NULL"]
                    params = [empresa_id]
                    if solo_activos is not None:
                        where.append("activo = %s")
                        params.append(bool(solo_activos))
                    cur.execute(
                        f"SELECT id, empresa_id, nombre, activo, created_at, updated_at "
                        f"FROM marcas WHERE {' AND '.join(where)} ORDER BY nombre ASC, id ASC",
                        tuple(params),
                    )
                    out["marcas"] = [_fmt_simple_cat(r) for r in cur.fetchall()]
                if t in ("todos", "grupos_impuesto"):
                    where = ["empresa_id = %s", "deleted_at IS NULL"]
                    params = [empresa_id]
                    if solo_activos is not None:
                        where.append("activo = %s")
                        params.append(bool(solo_activos))
                    cur.execute(
                        f"SELECT id, empresa_id, nombre, tarifa, activo, created_at, updated_at "
                        f"FROM grupos_impuesto WHERE {' AND '.join(where)} ORDER BY nombre ASC, id ASC",
                        tuple(params),
                    )
                    out["grupos_impuesto"] = [
                        {**_fmt_simple_cat(r), "tarifa": to_float(r["tarifa"])}
                        for r in cur.fetchall()
                    ]
        return out

    def gestionar_catalogo(
        self,
        empresa_id: int,
        *,
        catalogo: str,
        accion: str,
        registro_id: int | None = None,
        nombre: str | None = None,
        tarifa: float | None = None,
        activo: bool | None = None,
    ) -> dict[str, Any]:
        cat = (catalogo or "").strip().lower()
        act = (accion or "").strip().lower()
        if act not in ("crear", "actualizar", "eliminar"):
            raise err_validacion("accion debe ser 'crear', 'actualizar' o 'eliminar'")

        table_map = {
            "categoria": "categorias_producto",
            "marca": "marcas",
            "grupo_impuesto": "grupos_impuesto",
        }
        if cat not in table_map:
            raise err_validacion("catalogo debe ser 'categoria', 'marca' o 'grupo_impuesto'")
        table = table_map[cat]

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    if act == "crear":
                        n = (nombre or "").strip()
                        if not n or len(n) > 100:
                            raise err_validacion("nombre es obligatorio (máx 100 caracteres)")
                        act_v = True if activo is None else bool(activo)
                        if cat == "grupo_impuesto":
                            tar = 0.0 if tarifa is None else float(tarifa)
                            if not (0.0 <= tar <= 100.0):
                                raise err_validacion("tarifa debe estar entre 0 y 100")
                            cur.execute(
                                f"INSERT INTO {table} (empresa_id, nombre, tarifa, activo) "
                                "VALUES (%s, %s, %s, %s) RETURNING *",
                                (empresa_id, n, tar, act_v),
                            )
                            r = cur.fetchone()
                            res = {**_fmt_simple_cat(r), "tarifa": to_float(r["tarifa"])}
                        else:
                            cur.execute(
                                f"INSERT INTO {table} (empresa_id, nombre, activo) "
                                "VALUES (%s, %s, %s) RETURNING *",
                                (empresa_id, n, act_v),
                            )
                            res = _fmt_simple_cat(cur.fetchone())
                    elif act == "actualizar":
                        if not registro_id or registro_id <= 0:
                            raise err_validacion("registro_id es obligatorio para actualizar")
                        cambios: dict[str, Any] = {"updated_at": utc_now()}
                        if nombre is not None:
                            n = nombre.strip()
                            if not n or len(n) > 100:
                                raise err_validacion("nombre inválido")
                            cambios["nombre"] = n
                        if activo is not None:
                            cambios["activo"] = bool(activo)
                        if cat == "grupo_impuesto" and tarifa is not None:
                            if not (0.0 <= tarifa <= 100.0):
                                raise err_validacion("tarifa debe estar entre 0 y 100")
                            cambios["tarifa"] = float(tarifa)
                        set_sql = ", ".join(f"{k} = %s" for k in cambios)
                        cur.execute(
                            f"UPDATE {table} SET {set_sql} WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL RETURNING *",
                            tuple([*cambios.values(), empresa_id, registro_id]),
                        )
                        row = cur.fetchone()
                        if not row:
                            raise ERR_CATALOGO_PRODUCTO_NO_ENCONTRADO
                        res = (
                            {**_fmt_simple_cat(row), "tarifa": to_float(row["tarifa"])}
                            if cat == "grupo_impuesto"
                            else _fmt_simple_cat(row)
                        )
                    else:
                        if not registro_id or registro_id <= 0:
                            raise err_validacion("registro_id es obligatorio para eliminar")
                        now = utc_now()
                        cur.execute(
                            f"UPDATE {table} SET deleted_at = %s, updated_at = %s "
                            "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL",
                            (now, now, empresa_id, registro_id),
                        )
                        if cur.rowcount == 0:
                            raise ERR_CATALOGO_PRODUCTO_NO_ENCONTRADO
                        res = {"ok": True, "id": registro_id}
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise _map_producto_error(exc) from exc

    # =====================================================================
    # Artículos (Productos y Servicios)
    # =====================================================================

    def listar(
        self,
        empresa_id: int,
        *,
        tipo_articulo_id: int = 0,
        tipo_codigo: str = "",
        categoria_id: int = 0,
        marca_id: int = 0,
        estado: bool | None = None,
        q: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        page, page_size = normalizar_paginacion(page, page_size)
        where = ["a.empresa_id = %s", "a.deleted_at IS NULL"]
        params: list[Any] = [empresa_id]
        if tipo_articulo_id > 0:
            where.append("a.tipo_articulo_id = %s")
            params.append(tipo_articulo_id)
        if tipo_codigo.strip():
            where.append("upper(ta.codigo) = %s")
            params.append(tipo_codigo.strip().upper())
        if categoria_id > 0:
            where.append("a.categoria_id = %s")
            params.append(categoria_id)
        if marca_id > 0:
            where.append("a.marca_id = %s")
            params.append(marca_id)
        if estado is not None:
            where.append("a.estado = %s")
            params.append(bool(estado))
        if q.strip():
            like = f"%{escape_like(q.strip())}%"
            where.append("(a.codigo ILIKE %s OR a.nombre ILIKE %s OR a.descripcion ILIKE %s)")
            params.extend([like, like, like])

        where_sql = " AND ".join(where)
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT COUNT(*) AS total
                    FROM articulos a
                    JOIN tipos_articulo ta ON ta.id = a.tipo_articulo_id
                    WHERE {where_sql}
                    """,
                    tuple(params),
                )
                total = int(cur.fetchone()["total"])

                offset = (page - 1) * page_size
                cur.execute(
                    f"""
                    SELECT a.*,
                           ta.codigo AS tipo_codigo, ta.nombre AS tipo_nombre,
                           um.nombre AS unidad_nombre,
                           c.nombre AS categoria_nombre,
                           m.nombre AS marca_nombre,
                           gi.nombre AS impuesto_nombre, gi.tarifa AS impuesto_tarifa,
                           pr.control_inventario, pr.metodo_valoracion_id,
                           mv.codigo AS metodo_valoracion_codigo,
                           pr.permite_compra, pr.permite_venta,
                           sv.modalidad_id, ms.codigo AS modalidad_codigo,
                           sv.duracion_estimada, sv.requiere_programacion, sv.control_consumos
                    FROM articulos a
                    JOIN tipos_articulo ta ON ta.id = a.tipo_articulo_id
                    LEFT JOIN unidades_medida um ON um.id = a.unidad_medida_id
                    LEFT JOIN categorias_producto c ON c.id = a.categoria_id
                    LEFT JOIN marcas m ON m.id = a.marca_id
                    LEFT JOIN grupos_impuesto gi ON gi.id = a.grupo_impuesto_id
                    LEFT JOIN productos pr ON pr.articulo_id = a.id
                    LEFT JOIN metodos_valoracion mv ON mv.id = pr.metodo_valoracion_id
                    LEFT JOIN servicios sv ON sv.articulo_id = a.id
                    LEFT JOIN modalidades_servicio ms ON ms.id = sv.modalidad_id
                    WHERE {where_sql}
                    ORDER BY a.nombre ASC, a.id DESC
                    LIMIT %s OFFSET %s
                    """,
                    tuple([*params, page_size, offset]),
                )
                rows = cur.fetchall()

        return {
            "data": [_fmt_articulo(r) for r in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    def obtener(self, empresa_id: int, articulo_id: int) -> dict[str, Any]:
        if articulo_id <= 0:
            raise err_validacion("articulo_id debe ser un entero positivo")
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                return self._find_articulo_cur(cur, empresa_id, articulo_id)

    def crear(
        self,
        empresa_id: int,
        *,
        codigo: str,
        nombre: str,
        tipo_articulo_id: int,
        unidad_medida_id: int,
        categoria_id: int,
        grupo_impuesto_id: int,
        marca_id: int | None = None,
        descripcion: str | None = None,
        estado: bool = True,
        producto: dict[str, Any] | None = None,
        servicio: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        cod = (codigo or "").strip()
        nom = (nombre or "").strip()
        if not cod or len(cod) > 80:
            raise err_validacion("codigo es obligatorio (máx 80 caracteres)")
        if not nom or len(nom) > 150:
            raise err_validacion("nombre es obligatorio (máx 150 caracteres)")

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT id, codigo FROM tipos_articulo WHERE id = %s LIMIT 1", (tipo_articulo_id,))
                    tipo = cur.fetchone()
                    if not tipo:
                        raise ERR_TIPO_ARTICULO_INVALIDO
                    tipo_cod = str(tipo["codigo"]).upper()

                    prod_data: dict[str, Any] | None = None
                    serv_data: dict[str, Any] | None = None
                    if tipo_cod == "PRODUCTO":
                        p = producto or {}
                        ctrl_inv = True if p.get("control_inventario") is None else bool(p["control_inventario"])
                        met_id = p.get("metodo_valoracion_id")
                        if ctrl_inv and not met_id:
                            raise ERR_METODO_VALORACION_REQUERIDO
                        prod_data = {
                            "control_inventario": ctrl_inv,
                            "metodo_valoracion_id": int(met_id) if met_id is not None else None,
                            "permite_compra": True if p.get("permite_compra") is None else bool(p["permite_compra"]),
                            "permite_venta": True if p.get("permite_venta") is None else bool(p["permite_venta"]),
                        }
                    elif tipo_cod == "SERVICIO":
                        s = servicio or {}
                        if not s.get("modalidad_id"):
                            raise ERR_MODALIDAD_SERVICIO_REQUERIDA
                        dur = s.get("duracion_estimada")
                        if dur is not None and float(dur) <= 0:
                            raise err_validacion("duracion_estimada debe ser mayor a 0")
                        serv_data = {
                            "modalidad_id": int(s["modalidad_id"]),
                            "duracion_estimada": float(dur) if dur is not None else None,
                            "requiere_programacion": bool(s.get("requiere_programacion", False)),
                            "control_consumos": bool(s.get("control_consumos", False)),
                        }
                    else:
                        raise ERR_TIPO_ARTICULO_INVALIDO

                    cur.execute(
                        """
                        INSERT INTO articulos (
                            empresa_id, codigo, nombre, descripcion, tipo_articulo_id,
                            unidad_medida_id, categoria_id, marca_id, grupo_impuesto_id, estado
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id
                        """,
                        (
                            empresa_id,
                            cod,
                            nom,
                            trim_opt(descripcion),
                            tipo_articulo_id,
                            unidad_medida_id,
                            categoria_id,
                            marca_id,
                            grupo_impuesto_id,
                            bool(estado),
                        ),
                    )
                    aid = int(cur.fetchone()["id"])

                    if prod_data is not None:
                        cur.execute(
                            """
                            INSERT INTO productos (
                                articulo_id, control_inventario, metodo_valoracion_id,
                                permite_compra, permite_venta
                            )
                            VALUES (%s, %s, %s, %s, %s)
                            """,
                            (
                                aid,
                                prod_data["control_inventario"],
                                prod_data["metodo_valoracion_id"],
                                prod_data["permite_compra"],
                                prod_data["permite_venta"],
                            ),
                        )
                    if serv_data is not None:
                        cur.execute(
                            """
                            INSERT INTO servicios (
                                articulo_id, modalidad_id, duracion_estimada,
                                requiere_programacion, control_consumos
                            )
                            VALUES (%s, %s, %s, %s, %s)
                            """,
                            (
                                aid,
                                serv_data["modalidad_id"],
                                serv_data["duracion_estimada"],
                                serv_data["requiere_programacion"],
                                serv_data["control_consumos"],
                            ),
                        )

                    res = self._find_articulo_cur(cur, empresa_id, aid)
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise _map_producto_error(exc) from exc

    def actualizar(
        self,
        empresa_id: int,
        articulo_id: int,
        *,
        codigo: str | None = None,
        nombre: str | None = None,
        descripcion: str | None = None,
        unidad_medida_id: int | None = None,
        categoria_id: int | None = None,
        marca_id: int | None = None,
        limpiar_marca: bool = False,
        grupo_impuesto_id: int | None = None,
        estado: bool | None = None,
        producto: dict[str, Any] | None = None,
        servicio: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if articulo_id <= 0:
            raise err_validacion("articulo_id debe ser un entero positivo")

        cambios: dict[str, Any] = {"updated_at": utc_now()}
        if codigo is not None:
            c = codigo.strip()
            if not c or len(c) > 80:
                raise err_validacion("codigo inválido")
            cambios["codigo"] = c
        if nombre is not None:
            n = nombre.strip()
            if not n or len(n) > 150:
                raise err_validacion("nombre inválido")
            cambios["nombre"] = n
        if descripcion is not None:
            cambios["descripcion"] = trim_opt(descripcion)
        if unidad_medida_id is not None:
            cambios["unidad_medida_id"] = unidad_medida_id
        if categoria_id is not None:
            cambios["categoria_id"] = categoria_id
        if limpiar_marca:
            cambios["marca_id"] = None
        elif marca_id is not None:
            cambios["marca_id"] = marca_id
        if grupo_impuesto_id is not None:
            cambios["grupo_impuesto_id"] = grupo_impuesto_id
        if estado is not None:
            cambios["estado"] = bool(estado)

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    actual = self._find_articulo_cur(cur, empresa_id, articulo_id)

                    set_sql = ", ".join(f"{k} = %s" for k in cambios)
                    cur.execute(
                        f"UPDATE articulos SET {set_sql} WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL",
                        tuple([*cambios.values(), empresa_id, articulo_id]),
                    )

                    if actual.get("producto") is not None and producto:
                        eff_ctrl = (
                            actual["producto"]["control_inventario"]
                            if producto.get("control_inventario") is None
                            else bool(producto["control_inventario"])
                        )
                        eff_met = (
                            actual["producto"]["metodo_valoracion_id"]
                            if producto.get("metodo_valoracion_id") is None
                            else int(producto["metodo_valoracion_id"])
                        )
                        if eff_ctrl and not eff_met:
                            raise ERR_METODO_VALORACION_REQUERIDO
                        c_prod: dict[str, Any] = {}
                        for k in ("control_inventario", "metodo_valoracion_id", "permite_compra", "permite_venta"):
                            if k in producto and producto[k] is not None:
                                c_prod[k] = producto[k]
                        if c_prod:
                            ps = ", ".join(f"{k} = %s" for k in c_prod)
                            cur.execute(
                                f"UPDATE productos SET {ps} WHERE articulo_id = %s",
                                tuple([*c_prod.values(), articulo_id]),
                            )

                    if actual.get("servicio") is not None and servicio:
                        c_serv: dict[str, Any] = {}
                        for k in ("modalidad_id", "duracion_estimada", "requiere_programacion", "control_consumos"):
                            if k in servicio and servicio[k] is not None:
                                c_serv[k] = servicio[k]
                        if c_serv:
                            ss = ", ".join(f"{k} = %s" for k in c_serv)
                            cur.execute(
                                f"UPDATE servicios SET {ss} WHERE articulo_id = %s",
                                tuple([*c_serv.values(), articulo_id]),
                            )

                    res = self._find_articulo_cur(cur, empresa_id, articulo_id)
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise _map_producto_error(exc) from exc

    def eliminar(self, empresa_id: int, articulo_id: int) -> None:
        if articulo_id <= 0:
            raise err_validacion("articulo_id debe ser un entero positivo")
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    now = utc_now()
                    cur.execute(
                        "UPDATE articulos SET deleted_at = %s, updated_at = %s "
                        "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL",
                        (now, now, empresa_id, articulo_id),
                    )
                    if cur.rowcount == 0:
                        raise ERR_ARTICULO_NO_ENCONTRADO
                conn.commit()
            except Exception as exc:
                conn.rollback()
                raise _map_producto_error(exc) from exc

    @staticmethod
    def _find_articulo_cur(cur: Any, empresa_id: int, articulo_id: int) -> dict[str, Any]:
        cur.execute(
            """
            SELECT a.*,
                   ta.codigo AS tipo_codigo, ta.nombre AS tipo_nombre,
                   um.nombre AS unidad_nombre,
                   c.nombre AS categoria_nombre,
                   m.nombre AS marca_nombre,
                   gi.nombre AS impuesto_nombre, gi.tarifa AS impuesto_tarifa,
                   pr.control_inventario, pr.metodo_valoracion_id,
                   mv.codigo AS metodo_valoracion_codigo,
                   pr.permite_compra, pr.permite_venta,
                   sv.modalidad_id, ms.codigo AS modalidad_codigo,
                   sv.duracion_estimada, sv.requiere_programacion, sv.control_consumos
            FROM articulos a
            JOIN tipos_articulo ta ON ta.id = a.tipo_articulo_id
            LEFT JOIN unidades_medida um ON um.id = a.unidad_medida_id
            LEFT JOIN categorias_producto c ON c.id = a.categoria_id
            LEFT JOIN marcas m ON m.id = a.marca_id
            LEFT JOIN grupos_impuesto gi ON gi.id = a.grupo_impuesto_id
            LEFT JOIN productos pr ON pr.articulo_id = a.id
            LEFT JOIN metodos_valoracion mv ON mv.id = pr.metodo_valoracion_id
            LEFT JOIN servicios sv ON sv.articulo_id = a.id
            LEFT JOIN modalidades_servicio ms ON ms.id = sv.modalidad_id
            WHERE a.empresa_id = %s AND a.id = %s AND a.deleted_at IS NULL
            LIMIT 1
            """,
            (empresa_id, articulo_id),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_ARTICULO_NO_ENCONTRADO
        return _fmt_articulo(row)


def _fmt_simple_cat(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "empresa_id": int(r["empresa_id"]),
        "nombre": str(r["nombre"]),
        "activo": bool(r["activo"]),
        "created_at": format_iso(r.get("created_at")),
        "updated_at": format_iso(r.get("updated_at")),
    }


def _fmt_articulo(r: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": int(r["id"]),
        "empresa_id": int(r["empresa_id"]),
        "codigo": str(r["codigo"]),
        "nombre": str(r["nombre"]),
        "descripcion": r.get("descripcion"),
        "tipo_articulo_id": int(r["tipo_articulo_id"]),
        "tipo_codigo": str(r.get("tipo_codigo") or ""),
        "tipo_nombre": str(r.get("tipo_nombre") or ""),
        "unidad_medida_id": int(r["unidad_medida_id"]),
        "unidad_nombre": str(r.get("unidad_nombre") or ""),
        "categoria_id": int(r["categoria_id"]),
        "categoria_nombre": str(r.get("categoria_nombre") or ""),
        "marca_id": int(r["marca_id"]) if r.get("marca_id") is not None else None,
        "marca_nombre": str(r.get("marca_nombre") or ""),
        "grupo_impuesto_id": int(r["grupo_impuesto_id"]),
        "impuesto_nombre": str(r.get("impuesto_nombre") or ""),
        "impuesto_tarifa": to_float(r.get("impuesto_tarifa")),
        "estado": bool(r.get("estado", True)),
        "created_at": format_iso(r.get("created_at")),
        "updated_at": format_iso(r.get("updated_at")),
    }
    if r.get("control_inventario") is not None:
        out["producto"] = {
            "control_inventario": bool(r["control_inventario"]),
            "metodo_valoracion_id": (
                int(r["metodo_valoracion_id"]) if r.get("metodo_valoracion_id") is not None else None
            ),
            "metodo_valoracion_codigo": str(r.get("metodo_valoracion_codigo") or ""),
            "permite_compra": bool(r.get("permite_compra", True)),
            "permite_venta": bool(r.get("permite_venta", True)),
        }
    if r.get("modalidad_id") is not None:
        out["servicio"] = {
            "modalidad_id": int(r["modalidad_id"]),
            "modalidad_codigo": str(r.get("modalidad_codigo") or ""),
            "duracion_estimada": (
                to_float(r["duracion_estimada"]) if r.get("duracion_estimada") is not None else None
            ),
            "requiere_programacion": bool(r.get("requiere_programacion", False)),
            "control_consumos": bool(r.get("control_consumos", False)),
        }
    return out


def _map_producto_error(exc: Exception) -> Exception:
    if isinstance(exc, AppError):
        return exc
    if isinstance(exc, pg_errors.UniqueViolation):
        return ERR_CODIGO_ARTICULO_DUPLICADO
    if isinstance(exc, pg_errors.ForeignKeyViolation):
        return ERR_REFERENCIA_INVALIDA
    return exc
