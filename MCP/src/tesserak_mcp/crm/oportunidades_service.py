"""Servicios CRM de Oportunidades, Ítems ERP, Cotizaciones y Conversión a Venta."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from tesserak_mcp.auth.service import DatabaseProvider
from tesserak_mcp.crm.models import (
    ESTADOS_COTIZACION,
    PRIORIDADES,
    TIPO_DOC_COTIZACION,
    calcular_totales_linea,
    escape_like,
    format_date,
    format_iso,
    map_crm_db_error,
    normalizar_paginacion,
    parse_date,
    parse_date_opt,
    round2,
    to_float,
    trim_opt,
    utc_now,
)
from tesserak_mcp.errors import (
    ERR_ARTICULOS_INVALIDOS,
    ERR_CRM_COTIZACION_FECHA_VALIDEZ,
    ERR_CRM_COTIZACION_NO_ENCONTRADA,
    ERR_CRM_COTIZACION_SIN_DETALLES,
    ERR_CRM_COTIZACION_YA_CONVERTIDA,
    ERR_CRM_ESTADO_OTRA_EMPRESA,
    ERR_CRM_ETAPA_NO_ENCONTRADA,
    ERR_CRM_ITEM_NO_ENCONTRADO,
    ERR_CRM_OPORTUNIDAD_NO_ENCONTRADA,
    ERR_CRM_OPORTUNIDAD_SIN_ITEMS_VENTA,
    ERR_CRM_OPORTUNIDAD_YA_CONVERTIDA_VENTA,
    ERR_CRM_SUCURSAL_REQUERIDA_VENTA,
    ERR_CRM_USUARIO_OTRA_EMPRESA,
    ERR_CRM_VENTAS_NO_CONFIGURADO,
    err_validacion,
)
from tesserak_mcp.ventas.hooks import generar_consecutivo_tx
from tesserak_mcp.ventas.models import CrearVentaRequest, VentaDetalleInput
from tesserak_mcp.ventas.service import VentasService


class CRMOportunidadesService:
    """Gestiona oportunidades, ítems cotizables, cotizaciones versionadas y conversión a ventas."""

    def __init__(
        self,
        db: DatabaseProvider,
        ventas_service: VentasService | None = None,
    ) -> None:
        self._db = db
        self._ventas_service = ventas_service

    # =====================================================================
    # Oportunidades
    # =====================================================================

    def crear_oportunidad(
        self,
        empresa_id: int,
        created_by: int,
        *,
        estado_oportunidad_id: int,
        titulo: str,
        sucursal_id: int | None = None,
        lead_id: int | None = None,
        campana_id: int | None = None,
        tercero_id: int | None = None,
        lista_precio_id: int | None = None,
        motivo_descarte_id: int | None = None,
        usuario_asignado_id: int | None = None,
        descripcion: str | None = None,
        nombre_cliente: str | None = None,
        valor_estimado: float | None = None,
        moneda_id: int | None = None,
        probabilidad_pct: int | None = None,
        fecha_cierre_estimada: str | None = None,
        prioridad: str | None = None,
    ) -> dict[str, Any]:
        t = (titulo or "").strip()
        if not t or len(t) > 150:
            raise err_validacion("titulo es obligatorio (máx 150 caracteres)")
        if estado_oportunidad_id <= 0:
            raise err_validacion("estado_oportunidad_id debe ser un entero positivo")

        prio = (prioridad or "MEDIA").strip().upper()
        if prio not in PRIORIDADES:
            raise err_validacion(f"prioridad inválida: {prioridad!r}. Permitidas: {sorted(PRIORIDADES)}")

        val = 0.0 if valor_estimado is None else float(valor_estimado)
        if val < 0:
            raise err_validacion("valor_estimado debe ser >= 0")

        fecha_est = parse_date_opt(fecha_cierre_estimada)

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    if not self._usuario_en_empresa(cur, created_by, empresa_id):
                        raise ERR_CRM_USUARIO_OTRA_EMPRESA
                    if usuario_asignado_id is not None and not self._usuario_en_empresa(
                        cur, usuario_asignado_id, empresa_id
                    ):
                        raise ERR_CRM_USUARIO_OTRA_EMPRESA

                    etapa = self._find_etapa(cur, estado_oportunidad_id)
                    if int(etapa["empresa_id"]) != empresa_id:
                        raise ERR_CRM_ESTADO_OTRA_EMPRESA

                    prob = int(etapa["probabilidad_pct"]) if probabilidad_pct is None else int(probabilidad_pct)
                    if not (0 <= prob <= 100):
                        raise err_validacion("probabilidad_pct debe estar entre 0 y 100")

                    fecha_cierre_real = utc_now() if (etapa["es_ganada"] or etapa["es_perdida"]) else None

                    cur.execute(
                        """
                        INSERT INTO crm_oportunidades (
                            empresa_id, sucursal_id, lead_id, campana_id, tercero_id,
                            lista_precio_id, estado_oportunidad_id, motivo_descarte_id,
                            usuario_asignado_id, titulo, descripcion, nombre_cliente,
                            valor_estimado, moneda_id, probabilidad_pct,
                            fecha_cierre_estimada, fecha_cierre_real, prioridad, created_by
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING *
                        """,
                        (
                            empresa_id,
                            sucursal_id,
                            lead_id,
                            campana_id,
                            tercero_id,
                            lista_precio_id,
                            estado_oportunidad_id,
                            motivo_descarte_id,
                            usuario_asignado_id,
                            t,
                            trim_opt(descripcion),
                            trim_opt(nombre_cliente),
                            val,
                            moneda_id,
                            prob,
                            fecha_est,
                            fecha_cierre_real,
                            prio,
                            created_by,
                        ),
                    )
                    res = _fmt_oportunidad(cur.fetchone())
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def obtener_oportunidad(
        self,
        empresa_id: int,
        oportunidad_id: int,
        *,
        include_relaciones: bool = True,
    ) -> dict[str, Any]:
        if oportunidad_id <= 0:
            raise err_validacion("oportunidad_id debe ser un entero positivo")
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                row = self._find_oportunidad_enriched(cur, empresa_id, oportunidad_id)
                resp = _fmt_oportunidad(row)
                if include_relaciones:
                    suc_id = resp["sucursal_id"]
                    resp["items"] = self._list_items_cur(cur, empresa_id, oportunidad_id, suc_id)
                    resp["cotizaciones"] = self._list_cotizaciones_cur(cur, empresa_id, oportunidad_id)
                return resp

    def listar_oportunidades(
        self,
        empresa_id: int,
        *,
        sucursal_ids_scope: list[int] | None = None,
        estado_oportunidad_id: int = 0,
        lead_id: int = 0,
        campana_id: int = 0,
        prioridad: str = "",
        q: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        page, page_size = normalizar_paginacion(page, page_size)
        prio_clean = prioridad.strip().upper() if prioridad else ""
        if prio_clean and prio_clean not in PRIORIDADES:
            raise err_validacion(f"prioridad inválida: {prioridad!r}")

        where = ["o.empresa_id = %s", "o.deleted_at IS NULL"]
        params: list[Any] = [empresa_id]
        if sucursal_ids_scope is not None:
            where.append("(o.sucursal_id IS NULL OR o.sucursal_id = ANY(%s))")
            params.append(list(sucursal_ids_scope))
        if estado_oportunidad_id > 0:
            where.append("o.estado_oportunidad_id = %s")
            params.append(estado_oportunidad_id)
        if lead_id > 0:
            where.append("o.lead_id = %s")
            params.append(lead_id)
        if campana_id > 0:
            where.append("o.campana_id = %s")
            params.append(campana_id)
        if prio_clean:
            where.append("o.prioridad = %s")
            params.append(prio_clean)
        if q.strip():
            like = f"%{escape_like(q.strip())}%"
            where.append("(o.titulo ILIKE %s OR o.nombre_cliente ILIKE %s OR o.descripcion ILIKE %s)")
            params.extend([like, like, like])

        where_sql = " AND ".join(where)
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT COUNT(*) AS total FROM crm_oportunidades o WHERE {where_sql}",
                    tuple(params),
                )
                total = int(cur.fetchone()["total"])

                offset = (page - 1) * page_size
                cur.execute(
                    f"""
                    SELECT o.*, t.razon_social AS tercero_nombre, v.consecutivo AS venta_consecutivo
                    FROM crm_oportunidades o
                    LEFT JOIN tercero_maestro t ON t.id = o.tercero_id AND t.deleted_at IS NULL
                    LEFT JOIN ven_ventas v ON v.id = o.venta_id AND v.deleted_at IS NULL
                    WHERE {where_sql}
                    ORDER BY o.created_at DESC, o.id DESC
                    LIMIT %s OFFSET %s
                    """,
                    tuple([*params, page_size, offset]),
                )
                rows = cur.fetchall()

        return {
            "data": [_fmt_oportunidad(r) for r in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    def actualizar_oportunidad(
        self,
        empresa_id: int,
        oportunidad_id: int,
        *,
        sucursal_id: int | None = None,
        lead_id: int | None = None,
        campana_id: int | None = None,
        tercero_id: int | None = None,
        lista_precio_id: int | None = None,
        estado_oportunidad_id: int | None = None,
        motivo_descarte_id: int | None = None,
        usuario_asignado_id: int | None = None,
        titulo: str | None = None,
        descripcion: str | None = None,
        nombre_cliente: str | None = None,
        valor_estimado: float | None = None,
        moneda_id: int | None = None,
        probabilidad_pct: int | None = None,
        fecha_cierre_estimada: str | None = None,
        prioridad: str | None = None,
    ) -> dict[str, Any]:
        if oportunidad_id <= 0:
            raise err_validacion("oportunidad_id debe ser un entero positivo")

        cambios: dict[str, Any] = {}
        if sucursal_id is not None:
            cambios["sucursal_id"] = sucursal_id
        if lead_id is not None:
            cambios["lead_id"] = lead_id
        if campana_id is not None:
            cambios["campana_id"] = campana_id
        if tercero_id is not None:
            cambios["tercero_id"] = tercero_id
        if lista_precio_id is not None:
            cambios["lista_precio_id"] = lista_precio_id
        if motivo_descarte_id is not None:
            cambios["motivo_descarte_id"] = motivo_descarte_id
        if titulo is not None:
            t = titulo.strip()
            if not t or len(t) > 150:
                raise err_validacion("titulo debe tener entre 1 y 150 caracteres")
            cambios["titulo"] = t
        if descripcion is not None:
            cambios["descripcion"] = trim_opt(descripcion)
        if nombre_cliente is not None:
            cambios["nombre_cliente"] = trim_opt(nombre_cliente)
        if valor_estimado is not None:
            if valor_estimado < 0:
                raise err_validacion("valor_estimado debe ser >= 0")
            cambios["valor_estimado"] = float(valor_estimado)
        if moneda_id is not None:
            cambios["moneda_id"] = moneda_id
        if probabilidad_pct is not None:
            if not (0 <= probabilidad_pct <= 100):
                raise err_validacion("probabilidad_pct debe estar entre 0 y 100")
            cambios["probabilidad_pct"] = int(probabilidad_pct)
        if fecha_cierre_estimada is not None:
            cambios["fecha_cierre_estimada"] = (
                None if not fecha_cierre_estimada.strip() else parse_date(fecha_cierre_estimada)
            )
        if prioridad is not None:
            p = prioridad.strip().upper()
            if p not in PRIORIDADES:
                raise err_validacion(f"prioridad inválida: {prioridad!r}")
            cambios["prioridad"] = p

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    if usuario_asignado_id is not None:
                        if not self._usuario_en_empresa(cur, usuario_asignado_id, empresa_id):
                            raise ERR_CRM_USUARIO_OTRA_EMPRESA
                        cambios["usuario_asignado_id"] = usuario_asignado_id

                    if estado_oportunidad_id is not None:
                        etapa = self._find_etapa(cur, estado_oportunidad_id)
                        if int(etapa["empresa_id"]) != empresa_id:
                            raise ERR_CRM_ESTADO_OTRA_EMPRESA
                        cambios["estado_oportunidad_id"] = estado_oportunidad_id
                        cambios["fecha_cierre_real"] = (
                            utc_now() if (etapa["es_ganada"] or etapa["es_perdida"]) else None
                        )

                    cambios["updated_at"] = utc_now()
                    set_sql = ", ".join(f"{k} = %s" for k in cambios)
                    cur.execute(
                        f"UPDATE crm_oportunidades SET {set_sql} "
                        "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL "
                        "RETURNING id",
                        tuple([*cambios.values(), empresa_id, oportunidad_id]),
                    )
                    if not cur.fetchone():
                        raise ERR_CRM_OPORTUNIDAD_NO_ENCONTRADA
                    row = self._find_oportunidad_enriched(cur, empresa_id, oportunidad_id)
                    res = _fmt_oportunidad(row)
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def cambiar_estado_oportunidad(
        self,
        empresa_id: int,
        oportunidad_id: int,
        *,
        estado_oportunidad_id: int,
        motivo_descarte_id: int | None = None,
    ) -> dict[str, Any]:
        if oportunidad_id <= 0 or estado_oportunidad_id <= 0:
            raise err_validacion("oportunidad_id y estado_oportunidad_id deben ser positivos")
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    self._find_oportunidad_raw(cur, empresa_id, oportunidad_id)
                    etapa = self._find_etapa(cur, estado_oportunidad_id)
                    if int(etapa["empresa_id"]) != empresa_id:
                        raise ERR_CRM_ESTADO_OTRA_EMPRESA

                    cambios: dict[str, Any] = {
                        "estado_oportunidad_id": estado_oportunidad_id,
                        "probabilidad_pct": int(etapa["probabilidad_pct"]),
                        "fecha_cierre_real": (
                            utc_now() if (etapa["es_ganada"] or etapa["es_perdida"]) else None
                        ),
                        "updated_at": utc_now(),
                    }
                    if motivo_descarte_id is not None:
                        cambios["motivo_descarte_id"] = motivo_descarte_id
                    elif not etapa["es_perdida"]:
                        cambios["motivo_descarte_id"] = None

                    set_sql = ", ".join(f"{k} = %s" for k in cambios)
                    cur.execute(
                        f"UPDATE crm_oportunidades SET {set_sql} "
                        "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL",
                        tuple([*cambios.values(), empresa_id, oportunidad_id]),
                    )
                    row = self._find_oportunidad_enriched(cur, empresa_id, oportunidad_id)
                    res = _fmt_oportunidad(row)
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def eliminar_oportunidad(self, empresa_id: int, oportunidad_id: int) -> None:
        if oportunidad_id <= 0:
            raise err_validacion("oportunidad_id debe ser un entero positivo")
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    now = utc_now()
                    cur.execute(
                        "UPDATE crm_oportunidades SET deleted_at = %s, updated_at = %s "
                        "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL",
                        (now, now, empresa_id, oportunidad_id),
                    )
                    if cur.rowcount == 0:
                        raise ERR_CRM_OPORTUNIDAD_NO_ENCONTRADA
                conn.commit()
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    # =====================================================================
    # Ítems de oportunidad (con sync automático de valor_estimado)
    # =====================================================================

    def listar_items(self, empresa_id: int, oportunidad_id: int) -> list[dict[str, Any]]:
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                op = self._find_oportunidad_raw(cur, empresa_id, oportunidad_id)
                suc_id = int(op["sucursal_id"]) if op.get("sucursal_id") is not None else None
                return self._list_items_cur(cur, empresa_id, oportunidad_id, suc_id)

    def agregar_item(
        self,
        empresa_id: int,
        oportunidad_id: int,
        *,
        articulo_id: int,
        cantidad: float,
        precio_unitario: float | None = None,
        descuento_pct: float = 0.0,
        impuesto_pct: float | None = None,
        lista_precio_id: int | None = None,
        descripcion: str | None = None,
        notas: str | None = None,
    ) -> dict[str, Any]:
        if articulo_id <= 0 or cantidad <= 0:
            raise err_validacion("articulo_id y cantidad deben ser positivos")
        if not (0.0 <= descuento_pct <= 100.0):
            raise err_validacion("descuento_pct debe estar entre 0 y 100")
        if impuesto_pct is not None and not (0.0 <= impuesto_pct <= 100.0):
            raise err_validacion("impuesto_pct debe estar entre 0 y 100")

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    op = self._find_oportunidad_raw(cur, empresa_id, oportunidad_id)
                    art = self._get_articulo_info(cur, empresa_id, articulo_id)

                    eff_lista = lista_precio_id if lista_precio_id is not None else op.get("lista_precio_id")
                    eff_precio = (
                        float(precio_unitario)
                        if precio_unitario is not None
                        else self._resolver_precio_articulo(cur, empresa_id, articulo_id, eff_lista)
                    )
                    if eff_precio < 0:
                        raise err_validacion("precio_unitario debe ser >= 0")

                    eff_imp = float(art["tarifa"]) if impuesto_pct is None else float(impuesto_pct)
                    sub, _desc, imp, tot = calcular_totales_linea(
                        cantidad, eff_precio, descuento_pct, eff_imp
                    )
                    cur.execute(
                        """
                        INSERT INTO crm_oportunidad_items (
                            empresa_id, oportunidad_id, articulo_id, lista_precio_id,
                            descripcion, cantidad, precio_unitario, descuento_pct,
                            impuesto_pct, subtotal, impuesto, total, notas
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING *
                        """,
                        (
                            empresa_id,
                            oportunidad_id,
                            articulo_id,
                            eff_lista,
                            trim_opt(descripcion) or art["nombre"],
                            float(cantidad),
                            eff_precio,
                            float(descuento_pct),
                            eff_imp,
                            sub,
                            imp,
                            tot,
                            trim_opt(notas),
                        ),
                    )
                    item = cur.fetchone()
                    self._sync_valor_estimado_cur(cur, oportunidad_id)
                    suc_id = int(op["sucursal_id"]) if op.get("sucursal_id") is not None else None
                    stock = self._stock_por_articulos(cur, empresa_id, suc_id, [articulo_id]).get(
                        articulo_id, 0.0
                    )
                    res = _fmt_item(item, art["codigo"], art["nombre"], stock)
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def actualizar_item(
        self,
        empresa_id: int,
        oportunidad_id: int,
        item_id: int,
        *,
        cantidad: float | None = None,
        precio_unitario: float | None = None,
        descuento_pct: float | None = None,
        impuesto_pct: float | None = None,
        lista_precio_id: int | None = None,
        descripcion: str | None = None,
        notas: str | None = None,
    ) -> dict[str, Any]:
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    op = self._find_oportunidad_raw(cur, empresa_id, oportunidad_id)
                    cur.execute(
                        "SELECT * FROM crm_oportunidad_items WHERE id = %s AND oportunidad_id = %s AND empresa_id = %s LIMIT 1",
                        (item_id, oportunidad_id, empresa_id),
                    )
                    it = cur.fetchone()
                    if not it:
                        raise ERR_CRM_ITEM_NO_ENCONTRADO

                    eff_cant = to_float(it["cantidad"]) if cantidad is None else float(cantidad)
                    eff_precio = to_float(it["precio_unitario"]) if precio_unitario is None else float(precio_unitario)
                    eff_desc = to_float(it["descuento_pct"]) if descuento_pct is None else float(descuento_pct)
                    eff_imp = to_float(it["impuesto_pct"]) if impuesto_pct is None else float(impuesto_pct)
                    if eff_cant <= 0 or eff_precio < 0 or not (0 <= eff_desc <= 100) or not (0 <= eff_imp <= 100):
                        raise err_validacion("valores numéricos del ítem fuera de rango")

                    sub, _d, imp, tot = calcular_totales_linea(eff_cant, eff_precio, eff_desc, eff_imp)
                    cambios: dict[str, Any] = {
                        "cantidad": eff_cant,
                        "precio_unitario": eff_precio,
                        "descuento_pct": eff_desc,
                        "impuesto_pct": eff_imp,
                        "subtotal": sub,
                        "impuesto": imp,
                        "total": tot,
                        "updated_at": utc_now(),
                    }
                    if lista_precio_id is not None:
                        cambios["lista_precio_id"] = lista_precio_id
                    if descripcion is not None:
                        cambios["descripcion"] = trim_opt(descripcion)
                    if notas is not None:
                        cambios["notas"] = trim_opt(notas)

                    set_sql = ", ".join(f"{k} = %s" for k in cambios)
                    cur.execute(
                        f"UPDATE crm_oportunidad_items SET {set_sql} WHERE id = %s RETURNING *",
                        tuple([*cambios.values(), item_id]),
                    )
                    updated = cur.fetchone()
                    self._sync_valor_estimado_cur(cur, oportunidad_id)
                    art = self._get_articulo_info(cur, empresa_id, int(updated["articulo_id"]))
                    suc_id = int(op["sucursal_id"]) if op.get("sucursal_id") is not None else None
                    stock = self._stock_por_articulos(
                        cur, empresa_id, suc_id, [int(updated["articulo_id"])]
                    ).get(int(updated["articulo_id"]), 0.0)
                    res = _fmt_item(updated, art["codigo"], art["nombre"], stock)
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def eliminar_item(self, empresa_id: int, oportunidad_id: int, item_id: int) -> None:
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    self._find_oportunidad_raw(cur, empresa_id, oportunidad_id)
                    cur.execute(
                        "DELETE FROM crm_oportunidad_items WHERE id = %s AND oportunidad_id = %s AND empresa_id = %s",
                        (item_id, oportunidad_id, empresa_id),
                    )
                    if cur.rowcount == 0:
                        raise ERR_CRM_ITEM_NO_ENCONTRADO
                    self._sync_valor_estimado_cur(cur, oportunidad_id)
                conn.commit()
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    # =====================================================================
    # Cotizaciones versionadas (consecutivo COT)
    # =====================================================================

    def crear_cotizacion(
        self,
        empresa_id: int,
        oportunidad_id: int,
        actor_user_id: int,
        *,
        fecha_emision: str | None = None,
        fecha_validez: str | None = None,
        tercero_id: int | None = None,
        lista_precio_id: int | None = None,
        moneda_id: int | None = None,
        condiciones_comerciales: str | None = None,
        notas: str | None = None,
        detalles: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        f_emi = parse_date(fecha_emision) if fecha_emision and fecha_emision.strip() else utc_now().date()
        if fecha_validez and fecha_validez.strip():
            f_val = parse_date(fecha_validez)
            if f_val < f_emi:
                raise ERR_CRM_COTIZACION_FECHA_VALIDEZ
        else:
            f_val = f_emi + timedelta(days=15)

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    op = self._find_oportunidad_raw(cur, empresa_id, oportunidad_id)

                    lineas: list[dict[str, Any]] = []
                    sub_sum = desc_sum = imp_sum = tot_sum = 0.0

                    if detalles:
                        for d in detalles:
                            art_id = int(d["articulo_id"])
                            art = self._get_articulo_info(cur, empresa_id, art_id)
                            cant = float(d["cantidad"])
                            precio = float(d["precio_unitario"])
                            desc_pct = float(d.get("descuento_pct") or 0.0)
                            imp_pct = (
                                float(art["tarifa"])
                                if d.get("impuesto_pct") is None
                                else float(d["impuesto_pct"])
                            )
                            if cant <= 0 or precio < 0 or not (0 <= desc_pct <= 100) or not (0 <= imp_pct <= 100):
                                raise err_validacion("valores inválidos en detalle de cotización")
                            sub, desc, imp, tot = calcular_totales_linea(cant, precio, desc_pct, imp_pct)
                            sub_sum = round2(sub_sum + sub)
                            desc_sum = round2(desc_sum + desc)
                            imp_sum = round2(imp_sum + imp)
                            tot_sum = round2(tot_sum + tot)
                            lineas.append(
                                {
                                    "articulo_id": art_id,
                                    "descripcion": trim_opt(d.get("descripcion")),
                                    "cantidad": cant,
                                    "precio_unitario": precio,
                                    "descuento_pct": desc_pct,
                                    "impuesto_pct": imp_pct,
                                    "subtotal": sub,
                                    "impuesto": imp,
                                    "total": tot,
                                }
                            )
                    else:
                        cur.execute(
                            "SELECT * FROM crm_oportunidad_items WHERE oportunidad_id = %s ORDER BY id ASC",
                            (oportunidad_id,),
                        )
                        op_items = cur.fetchall()
                        if not op_items:
                            raise ERR_CRM_COTIZACION_SIN_DETALLES
                        for it in op_items:
                            sub, desc, imp, tot = calcular_totales_linea(
                                to_float(it["cantidad"]),
                                to_float(it["precio_unitario"]),
                                to_float(it["descuento_pct"]),
                                to_float(it["impuesto_pct"]),
                            )
                            sub_sum = round2(sub_sum + sub)
                            desc_sum = round2(desc_sum + desc)
                            imp_sum = round2(imp_sum + imp)
                            tot_sum = round2(tot_sum + tot)
                            lineas.append(
                                {
                                    "articulo_id": int(it["articulo_id"]),
                                    "descripcion": it.get("descripcion"),
                                    "cantidad": to_float(it["cantidad"]),
                                    "precio_unitario": to_float(it["precio_unitario"]),
                                    "descuento_pct": to_float(it["descuento_pct"]),
                                    "impuesto_pct": to_float(it["impuesto_pct"]),
                                    "subtotal": sub,
                                    "impuesto": imp,
                                    "total": tot,
                                }
                            )

                    cur.execute(
                        "SELECT COALESCE(MAX(version), 0) AS max_ver "
                        "FROM crm_cotizaciones WHERE oportunidad_id = %s AND deleted_at IS NULL",
                        (oportunidad_id,),
                    )
                    next_ver = int(cur.fetchone()["max_ver"]) + 1

                    f_emi_dt = datetime(f_emi.year, f_emi.month, f_emi.day, tzinfo=timezone.utc)
                    consecutivo = generar_consecutivo_tx(cur, empresa_id, TIPO_DOC_COTIZACION, f_emi_dt)

                    eff_tercero = tercero_id if tercero_id is not None else op.get("tercero_id")
                    eff_lista = lista_precio_id if lista_precio_id is not None else op.get("lista_precio_id")
                    eff_moneda = moneda_id if moneda_id is not None else op.get("moneda_id")

                    cur.execute(
                        """
                        INSERT INTO crm_cotizaciones (
                            empresa_id, sucursal_id, oportunidad_id, tercero_id, lista_precio_id,
                            moneda_id, consecutivo, version, estado, fecha_emision, fecha_validez,
                            subtotal, total_descuento, total_impuesto, total,
                            condiciones_comerciales, notas, created_by
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'BORRADOR', %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id
                        """,
                        (
                            empresa_id,
                            op.get("sucursal_id"),
                            oportunidad_id,
                            eff_tercero,
                            eff_lista,
                            eff_moneda,
                            consecutivo,
                            next_ver,
                            f_emi,
                            f_val,
                            sub_sum,
                            desc_sum,
                            imp_sum,
                            tot_sum,
                            trim_opt(condiciones_comerciales),
                            trim_opt(notas),
                            actor_user_id or int(op["created_by"]),
                        ),
                    )
                    cot_id = int(cur.fetchone()["id"])

                    for ln in lineas:
                        cur.execute(
                            """
                            INSERT INTO crm_cotizacion_detalles (
                                cotizacion_id, articulo_id, descripcion, cantidad,
                                precio_unitario, descuento_pct, impuesto_pct,
                                subtotal, impuesto, total
                            )
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            (
                                cot_id,
                                ln["articulo_id"],
                                ln["descripcion"],
                                ln["cantidad"],
                                ln["precio_unitario"],
                                ln["descuento_pct"],
                                ln["impuesto_pct"],
                                ln["subtotal"],
                                ln["impuesto"],
                                ln["total"],
                            ),
                        )

                    res = self._find_cotizacion_by_id_cur(cur, empresa_id, cot_id)
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def listar_cotizaciones(self, empresa_id: int, oportunidad_id: int) -> list[dict[str, Any]]:
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                self._find_oportunidad_raw(cur, empresa_id, oportunidad_id)
                return self._list_cotizaciones_cur(cur, empresa_id, oportunidad_id)

    def obtener_cotizacion(self, empresa_id: int, cotizacion_id: int) -> dict[str, Any]:
        if cotizacion_id <= 0:
            raise err_validacion("cotizacion_id debe ser un entero positivo")
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                return self._find_cotizacion_by_id_cur(cur, empresa_id, cotizacion_id)

    def cambiar_estado_cotizacion(
        self, empresa_id: int, cotizacion_id: int, estado: str
    ) -> dict[str, Any]:
        est = (estado or "").strip().upper()
        if est not in ESTADOS_COTIZACION:
            raise err_validacion(f"estado de cotización inválido: {estado!r}. Permitidos: {sorted(ESTADOS_COTIZACION)}")
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE crm_cotizaciones SET estado = %s, updated_at = %s "
                        "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL",
                        (est, utc_now(), empresa_id, cotizacion_id),
                    )
                    if cur.rowcount == 0:
                        raise ERR_CRM_COTIZACION_NO_ENCONTRADA
                    res = self._find_cotizacion_by_id_cur(cur, empresa_id, cotizacion_id)
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def nueva_version_cotizacion(
        self, empresa_id: int, cotizacion_id: int, actor_user_id: int
    ) -> dict[str, Any]:
        orig = self.obtener_cotizacion(empresa_id, cotizacion_id)
        detalles = [
            {
                "articulo_id": d["articulo_id"],
                "descripcion": d.get("descripcion"),
                "cantidad": d["cantidad"],
                "precio_unitario": d["precio_unitario"],
                "descuento_pct": d["descuento_pct"],
                "impuesto_pct": d["impuesto_pct"],
            }
            for d in orig.get("detalles", [])
        ]
        return self.crear_cotizacion(
            empresa_id,
            int(orig["oportunidad_id"]),
            actor_user_id,
            tercero_id=orig.get("tercero_id"),
            lista_precio_id=orig.get("lista_precio_id"),
            moneda_id=orig.get("moneda_id"),
            condiciones_comerciales=orig.get("condiciones_comerciales"),
            notas=orig.get("notas"),
            detalles=detalles,
        )

    # =====================================================================
    # Conversión de Oportunidad / Cotización a Venta (integración ERP)
    # =====================================================================

    def convertir_a_venta(
        self,
        empresa_id: int,
        oportunidad_id: int,
        actor_user_id: int,
        actor_sucursal_id: int,
        *,
        cotizacion_id: int | None = None,
        sucursal_id: int | None = None,
        ubicacion_id: int | None = None,
        cliente_id: int | None = None,
        estado: str | None = None,
        fecha_venta: str | None = None,
        fecha_vencimiento: str | None = None,
        observaciones: str | None = None,
        puntos_redimir: int | None = None,
    ) -> dict[str, Any]:
        """Convierte una oportunidad o cotización en una venta real vía VentasService."""
        if self._ventas_service is None:
            raise ERR_CRM_VENTAS_NO_CONFIGURADO

        if estado is not None and estado.strip().upper() not in ("BORRADOR", "REGISTRADA", "PAGADA"):
            raise err_validacion("estado para conversión debe ser BORRADOR, REGISTRADA o PAGADA")

        with self._db.connection() as conn:
            with conn.cursor() as cur:
                op = self._find_oportunidad_raw(cur, empresa_id, oportunidad_id)
                if op.get("venta_id") is not None:
                    raise ERR_CRM_OPORTUNIDAD_YA_CONVERTIDA_VENTA

                # Resolver sucursal destino
                target_suc = (
                    sucursal_id
                    if sucursal_id and sucursal_id > 0
                    else (
                        int(op["sucursal_id"])
                        if op.get("sucursal_id") and int(op["sucursal_id"]) > 0
                        else (actor_sucursal_id if actor_sucursal_id > 0 else 0)
                    )
                )
                if target_suc <= 0:
                    cur.execute(
                        "SELECT id FROM sucursales WHERE empresa_id = %s AND deleted_at IS NULL AND activo = TRUE ORDER BY id ASC LIMIT 1",
                        (empresa_id,),
                    )
                    srow = cur.fetchone()
                    target_suc = int(srow["id"]) if srow else 0
                if target_suc <= 0:
                    raise ERR_CRM_SUCURSAL_REQUERIDA_VENTA

                detalles_venta: list[VentaDetalleInput] = []
                cot_sel: dict[str, Any] | None = None

                if cotizacion_id is not None:
                    cot_sel = self._find_cotizacion_by_id_cur(cur, empresa_id, cotizacion_id)
                    if int(cot_sel["oportunidad_id"]) != oportunidad_id:
                        raise ERR_CRM_COTIZACION_NO_ENCONTRADA
                    if cot_sel.get("venta_id") is not None:
                        raise ERR_CRM_COTIZACION_YA_CONVERTIDA
                    for d in cot_sel.get("detalles", []):
                        precio_ef = round2(d["precio_unitario"] * (1.0 - d["descuento_pct"] / 100.0))
                        detalles_venta.append(
                            VentaDetalleInput(
                                articulo_id=int(d["articulo_id"]),
                                descripcion=d.get("descripcion"),
                                cantidad=float(d["cantidad"]),
                                precio_unitario=precio_ef,
                                impuesto=float(d["impuesto"]),
                            )
                        )
                else:
                    cur.execute(
                        "SELECT * FROM crm_oportunidad_items WHERE oportunidad_id = %s ORDER BY id ASC",
                        (oportunidad_id,),
                    )
                    for it in cur.fetchall():
                        precio_ef = round2(
                            to_float(it["precio_unitario"]) * (1.0 - to_float(it["descuento_pct"]) / 100.0)
                        )
                        detalles_venta.append(
                            VentaDetalleInput(
                                articulo_id=int(it["articulo_id"]),
                                descripcion=it.get("descripcion"),
                                cantidad=to_float(it["cantidad"]),
                                precio_unitario=precio_ef,
                                impuesto=to_float(it["impuesto"]),
                            )
                        )

        if not detalles_venta:
            raise ERR_CRM_OPORTUNIDAD_SIN_ITEMS_VENTA

        eff_cliente = cliente_id
        if eff_cliente is None and cot_sel is not None:
            eff_cliente = cot_sel.get("tercero_id")
        if eff_cliente is None:
            eff_cliente = op.get("tercero_id")

        f_venta = (fecha_venta or "").strip() or utc_now().date().isoformat()
        if cot_sel is not None:
            obs = (
                f"Generada desde CRM Cotización {cot_sel['consecutivo']} v{cot_sel['version']} "
                f"/ Oportunidad #{oportunidad_id} ({op['titulo']})"
            )
        else:
            obs = f"Generada desde CRM Oportunidad #{oportunidad_id} ({op['titulo']})"
        if observaciones and observaciones.strip():
            obs = f"{obs} — {observaciones.strip()}"

        usuario_id = actor_user_id if actor_user_id > 0 else int(op["created_by"])

        venta_resp = self._ventas_service.crear(
            empresa_id=empresa_id,
            sucursal_default_id=target_suc,
            usuario_id=usuario_id,
            req=CrearVentaRequest(
                sucursal_id=target_suc,
                ubicacion_id=ubicacion_id,
                cliente_id=eff_cliente,
                moneda_id=op.get("moneda_id"),
                estado=estado,
                fecha_venta=f_venta,
                fecha_vencimiento=fecha_vencimiento,
                observaciones=obs,
                puntos_redimir=puntos_redimir,
                detalles=detalles_venta,
            ),
        )

        # Vincular venta_id en oportunidad (+ marcar etapa ganada si existe) y cotización
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    now = utc_now()
                    cambios_op: dict[str, Any] = {
                        "venta_id": int(venta_resp["id"]),
                        "fecha_cierre_real": now,
                        "updated_at": now,
                    }
                    if op.get("tercero_id") is None and venta_resp.get("cliente_id"):
                        cambios_op["tercero_id"] = int(venta_resp["cliente_id"])

                    cur.execute(
                        """
                        SELECT id
                        FROM crm_estado_oportunidades
                        WHERE empresa_id = %s AND es_ganada = TRUE AND activo = TRUE AND deleted_at IS NULL
                        ORDER BY orden DESC
                        LIMIT 1
                        """,
                        (empresa_id,),
                    )
                    et_ganada = cur.fetchone()
                    if et_ganada:
                        cambios_op["estado_oportunidad_id"] = int(et_ganada["id"])
                        cambios_op["probabilidad_pct"] = 100

                    set_sql = ", ".join(f"{k} = %s" for k in cambios_op)
                    cur.execute(
                        f"UPDATE crm_oportunidades SET {set_sql} WHERE empresa_id = %s AND id = %s",
                        tuple([*cambios_op.values(), empresa_id, oportunidad_id]),
                    )

                    if cot_sel is not None:
                        cur.execute(
                            "UPDATE crm_cotizaciones SET venta_id = %s, estado = %s, updated_at = %s "
                            "WHERE empresa_id = %s AND id = %s",
                            (int(venta_resp["id"]), "APROBADA", now, empresa_id, int(cot_sel["id"])),
                        )

                    op_updated = _fmt_oportunidad(
                        self._find_oportunidad_enriched(cur, empresa_id, oportunidad_id)
                    )
                conn.commit()
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

        return {"oportunidad": op_updated, "venta": venta_resp}

    # =====================================================================
    # Helpers internos
    # =====================================================================

    @staticmethod
    def _usuario_en_empresa(cur: Any, usuario_id: int, empresa_id: int) -> bool:
        cur.execute(
            "SELECT COUNT(*) AS total FROM usuarios WHERE id = %s AND empresa_id = %s AND deleted_at IS NULL",
            (usuario_id, empresa_id),
        )
        return int(cur.fetchone()["total"]) > 0

    @staticmethod
    def _find_etapa(cur: Any, etapa_id: int) -> dict[str, Any]:
        cur.execute(
            "SELECT * FROM crm_estado_oportunidades WHERE id = %s AND deleted_at IS NULL LIMIT 1",
            (etapa_id,),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_CRM_ETAPA_NO_ENCONTRADA
        return row

    @staticmethod
    def _find_oportunidad_raw(cur: Any, empresa_id: int, oportunidad_id: int) -> dict[str, Any]:
        cur.execute(
            "SELECT * FROM crm_oportunidades WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL LIMIT 1",
            (empresa_id, oportunidad_id),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_CRM_OPORTUNIDAD_NO_ENCONTRADA
        return row

    @staticmethod
    def _find_oportunidad_enriched(cur: Any, empresa_id: int, oportunidad_id: int) -> dict[str, Any]:
        cur.execute(
            """
            SELECT o.*, t.razon_social AS tercero_nombre, v.consecutivo AS venta_consecutivo
            FROM crm_oportunidades o
            LEFT JOIN tercero_maestro t ON t.id = o.tercero_id AND t.deleted_at IS NULL
            LEFT JOIN ven_ventas v ON v.id = o.venta_id AND v.deleted_at IS NULL
            WHERE o.empresa_id = %s AND o.id = %s AND o.deleted_at IS NULL
            LIMIT 1
            """,
            (empresa_id, oportunidad_id),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_CRM_OPORTUNIDAD_NO_ENCONTRADA
        return row

    @staticmethod
    def _get_articulo_info(cur: Any, empresa_id: int, articulo_id: int) -> dict[str, Any]:
        cur.execute(
            """
            SELECT a.id, a.codigo, a.nombre, COALESCE(gi.tarifa, 0) AS tarifa
            FROM articulos a
            LEFT JOIN grupos_impuesto gi ON gi.id = a.grupo_impuesto_id AND gi.empresa_id = a.empresa_id
            WHERE a.empresa_id = %s AND a.id = %s AND a.deleted_at IS NULL
            LIMIT 1
            """,
            (empresa_id, articulo_id),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_ARTICULOS_INVALIDOS
        return row

    @staticmethod
    def _resolver_precio_articulo(
        cur: Any, empresa_id: int, articulo_id: int, lista_precio_id: int | None
    ) -> float:
        if lista_precio_id:
            cur.execute(
                """
                SELECT d.precio
                FROM lista_precios_detalle d
                JOIN listas_precios lp ON lp.id = d.lista_precio_id AND lp.empresa_id = %s AND lp.deleted_at IS NULL
                WHERE d.lista_precio_id = %s AND d.articulo_id = %s
                ORDER BY d.cantidad_minima ASC
                LIMIT 1
                """,
                (empresa_id, lista_precio_id, articulo_id),
            )
            r = cur.fetchone()
            if r:
                return to_float(r["precio"])
        return 0.0

    @staticmethod
    def _stock_por_articulos(
        cur: Any, empresa_id: int, sucursal_id: int | None, articulo_ids: list[int]
    ) -> dict[int, float]:
        if not articulo_ids:
            return {}
        uniq = list(dict.fromkeys(articulo_ids))
        if sucursal_id and sucursal_id > 0:
            cur.execute(
                """
                SELECT s.articulo_id, COALESCE(SUM(s.cantidad), 0) AS stock
                FROM inv_stock s
                JOIN inv_ubicaciones u
                  ON u.id = s.ubicacion_id AND u.empresa_id = s.empresa_id
                 AND u.deleted_at IS NULL AND u.activo = TRUE
                WHERE s.empresa_id = %s AND s.articulo_id = ANY(%s) AND u.sucursal_id = %s
                GROUP BY s.articulo_id
                """,
                (empresa_id, uniq, sucursal_id),
            )
        else:
            cur.execute(
                """
                SELECT s.articulo_id, COALESCE(SUM(s.cantidad), 0) AS stock
                FROM inv_stock s
                JOIN inv_ubicaciones u
                  ON u.id = s.ubicacion_id AND u.empresa_id = s.empresa_id
                 AND u.deleted_at IS NULL AND u.activo = TRUE
                WHERE s.empresa_id = %s AND s.articulo_id = ANY(%s)
                GROUP BY s.articulo_id
                """,
                (empresa_id, uniq),
            )
        return {int(r["articulo_id"]): to_float(r["stock"]) for r in cur.fetchall()}

    @staticmethod
    def _sync_valor_estimado_cur(cur: Any, oportunidad_id: int) -> None:
        cur.execute(
            "SELECT COALESCE(SUM(total), 0) AS total FROM crm_oportunidad_items WHERE oportunidad_id = %s",
            (oportunidad_id,),
        )
        total = round2(to_float(cur.fetchone()["total"]))
        cur.execute(
            "UPDATE crm_oportunidades SET valor_estimado = %s, updated_at = %s WHERE id = %s",
            (total, utc_now(), oportunidad_id),
        )

    def _list_items_cur(
        self, cur: Any, empresa_id: int, oportunidad_id: int, sucursal_id: int | None
    ) -> list[dict[str, Any]]:
        cur.execute(
            """
            SELECT it.*, a.codigo AS articulo_codigo, a.nombre AS articulo_nombre
            FROM crm_oportunidad_items it
            LEFT JOIN articulos a ON a.id = it.articulo_id
            WHERE it.oportunidad_id = %s AND it.empresa_id = %s
            ORDER BY it.id ASC
            """,
            (oportunidad_id, empresa_id),
        )
        rows = cur.fetchall()
        art_ids = [int(r["articulo_id"]) for r in rows]
        stock_map = self._stock_por_articulos(cur, empresa_id, sucursal_id, art_ids)
        return [
            _fmt_item(
                r,
                str(r.get("articulo_codigo") or ""),
                str(r.get("articulo_nombre") or ""),
                stock_map.get(int(r["articulo_id"]), 0.0),
            )
            for r in rows
        ]

    def _list_cotizaciones_cur(
        self, cur: Any, empresa_id: int, oportunidad_id: int
    ) -> list[dict[str, Any]]:
        cur.execute(
            """
            SELECT c.*, t.razon_social AS tercero_nombre
            FROM crm_cotizaciones c
            LEFT JOIN tercero_maestro t ON t.id = c.tercero_id AND t.deleted_at IS NULL
            WHERE c.empresa_id = %s AND c.oportunidad_id = %s AND c.deleted_at IS NULL
            ORDER BY c.version DESC, c.id DESC
            """,
            (empresa_id, oportunidad_id),
        )
        rows = cur.fetchall()
        out = []
        for r in rows:
            dets = self._list_cot_detalles_cur(cur, int(r["id"]))
            out.append(_fmt_cotizacion(r, dets))
        return out

    def _find_cotizacion_by_id_cur(
        self, cur: Any, empresa_id: int, cotizacion_id: int
    ) -> dict[str, Any]:
        cur.execute(
            """
            SELECT c.*, t.razon_social AS tercero_nombre
            FROM crm_cotizaciones c
            LEFT JOIN tercero_maestro t ON t.id = c.tercero_id AND t.deleted_at IS NULL
            WHERE c.empresa_id = %s AND c.id = %s AND c.deleted_at IS NULL
            LIMIT 1
            """,
            (empresa_id, cotizacion_id),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_CRM_COTIZACION_NO_ENCONTRADA
        dets = self._list_cot_detalles_cur(cur, cotizacion_id)
        return _fmt_cotizacion(row, dets)

    @staticmethod
    def _list_cot_detalles_cur(cur: Any, cotizacion_id: int) -> list[dict[str, Any]]:
        cur.execute(
            """
            SELECT d.*, a.codigo AS articulo_codigo, a.nombre AS articulo_nombre
            FROM crm_cotizacion_detalles d
            LEFT JOIN articulos a ON a.id = d.articulo_id
            WHERE d.cotizacion_id = %s
            ORDER BY d.id ASC
            """,
            (cotizacion_id,),
        )
        return [
            {
                "id": int(r["id"]),
                "articulo_id": int(r["articulo_id"]),
                "articulo_codigo": str(r.get("articulo_codigo") or ""),
                "articulo_nombre": str(r.get("articulo_nombre") or ""),
                "descripcion": r.get("descripcion"),
                "cantidad": to_float(r["cantidad"]),
                "precio_unitario": to_float(r["precio_unitario"]),
                "descuento_pct": to_float(r["descuento_pct"]),
                "impuesto_pct": to_float(r["impuesto_pct"]),
                "subtotal": to_float(r["subtotal"]),
                "impuesto": to_float(r["impuesto"]),
                "total": to_float(r["total"]),
            }
            for r in cur.fetchall()
        ]


def _fmt_oportunidad(r: dict[str, Any]) -> dict[str, Any]:
    resp: dict[str, Any] = {
        "id": int(r["id"]),
        "empresa_id": int(r["empresa_id"]),
        "sucursal_id": int(r["sucursal_id"]) if r.get("sucursal_id") is not None else None,
        "lead_id": int(r["lead_id"]) if r.get("lead_id") is not None else None,
        "campana_id": int(r["campana_id"]) if r.get("campana_id") is not None else None,
        "tercero_id": int(r["tercero_id"]) if r.get("tercero_id") is not None else None,
        "lista_precio_id": int(r["lista_precio_id"]) if r.get("lista_precio_id") is not None else None,
        "venta_id": int(r["venta_id"]) if r.get("venta_id") is not None else None,
        "estado_oportunidad_id": int(r["estado_oportunidad_id"]),
        "motivo_descarte_id": (
            int(r["motivo_descarte_id"]) if r.get("motivo_descarte_id") is not None else None
        ),
        "usuario_asignado_id": (
            int(r["usuario_asignado_id"]) if r.get("usuario_asignado_id") is not None else None
        ),
        "titulo": str(r["titulo"]),
        "descripcion": r.get("descripcion"),
        "nombre_cliente": r.get("nombre_cliente"),
        "valor_estimado": to_float(r.get("valor_estimado")),
        "moneda_id": int(r["moneda_id"]) if r.get("moneda_id") is not None else None,
        "probabilidad_pct": int(r.get("probabilidad_pct") or 0),
        "fecha_cierre_estimada": format_date(r.get("fecha_cierre_estimada")),
        "fecha_cierre_real": format_iso(r.get("fecha_cierre_real")),
        "prioridad": str(r["prioridad"]),
        "created_by": int(r["created_by"]),
        "created_at": format_iso(r.get("created_at")),
        "updated_at": format_iso(r.get("updated_at")),
    }
    if r.get("tercero_nombre"):
        resp["tercero_nombre"] = str(r["tercero_nombre"])
    if r.get("venta_consecutivo"):
        resp["venta_consecutivo"] = str(r["venta_consecutivo"])
    return resp


def _fmt_item(
    r: dict[str, Any], codigo: str, nombre: str, stock_disponible: float
) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "empresa_id": int(r["empresa_id"]),
        "oportunidad_id": int(r["oportunidad_id"]),
        "articulo_id": int(r["articulo_id"]),
        "articulo_codigo": codigo,
        "articulo_nombre": nombre,
        "lista_precio_id": int(r["lista_precio_id"]) if r.get("lista_precio_id") is not None else None,
        "descripcion": r.get("descripcion"),
        "cantidad": to_float(r["cantidad"]),
        "precio_unitario": to_float(r["precio_unitario"]),
        "descuento_pct": to_float(r["descuento_pct"]),
        "impuesto_pct": to_float(r["impuesto_pct"]),
        "subtotal": to_float(r["subtotal"]),
        "impuesto": to_float(r["impuesto"]),
        "total": to_float(r["total"]),
        "stock_disponible": stock_disponible,
        "notas": r.get("notas"),
        "created_at": format_iso(r.get("created_at")),
        "updated_at": format_iso(r.get("updated_at")),
    }


def _fmt_cotizacion(r: dict[str, Any], detalles: list[dict[str, Any]]) -> dict[str, Any]:
    resp: dict[str, Any] = {
        "id": int(r["id"]),
        "empresa_id": int(r["empresa_id"]),
        "sucursal_id": int(r["sucursal_id"]) if r.get("sucursal_id") is not None else None,
        "oportunidad_id": int(r["oportunidad_id"]),
        "tercero_id": int(r["tercero_id"]) if r.get("tercero_id") is not None else None,
        "lista_precio_id": int(r["lista_precio_id"]) if r.get("lista_precio_id") is not None else None,
        "moneda_id": int(r["moneda_id"]) if r.get("moneda_id") is not None else None,
        "consecutivo": str(r["consecutivo"]),
        "version": int(r["version"]),
        "estado": str(r["estado"]),
        "fecha_emision": format_date(r.get("fecha_emision")),
        "fecha_validez": format_date(r.get("fecha_validez")),
        "subtotal": to_float(r["subtotal"]),
        "total_descuento": to_float(r["total_descuento"]),
        "total_impuesto": to_float(r["total_impuesto"]),
        "total": to_float(r["total"]),
        "condiciones_comerciales": r.get("condiciones_comerciales"),
        "notas": r.get("notas"),
        "venta_id": int(r["venta_id"]) if r.get("venta_id") is not None else None,
        "created_by": int(r["created_by"]),
        "created_at": format_iso(r.get("created_at")),
        "updated_at": format_iso(r.get("updated_at")),
        "detalles": detalles,
    }
    if r.get("tercero_nombre"):
        resp["tercero_nombre"] = str(r["tercero_nombre"])
    return resp
