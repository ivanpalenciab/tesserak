"""Servicios CRM de Leads, Actividades e Intereses en productos."""

from __future__ import annotations

from typing import Any

from tesserak_mcp.auth.service import DatabaseProvider
from tesserak_mcp.crm.models import (
    ESTADOS_ACTIVIDAD,
    TEMPERATURAS,
    TIPOS_ACTIVIDAD,
    escape_like,
    format_iso,
    map_crm_db_error,
    normalizar_email_opt,
    normalizar_paginacion,
    parse_timestamp,
    to_float,
    trim_opt,
    utc_now,
)
from tesserak_mcp.errors import (
    ERR_CRM_ACTIVIDAD_NO_ENCONTRADA,
    ERR_CRM_ESTADO_NO_ENCONTRADO,
    ERR_CRM_ESTADO_OTRA_EMPRESA,
    ERR_CRM_INTERES_NO_ENCONTRADO,
    ERR_CRM_INTERES_SIN_REFERENCIA,
    ERR_CRM_LEAD_NO_ENCONTRADO,
    ERR_CRM_LEAD_YA_CONVERTIDO,
    ERR_CRM_USUARIO_OTRA_EMPRESA,
    err_validacion,
)


class CRMLeadsService:
    """CRUD de Leads, pipeline de estados, conversión, actividades e intereses."""

    def __init__(self, db: DatabaseProvider) -> None:
        self._db = db

    # =====================================================================
    # Leads
    # =====================================================================

    def crear_lead(
        self,
        empresa_id: int,
        created_by: int,
        *,
        origen_id: int,
        estado_id: int,
        nombre: str,
        apellido: str,
        sucursal_id: int | None = None,
        motivo_descarte_id: int | None = None,
        usuario_asignado_id: int | None = None,
        nombre_empresa: str | None = None,
        cargo: str | None = None,
        email: str | None = None,
        telefono: str | None = None,
        usuario_facebook: str | None = None,
        temperatura: str | None = None,
        score: int | None = None,
        valor_estimado: float | None = None,
        moneda_id: int | None = None,
    ) -> dict[str, Any]:
        n = (nombre or "").strip()
        ap = (apellido or "").strip()
        if not n or len(n) > 100:
            raise err_validacion("nombre es obligatorio (máx 100 caracteres)")
        if not ap or len(ap) > 100:
            raise err_validacion("apellido es obligatorio (máx 100 caracteres)")
        if origen_id <= 0 or estado_id <= 0:
            raise err_validacion("origen_id y estado_id deben ser enteros positivos")

        temp = (temperatura or "TIBIO").strip().upper()
        if temp not in TEMPERATURAS:
            raise err_validacion(f"temperatura inválida: {temperatura!r}. Permitidas: {sorted(TEMPERATURAS)}")

        sc = 0 if score is None else int(score)
        if not (0 <= sc <= 100):
            raise err_validacion("score debe estar entre 0 y 100")

        val = 0.0 if valor_estimado is None else float(valor_estimado)
        if val < 0:
            raise err_validacion("valor_estimado debe ser >= 0")

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    if not self._usuario_en_empresa(cur, created_by, empresa_id):
                        raise ERR_CRM_USUARIO_OTRA_EMPRESA
                    if usuario_asignado_id is not None and not self._usuario_en_empresa(
                        cur, usuario_asignado_id, empresa_id
                    ):
                        raise ERR_CRM_USUARIO_OTRA_EMPRESA

                    cur.execute(
                        """
                        INSERT INTO crm_leads (
                            empresa_id, sucursal_id, origen_id, estado_id, motivo_descarte_id,
                            usuario_asignado_id, nombre, apellido, nombre_empresa, cargo,
                            email, telefono, usuario_facebook, temperatura, score,
                            valor_estimado, moneda_id, convertido, created_by
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, FALSE, %s)
                        RETURNING *
                        """,
                        (
                            empresa_id,
                            sucursal_id,
                            origen_id,
                            estado_id,
                            motivo_descarte_id,
                            usuario_asignado_id,
                            n,
                            ap,
                            trim_opt(nombre_empresa),
                            trim_opt(cargo),
                            normalizar_email_opt(email),
                            trim_opt(telefono),
                            trim_opt(usuario_facebook),
                            temp,
                            sc,
                            val,
                            moneda_id,
                            created_by,
                        ),
                    )
                    res = _fmt_lead(cur.fetchone())
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def obtener_lead(
        self,
        empresa_id: int,
        lead_id: int,
        *,
        include_relaciones: bool = True,
    ) -> dict[str, Any]:
        if lead_id <= 0:
            raise err_validacion("lead_id debe ser un entero positivo")
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT *
                    FROM crm_leads
                    WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
                    LIMIT 1
                    """,
                    (empresa_id, lead_id),
                )
                row = cur.fetchone()
                if not row:
                    raise ERR_CRM_LEAD_NO_ENCONTRADO
                resp = _fmt_lead(row)
                if include_relaciones:
                    cur.execute(
                        """
                        SELECT *
                        FROM crm_lead_actividades
                        WHERE lead_id = %s AND deleted_at IS NULL
                        ORDER BY fecha_actividad DESC, id DESC
                        """,
                        (lead_id,),
                    )
                    resp["actividades"] = [_fmt_actividad(a) for a in cur.fetchall()]

                    cur.execute(
                        """
                        SELECT *
                        FROM crm_lead_interes_productos
                        WHERE lead_id = %s
                        ORDER BY id ASC
                        """,
                        (lead_id,),
                    )
                    resp["intereses"] = [_fmt_interes(i) for i in cur.fetchall()]
                return resp

    def listar_leads(
        self,
        empresa_id: int,
        *,
        sucursal_ids_scope: list[int] | None = None,
        sucursal_id: int = 0,
        estado_id: int = 0,
        origen_id: int = 0,
        usuario_asignado_id: int = 0,
        temperatura: str = "",
        convertido: bool | None = None,
        q: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        page, page_size = normalizar_paginacion(page, page_size)
        temp_clean = temperatura.strip().upper() if temperatura else ""
        if temp_clean and temp_clean not in TEMPERATURAS:
            raise err_validacion(f"temperatura inválida: {temperatura!r}")

        where = ["empresa_id = %s", "deleted_at IS NULL"]
        params: list[Any] = [empresa_id]

        if sucursal_ids_scope is not None:
            where.append("(sucursal_id IS NULL OR sucursal_id = ANY(%s))")
            params.append(list(sucursal_ids_scope))
        if sucursal_id > 0:
            where.append("sucursal_id = %s")
            params.append(sucursal_id)
        if estado_id > 0:
            where.append("estado_id = %s")
            params.append(estado_id)
        if origen_id > 0:
            where.append("origen_id = %s")
            params.append(origen_id)
        if usuario_asignado_id > 0:
            where.append("usuario_asignado_id = %s")
            params.append(usuario_asignado_id)
        if temp_clean:
            where.append("temperatura = %s")
            params.append(temp_clean)
        if convertido is not None:
            where.append("convertido = %s")
            params.append(bool(convertido))
        if q.strip():
            like = f"%{escape_like(q.strip())}%"
            where.append(
                "(nombre ILIKE %s OR apellido ILIKE %s OR nombre_empresa ILIKE %s "
                "OR email ILIKE %s OR telefono ILIKE %s)"
            )
            params.extend([like, like, like, like, like])

        where_sql = " AND ".join(where)
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT COUNT(*) AS total FROM crm_leads WHERE {where_sql}",
                    tuple(params),
                )
                total = int(cur.fetchone()["total"])

                offset = (page - 1) * page_size
                cur.execute(
                    f"""
                    SELECT *
                    FROM crm_leads
                    WHERE {where_sql}
                    ORDER BY created_at DESC, id DESC
                    LIMIT %s OFFSET %s
                    """,
                    tuple([*params, page_size, offset]),
                )
                rows = cur.fetchall()

        return {
            "data": [_fmt_lead(r) for r in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    def actualizar_lead(
        self,
        empresa_id: int,
        lead_id: int,
        *,
        sucursal_id: int | None = None,
        origen_id: int | None = None,
        estado_id: int | None = None,
        motivo_descarte_id: int | None = None,
        usuario_asignado_id: int | None = None,
        nombre: str | None = None,
        apellido: str | None = None,
        nombre_empresa: str | None = None,
        cargo: str | None = None,
        email: str | None = None,
        telefono: str | None = None,
        usuario_facebook: str | None = None,
        temperatura: str | None = None,
        score: int | None = None,
        valor_estimado: float | None = None,
        moneda_id: int | None = None,
    ) -> dict[str, Any]:
        if lead_id <= 0:
            raise err_validacion("lead_id debe ser un entero positivo")

        cambios: dict[str, Any] = {}
        if sucursal_id is not None:
            cambios["sucursal_id"] = sucursal_id
        if origen_id is not None:
            cambios["origen_id"] = origen_id
        if estado_id is not None:
            cambios["estado_id"] = estado_id
        if motivo_descarte_id is not None:
            cambios["motivo_descarte_id"] = motivo_descarte_id
        if nombre is not None:
            n = nombre.strip()
            if not n or len(n) > 100:
                raise err_validacion("nombre debe tener entre 1 y 100 caracteres")
            cambios["nombre"] = n
        if apellido is not None:
            ap = apellido.strip()
            if not ap or len(ap) > 100:
                raise err_validacion("apellido debe tener entre 1 y 100 caracteres")
            cambios["apellido"] = ap
        if nombre_empresa is not None:
            cambios["nombre_empresa"] = trim_opt(nombre_empresa)
        if cargo is not None:
            cambios["cargo"] = trim_opt(cargo)
        if email is not None:
            cambios["email"] = normalizar_email_opt(email)
        if telefono is not None:
            cambios["telefono"] = trim_opt(telefono)
        if usuario_facebook is not None:
            cambios["usuario_facebook"] = trim_opt(usuario_facebook)
        if temperatura is not None:
            t = temperatura.strip().upper()
            if t not in TEMPERATURAS:
                raise err_validacion(f"temperatura inválida: {temperatura!r}")
            cambios["temperatura"] = t
        if score is not None:
            if not (0 <= score <= 100):
                raise err_validacion("score debe estar entre 0 y 100")
            cambios["score"] = int(score)
        if valor_estimado is not None:
            if valor_estimado < 0:
                raise err_validacion("valor_estimado debe ser >= 0")
            cambios["valor_estimado"] = float(valor_estimado)
        if moneda_id is not None:
            cambios["moneda_id"] = moneda_id

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    if usuario_asignado_id is not None:
                        if not self._usuario_en_empresa(cur, usuario_asignado_id, empresa_id):
                            raise ERR_CRM_USUARIO_OTRA_EMPRESA
                        cambios["usuario_asignado_id"] = usuario_asignado_id

                    cambios["updated_at"] = utc_now()
                    set_sql = ", ".join(f"{k} = %s" for k in cambios)
                    cur.execute(
                        f"UPDATE crm_leads SET {set_sql} "
                        "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL "
                        "RETURNING *",
                        tuple([*cambios.values(), empresa_id, lead_id]),
                    )
                    row = cur.fetchone()
                    if not row:
                        raise ERR_CRM_LEAD_NO_ENCONTRADO
                    res = _fmt_lead(row)
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def cambiar_estado_lead(
        self,
        empresa_id: int,
        lead_id: int,
        *,
        estado_id: int,
        motivo_descarte_id: int | None = None,
    ) -> dict[str, Any]:
        if lead_id <= 0 or estado_id <= 0:
            raise err_validacion("lead_id y estado_id deben ser enteros positivos")
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT id FROM crm_leads WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL LIMIT 1",
                        (empresa_id, lead_id),
                    )
                    if not cur.fetchone():
                        raise ERR_CRM_LEAD_NO_ENCONTRADO

                    cur.execute(
                        "SELECT id, empresa_id, es_estado_final FROM crm_estado_lead WHERE id = %s AND deleted_at IS NULL LIMIT 1",
                        (estado_id,),
                    )
                    estado = cur.fetchone()
                    if not estado:
                        raise ERR_CRM_ESTADO_NO_ENCONTRADO
                    if int(estado["empresa_id"]) != empresa_id:
                        raise ERR_CRM_ESTADO_OTRA_EMPRESA

                    cambios: dict[str, Any] = {
                        "estado_id": estado_id,
                        "updated_at": utc_now(),
                    }
                    if motivo_descarte_id is not None:
                        cambios["motivo_descarte_id"] = motivo_descarte_id
                    elif not estado["es_estado_final"]:
                        cambios["motivo_descarte_id"] = None

                    set_sql = ", ".join(f"{k} = %s" for k in cambios)
                    cur.execute(
                        f"UPDATE crm_leads SET {set_sql} "
                        "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL "
                        "RETURNING *",
                        tuple([*cambios.values(), empresa_id, lead_id]),
                    )
                    res = _fmt_lead(cur.fetchone())
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def convertir_lead(
        self,
        empresa_id: int,
        lead_id: int,
        *,
        tercero_empresa_rol_id: int | None = None,
        estado_id: int | None = None,
    ) -> dict[str, Any]:
        if lead_id <= 0:
            raise err_validacion("lead_id debe ser un entero positivo")
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT id, convertido FROM crm_leads WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL LIMIT 1",
                        (empresa_id, lead_id),
                    )
                    lead = cur.fetchone()
                    if not lead:
                        raise ERR_CRM_LEAD_NO_ENCONTRADO
                    if lead["convertido"]:
                        raise ERR_CRM_LEAD_YA_CONVERTIDO

                    now = utc_now()
                    cambios: dict[str, Any] = {
                        "convertido": True,
                        "fecha_conversion": now,
                        "motivo_descarte_id": None,
                        "updated_at": now,
                    }
                    if tercero_empresa_rol_id is not None:
                        cambios["convertido_tercero_empresa_rol_id"] = tercero_empresa_rol_id
                    if estado_id is not None:
                        cur.execute(
                            "SELECT empresa_id FROM crm_estado_lead WHERE id = %s AND deleted_at IS NULL LIMIT 1",
                            (estado_id,),
                        )
                        est = cur.fetchone()
                        if not est:
                            raise ERR_CRM_ESTADO_NO_ENCONTRADO
                        if int(est["empresa_id"]) != empresa_id:
                            raise ERR_CRM_ESTADO_OTRA_EMPRESA
                        cambios["estado_id"] = estado_id

                    set_sql = ", ".join(f"{k} = %s" for k in cambios)
                    cur.execute(
                        f"UPDATE crm_leads SET {set_sql} "
                        "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL "
                        "RETURNING *",
                        tuple([*cambios.values(), empresa_id, lead_id]),
                    )
                    res = _fmt_lead(cur.fetchone())
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def eliminar_lead(self, empresa_id: int, lead_id: int) -> None:
        if lead_id <= 0:
            raise err_validacion("lead_id debe ser un entero positivo")
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    now = utc_now()
                    cur.execute(
                        "UPDATE crm_leads SET deleted_at = %s, updated_at = %s "
                        "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL",
                        (now, now, empresa_id, lead_id),
                    )
                    if cur.rowcount == 0:
                        raise ERR_CRM_LEAD_NO_ENCONTRADO
                conn.commit()
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    # =====================================================================
    # Actividades
    # =====================================================================

    def crear_actividad(
        self,
        empresa_id: int,
        lead_id: int,
        usuario_id: int,
        *,
        tipo_actividad: str,
        asunto: str,
        fecha_actividad: str | None = None,
        fecha_vencimiento: str | None = None,
        estado: str | None = None,
        observaciones: str | None = None,
    ) -> dict[str, Any]:
        if lead_id <= 0:
            raise err_validacion("lead_id debe ser un entero positivo")
        tipo = (tipo_actividad or "").strip().upper()
        if tipo not in TIPOS_ACTIVIDAD:
            raise err_validacion(f"tipo_actividad inválido: {tipo_actividad!r}. Permitidos: {sorted(TIPOS_ACTIVIDAD)}")
        est = (estado or "PENDIENTE").strip().upper()
        if est not in ESTADOS_ACTIVIDAD:
            raise err_validacion(f"estado inválido: {estado!r}. Permitidos: {sorted(ESTADOS_ACTIVIDAD)}")
        asunto_clean = (asunto or "").strip()
        if not asunto_clean or len(asunto_clean) > 200:
            raise err_validacion("asunto es obligatorio (máx 200 caracteres)")

        f_act = parse_timestamp(fecha_actividad) if fecha_actividad and fecha_actividad.strip() else utc_now()
        f_venc = parse_timestamp(fecha_vencimiento) if fecha_vencimiento and fecha_vencimiento.strip() else None

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT id FROM crm_leads WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL LIMIT 1",
                        (empresa_id, lead_id),
                    )
                    if not cur.fetchone():
                        raise ERR_CRM_LEAD_NO_ENCONTRADO
                    if not self._usuario_en_empresa(cur, usuario_id, empresa_id):
                        raise ERR_CRM_USUARIO_OTRA_EMPRESA

                    cur.execute(
                        """
                        INSERT INTO crm_lead_actividades (
                            lead_id, usuario_id, tipo_actividad, fecha_actividad,
                            fecha_vencimiento, estado, asunto, observaciones
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING *
                        """,
                        (
                            lead_id,
                            usuario_id,
                            tipo,
                            f_act,
                            f_venc,
                            est,
                            asunto_clean,
                            trim_opt(observaciones),
                        ),
                    )
                    res = _fmt_actividad(cur.fetchone())
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def listar_actividades(
        self,
        empresa_id: int,
        *,
        sucursal_ids_scope: list[int] | None = None,
        lead_id: int = 0,
        usuario_id: int = 0,
        estado: str = "",
        tipo_actividad: str = "",
        solo_vencidas: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        page, page_size = normalizar_paginacion(page, page_size)
        est_clean = estado.strip().upper() if estado else ""
        if est_clean and est_clean not in ESTADOS_ACTIVIDAD:
            raise err_validacion(f"estado inválido: {estado!r}")
        tipo_clean = tipo_actividad.strip().upper() if tipo_actividad else ""
        if tipo_clean and tipo_clean not in TIPOS_ACTIVIDAD:
            raise err_validacion(f"tipo_actividad inválido: {tipo_actividad!r}")

        where = ["l.empresa_id = %s", "l.deleted_at IS NULL", "a.deleted_at IS NULL"]
        params: list[Any] = [empresa_id]
        if sucursal_ids_scope is not None:
            where.append("(l.sucursal_id IS NULL OR l.sucursal_id = ANY(%s))")
            params.append(list(sucursal_ids_scope))
        if lead_id > 0:
            where.append("a.lead_id = %s")
            params.append(lead_id)
        if usuario_id > 0:
            where.append("a.usuario_id = %s")
            params.append(usuario_id)
        if est_clean:
            where.append("a.estado = %s")
            params.append(est_clean)
        if tipo_clean:
            where.append("a.tipo_actividad = %s")
            params.append(tipo_clean)
        if solo_vencidas:
            where.append("a.estado = 'PENDIENTE' AND a.fecha_vencimiento IS NOT NULL AND a.fecha_vencimiento < %s")
            params.append(utc_now())

        where_sql = " AND ".join(where)
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT COUNT(*) AS total
                    FROM crm_lead_actividades a
                    JOIN crm_leads l ON l.id = a.lead_id
                    WHERE {where_sql}
                    """,
                    tuple(params),
                )
                total = int(cur.fetchone()["total"])

                offset = (page - 1) * page_size
                cur.execute(
                    f"""
                    SELECT a.*
                    FROM crm_lead_actividades a
                    JOIN crm_leads l ON l.id = a.lead_id
                    WHERE {where_sql}
                    ORDER BY a.fecha_actividad DESC, a.id DESC
                    LIMIT %s OFFSET %s
                    """,
                    tuple([*params, page_size, offset]),
                )
                rows = cur.fetchall()

        return {
            "data": [_fmt_actividad(r) for r in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    def obtener_actividad_sucursal(self, empresa_id: int, actividad_id: int) -> int | None:
        """Devuelve la sucursal del lead asociado a la actividad (para validar permisos)."""
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT l.sucursal_id
                    FROM crm_lead_actividades a
                    JOIN crm_leads l ON l.id = a.lead_id AND l.deleted_at IS NULL
                    WHERE l.empresa_id = %s AND a.id = %s AND a.deleted_at IS NULL
                    LIMIT 1
                    """,
                    (empresa_id, actividad_id),
                )
                row = cur.fetchone()
                if not row:
                    raise ERR_CRM_ACTIVIDAD_NO_ENCONTRADA
                return int(row["sucursal_id"]) if row["sucursal_id"] is not None else None

    def actualizar_actividad(
        self,
        empresa_id: int,
        actividad_id: int,
        *,
        tipo_actividad: str | None = None,
        fecha_actividad: str | None = None,
        fecha_vencimiento: str | None = None,
        estado: str | None = None,
        asunto: str | None = None,
        observaciones: str | None = None,
    ) -> dict[str, Any]:
        if actividad_id <= 0:
            raise err_validacion("actividad_id debe ser un entero positivo")
        cambios: dict[str, Any] = {"updated_at": utc_now()}
        if tipo_actividad is not None:
            t = tipo_actividad.strip().upper()
            if t not in TIPOS_ACTIVIDAD:
                raise err_validacion(f"tipo_actividad inválido: {tipo_actividad!r}")
            cambios["tipo_actividad"] = t
        if fecha_actividad is not None:
            cambios["fecha_actividad"] = parse_timestamp(fecha_actividad)
        if fecha_vencimiento is not None:
            cambios["fecha_vencimiento"] = (
                parse_timestamp(fecha_vencimiento) if fecha_vencimiento.strip() else None
            )
        if estado is not None:
            e = estado.strip().upper()
            if e not in ESTADOS_ACTIVIDAD:
                raise err_validacion(f"estado inválido: {estado!r}")
            cambios["estado"] = e
        if asunto is not None:
            a = asunto.strip()
            if not a or len(a) > 200:
                raise err_validacion("asunto debe tener entre 1 y 200 caracteres")
            cambios["asunto"] = a
        if observaciones is not None:
            cambios["observaciones"] = trim_opt(observaciones)

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT a.id
                        FROM crm_lead_actividades a
                        JOIN crm_leads l ON l.id = a.lead_id AND l.deleted_at IS NULL
                        WHERE l.empresa_id = %s AND a.id = %s AND a.deleted_at IS NULL
                        LIMIT 1
                        """,
                        (empresa_id, actividad_id),
                    )
                    if not cur.fetchone():
                        raise ERR_CRM_ACTIVIDAD_NO_ENCONTRADA

                    set_sql = ", ".join(f"{k} = %s" for k in cambios)
                    cur.execute(
                        f"UPDATE crm_lead_actividades SET {set_sql} WHERE id = %s RETURNING *",
                        tuple([*cambios.values(), actividad_id]),
                    )
                    res = _fmt_actividad(cur.fetchone())
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def eliminar_actividad(self, empresa_id: int, actividad_id: int) -> None:
        if actividad_id <= 0:
            raise err_validacion("actividad_id debe ser un entero positivo")
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    now = utc_now()
                    cur.execute(
                        """
                        UPDATE crm_lead_actividades a
                        SET deleted_at = %s, updated_at = %s
                        FROM crm_leads l
                        WHERE a.lead_id = l.id
                          AND l.empresa_id = %s
                          AND a.id = %s
                          AND a.deleted_at IS NULL
                        """,
                        (now, now, empresa_id, actividad_id),
                    )
                    if cur.rowcount == 0:
                        raise ERR_CRM_ACTIVIDAD_NO_ENCONTRADA
                conn.commit()
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    # =====================================================================
    # Intereses en productos
    # =====================================================================

    def listar_intereses(self, empresa_id: int, lead_id: int) -> list[dict[str, Any]]:
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM crm_leads WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL LIMIT 1",
                    (empresa_id, lead_id),
                )
                if not cur.fetchone():
                    raise ERR_CRM_LEAD_NO_ENCONTRADO
                cur.execute(
                    "SELECT * FROM crm_lead_interes_productos WHERE lead_id = %s ORDER BY id ASC",
                    (lead_id,),
                )
                return [_fmt_interes(r) for r in cur.fetchall()]

    def agregar_interes(
        self,
        empresa_id: int,
        lead_id: int,
        *,
        empresa_producto_id: int | None = None,
        categoria_id: int | None = None,
        cantidad_estimada: float = 1.0,
        notas: str | None = None,
    ) -> dict[str, Any]:
        notas_clean = trim_opt(notas)
        if empresa_producto_id is None and categoria_id is None and notas_clean is None:
            raise ERR_CRM_INTERES_SIN_REFERENCIA
        if cantidad_estimada <= 0:
            raise err_validacion("cantidad_estimada debe ser mayor a 0")
        if notas_clean is not None and len(notas_clean) > 255:
            raise err_validacion("notas no puede superar 255 caracteres")

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT id FROM crm_leads WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL LIMIT 1",
                        (empresa_id, lead_id),
                    )
                    if not cur.fetchone():
                        raise ERR_CRM_LEAD_NO_ENCONTRADO
                    cur.execute(
                        """
                        INSERT INTO crm_lead_interes_productos (
                            lead_id, empresa_producto_id, categoria_id, cantidad_estimada, notas
                        )
                        VALUES (%s, %s, %s, %s, %s)
                        RETURNING *
                        """,
                        (lead_id, empresa_producto_id, categoria_id, float(cantidad_estimada), notas_clean),
                    )
                    res = _fmt_interes(cur.fetchone())
                conn.commit()
                return res
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    def eliminar_interes(self, empresa_id: int, lead_id: int, interes_id: int) -> None:
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT id FROM crm_leads WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL LIMIT 1",
                        (empresa_id, lead_id),
                    )
                    if not cur.fetchone():
                        raise ERR_CRM_LEAD_NO_ENCONTRADO
                    cur.execute(
                        "DELETE FROM crm_lead_interes_productos WHERE id = %s AND lead_id = %s",
                        (interes_id, lead_id),
                    )
                    if cur.rowcount == 0:
                        raise ERR_CRM_INTERES_NO_ENCONTRADO
                conn.commit()
            except Exception as exc:
                conn.rollback()
                raise map_crm_db_error(exc) from exc

    @staticmethod
    def _usuario_en_empresa(cur: Any, usuario_id: int, empresa_id: int) -> bool:
        cur.execute(
            "SELECT COUNT(*) AS total FROM usuarios WHERE id = %s AND empresa_id = %s AND deleted_at IS NULL",
            (usuario_id, empresa_id),
        )
        return int(cur.fetchone()["total"]) > 0


