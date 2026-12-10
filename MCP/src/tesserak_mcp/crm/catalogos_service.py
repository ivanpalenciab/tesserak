"""Servicios de catálogos CRM y resumen/KPIs del pipeline."""

from __future__ import annotations

from typing import Any

from tesserak_mcp.auth.service import DatabaseProvider
from tesserak_mcp.crm.models import format_iso, map_crm_db_error, round2, to_float, trim_opt, utc_now
from tesserak_mcp.errors import (
    ERR_CRM_ESTADO_NO_ENCONTRADO,
    ERR_CRM_ETAPA_CIERRE_INVALIDO,
    ERR_CRM_ETAPA_NO_ENCONTRADA,
    ERR_CRM_MOTIVO_NO_ENCONTRADO,
    ERR_CRM_ORIGEN_NO_ENCONTRADO,
    ERR_CRM_TIPO_CAMPANA_NO_ENCONTRADO,
    err_validacion,
)


class CRMCatalogosService:
    """Gestiona catálogos CRM por empresa, monedas globales y KPIs del pipeline."""

    def __init__(self, db: DatabaseProvider) -> None:
        self._db = db

    # =====================================================================
    # Resumen / Dashboard CRM
    # =====================================================================

    def resumen(self, empresa_id: int) -> dict[str, Any]:
        """Calcula indicadores clave de leads, actividades, oportunidades y cotizaciones."""
        now = utc_now()
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT COUNT(*) AS total_leads,
                           COALESCE(SUM(CASE WHEN convertido THEN 1 ELSE 0 END), 0) AS leads_convertidos,
                           COALESCE(SUM(valor_estimado), 0) AS valor_estimado_total
                    FROM crm_leads
                    WHERE empresa_id = %s AND deleted_at IS NULL
                    """,
                    (empresa_id,),
                )
                tot = cur.fetchone() or {}
                total_leads = int(tot.get("total_leads") or 0)
                leads_convertidos = int(tot.get("leads_convertidos") or 0)
                valor_estimado_total = to_float(tot.get("valor_estimado_total"))
                tasa_conv = (
                    round2(leads_convertidos * 100.0 / total_leads) if total_leads > 0 else 0.0
                )

                cur.execute(
                    """
                    SELECT e.id AS estado_id, e.nombre, e.orden, e.es_estado_final,
                           COUNT(l.id) AS cantidad,
                           COALESCE(SUM(l.valor_estimado), 0) AS valor_estimado
                    FROM crm_estado_lead e
                    LEFT JOIN crm_leads l
                      ON l.estado_id = e.id
                     AND l.empresa_id = e.empresa_id
                     AND l.deleted_at IS NULL
                    WHERE e.empresa_id = %s AND e.deleted_at IS NULL
                    GROUP BY e.id, e.nombre, e.orden, e.es_estado_final
                    ORDER BY e.orden ASC, e.id ASC
                    """,
                    (empresa_id,),
                )
                por_etapa = [
                    {
                        "estado_id": int(r["estado_id"]),
                        "nombre": str(r["nombre"]),
                        "orden": int(r["orden"]),
                        "es_estado_final": bool(r["es_estado_final"]),
                        "cantidad": int(r["cantidad"]),
                        "valor_estimado": to_float(r["valor_estimado"]),
                    }
                    for r in cur.fetchall()
                ]

                cur.execute(
                    """
                    SELECT temperatura, COUNT(*) AS cantidad,
                           COALESCE(SUM(valor_estimado), 0) AS valor_estimado
                    FROM crm_leads
                    WHERE empresa_id = %s AND deleted_at IS NULL
                    GROUP BY temperatura
                    ORDER BY temperatura ASC
                    """,
                    (empresa_id,),
                )
                por_temperatura = [
                    {
                        "temperatura": str(r["temperatura"]),
                        "cantidad": int(r["cantidad"]),
                        "valor_estimado": to_float(r["valor_estimado"]),
                    }
                    for r in cur.fetchall()
                ]

                cur.execute(
                    """
                    SELECT COUNT(*) AS pendientes,
                           COALESCE(SUM(CASE WHEN a.fecha_vencimiento IS NOT NULL AND a.fecha_vencimiento < %s THEN 1 ELSE 0 END), 0) AS vencidas
                    FROM crm_lead_actividades a
                    JOIN crm_leads l ON l.id = a.lead_id AND l.deleted_at IS NULL
                    WHERE l.empresa_id = %s AND a.deleted_at IS NULL AND a.estado = 'PENDIENTE'
                    """,
                    (now, empresa_id),
                )
                acts = cur.fetchone() or {}
                actividades_pendientes = int(acts.get("pendientes") or 0)
                actividades_vencidas = int(acts.get("vencidas") or 0)

                cur.execute(
                    """
                    SELECT e.id AS etapa_id, e.nombre, e.orden, e.probabilidad_pct,
                           e.es_ganada, e.es_perdida,
                           COUNT(o.id) AS cantidad,
                           COALESCE(SUM(o.valor_estimado), 0) AS valor_estimado,
                           COALESCE(SUM(o.valor_estimado * o.probabilidad_pct / 100.0), 0) AS valor_ponderado
                    FROM crm_estado_oportunidades e
                    LEFT JOIN crm_oportunidades o
                      ON o.estado_oportunidad_id = e.id
                     AND o.empresa_id = e.empresa_id
                     AND o.deleted_at IS NULL
                    WHERE e.empresa_id = %s AND e.deleted_at IS NULL AND e.activo = TRUE
                    GROUP BY e.id, e.nombre, e.orden, e.probabilidad_pct, e.es_ganada, e.es_perdida
                    ORDER BY e.orden ASC, e.id ASC
                    """,
                    (empresa_id,),
                )
                por_etapa_op = []
                total_ops = 0
                ops_abiertas = 0
                ops_ganadas = 0
                ops_perdidas = 0
                valor_pipeline_abierto = 0.0
                valor_pipeline_ponderado = 0.0
                valor_ganado = 0.0

                for r in cur.fetchall():
                    cant = int(r["cantidad"])
                    val_est = to_float(r["valor_estimado"])
                    val_pond = round2(to_float(r["valor_ponderado"]))
                    es_ganada = bool(r["es_ganada"])
                    es_perdida = bool(r["es_perdida"])
                    por_etapa_op.append(
                        {
                            "etapa_id": int(r["etapa_id"]),
                            "nombre": str(r["nombre"]),
                            "orden": int(r["orden"]),
                            "probabilidad_pct": int(r["probabilidad_pct"]),
                            "es_ganada": es_ganada,
                            "es_perdida": es_perdida,
                            "cantidad": cant,
                            "valor_estimado": val_est,
                            "valor_ponderado": val_pond,
                        }
                    )
                    total_ops += cant
                    if es_ganada:
                        ops_ganadas += cant
                        valor_ganado = round2(valor_ganado + val_est)
                    elif es_perdida:
                        ops_perdidas += cant
                    else:
                        ops_abiertas += cant
                        valor_pipeline_abierto = round2(valor_pipeline_abierto + val_est)
                        valor_pipeline_ponderado = round2(valor_pipeline_ponderado + val_pond)

                cur.execute(
                    """
                    SELECT COUNT(*) AS total
                    FROM crm_oportunidades
                    WHERE empresa_id = %s AND deleted_at IS NULL AND venta_id IS NOT NULL
                    """,
                    (empresa_id,),
                )
                ventas_desde_crm = int((cur.fetchone() or {}).get("total") or 0)

                cur.execute(
                    """
                    SELECT COUNT(*) AS total,
                           COALESCE(SUM(CASE WHEN estado = 'APROBADA' THEN 1 ELSE 0 END), 0) AS aprobadas
                    FROM crm_cotizaciones
                    WHERE empresa_id = %s AND deleted_at IS NULL
                    """,
                    (empresa_id,),
                )
                cots = cur.fetchone() or {}

        return {
            "empresa_id": empresa_id,
            "total_leads": total_leads,
            "leads_convertidos": leads_convertidos,
            "tasa_conversion_pct": tasa_conv,
            "valor_estimado_total": valor_estimado_total,
            "actividades_pendientes": actividades_pendientes,
            "actividades_vencidas": actividades_vencidas,
            "por_etapa": por_etapa,
            "por_temperatura": por_temperatura,
            "total_oportunidades": total_ops,
            "oportunidades_abiertas": ops_abiertas,
            "oportunidades_ganadas": ops_ganadas,
            "oportunidades_perdidas": ops_perdidas,
            "valor_pipeline_abierto": valor_pipeline_abierto,
            "valor_pipeline_ponderado": valor_pipeline_ponderado,
            "valor_ganado": valor_ganado,
            "ventas_desde_crm": ventas_desde_crm,
            "total_cotizaciones": int(cots.get("total") or 0),
            "cotizaciones_aprobadas": int(cots.get("aprobadas") or 0),
            "por_etapa_oportunidad": por_etapa_op,
        }

    # =====================================================================
    # Listado unificado de catálogos
    # =====================================================================

    def listar_catalogos(
        self,
        empresa_id: int,
        *,
        tipo: str = "todos",
        solo_activos: bool | None = None,
    ) -> dict[str, Any]:
        """Lista catálogos CRM (todos o filtrado por tipo específico)."""
        t = (tipo or "todos").strip().lower()
        valid = {
            "todos",
            "monedas",
            "origenes",
            "estados_lead",
            "motivos_descarte",
            "etapas_oportunidad",
            "tipos_campana",
        }
        if t not in valid:
            raise err_validacion(f"tipo de catálogo inválido: {tipo!r}. Permitidos: {sorted(valid)}")

        out: dict[str, Any] = {}
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                if t in ("todos", "monedas"):
                    cur.execute(
                        "SELECT id, codigo_iso, nombre_moneda, simbolo FROM monedas ORDER BY id ASC"
                    )
                    out["monedas"] = [
                        {
                            "id": int(r["id"]),
                            "codigo_iso": str(r["codigo_iso"]).strip(),
                            "nombre_moneda": str(r["nombre_moneda"]),
                            "simbolo": str(r["simbolo"]),
                        }
                        for r in cur.fetchall()
                    ]

                if t in ("todos", "origenes"):
                    where = ["empresa_id = %s", "deleted_at IS NULL"]
                    params: list[Any] = [empresa_id]
                    if solo_activos is not None:
                        where.append("activo = %s")
                        params.append(solo_activos)
                    cur.execute(
                        f"SELECT id, empresa_id, nombre, activo, created_at, updated_at "
                        f"FROM crm_origen_lead WHERE {' AND '.join(where)} ORDER BY nombre ASC, id ASC",
                        tuple(params),
                    )
                    out["origenes"] = [_fmt_origen(r) for r in cur.fetchall()]

                if t in ("todos", "estados_lead"):
                    cur.execute(
                        """
                        SELECT id, empresa_id, nombre, orden, es_estado_final, created_at, updated_at
                        FROM crm_estado_lead
                        WHERE empresa_id = %s AND deleted_at IS NULL
                        ORDER BY orden ASC, id ASC
                        """,
                        (empresa_id,),
                    )
                    out["estados_lead"] = [_fmt_estado_lead(r) for r in cur.fetchall()]

                if t in ("todos", "motivos_descarte"):
                    where = ["empresa_id = %s", "deleted_at IS NULL"]
                    params = [empresa_id]
                    if solo_activos is not None:
                        where.append("activo = %s")
                        params.append(solo_activos)
                    cur.execute(
                        f"SELECT id, empresa_id, descripcion, activo, created_at, updated_at "
                        f"FROM crm_motivo_descarte WHERE {' AND '.join(where)} ORDER BY descripcion ASC, id ASC",
                        tuple(params),
                    )
                    out["motivos_descarte"] = [_fmt_motivo(r) for r in cur.fetchall()]

                if t in ("todos", "etapas_oportunidad"):
                    where = ["empresa_id = %s", "deleted_at IS NULL"]
                    params = [empresa_id]
                    if solo_activos is not None:
                        where.append("activo = %s")
                        params.append(solo_activos)
                    cur.execute(
                        f"SELECT id, empresa_id, nombre, orden, probabilidad_pct, es_ganada, es_perdida, "
                        f"activo, created_at, updated_at "
                        f"FROM crm_estado_oportunidades WHERE {' AND '.join(where)} ORDER BY orden ASC, id ASC",
                        tuple(params),
                    )
                    out["etapas_oportunidad"] = [_fmt_etapa_op(r) for r in cur.fetchall()]

                if t in ("todos", "tipos_campana"):
                    where = ["empresa_id = %s", "deleted_at IS NULL"]
                    params = [empresa_id]
                    if solo_activos is not None:
                        where.append("activo = %s")
                        params.append(solo_activos)
                    cur.execute(
                        f"SELECT id, empresa_id, nombre, descripcion, activo, created_at, updated_at "
                        f"FROM crm_tipos_campana WHERE {' AND '.join(where)} ORDER BY nombre ASC, id ASC",
                        tuple(params),
                    )
                    out["tipos_campana"] = [_fmt_tipo_campana(r) for r in cur.fetchall()]

        return out

    # =====================================================================
    # Gestión CRUD de catálogos por empresa
    # =====================================================================

    def gestionar_catalogo(
        self,
        empresa_id: int,
        *,
        catalogo: str,
        accion: str,
        registro_id: int | None = None,
        nombre: str | None = None,
        descripcion: str | None = None,
        orden: int | None = None,
        es_estado_final: bool | None = None,
        probabilidad_pct: int | None = None,
        es_ganada: bool | None = None,
        es_perdida: bool | None = None,
        activo: bool | None = None,
    ) -> dict[str, Any]:
        """Crea, actualiza o elimina (soft delete) registros de catálogos CRM."""
        cat = (catalogo or "").strip().lower()
        act = (accion or "").strip().lower()
        if act not in ("crear", "actualizar", "eliminar"):
            raise err_validacion("accion debe ser 'crear', 'actualizar' o 'eliminar'")

        if cat == "origen":
            return self._manage_origen(empresa_id, act, registro_id, nombre, activo)
        if cat == "estado_lead":
            return self._manage_estado_lead(
                empresa_id, act, registro_id, nombre, orden, es_estado_final
            )
        if cat == "motivo_descarte":
            return self._manage_motivo(empresa_id, act, registro_id, descripcion, activo)
        if cat == "etapa_oportunidad":
            return self._manage_etapa_op(
                empresa_id,
                act,
                registro_id,
                nombre,
                orden,
                probabilidad_pct,
                es_ganada,
                es_perdida,
                activo,
            )
        if cat == "tipo_campana":
            return self._manage_tipo_campana(
                empresa_id, act, registro_id, nombre, descripcion, activo
            )

        raise err_validacion(
            f"catalogo inválido: {catalogo!r}. Permitidos: "
            "['origen', 'estado_lead', 'motivo_descarte', 'etapa_oportunidad', 'tipo_campana']"
        )

    def _manage_origen(
        self,
        empresa_id: int,
        accion: str,
        registro_id: int | None,
        nombre: str | None,
        activo: bool | None,
    ) -> dict[str, Any]:
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    if accion == "crear":
                        n = (nombre or "").strip()
                        if not n or len(n) > 100:
                            raise err_validacion("nombre es obligatorio (máx 100 caracteres)")
                        cur.execute(
                            """
                            INSERT INTO crm_origen_lead (empresa_id, nombre, activo)
                            VALUES (%s, %s, %s)
                            RETURNING id, empresa_id, nombre, activo, created_at, updated_at
                            """,
                            (empresa_id, n, True if activo is None else bool(activo)),
                        )
                        res = _fmt_origen(cur.fetchone())
                    elif accion == "actualizar":
                        if not registro_id or registro_id <= 0:
                            raise err_validacion("registro_id es obligatorio para actualizar")
                        cambios: dict[str, Any] = {"updated_at": utc_now()}
                        if nombre is not None:
                            n = nombre.strip()
                            if not n or len(n) > 100:
                                raise err_validacion("nombre debe tener entre 1 y 100 caracteres")
                            cambios["nombre"] = n
                        if activo is not None:
                            cambios["activo"] = bool(activo)
                        set_sql = ", ".join(f"{k} = %s" for k in cambios)
                        cur.execute(
                            f"UPDATE crm_origen_lead SET {set_sql} "
                            "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL "
                            "RETURNING id, empresa_id, nombre, activo, created_at, updated_at",
                            tuple([*cambios.values(), empresa_id, registro_id]),
                        )
                        row = cur.fetchone()
                        if not row:
                            raise ERR_CRM_ORIGEN_NO_ENCONTRADO
                        res = _fmt_origen(row)
                    else:
                        if not registro_id or registro_id <= 0:
                            raise err_validacion("registro_id es obligatorio para eliminar")
                        now = utc_now()
                        cur.execute(
                            "UPDATE crm_origen_lead SET deleted_at = %s, updated_at = %s "
                            "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL",
                            (now, now, empresa_id, registro_id),
                        )
                        if cur.rowcount == 0:
                            raise ERR_CRM_ORIGEN_NO_ENCONTRADO
                        res = {"ok": True, "id": registro_id}
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def _manage_estado_lead(
        self,
        empresa_id: int,
        accion: str,
        registro_id: int | None,
        nombre: str | None,
        orden: int | None,
        es_estado_final: bool | None,
    ) -> dict[str, Any]:
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    if accion == "crear":
                        n = (nombre or "").strip()
                        if not n or len(n) > 50:
                            raise err_validacion("nombre es obligatorio (máx 50 caracteres)")
                        ord_v = 1 if orden is None else int(orden)
                        if ord_v < 0:
                            raise err_validacion("orden debe ser mayor o igual a 0")
                        cur.execute(
                            """
                            INSERT INTO crm_estado_lead (empresa_id, nombre, orden, es_estado_final)
                            VALUES (%s, %s, %s, %s)
                            RETURNING id, empresa_id, nombre, orden, es_estado_final, created_at, updated_at
                            """,
                            (empresa_id, n, ord_v, bool(es_estado_final or False)),
                        )
                        res = _fmt_estado_lead(cur.fetchone())
                    elif accion == "actualizar":
                        if not registro_id or registro_id <= 0:
                            raise err_validacion("registro_id es obligatorio para actualizar")
                        cambios: dict[str, Any] = {"updated_at": utc_now()}
                        if nombre is not None:
                            n = nombre.strip()
                            if not n or len(n) > 50:
                                raise err_validacion("nombre debe tener entre 1 y 50 caracteres")
                            cambios["nombre"] = n
                        if orden is not None:
                            if orden < 0:
                                raise err_validacion("orden debe ser mayor o igual a 0")
                            cambios["orden"] = int(orden)
                        if es_estado_final is not None:
                            cambios["es_estado_final"] = bool(es_estado_final)
                        set_sql = ", ".join(f"{k} = %s" for k in cambios)
                        cur.execute(
                            f"UPDATE crm_estado_lead SET {set_sql} "
                            "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL "
                            "RETURNING id, empresa_id, nombre, orden, es_estado_final, created_at, updated_at",
                            tuple([*cambios.values(), empresa_id, registro_id]),
                        )
                        row = cur.fetchone()
                        if not row:
                            raise ERR_CRM_ESTADO_NO_ENCONTRADO
                        res = _fmt_estado_lead(row)
                    else:
                        if not registro_id or registro_id <= 0:
                            raise err_validacion("registro_id es obligatorio para eliminar")
                        now = utc_now()
                        cur.execute(
                            "UPDATE crm_estado_lead SET deleted_at = %s, updated_at = %s "
                            "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL",
                            (now, now, empresa_id, registro_id),
                        )
                        if cur.rowcount == 0:
                            raise ERR_CRM_ESTADO_NO_ENCONTRADO
                        res = {"ok": True, "id": registro_id}
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def _manage_motivo(
        self,
        empresa_id: int,
        accion: str,
        registro_id: int | None,
        descripcion: str | None,
        activo: bool | None,
    ) -> dict[str, Any]:
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    if accion == "crear":
                        d = (descripcion or "").strip()
                        if not d or len(d) > 150:
                            raise err_validacion("descripcion es obligatoria (máx 150 caracteres)")
                        cur.execute(
                            """
                            INSERT INTO crm_motivo_descarte (empresa_id, descripcion, activo)
                            VALUES (%s, %s, %s)
                            RETURNING id, empresa_id, descripcion, activo, created_at, updated_at
                            """,
                            (empresa_id, d, True if activo is None else bool(activo)),
                        )
                        res = _fmt_motivo(cur.fetchone())
                    elif accion == "actualizar":
                        if not registro_id or registro_id <= 0:
                            raise err_validacion("registro_id es obligatorio para actualizar")
                        cambios: dict[str, Any] = {"updated_at": utc_now()}
                        if descripcion is not None:
                            d = descripcion.strip()
                            if not d or len(d) > 150:
                                raise err_validacion("descripcion debe tener entre 1 y 150 caracteres")
                            cambios["descripcion"] = d
                        if activo is not None:
                            cambios["activo"] = bool(activo)
                        set_sql = ", ".join(f"{k} = %s" for k in cambios)
                        cur.execute(
                            f"UPDATE crm_motivo_descarte SET {set_sql} "
                            "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL "
                            "RETURNING id, empresa_id, descripcion, activo, created_at, updated_at",
                            tuple([*cambios.values(), empresa_id, registro_id]),
                        )
                        row = cur.fetchone()
                        if not row:
                            raise ERR_CRM_MOTIVO_NO_ENCONTRADO
                        res = _fmt_motivo(row)
                    else:
                        if not registro_id or registro_id <= 0:
                            raise err_validacion("registro_id es obligatorio para eliminar")
                        now = utc_now()
                        cur.execute(
                            "UPDATE crm_motivo_descarte SET deleted_at = %s, updated_at = %s "
                            "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL",
                            (now, now, empresa_id, registro_id),
                        )
                        if cur.rowcount == 0:
                            raise ERR_CRM_MOTIVO_NO_ENCONTRADO
                        res = {"ok": True, "id": registro_id}
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def _manage_etapa_op(
        self,
        empresa_id: int,
        accion: str,
        registro_id: int | None,
        nombre: str | None,
        orden: int | None,
        probabilidad_pct: int | None,
        es_ganada: bool | None,
        es_perdida: bool | None,
        activo: bool | None,
    ) -> dict[str, Any]:
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    if accion == "crear":
                        n = (nombre or "").strip()
                        if not n or len(n) > 80:
                            raise err_validacion("nombre es obligatorio (máx 80 caracteres)")
                        ord_v = 1 if orden is None else int(orden)
                        prob_v = 0 if probabilidad_pct is None else int(probabilidad_pct)
                        gan = bool(es_ganada or False)
                        per = bool(es_perdida or False)
                        if ord_v < 0:
                            raise err_validacion("orden debe ser >= 0")
                        if not (0 <= prob_v <= 100):
                            raise err_validacion("probabilidad_pct debe estar entre 0 y 100")
                        if gan and per:
                            raise ERR_CRM_ETAPA_CIERRE_INVALIDO
                        cur.execute(
                            """
                            INSERT INTO crm_estado_oportunidades (
                                empresa_id, nombre, orden, probabilidad_pct,
                                es_ganada, es_perdida, activo
                            )
                            VALUES (%s, %s, %s, %s, %s, %s, %s)
                            RETURNING id, empresa_id, nombre, orden, probabilidad_pct,
                                      es_ganada, es_perdida, activo, created_at, updated_at
                            """,
                            (empresa_id, n, ord_v, prob_v, gan, per, True if activo is None else bool(activo)),
                        )
                        res = _fmt_etapa_op(cur.fetchone())
                    elif accion == "actualizar":
                        if not registro_id or registro_id <= 0:
                            raise err_validacion("registro_id es obligatorio para actualizar")
                        cur.execute(
                            """
                            SELECT es_ganada, es_perdida
                            FROM crm_estado_oportunidades
                            WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
                            LIMIT 1
                            """,
                            (empresa_id, registro_id),
                        )
                        existing = cur.fetchone()
                        if not existing:
                            raise ERR_CRM_ETAPA_NO_ENCONTRADA
                        eff_gan = existing["es_ganada"] if es_ganada is None else bool(es_ganada)
                        eff_per = existing["es_perdida"] if es_perdida is None else bool(es_perdida)
                        if eff_gan and eff_per:
                            raise ERR_CRM_ETAPA_CIERRE_INVALIDO

                        cambios: dict[str, Any] = {"updated_at": utc_now()}
                        if nombre is not None:
                            n = nombre.strip()
                            if not n or len(n) > 80:
                                raise err_validacion("nombre debe tener entre 1 y 80 caracteres")
                            cambios["nombre"] = n
                        if orden is not None:
                            if orden < 0:
                                raise err_validacion("orden debe ser >= 0")
                            cambios["orden"] = int(orden)
                        if probabilidad_pct is not None:
                            if not (0 <= probabilidad_pct <= 100):
                                raise err_validacion("probabilidad_pct debe estar entre 0 y 100")
                            cambios["probabilidad_pct"] = int(probabilidad_pct)
                        if es_ganada is not None:
                            cambios["es_ganada"] = bool(es_ganada)
                        if es_perdida is not None:
                            cambios["es_perdida"] = bool(es_perdida)
                        if activo is not None:
                            cambios["activo"] = bool(activo)
                        set_sql = ", ".join(f"{k} = %s" for k in cambios)
                        cur.execute(
                            f"UPDATE crm_estado_oportunidades SET {set_sql} "
                            "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL "
                            "RETURNING id, empresa_id, nombre, orden, probabilidad_pct, "
                            "es_ganada, es_perdida, activo, created_at, updated_at",
                            tuple([*cambios.values(), empresa_id, registro_id]),
                        )
                        res = _fmt_etapa_op(cur.fetchone())
                    else:
                        if not registro_id or registro_id <= 0:
                            raise err_validacion("registro_id es obligatorio para eliminar")
                        now = utc_now()
                        cur.execute(
                            "UPDATE crm_estado_oportunidades SET deleted_at = %s, updated_at = %s "
                            "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL",
                            (now, now, empresa_id, registro_id),
                        )
                        if cur.rowcount == 0:
                            raise ERR_CRM_ETAPA_NO_ENCONTRADA
                        res = {"ok": True, "id": registro_id}
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def _manage_tipo_campana(
        self,
        empresa_id: int,
        accion: str,
        registro_id: int | None,
        nombre: str | None,
        descripcion: str | None,
        activo: bool | None,
    ) -> dict[str, Any]:
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    if accion == "crear":
                        n = (nombre or "").strip()
                        if not n or len(n) > 80:
                            raise err_validacion("nombre es obligatorio (máx 80 caracteres)")
                        if descripcion is not None and len(descripcion) > 255:
                            raise err_validacion("descripcion no puede superar 255 caracteres")
                        cur.execute(
                            """
                            INSERT INTO crm_tipos_campana (empresa_id, nombre, descripcion, activo)
                            VALUES (%s, %s, %s, %s)
                            RETURNING id, empresa_id, nombre, descripcion, activo, created_at, updated_at
                            """,
                            (empresa_id, n, trim_opt(descripcion), True if activo is None else bool(activo)),
                        )
                        res = _fmt_tipo_campana(cur.fetchone())
                    elif accion == "actualizar":
                        if not registro_id or registro_id <= 0:
                            raise err_validacion("registro_id es obligatorio para actualizar")
                        cambios: dict[str, Any] = {"updated_at": utc_now()}
                        if nombre is not None:
                            n = nombre.strip()
                            if not n or len(n) > 80:
                                raise err_validacion("nombre debe tener entre 1 y 80 caracteres")
                            cambios["nombre"] = n
                        if descripcion is not None:
                            if len(descripcion) > 255:
                                raise err_validacion("descripcion no puede superar 255 caracteres")
                            cambios["descripcion"] = trim_opt(descripcion)
                        if activo is not None:
                            cambios["activo"] = bool(activo)
                        set_sql = ", ".join(f"{k} = %s" for k in cambios)
                        cur.execute(
                            f"UPDATE crm_tipos_campana SET {set_sql} "
                            "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL "
                            "RETURNING id, empresa_id, nombre, descripcion, activo, created_at, updated_at",
                            tuple([*cambios.values(), empresa_id, registro_id]),
                        )
                        row = cur.fetchone()
                        if not row:
                            raise ERR_CRM_TIPO_CAMPANA_NO_ENCONTRADO
                        res = _fmt_tipo_campana(row)
                    else:
                        if not registro_id or registro_id <= 0:
                            raise err_validacion("registro_id es obligatorio para eliminar")
                        now = utc_now()
                        cur.execute(
                            "UPDATE crm_tipos_campana SET deleted_at = %s, updated_at = %s "
                            "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL",
                            (now, now, empresa_id, registro_id),
                        )
                        if cur.rowcount == 0:
                            raise ERR_CRM_TIPO_CAMPANA_NO_ENCONTRADO
                        res = {"ok": True, "id": registro_id}
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc


def _fmt_origen(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "empresa_id": int(r["empresa_id"]),
        "nombre": str(r["nombre"]),
        "activo": bool(r["activo"]),
        "created_at": format_iso(r.get("created_at")),
        "updated_at": format_iso(r.get("updated_at")),
    }


def _fmt_estado_lead(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "empresa_id": int(r["empresa_id"]),
        "nombre": str(r["nombre"]),
        "orden": int(r["orden"]),
        "es_estado_final": bool(r["es_estado_final"]),
        "created_at": format_iso(r.get("created_at")),
        "updated_at": format_iso(r.get("updated_at")),
    }


def _fmt_motivo(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "empresa_id": int(r["empresa_id"]),
        "descripcion": str(r["descripcion"]),
        "activo": bool(r["activo"]),
        "created_at": format_iso(r.get("created_at")),
        "updated_at": format_iso(r.get("updated_at")),
    }


def _fmt_etapa_op(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "empresa_id": int(r["empresa_id"]),
        "nombre": str(r["nombre"]),
        "orden": int(r["orden"]),
        "probabilidad_pct": int(r["probabilidad_pct"]),
        "es_ganada": bool(r["es_ganada"]),
        "es_perdida": bool(r["es_perdida"]),
        "activo": bool(r["activo"]),
        "created_at": format_iso(r.get("created_at")),
        "updated_at": format_iso(r.get("updated_at")),
    }


def _fmt_tipo_campana(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "empresa_id": int(r["empresa_id"]),
        "nombre": str(r["nombre"]),
        "descripcion": r.get("descripcion"),
        "activo": bool(r["activo"]),
        "created_at": format_iso(r.get("created_at")),
        "updated_at": format_iso(r.get("updated_at")),
    }
