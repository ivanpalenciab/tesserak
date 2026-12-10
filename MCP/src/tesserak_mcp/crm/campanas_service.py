"""Servicios CRM de Campañas de marketing, atribución de leads y control de gastos."""

from __future__ import annotations

from typing import Any

from tesserak_mcp.auth.service import DatabaseProvider
from tesserak_mcp.crm.models import (
    ESTADOS_CAMPANA,
    TIPOS_ATRIBUCION,
    campana_habilitada_para_leads,
    es_transicion_campana_valida,
    escape_like,
    format_date,
    format_iso,
    map_crm_db_error,
    normalizar_paginacion,
    parse_date,
    parse_date_opt,
    parse_timestamp,
    round2,
    to_float,
    trim_opt,
    utc_now,
)
from tesserak_mcp.errors import (
    ERR_CRM_ASOCIACION_DUPLICADA,
    ERR_CRM_CAMPANA_FINALIZADA,
    ERR_CRM_CAMPANA_GASTO_NO_ENCONTRADO,
    ERR_CRM_CAMPANA_LEAD_NO_ENCONTRADO,
    ERR_CRM_CAMPANA_NO_ENCONTRADA,
    ERR_CRM_CAMPANA_NO_HABILITADA,
    ERR_CRM_FIRST_TOUCH_DUPLICADO,
    ERR_CRM_LEAD_NO_ENCONTRADO,
    ERR_CRM_MONEDA_INCOMPATIBLE,
    ERR_CRM_MONEDA_REQUERIDA_PRESUPUESTO,
    ERR_CRM_RANGO_FECHAS_INVALIDO,
    ERR_CRM_TIPO_CAMPANA_INACTIVO,
    ERR_CRM_TIPO_CAMPANA_NO_ENCONTRADO,
    ERR_CRM_TRANSICION_ESTADO_INVALIDA,
    ERR_REFERENCIA_INVALIDA,
    err_validacion,
)