def _fmt_lead(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "empresa_id": int(r["empresa_id"]),
        "sucursal_id": int(r["sucursal_id"]) if r.get("sucursal_id") is not None else None,
        "origen_id": int(r["origen_id"]),
        "estado_id": int(r["estado_id"]),
        "motivo_descarte_id": (
            int(r["motivo_descarte_id"]) if r.get("motivo_descarte_id") is not None else None
        ),
        "usuario_asignado_id": (
            int(r["usuario_asignado_id"]) if r.get("usuario_asignado_id") is not None else None
        ),
        "nombre": str(r["nombre"]),
        "apellido": str(r["apellido"]),
        "nombre_empresa": r.get("nombre_empresa"),
        "cargo": r.get("cargo"),
        "email": r.get("email"),
        "telefono": r.get("telefono"),
        "usuario_facebook": r.get("usuario_facebook"),
        "temperatura": str(r["temperatura"]),
        "score": int(r.get("score") or 0),
        "valor_estimado": to_float(r.get("valor_estimado")),
        "moneda_id": int(r["moneda_id"]) if r.get("moneda_id") is not None else None,
        "convertido": bool(r.get("convertido", False)),
        "convertido_tercero_empresa_rol_id": (
            int(r["convertido_tercero_empresa_rol_id"])
            if r.get("convertido_tercero_empresa_rol_id") is not None
            else None
        ),
        "fecha_conversion": format_iso(r.get("fecha_conversion")),
        "created_by": int(r["created_by"]),
        "created_at": format_iso(r.get("created_at")),
        "updated_at": format_iso(r.get("updated_at")),
    }


def _fmt_actividad(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "lead_id": int(r["lead_id"]),
        "usuario_id": int(r["usuario_id"]),
        "tipo_actividad": str(r["tipo_actividad"]),
        "fecha_actividad": format_iso(r.get("fecha_actividad")),
        "fecha_vencimiento": format_iso(r.get("fecha_vencimiento")),
        "estado": str(r["estado"]),
        "asunto": str(r["asunto"]),
        "observaciones": r.get("observaciones"),
        "created_at": format_iso(r.get("created_at")),
        "updated_at": format_iso(r.get("updated_at")),
    }


def _fmt_interes(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "lead_id": int(r["lead_id"]),
        "empresa_producto_id": (
            int(r["empresa_producto_id"]) if r.get("empresa_producto_id") is not None else None
        ),
        "categoria_id": int(r["categoria_id"]) if r.get("categoria_id") is not None else None,
        "cantidad_estimada": to_float(r.get("cantidad_estimada")),
        "notas": r.get("notas"),
        "created_at": format_iso(r.get("created_at")),
    }