class CRMCampanasService:
    """CRUD de campañas, máquina de estados, indicadores, atribución de leads y gastos."""

    def __init__(self, db: DatabaseProvider) -> None:
        self._db = db

    def crear_campana(
        self,
        empresa_id: int,
        usuario_id: int,
        *,
        tipo_campana_id: int,
        nombre: str,
        fecha_inicio: str,
        fecha_fin: str | None = None,
        origen_id: int | None = None,
        moneda_id: int | None = None,
        presupuesto: float | None = None,
        descripcion: str | None = None,
        objetivo: str | None = None,
        estado: str | None = None,
    ) -> dict[str, Any]:
        n = (nombre or "").strip()
        if not n or len(n) > 150:
            raise err_validacion("nombre es obligatorio (máx 150 caracteres)")
        f_ini = parse_date(fecha_inicio)
        f_fin = parse_date_opt(fecha_fin)
        if f_fin is not None and f_fin < f_ini:
            raise ERR_CRM_RANGO_FECHAS_INVALIDO
        if presupuesto is not None:
            if presupuesto < 0:
                raise err_validacion("presupuesto debe ser >= 0")
            if moneda_id is None:
                raise ERR_CRM_MONEDA_REQUERIDA_PRESUPUESTO

        est = (estado or "BORRADOR").strip().upper()
        if est not in ESTADOS_CAMPANA:
            raise err_validacion(f"estado inválido: {estado!r}. Permitidos: {sorted(ESTADOS_CAMPANA)}")

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT id, activo FROM crm_tipos_campana WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL LIMIT 1",
                        (empresa_id, tipo_campana_id),
                    )
                    tipo = cur.fetchone()
                    if not tipo:
                        raise ERR_CRM_TIPO_CAMPANA_NO_ENCONTRADO
                    if not tipo["activo"]:
                        raise ERR_CRM_TIPO_CAMPANA_INACTIVO

                    if origen_id is not None:
                        cur.execute(
                            "SELECT COUNT(*) AS total FROM crm_origen_lead WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL",
                            (empresa_id, origen_id),
                        )
                        if int(cur.fetchone()["total"]) == 0:
                            raise ERR_REFERENCIA_INVALIDA

                    if moneda_id is not None and not self._moneda_existe(cur, moneda_id):
                        raise ERR_REFERENCIA_INVALIDA

                    cur.execute(
                        """
                        INSERT INTO crm_campanas (
                            empresa_id, tipo_campana_id, origen_id, moneda_id, nombre,
                            descripcion, objetivo, fecha_inicio, fecha_fin,
                            presupuesto, estado, created_by
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING *
                        """,
                        (
                            empresa_id,
                            tipo_campana_id,
                            origen_id,
                            moneda_id,
                            n,
                            trim_opt(descripcion),
                            trim_opt(objetivo),
                            f_ini,
                            f_fin,
                            float(presupuesto) if presupuesto is not None else None,
                            est,
                            usuario_id,
                        ),
                    )
                    res = _fmt_campana(cur.fetchone())
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def obtener_campana(
        self,
        empresa_id: int,
        campana_id: int,
        *,
        include_indicadores: bool = True,
    ) -> dict[str, Any]:
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                c = self._find_campana_raw(cur, empresa_id, campana_id)
                res = _fmt_campana(c)
                if include_indicadores:
                    res["indicadores"] = self._calc_indicadores_cur(cur, c)
                return res

    def listar_campanas(
        self,
        empresa_id: int,
        *,
        estado: str = "",
        tipo_campana_id: int = 0,
        origen_id: int = 0,
        fecha_desde: str = "",
        fecha_hasta: str = "",
        q: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        page, page_size = normalizar_paginacion(page, page_size)
        est_clean = estado.strip().upper() if estado else ""
        if est_clean and est_clean not in ESTADOS_CAMPANA:
            raise err_validacion(f"estado inválido: {estado!r}")
        fd = parse_date_opt(fecha_desde)
        fh = parse_date_opt(fecha_hasta)
        if fd is not None and fh is not None and fh < fd:
            raise ERR_CRM_RANGO_FECHAS_INVALIDO

        where = ["empresa_id = %s", "deleted_at IS NULL"]
        params: list[Any] = [empresa_id]
        if est_clean:
            where.append("estado = %s")
            params.append(est_clean)
        if tipo_campana_id > 0:
            where.append("tipo_campana_id = %s")
            params.append(tipo_campana_id)
        if origen_id > 0:
            where.append("origen_id = %s")
            params.append(origen_id)
        if fd is not None:
            where.append("fecha_inicio >= %s")
            params.append(fd)
        if fh is not None:
            where.append("fecha_inicio <= %s")
            params.append(fh)
        if q.strip():
            like = f"%{escape_like(q.strip())}%"
            where.append("(nombre ILIKE %s OR descripcion ILIKE %s OR objetivo ILIKE %s)")
            params.extend([like, like, like])

        where_sql = " AND ".join(where)
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT COUNT(*) AS total FROM crm_campanas WHERE {where_sql}",
                    tuple(params),
                )
                total = int(cur.fetchone()["total"])
                offset = (page - 1) * page_size
                cur.execute(
                    f"""
                    SELECT *
                    FROM crm_campanas
                    WHERE {where_sql}
                    ORDER BY fecha_inicio DESC, id DESC
                    LIMIT %s OFFSET %s
                    """,
                    tuple([*params, page_size, offset]),
                )
                rows = cur.fetchall()

        return {
            "data": [_fmt_campana(r) for r in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    def actualizar_campana(
        self,
        empresa_id: int,
        campana_id: int,
        *,
        tipo_campana_id: int | None = None,
        origen_id: int | None = None,
        moneda_id: int | None = None,
        nombre: str | None = None,
        descripcion: str | None = None,
        objetivo: str | None = None,
        fecha_inicio: str | None = None,
        fecha_fin: str | None = None,
        presupuesto: float | None = None,
    ) -> dict[str, Any]:
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    c = self._find_campana_raw(cur, empresa_id, campana_id)
                    if c["estado"] == "FINALIZADA":
                        raise ERR_CRM_CAMPANA_FINALIZADA

                    eff_ini = parse_date(fecha_inicio) if fecha_inicio is not None else c["fecha_inicio"]
                    if fecha_fin is not None:
                        eff_fin = None if not fecha_fin.strip() else parse_date(fecha_fin)
                    else:
                        eff_fin = c["fecha_fin"]
                    if eff_fin is not None and eff_fin < eff_ini:
                        raise ERR_CRM_RANGO_FECHAS_INVALIDO

                    eff_moneda = c["moneda_id"]
                    if moneda_id is not None:
                        if not self._moneda_existe(cur, moneda_id):
                            raise ERR_REFERENCIA_INVALIDA
                        gastos_mon = self._sum_gastos_por_moneda(cur, empresa_id, campana_id)
                        for gm in gastos_mon:
                            if int(gm["moneda_id"]) != moneda_id:
                                raise ERR_CRM_MONEDA_INCOMPATIBLE
                        eff_moneda = moneda_id

                    eff_pres = c["presupuesto"] if presupuesto is None else float(presupuesto)
                    if eff_pres is not None and eff_pres < 0:
                        raise err_validacion("presupuesto debe ser >= 0")
                    if eff_pres is not None and eff_moneda is None:
                        raise ERR_CRM_MONEDA_REQUERIDA_PRESUPUESTO

                    cambios: dict[str, Any] = {"updated_at": utc_now()}
                    if tipo_campana_id is not None:
                        cur.execute(
                            "SELECT id, activo FROM crm_tipos_campana WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL LIMIT 1",
                            (empresa_id, tipo_campana_id),
                        )
                        tipo = cur.fetchone()
                        if not tipo:
                            raise ERR_CRM_TIPO_CAMPANA_NO_ENCONTRADO
                        if not tipo["activo"]:
                            raise ERR_CRM_TIPO_CAMPANA_INACTIVO
                        cambios["tipo_campana_id"] = tipo_campana_id
                    if origen_id is not None:
                        cambios["origen_id"] = origen_id
                    if moneda_id is not None:
                        cambios["moneda_id"] = moneda_id
                    if nombre is not None:
                        n = nombre.strip()
                        if not n or len(n) > 150:
                            raise err_validacion("nombre debe tener entre 1 y 150 caracteres")
                        cambios["nombre"] = n
                    if descripcion is not None:
                        cambios["descripcion"] = trim_opt(descripcion)
                    if objetivo is not None:
                        cambios["objetivo"] = trim_opt(objetivo)
                    if fecha_inicio is not None:
                        cambios["fecha_inicio"] = eff_ini
                    if fecha_fin is not None:
                        cambios["fecha_fin"] = eff_fin
                    if presupuesto is not None:
                        cambios["presupuesto"] = float(presupuesto)

                    set_sql = ", ".join(f"{k} = %s" for k in cambios)
                    cur.execute(
                        f"UPDATE crm_campanas SET {set_sql} WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL RETURNING *",
                        tuple([*cambios.values(), empresa_id, campana_id]),
                    )
                    res = _fmt_campana(cur.fetchone())
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def cambiar_estado_campana(
        self, empresa_id: int, campana_id: int, nuevo_estado: str
    ) -> dict[str, Any]:
        est = (nuevo_estado or "").strip().upper()
        if est not in ESTADOS_CAMPANA:
            raise err_validacion(f"estado inválido: {nuevo_estado!r}. Permitidos: {sorted(ESTADOS_CAMPANA)}")
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    c = self._find_campana_raw(cur, empresa_id, campana_id)
                    if c["estado"] == est:
                        return _fmt_campana(c)
                    if not es_transicion_campana_valida(str(c["estado"]), est):
                        raise ERR_CRM_TRANSICION_ESTADO_INVALIDA
                    cur.execute(
                        "UPDATE crm_campanas SET estado = %s, updated_at = %s "
                        "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL RETURNING *",
                        (est, utc_now(), empresa_id, campana_id),
                    )
                    res = _fmt_campana(cur.fetchone())
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    # =====================================================================
    # Asociación Campaña <-> Leads
    # =====================================================================

    def asociar_lead(
        self,
        empresa_id: int,
        campana_id: int,
        lead_id: int,
        *,
        tipo_atribucion: str | None = None,
        fecha_asociacion: str | None = None,
        utm_source: str | None = None,
        utm_medium: str | None = None,
        utm_campaign: str | None = None,
        utm_content: str | None = None,
        utm_term: str | None = None,
        landing_page: str | None = None,
        referrer_url: str | None = None,
    ) -> dict[str, Any]:
        atrib = trim_opt(tipo_atribucion)
        if atrib is not None:
            atrib = atrib.lower()
            if atrib not in TIPOS_ATRIBUCION:
                raise err_validacion(f"tipo_atribucion inválido: {tipo_atribucion!r}. Permitidos: {sorted(TIPOS_ATRIBUCION)}")

        f_asoc = parse_timestamp(fecha_asociacion) if fecha_asociacion and fecha_asociacion.strip() else utc_now()

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    c = self._find_campana_raw(cur, empresa_id, campana_id)
                    if not campana_habilitada_para_leads(str(c["estado"])):
                        raise ERR_CRM_CAMPANA_NO_HABILITADA

                    cur.execute(
                        "SELECT id FROM crm_leads WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL LIMIT 1",
                        (empresa_id, lead_id),
                    )
                    if not cur.fetchone():
                        raise ERR_CRM_LEAD_NO_ENCONTRADO

                    # Validar duplicados y unicidad de first_touch también a nivel aplicación
                    cur.execute(
                        "SELECT COUNT(*) AS total FROM crm_campana_leads WHERE empresa_id = %s AND campana_id = %s AND lead_id = %s",
                        (empresa_id, campana_id, lead_id),
                    )
                    if int(cur.fetchone()["total"]) > 0:
                        raise ERR_CRM_ASOCIACION_DUPLICADA

                    if atrib == "first_touch":
                        cur.execute(
                            "SELECT COUNT(*) AS total FROM crm_campana_leads WHERE empresa_id = %s AND lead_id = %s AND tipo_atribucion = 'first_touch'",
                            (empresa_id, lead_id),
                        )
                        if int(cur.fetchone()["total"]) > 0:
                            raise ERR_CRM_FIRST_TOUCH_DUPLICADO

                    cur.execute(
                        """
                        INSERT INTO crm_campana_leads (
                            empresa_id, campana_id, lead_id, fecha_asociacion,
                            tipo_atribucion, utm_source, utm_medium, utm_campaign,
                            utm_content, utm_term, landing_page, referrer_url
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING *
                        """,
                        (
                            empresa_id,
                            campana_id,
                            lead_id,
                            f_asoc,
                            atrib,
                            trim_opt(utm_source),
                            trim_opt(utm_medium),
                            trim_opt(utm_campaign),
                            trim_opt(utm_content),
                            trim_opt(utm_term),
                            trim_opt(landing_page),
                            trim_opt(referrer_url),
                        ),
                    )
                    res = _fmt_campana_lead(cur.fetchone())
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def listar_leads_campana(
        self, empresa_id: int, campana_id: int, *, page: int = 1, page_size: int = 20
    ) -> dict[str, Any]:
        page, page_size = normalizar_paginacion(page, page_size)
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                self._find_campana_raw(cur, empresa_id, campana_id)
                cur.execute(
                    "SELECT COUNT(*) AS total FROM crm_campana_leads WHERE empresa_id = %s AND campana_id = %s",
                    (empresa_id, campana_id),
                )
                total = int(cur.fetchone()["total"])
                offset = (page - 1) * page_size
                cur.execute(
                    """
                    SELECT cl.*, l.nombre AS lead_nombre, l.apellido AS lead_apellido, l.email AS lead_email
                    FROM crm_campana_leads cl
                    JOIN crm_leads l ON l.id = cl.lead_id
                    WHERE cl.empresa_id = %s AND cl.campana_id = %s
                    ORDER BY cl.fecha_asociacion DESC, cl.id DESC
                    LIMIT %s OFFSET %s
                    """,
                    (empresa_id, campana_id, page_size, offset),
                )
                rows = cur.fetchall()
        return {
            "data": [_fmt_campana_lead(r) for r in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    def desasociar_lead(self, empresa_id: int, campana_id: int, lead_id: int) -> None:
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    c = self._find_campana_raw(cur, empresa_id, campana_id)
                    if c["estado"] == "FINALIZADA":
                        raise ERR_CRM_CAMPANA_FINALIZADA
                    cur.execute(
                        "DELETE FROM crm_campana_leads WHERE empresa_id = %s AND campana_id = %s AND lead_id = %s",
                        (empresa_id, campana_id, lead_id),
                    )
                    if cur.rowcount == 0:
                        raise ERR_CRM_CAMPANA_LEAD_NO_ENCONTRADO
                conn.commit()
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    # =====================================================================
    # Gastos de campaña
    # =====================================================================

    def crear_gasto(
        self,
        empresa_id: int,
        usuario_id: int,
        campana_id: int,
        *,
        fecha: str,
        concepto: str,
        valor: float,
        moneda_id: int,
        categoria_gasto: str | None = None,
    ) -> dict[str, Any]:
        conc = (concepto or "").strip()
        if not conc or len(conc) > 150:
            raise err_validacion("concepto es obligatorio (máx 150 caracteres)")
        if valor < 0:
            raise err_validacion("valor debe ser >= 0")
        f_gasto = parse_date(fecha)

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    c = self._find_campana_raw(cur, empresa_id, campana_id)
                    if c["estado"] == "FINALIZADA":
                        raise ERR_CRM_CAMPANA_FINALIZADA
                    if not self._moneda_existe(cur, moneda_id):
                        raise ERR_REFERENCIA_INVALIDA
                    if c["moneda_id"] is not None and int(c["moneda_id"]) != moneda_id:
                        raise ERR_CRM_MONEDA_INCOMPATIBLE

                    cur.execute(
                        """
                        INSERT INTO crm_campana_gastos (
                            empresa_id, campana_id, fecha, concepto, categoria_gasto,
                            valor, moneda_id, created_by
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING *
                        """,
                        (
                            empresa_id,
                            campana_id,
                            f_gasto,
                            conc,
                            trim_opt(categoria_gasto),
                            round2(valor),
                            moneda_id,
                            usuario_id,
                        ),
                    )
                    res = _fmt_gasto(cur.fetchone())
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def listar_gastos(
        self, empresa_id: int, campana_id: int, *, page: int = 1, page_size: int = 20
    ) -> dict[str, Any]:
        page, page_size = normalizar_paginacion(page, page_size)
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                self._find_campana_raw(cur, empresa_id, campana_id)
                cur.execute(
                    "SELECT COUNT(*) AS total FROM crm_campana_gastos "
                    "WHERE empresa_id = %s AND campana_id = %s AND deleted_at IS NULL",
                    (empresa_id, campana_id),
                )
                total = int(cur.fetchone()["total"])
                offset = (page - 1) * page_size
                cur.execute(
                    """
                    SELECT *
                    FROM crm_campana_gastos
                    WHERE empresa_id = %s AND campana_id = %s AND deleted_at IS NULL
                    ORDER BY fecha DESC, id DESC
                    LIMIT %s OFFSET %s
                    """,
                    (empresa_id, campana_id, page_size, offset),
                )
                rows = cur.fetchall()
        return {
            "data": [_fmt_gasto(r) for r in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    def eliminar_gasto(self, empresa_id: int, gasto_id: int) -> None:
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT id, campana_id FROM crm_campana_gastos WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL LIMIT 1",
                        (empresa_id, gasto_id),
                    )
                    g = cur.fetchone()
                    if not g:
                        raise ERR_CRM_CAMPANA_GASTO_NO_ENCONTRADO
                    c = self._find_campana_raw(cur, empresa_id, int(g["campana_id"]))
                    if c["estado"] == "FINALIZADA":
                        raise ERR_CRM_CAMPANA_FINALIZADA
                    now = utc_now()
                    cur.execute(
                        "UPDATE crm_campana_gastos SET deleted_at = %s, updated_at = %s WHERE id = %s",
                        (now, now, gasto_id),
                    )
                conn.commit()
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    # =====================================================================
    # Helpers internos
    # =====================================================================

    @staticmethod
    def _find_campana_raw(cur: Any, empresa_id: int, campana_id: int) -> dict[str, Any]:
        cur.execute(
            "SELECT * FROM crm_campanas WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL LIMIT 1",
            (empresa_id, campana_id),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_CRM_CAMPANA_NO_ENCONTRADA
        return row

    @staticmethod
    def _moneda_existe(cur: Any, moneda_id: int) -> bool:
        cur.execute("SELECT COUNT(*) AS total FROM monedas WHERE id = %s", (moneda_id,))
        return int(cur.fetchone()["total"]) > 0

    @staticmethod
    def _sum_gastos_por_moneda(cur: Any, empresa_id: int, campana_id: int) -> list[dict[str, Any]]:
        cur.execute(
            """
            SELECT moneda_id, COALESCE(SUM(valor), 0) AS total_gastado
            FROM crm_campana_gastos
            WHERE empresa_id = %s AND campana_id = %s AND deleted_at IS NULL
            GROUP BY moneda_id
            ORDER BY moneda_id ASC
            """,
            (empresa_id, campana_id),
        )
        return [
            {"moneda_id": int(r["moneda_id"]), "total_gastado": round2(to_float(r["total_gastado"]))}
            for r in cur.fetchall()
        ]

    def _calc_indicadores_cur(self, cur: Any, c: dict[str, Any]) -> dict[str, Any]:
        empresa_id = int(c["empresa_id"])
        campana_id = int(c["id"])
        cur.execute(
            "SELECT COUNT(*) AS total FROM crm_campana_leads WHERE empresa_id = %s AND campana_id = %s",
            (empresa_id, campana_id),
        )
        total_leads = int(cur.fetchone()["total"])
        gastos_mon = self._sum_gastos_por_moneda(cur, empresa_id, campana_id)

        gasto_acum: float | None = None
        pres_disp: float | None = None
        if c.get("moneda_id") is not None:
            mid = int(c["moneda_id"])
            suma = next((g["total_gastado"] for g in gastos_mon if g["moneda_id"] == mid), 0.0)
            gasto_acum = round2(suma)
            if c.get("presupuesto") is not None:
                pres_disp = round2(to_float(c["presupuesto"]) - suma)

        return {
            "total_leads": total_leads,
            "gasto_acumulado": gasto_acum,
            "presupuesto_disponible": pres_disp,
            "gastos_por_moneda": gastos_mon,
        }


def _fmt_campana(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "empresa_id": int(r["empresa_id"]),
        "tipo_campana_id": int(r["tipo_campana_id"]),
        "origen_id": int(r["origen_id"]) if r.get("origen_id") is not None else None,
        "moneda_id": int(r["moneda_id"]) if r.get("moneda_id") is not None else None,
        "nombre": str(r["nombre"]),
        "descripcion": r.get("descripcion"),
        "objetivo": r.get("objetivo"),
        "fecha_inicio": format_date(r.get("fecha_inicio")),
        "fecha_fin": format_date(r.get("fecha_fin")),
        "presupuesto": to_float(r["presupuesto"]) if r.get("presupuesto") is not None else None,
        "estado": str(r["estado"]),
        "created_by": int(r["created_by"]),
        "created_at": format_iso(r.get("created_at")),
        "updated_at": format_iso(r.get("updated_at")),
    }


def _fmt_campana_lead(r: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": int(r["id"]),
        "empresa_id": int(r["empresa_id"]),
        "campana_id": int(r["campana_id"]),
        "lead_id": int(r["lead_id"]),
        "fecha_asociacion": format_iso(r.get("fecha_asociacion")),
        "tipo_atribucion": r.get("tipo_atribucion"),
        "utm_source": r.get("utm_source"),
        "utm_medium": r.get("utm_medium"),
        "utm_campaign": r.get("utm_campaign"),
        "utm_content": r.get("utm_content"),
        "utm_term": r.get("utm_term"),
        "landing_page": r.get("landing_page"),
        "referrer_url": r.get("referrer_url"),
    }
    if r.get("lead_nombre") or r.get("lead_apellido"):
        out["lead_nombre"] = f"{r.get('lead_nombre') or ''} {r.get('lead_apellido') or ''}".strip()
    if r.get("lead_email"):
        out["lead_email"] = str(r["lead_email"])
    return out


def _fmt_gasto(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "empresa_id": int(r["empresa_id"]),
        "campana_id": int(r["campana_id"]),
        "fecha": format_date(r.get("fecha")),
        "concepto": str(r["concepto"]),
        "categoria_gasto": r.get("categoria_gasto"),
        "valor": to_float(r["valor"]),
        "moneda_id": int(r["moneda_id"]),
        "created_by": int(r["created_by"]),
        "created_at": format_iso(r.get("created_at")),
        "updated_at": format_iso(r.get("updated_at")),
    }
