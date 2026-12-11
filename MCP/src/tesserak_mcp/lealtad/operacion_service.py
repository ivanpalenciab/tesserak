"""Servicio operativo de Lealtad: miembros, cuentas, transacciones, acumulación y redención."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from psycopg.errors import UniqueViolation

from tesserak_mcp.auth.claims import Claims
from tesserak_mcp.auth.service import DatabaseProvider
from tesserak_mcp.errors import (
    ERR_LEALTAD_ACUMULACION_NO_PERMITIDA,
    ERR_LEALTAD_CUENTA_DUPLICADA,
    ERR_LEALTAD_CUENTA_INACTIVA,
    ERR_LEALTAD_CUENTA_NO_ENCONTRADA,
    ERR_LEALTAD_EMPRESA_NO_ADHERIDA,
    ERR_LEALTAD_PAIS_INVALIDO,
    ERR_LEALTAD_PLAN_NO_DISPONIBLE,
    ERR_LEALTAD_PROGRAMA_NO_ENCONTRADO,
    ERR_LEALTAD_SIN_REGLA_APLICABLE,
    ERR_MIEMBRO_LEALTAD_NO_ENCONTRADO,
    ERR_REDENCION_NO_PERMITIDA,
    ERR_SALDO_PUNTOS_INSUFICIENTE,
    ERR_TERCERO_NO_ENCONTRADO,
    err_validacion,
)
from tesserak_mcp.lealtad.programas_service import ESTADO_ACTIVO, _empresa_display, _fmt_ts, _trim_opt
from tesserak_mcp.ventas.hooks import CONSUMIDOR_FINAL_NUMERO_ID, calcular_puntos_por_reglas
from tesserak_mcp.ventas.models import round4

TIPOS_DOC_VALIDOS = frozenset({"NIT", "CC", "CE", "PASAPORTE", "RUT", "DNI", "OTRO"})
ESTADOS_CUENTA_VALIDOS = frozenset({"ACTIVA", "BLOQUEADA", "CERRADA"})


def _to_miembro_resp(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "pais_id": int(row["pais_id"]),
        "pais_nombre": str(row.get("pais_nombre") or ""),
        "pais_iso": str(row.get("pais_iso") or ""),
        "tipo_identificacion": str(row["tipo_identificacion"]),
        "numero_identificacion": str(row["numero_identificacion"]),
        "nombre_completo": str(row["nombre_completo"]),
        "email": row.get("email"),
        "telefono": row.get("telefono"),
        "created_at": _fmt_ts(row.get("created_at")),
        "updated_at": _fmt_ts(row.get("updated_at")),
    }


def _to_cuenta_resp(row: dict[str, Any]) -> dict[str, Any]:
    saldo = int(row["saldo_puntos"])
    vpr = float(row.get("valor_punto_redencion") or 0.0)
    return {
        "id": int(row["id"]),
        "programa_id": int(row["programa_id"]),
        "programa_codigo": str(row.get("programa_codigo") or ""),
        "programa_nombre": str(row.get("programa_nombre") or ""),
        "programa_alcance": str(row.get("programa_alcance") or ""),
        "valor_punto_redencion": vpr,
        "moneda_codigo": str(row.get("moneda_codigo") or "").strip(),
        "moneda_simbolo": str(row.get("moneda_simbolo") or ""),
        "valor_estimado_saldo": round(saldo * vpr, 2),
        "miembro_id": int(row["miembro_id"]),
        "miembro_nombre": str(row.get("miembro_nombre") or ""),
        "miembro_tipo_doc": str(row.get("miembro_tipo_doc") or ""),
        "miembro_num_doc": str(row.get("miembro_num_doc") or ""),
        "miembro_pais_iso": str(row.get("miembro_pais_iso") or ""),
        "miembro_email": row.get("miembro_email"),
        "miembro_telefono": row.get("miembro_telefono"),
        "saldo_puntos": saldo,
        "estado": str(row["estado"]),
        "created_at": _fmt_ts(row.get("created_at")),
        "updated_at": _fmt_ts(row.get("updated_at")),
    }


def _to_tx_resp(row: dict[str, Any]) -> dict[str, Any]:
    created_by_nom = f"{row.get('usuario_nombres') or ''} {row.get('usuario_apellidos') or ''}".strip()
    if not created_by_nom:
        created_by_nom = str(row.get("usuario_username") or "")
    return {
        "id": int(row["id"]),
        "cuenta_id": int(row["cuenta_id"]),
        "programa_id": int(row["programa_id"]),
        "empresa_id": int(row["empresa_id"]),
        "empresa_nombre": _empresa_display(row),
        "sucursal_id": int(row["sucursal_id"]) if row.get("sucursal_id") is not None else None,
        "venta_id": int(row["venta_id"]) if row.get("venta_id") is not None else None,
        "regla_id": int(row["regla_id"]) if row.get("regla_id") is not None else None,
        "regla_nombre": str(row.get("regla_nombre") or ""),
        "tipo_transaccion": str(row["tipo_transaccion"]),
        "puntos": int(row["puntos"]),
        "saldo_posterior": int(row["saldo_posterior"]),
        "fecha_vencimiento": _fmt_ts(row.get("fecha_vencimiento")),
        "observaciones": row.get("observaciones"),
        "created_by": int(row["created_by"]),
        "created_by_nombre": created_by_nom,
        "created_at": _fmt_ts(row.get("created_at")),
    }


class OperacionLealtadService:
    """Operaciones de miembros, cuentas, transacciones, acumulación y redención de puntos."""

    def __init__(self, db: DatabaseProvider) -> None:
        self._db = db

    # =====================================================================
    # Helpers internos
    # =====================================================================

    def _find_programa_activo_y_adherido(
        self, cur: Any, empresa_id: int, programa_id: int
    ) -> dict[str, Any]:
        cur.execute(
            """
            SELECT id, codigo, nombre, estado, valor_punto_redencion,
                   dias_vencimiento, moneda_referencia_id
            FROM lealtad_programas
            WHERE id = %s AND deleted_at IS NULL
            """,
            (programa_id,),
        )
        p = cur.fetchone()
        if not p:
            raise ERR_LEALTAD_PROGRAMA_NO_ENCONTRADO
        if str(p["estado"]) != ESTADO_ACTIVO:
            raise ERR_LEALTAD_PLAN_NO_DISPONIBLE

        cur.execute(
            """
            SELECT COUNT(*) AS total
            FROM lealtad_programa_empresas
            WHERE empresa_id = %s AND programa_id = %s AND activo = TRUE
            """,
            (empresa_id, programa_id),
        )
        if int(cur.fetchone()["total"]) == 0:
            raise ERR_LEALTAD_EMPRESA_NO_ADHERIDA
        return p

    def _find_cuenta_full(self, cur: Any, cuenta_id: int) -> dict[str, Any]:
        cur.execute(
            """
            SELECT lc.id, lc.programa_id, lc.miembro_id, lc.saldo_puntos,
                   lc.estado, lc.created_at, lc.updated_at,
                   lp.codigo AS programa_codigo, lp.nombre AS programa_nombre,
                   lp.alcance AS programa_alcance, lp.valor_punto_redencion,
                   m.codigo_iso AS moneda_codigo, m.simbolo AS moneda_simbolo,
                   lm.nombre_completo AS miembro_nombre,
                   lm.tipo_identificacion AS miembro_tipo_doc,
                   lm.numero_identificacion AS miembro_num_doc,
                   lm.email AS miembro_email, lm.telefono AS miembro_telefono,
                   pa.iso_alpha_2 AS miembro_pais_iso
            FROM lealtad_cuentas lc
            LEFT JOIN lealtad_programas lp ON lp.id = lc.programa_id
            LEFT JOIN monedas m ON m.id = lp.moneda_referencia_id
            LEFT JOIN lealtad_miembros lm ON lm.id = lc.miembro_id
            LEFT JOIN paises pa ON pa.id = lm.pais_id
            WHERE lc.id = %s
            """,
            (cuenta_id,),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_LEALTAD_CUENTA_NO_ENCONTRADA
        return _to_cuenta_resp(row)

    def _find_cuenta_para_empresa(self, cur: Any, empresa_id: int, cuenta_id: int) -> dict[str, Any]:
        cur.execute(
            """
            SELECT lc.id
            FROM lealtad_cuentas lc
            JOIN lealtad_programa_empresas lpe
              ON lpe.programa_id = lc.programa_id
             AND lpe.empresa_id = %s
             AND lpe.activo = TRUE
            WHERE lc.id = %s
            LIMIT 1
            """,
            (empresa_id, cuenta_id),
        )
        if not cur.fetchone():
            raise ERR_LEALTAD_CUENTA_NO_ENCONTRADA
        return self._find_cuenta_full(cur, cuenta_id)

    def _get_default_pais_id(self, cur: Any) -> int:
        cur.execute(
            """
            SELECT id FROM paises
            ORDER BY CASE WHEN iso_alpha_2 = 'CO' THEN 0 ELSE 1 END, id ASC
            LIMIT 1
            """
        )
        row = cur.fetchone()
        if not row:
            raise ERR_LEALTAD_PAIS_INVALIDO
        return int(row["id"])

    def _upsert_miembro_y_abrir_cuenta(
        self,
        cur: Any,
        *,
        pais_id: int,
        tipo_doc: str,
        num_doc: str,
        nombre_completo: str,
        email: str | None,
        telefono: str | None,
        programa_id: int,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        td = tipo_doc.strip().upper()
        nd = num_doc.strip()
        nom = nombre_completo.strip()

        cur.execute(
            """
            SELECT id
            FROM lealtad_miembros
            WHERE pais_id = %s
              AND upper(tipo_identificacion) = %s
              AND lower(trim(numero_identificacion)) = %s
            LIMIT 1
            """,
            (pais_id, td, nd.lower()),
        )
        m_row = cur.fetchone()
        if m_row:
            miembro_id = int(m_row["id"])
        else:
            cur.execute(
                """
                INSERT INTO lealtad_miembros
                    (pais_id, tipo_identificacion, numero_identificacion,
                     nombre_completo, email, telefono, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (pais_id, td, nd, nom, email, telefono, now, now),
            )
            miembro_id = int(cur.fetchone()["id"])

        cur.execute(
            """
            INSERT INTO lealtad_cuentas
                (programa_id, miembro_id, saldo_puntos, estado, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (programa_id, miembro_id) DO NOTHING
            """,
            (programa_id, miembro_id, 0, "ACTIVA", now, now),
        )
        cur.execute(
            """
            SELECT id FROM lealtad_cuentas
            WHERE programa_id = %s AND miembro_id = %s
            LIMIT 1
            """,
            (programa_id, miembro_id),
        )
        cuenta_id = int(cur.fetchone()["id"])
        return self._find_cuenta_full(cur, cuenta_id)

    # =====================================================================
    # Consultas de operación y ventas
    # =====================================================================

    def listar_paises(self) -> list[dict[str, Any]]:
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, nombre, iso_alpha_2
                    FROM paises
                    ORDER BY CASE WHEN iso_alpha_2 = 'CO' THEN 0 ELSE 1 END, nombre ASC
                    """
                )
                return [
                    {
                        "id": int(r["id"]),
                        "nombre": str(r["nombre"]),
                        "iso_alpha_2": str(r["iso_alpha_2"]),
                    }
                    for r in cur.fetchall()
                ]

    def listar_programas_operacion(self, empresa_id: int) -> list[dict[str, Any]]:
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT lp.id, lp.codigo, lp.nombre, lp.alcance, lp.estado,
                           lp.valor_punto_redencion,
                           m.codigo_iso AS moneda_codigo, m.simbolo AS moneda_simbolo,
                           lpe.es_programa_principal, lpe.permite_acumular, lpe.permite_redimir
                    FROM lealtad_programa_empresas lpe
                    JOIN lealtad_programas lp ON lp.id = lpe.programa_id AND lp.deleted_at IS NULL
                    JOIN monedas m ON m.id = lp.moneda_referencia_id
                    WHERE lpe.empresa_id = %s AND lpe.activo = TRUE
                    ORDER BY lpe.es_programa_principal DESC, lp.es_sistema DESC, lp.nombre ASC
                    """,
                    (empresa_id,),
                )
                return [
                    {
                        "id": int(r["id"]),
                        "codigo": str(r["codigo"]),
                        "nombre": str(r["nombre"]),
                        "alcance": str(r["alcance"]),
                        "estado": str(r["estado"]),
                        "valor_punto_redencion": float(r["valor_punto_redencion"]),
                        "moneda_codigo": str(r["moneda_codigo"]).strip(),
                        "moneda_simbolo": str(r["moneda_simbolo"]),
                        "es_programa_principal": bool(r["es_programa_principal"]),
                        "permite_acumular": bool(r["permite_acumular"]),
                        "permite_redimir": bool(r["permite_redimir"]),
                    }
                    for r in cur.fetchall()
                ]

    def consultar_cuenta_por_cliente(self, empresa_id: int, tercero_id: int) -> dict[str, Any]:
        if tercero_id <= 0:
            raise err_validacion("tercero_id debe ser un entero positivo")
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, pais_id, tipo_identificacion, numero_identificacion
                    FROM tercero_maestro
                    WHERE id = %s AND empresa_id = %s AND deleted_at IS NULL
                    LIMIT 1
                    """,
                    (tercero_id, empresa_id),
                )
                ter = cur.fetchone()
                if not ter:
                    return {"tiene_cuenta": False}
                if str(ter["numero_identificacion"]).strip() == CONSUMIDOR_FINAL_NUMERO_ID:
                    return {"tiene_cuenta": False}

                pais_id = int(ter["pais_id"]) if ter.get("pais_id") else None
                if not pais_id:
                    try:
                        pais_id = self._get_default_pais_id(cur)
                    except Exception:
                        return {"tiene_cuenta": False}

                cur.execute(
                    """
                    SELECT id
                    FROM lealtad_miembros
                    WHERE pais_id = %s
                      AND upper(tipo_identificacion) = %s
                      AND lower(trim(numero_identificacion)) = %s
                    LIMIT 1
                    """,
                    (
                        pais_id,
                        str(ter["tipo_identificacion"]).strip().upper(),
                        str(ter["numero_identificacion"]).strip().lower(),
                    ),
                )
                miembro = cur.fetchone()
                if not miembro:
                    return {"tiene_cuenta": False}

                cur.execute(
                    """
                    SELECT lc.id AS cuenta_id, lp.id AS programa_id,
                           lp.codigo AS programa_codigo, lp.nombre AS programa_nombre,
                           lc.saldo_puntos, lp.valor_punto_redencion,
                           m.codigo_iso AS moneda_codigo, m.simbolo AS moneda_simbolo,
                           lpe.permite_acumular, lpe.permite_redimir
                    FROM lealtad_cuentas lc
                    JOIN lealtad_programa_empresas lpe
                      ON lpe.programa_id = lc.programa_id
                     AND lpe.empresa_id = %s
                     AND lpe.activo = TRUE
                    JOIN lealtad_programas lp
                      ON lp.id = lc.programa_id
                     AND lp.estado = %s
                     AND lp.deleted_at IS NULL
                    JOIN monedas m ON m.id = lp.moneda_referencia_id
                    WHERE lc.miembro_id = %s AND lc.estado = %s
                    ORDER BY lpe.es_programa_principal DESC, lp.es_sistema DESC, lc.id ASC
                    LIMIT 1
                    """,
                    (empresa_id, ESTADO_ACTIVO, int(miembro["id"]), "ACTIVA"),
                )
                found = cur.fetchone()
                if not found:
                    return {"tiene_cuenta": False}
                saldo = int(found["saldo_puntos"])
                vpr = float(found["valor_punto_redencion"])
                return {
                    "tiene_cuenta": True,
                    "cuenta_id": int(found["cuenta_id"]),
                    "programa_id": int(found["programa_id"]),
                    "programa_codigo": str(found["programa_codigo"]),
                    "programa_nombre": str(found["programa_nombre"]),
                    "saldo_puntos": saldo,
                    "valor_punto_redencion": vpr,
                    "valor_maximo_descuento": round(saldo * vpr, 2),
                    "moneda_codigo": str(found["moneda_codigo"]).strip(),
                    "moneda_simbolo": str(found["moneda_simbolo"]),
                    "permite_acumular": bool(found["permite_acumular"]),
                    "permite_redimir": bool(found["permite_redimir"]),
                }

    def listar_clientes_disponibles(self, empresa_id: int, search: str = "") -> list[dict[str, Any]]:
        conds = ["tm.empresa_id = %s", "tm.activo = TRUE", "tm.deleted_at IS NULL"]
        params: list[Any] = [empresa_id]
        if search.strip():
            like = f"%{search.strip().lower()}%"
            conds.append(
                "(lower(tm.razon_social) LIKE %s OR lower(tm.numero_identificacion) LIKE %s "
                "OR lower(COALESCE(tm.email, '')) LIKE %s)"
            )
            params.extend([like, like, like])
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT tm.id, tm.pais_id, tm.tipo_identificacion,
                           tm.numero_identificacion, tm.razon_social,
                           tm.email, tm.telefono
                    FROM tercero_maestro tm
                    JOIN tercero_empresa_roles ter ON ter.tercero_id = tm.id
                    JOIN roles_tercero rt
                      ON rt.id = ter.rol_id AND upper(rt.codigo) = 'CLIENTE' AND rt.deleted_at IS NULL
                    WHERE {' AND '.join(conds)}
                    ORDER BY tm.razon_social ASC
                    LIMIT 50
                    """,
                    tuple(params),
                )
                return [
                    {
                        "id": int(r["id"]),
                        "pais_id": int(r["pais_id"]) if r.get("pais_id") is not None else None,
                        "tipo_identificacion": str(r["tipo_identificacion"]),
                        "numero_identificacion": str(r["numero_identificacion"]),
                        "razon_social": str(r["razon_social"]),
                        "email": r.get("email"),
                        "telefono": r.get("telefono"),
                    }
                    for r in cur.fetchall()
                ]

    # =====================================================================
    # Miembros y Cuentas
    # =====================================================================

    def buscar_miembro_por_documento(
        self, pais_id: int, tipo_identificacion: str, numero_identificacion: str
    ) -> dict[str, Any]:
        if pais_id <= 0:
            raise err_validacion("pais_id debe ser positivo")
        td = tipo_identificacion.strip().upper()
        nd = numero_identificacion.strip()
        if not td or not nd:
            raise err_validacion("tipo_identificacion y numero_identificacion son obligatorios")

        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT lm.id, lm.pais_id, lm.tipo_identificacion,
                           lm.numero_identificacion, lm.nombre_completo,
                           lm.email, lm.telefono, lm.created_at, lm.updated_at,
                           pa.nombre AS pais_nombre, pa.iso_alpha_2 AS pais_iso
                    FROM lealtad_miembros lm
                    LEFT JOIN paises pa ON pa.id = lm.pais_id
                    WHERE lm.pais_id = %s
                      AND upper(lm.tipo_identificacion) = %s
                      AND lower(trim(lm.numero_identificacion)) = %s
                    LIMIT 1
                    """,
                    (pais_id, td, nd.lower()),
                )
                row = cur.fetchone()
                if not row:
                    raise ERR_MIEMBRO_LEALTAD_NO_ENCONTRADO
                return _to_miembro_resp(row)

    def registrar_miembro_y_abrir_cuenta(
        self,
        empresa_id: int,
        *,
        pais_id: int,
        tipo_identificacion: str,
        numero_identificacion: str,
        nombre_completo: str,
        programa_id: int,
        email: str | None = None,
        telefono: str | None = None,
    ) -> dict[str, Any]:
        td = tipo_identificacion.strip().upper()
        nd = numero_identificacion.strip()
        nom = nombre_completo.strip()
        if td not in TIPOS_DOC_VALIDOS:
            raise err_validacion(
                f"tipo_identificacion inválido; permitidos: {', '.join(sorted(TIPOS_DOC_VALIDOS))}"
            )
        if len(nd) < 2 or len(nd) > 50:
            raise err_validacion("numero_identificacion debe tener entre 2 y 50 caracteres")
        if len(nom) < 2 or len(nom) > 200:
            raise err_validacion("nombre_completo debe tener entre 2 y 200 caracteres")

        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    self._find_programa_activo_y_adherido(cur, empresa_id, programa_id)
                    cur.execute("SELECT COUNT(*) AS total FROM paises WHERE id = %s", (pais_id,))
                    if int(cur.fetchone()["total"]) == 0:
                        raise ERR_LEALTAD_PAIS_INVALIDO
                    return self._upsert_miembro_y_abrir_cuenta(
                        cur,
                        pais_id=pais_id,
                        tipo_doc=td,
                        num_doc=nd,
                        nombre_completo=nom,
                        email=_trim_opt(email),
                        telefono=_trim_opt(telefono),
                        programa_id=programa_id,
                    )

    def inscribir_desde_tercero(
        self,
        empresa_id: int,
        *,
        tercero_id: int,
        programa_id: int,
        pais_id: int | None = None,
    ) -> dict[str, Any]:
        if tercero_id <= 0 or programa_id <= 0:
            raise err_validacion("tercero_id y programa_id deben ser enteros positivos")
        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    self._find_programa_activo_y_adherido(cur, empresa_id, programa_id)
                    cur.execute(
                        """
                        SELECT id, pais_id, tipo_identificacion, numero_identificacion,
                               razon_social, email, telefono
                        FROM tercero_maestro
                        WHERE id = %s AND empresa_id = %s AND deleted_at IS NULL
                        LIMIT 1
                        """,
                        (tercero_id, empresa_id),
                    )
                    ter = cur.fetchone()
                    if not ter:
                        raise ERR_TERCERO_NO_ENCONTRADO

                    if pais_id is not None and pais_id > 0:
                        resolved_pais = pais_id
                    elif ter.get("pais_id"):
                        resolved_pais = int(ter["pais_id"])
                    else:
                        resolved_pais = self._get_default_pais_id(cur)

                    return self._upsert_miembro_y_abrir_cuenta(
                        cur,
                        pais_id=resolved_pais,
                        tipo_doc=str(ter["tipo_identificacion"]),
                        num_doc=str(ter["numero_identificacion"]),
                        nombre_completo=str(ter["razon_social"]),
                        email=ter.get("email"),
                        telefono=ter.get("telefono"),
                        programa_id=programa_id,
                    )

    def actualizar_miembro(
        self,
        miembro_id: int,
        *,
        nombre_completo: str | None = None,
        email: str | None = None,
        telefono: str | None = None,
    ) -> dict[str, Any]:
        if miembro_id <= 0:
            raise err_validacion("miembro_id debe ser un entero positivo")
        now = datetime.now(timezone.utc)
        sets = ["updated_at = %s"]
        params: list[Any] = [now]
        if nombre_completo is not None and nombre_completo.strip():
            sets.append("nombre_completo = %s")
            params.append(nombre_completo.strip())
        if email is not None:
            sets.append("email = %s")
            params.append(_trim_opt(email))
        if telefono is not None:
            sets.append("telefono = %s")
            params.append(_trim_opt(telefono))

        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    params.append(miembro_id)
                    cur.execute(
                        f"UPDATE lealtad_miembros SET {', '.join(sets)} WHERE id = %s",
                        tuple(params),
                    )
                    if cur.rowcount == 0:
                        raise ERR_MIEMBRO_LEALTAD_NO_ENCONTRADO
                    cur.execute(
                        """
                        SELECT lm.id, lm.pais_id, lm.tipo_identificacion,
                               lm.numero_identificacion, lm.nombre_completo,
                               lm.email, lm.telefono, lm.created_at, lm.updated_at,
                               pa.nombre AS pais_nombre, pa.iso_alpha_2 AS pais_iso
                        FROM lealtad_miembros lm
                        LEFT JOIN paises pa ON pa.id = lm.pais_id
                        WHERE lm.id = %s
                        """,
                        (miembro_id,),
                    )
                    return _to_miembro_resp(cur.fetchone())

    def listar_cuentas(
        self,
        empresa_id: int,
        *,
        programa_id: int = 0,
        estado: str = "",
        search: str = "",
    ) -> list[dict[str, Any]]:
        conds = ["lpe.empresa_id = %s", "lpe.activo = TRUE"]
        params: list[Any] = [empresa_id]
        if programa_id > 0:
            conds.append("lc.programa_id = %s")
            params.append(programa_id)
        if estado.strip():
            est = estado.strip().upper()
            if est not in ESTADOS_CUENTA_VALIDOS:
                raise err_validacion("estado de cuenta inválido")
            conds.append("lc.estado = %s")
            params.append(est)
        if search.strip():
            like = f"%{search.strip().lower()}%"
            conds.append(
                "(lower(lm.nombre_completo) LIKE %s OR lower(lm.numero_identificacion) LIKE %s "
                "OR lower(COALESCE(lm.email, '')) LIKE %s)"
            )
            params.extend([like, like, like])

        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT lc.id, lc.programa_id, lc.miembro_id, lc.saldo_puntos,
                           lc.estado, lc.created_at, lc.updated_at,
                           lp.codigo AS programa_codigo, lp.nombre AS programa_nombre,
                           lp.alcance AS programa_alcance, lp.valor_punto_redencion,
                           m.codigo_iso AS moneda_codigo, m.simbolo AS moneda_simbolo,
                           lm.nombre_completo AS miembro_nombre,
                           lm.tipo_identificacion AS miembro_tipo_doc,
                           lm.numero_identificacion AS miembro_num_doc,
                           lm.email AS miembro_email, lm.telefono AS miembro_telefono,
                           pa.iso_alpha_2 AS miembro_pais_iso
                    FROM lealtad_cuentas lc
                    JOIN lealtad_programa_empresas lpe ON lpe.programa_id = lc.programa_id
                    JOIN lealtad_miembros lm ON lm.id = lc.miembro_id
                    LEFT JOIN lealtad_programas lp ON lp.id = lc.programa_id
                    LEFT JOIN monedas m ON m.id = lp.moneda_referencia_id
                    LEFT JOIN paises pa ON pa.id = lm.pais_id
                    WHERE {' AND '.join(conds)}
                    ORDER BY lc.updated_at DESC, lc.id DESC
                    """,
                    tuple(params),
                )
                return [_to_cuenta_resp(r) for r in cur.fetchall()]

    def abrir_cuenta(self, empresa_id: int, *, programa_id: int, miembro_id: int) -> dict[str, Any]:
        if programa_id <= 0 or miembro_id <= 0:
            raise err_validacion("programa_id y miembro_id deben ser positivos")
        now = datetime.now(timezone.utc)
        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        self._find_programa_activo_y_adherido(cur, empresa_id, programa_id)
                        cur.execute("SELECT id FROM lealtad_miembros WHERE id = %s", (miembro_id,))
                        if not cur.fetchone():
                            raise ERR_MIEMBRO_LEALTAD_NO_ENCONTRADO
                        cur.execute(
                            """
                            INSERT INTO lealtad_cuentas
                                (programa_id, miembro_id, saldo_puntos, estado, created_at, updated_at)
                            VALUES (%s, %s, %s, %s, %s, %s)
                            RETURNING id
                            """,
                            (programa_id, miembro_id, 0, "ACTIVA", now, now),
                        )
                        new_id = int(cur.fetchone()["id"])
                        return self._find_cuenta_full(cur, new_id)
        except UniqueViolation as exc:
            raise ERR_LEALTAD_CUENTA_DUPLICADA from exc

    def actualizar_estado_cuenta(
        self, empresa_id: int, cuenta_id: int, estado: str
    ) -> dict[str, Any]:
        est = estado.strip().upper()
        if est not in ESTADOS_CUENTA_VALIDOS:
            raise err_validacion(
                f"estado inválido; permitidos: {', '.join(sorted(ESTADOS_CUENTA_VALIDOS))}"
            )
        now = datetime.now(timezone.utc)
        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    self._find_cuenta_para_empresa(cur, empresa_id, cuenta_id)
                    cur.execute(
                        "UPDATE lealtad_cuentas SET estado = %s, updated_at = %s WHERE id = %s",
                        (est, now, cuenta_id),
                    )
                    return self._find_cuenta_full(cur, cuenta_id)

    # =====================================================================
    # Transacciones, Acumulación/Ajuste y Redención
    # =====================================================================

    def listar_transacciones_cuenta(self, empresa_id: int, cuenta_id: int) -> list[dict[str, Any]]:
        if cuenta_id <= 0:
            raise err_validacion("cuenta_id debe ser un entero positivo")
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                self._find_cuenta_para_empresa(cur, empresa_id, cuenta_id)
                cur.execute(
                    """
                    SELECT lt.id, lt.cuenta_id, lt.programa_id, lt.empresa_id,
                           lt.sucursal_id, lt.venta_id, lt.regla_id,
                           lt.tipo_transaccion, lt.puntos, lt.saldo_posterior,
                           lt.fecha_vencimiento, lt.observaciones,
                           lt.created_by, lt.created_at,
                           e.razon_social AS empresa_razon_social, e.nombre_legal AS empresa_nombre_legal,
                           r.nombre AS regla_nombre,
                           u.nombres AS usuario_nombres, u.apellidos AS usuario_apellidos,
                           u.nombre_usuario AS usuario_username
                    FROM lealtad_transacciones lt
                    LEFT JOIN empresas e ON e.id = lt.empresa_id
                    LEFT JOIN lealtad_reglas r ON r.id = lt.regla_id
                    LEFT JOIN usuarios u ON u.id = lt.created_by
                    WHERE lt.cuenta_id = %s
                    ORDER BY lt.created_at DESC, lt.id DESC
                    LIMIT 100
                    """,
                    (cuenta_id,),
                )
                return [_to_tx_resp(r) for r in cur.fetchall()]

    def acumular_o_ajustar_puntos(
        self,
        claims: Claims,
        cuenta_id: int,
        *,
        monto_compra: float | None = None,
        puntos: int | None = None,
        observaciones: str | None = None,
    ) -> dict[str, Any]:
        if monto_compra is None and (puntos is None or puntos == 0):
            raise err_validacion("debe indicar monto_compra o una cantidad de puntos distinta de cero")
        if monto_compra is not None and monto_compra <= 0:
            raise err_validacion("monto_compra debe ser mayor que 0")

        now = datetime.now(timezone.utc)
        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT id, programa_id, saldo_puntos, estado FROM lealtad_cuentas WHERE id = %s FOR UPDATE",
                        (cuenta_id,),
                    )
                    cta = cur.fetchone()
                    if not cta:
                        raise ERR_LEALTAD_CUENTA_NO_ENCONTRADA

                    programa_id = int(cta["programa_id"])
                    cur.execute(
                        """
                        SELECT permite_acumular, permite_redimir
                        FROM lealtad_programa_empresas
                        WHERE programa_id = %s AND empresa_id = %s AND activo = TRUE
                        LIMIT 1
                        """,
                        (programa_id, claims.empresa_id),
                    )
                    adh = cur.fetchone()
                    if not adh:
                        raise ERR_LEALTAD_CUENTA_NO_ENCONTRADA
                    if not bool(adh["permite_acumular"]):
                        raise ERR_LEALTAD_ACUMULACION_NO_PERMITIDA
                    if str(cta["estado"]) != "ACTIVA":
                        raise ERR_LEALTAD_CUENTA_INACTIVA

                    cur.execute(
                        """
                        SELECT id, dias_vencimiento, moneda_referencia_id, valor_punto_redencion
                        FROM lealtad_programas
                        WHERE id = %s AND deleted_at IS NULL
                        """,
                        (programa_id,),
                    )
                    prog = cur.fetchone()
                    if not prog:
                        raise ERR_LEALTAD_PROGRAMA_NO_ENCONTRADO

                    obs = _trim_opt(observaciones)
                    regla_id: int | None = None
                    if monto_compra is not None:
                        cur.execute(
                            """
                            SELECT id, empresa_id, tipo_regla, puntos_por_monto, monto_base,
                                   compra_minima, fecha_inicio, fecha_fin, activo, deleted_at
                            FROM lealtad_reglas
                            WHERE programa_id = %s AND activo = TRUE AND deleted_at IS NULL
                              AND (empresa_id IS NULL OR empresa_id = %s)
                            ORDER BY prioridad ASC, id ASC
                            """,
                            (programa_id, claims.empresa_id),
                        )
                        reglas = cur.fetchall()
                        pts_calc, regla_id = calcular_puntos_por_reglas(monto_compra, reglas, now)
                        if pts_calc <= 0:
                            raise ERR_LEALTAD_SIN_REGLA_APLICABLE
                        pts_delta = int(pts_calc)
                        tipo_tx = "ACUMULACION"
                        if obs is None:
                            obs = f"Acumulación por compra de {monto_compra:.2f}"
                    else:
                        pts_delta = int(puntos or 0)
                        tipo_tx = "AJUSTE_POSITIVO" if pts_delta > 0 else "AJUSTE_NEGATIVO"

                    nuevo_saldo = int(cta["saldo_puntos"]) + pts_delta
                    if nuevo_saldo < 0:
                        raise ERR_SALDO_PUNTOS_INSUFICIENTE

                    cur.execute(
                        "UPDATE lealtad_cuentas SET saldo_puntos = %s, updated_at = %s WHERE id = %s",
                        (nuevo_saldo, now, cuenta_id),
                    )
                    fecha_venc = None
                    if pts_delta > 0 and prog.get("dias_vencimiento") and int(prog["dias_vencimiento"]) > 0:
                        fecha_venc = now + timedelta(days=int(prog["dias_vencimiento"]))

                    suc_id = claims.sucursal_id if claims.sucursal_id > 0 else None
                    cur.execute(
                        """
                        INSERT INTO lealtad_transacciones
                            (cuenta_id, programa_id, empresa_id, sucursal_id, venta_id,
                             regla_id, tipo_transaccion, puntos, saldo_posterior,
                             fecha_vencimiento, observaciones, created_by, created_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id
                        """,
                        (
                            cuenta_id,
                            programa_id,
                            claims.empresa_id,
                            suc_id,
                            None,
                            regla_id,
                            tipo_tx,
                            pts_delta,
                            nuevo_saldo,
                            fecha_venc,
                            obs,
                            claims.sub,
                            now,
                        ),
                    )
                    tx_id = int(cur.fetchone()["id"])
                    cur.execute(
                        """
                        SELECT lt.id, lt.cuenta_id, lt.programa_id, lt.empresa_id,
                               lt.sucursal_id, lt.venta_id, lt.regla_id,
                               lt.tipo_transaccion, lt.puntos, lt.saldo_posterior,
                               lt.fecha_vencimiento, lt.observaciones,
                               lt.created_by, lt.created_at,
                               e.razon_social AS empresa_razon_social, e.nombre_legal AS empresa_nombre_legal,
                               r.nombre AS regla_nombre,
                               u.nombres AS usuario_nombres, u.apellidos AS usuario_apellidos,
                               u.nombre_usuario AS usuario_username
                        FROM lealtad_transacciones lt
                        LEFT JOIN empresas e ON e.id = lt.empresa_id
                        LEFT JOIN lealtad_reglas r ON r.id = lt.regla_id
                        LEFT JOIN usuarios u ON u.id = lt.created_by
                        WHERE lt.id = %s
                        """,
                        (tx_id,),
                    )
                    return _to_tx_resp(cur.fetchone())

    def redimir_puntos(
        self,
        claims: Claims,
        cuenta_id: int,
        *,
        puntos_redimidos: int,
        venta_id: int | None = None,
        observaciones: str | None = None,
    ) -> dict[str, Any]:
        if puntos_redimidos <= 0:
            raise err_validacion("puntos_redimidos debe ser mayor que 0")
        now = datetime.now(timezone.utc)
        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT id, programa_id, saldo_puntos, estado FROM lealtad_cuentas WHERE id = %s FOR UPDATE",
                        (cuenta_id,),
                    )
                    cta = cur.fetchone()
                    if not cta:
                        raise ERR_LEALTAD_CUENTA_NO_ENCONTRADA

                    programa_id = int(cta["programa_id"])
                    cur.execute(
                        """
                        SELECT permite_redimir
                        FROM lealtad_programa_empresas
                        WHERE programa_id = %s AND empresa_id = %s AND activo = TRUE
                        LIMIT 1
                        """,
                        (programa_id, claims.empresa_id),
                    )
                    adh = cur.fetchone()
                    if not adh:
                        raise ERR_LEALTAD_CUENTA_NO_ENCONTRADA
                    if not bool(adh["permite_redimir"]):
                        raise ERR_REDENCION_NO_PERMITIDA
                    if str(cta["estado"]) != "ACTIVA":
                        raise ERR_LEALTAD_CUENTA_INACTIVA
                    if int(cta["saldo_puntos"]) < puntos_redimidos:
                        raise ERR_SALDO_PUNTOS_INSUFICIENTE

                    cur.execute(
                        """
                        SELECT lp.id, lp.valor_punto_redencion, lp.moneda_referencia_id,
                               m.codigo_iso AS moneda_codigo, m.simbolo AS moneda_simbolo
                        FROM lealtad_programas lp
                        LEFT JOIN monedas m ON m.id = lp.moneda_referencia_id
                        WHERE lp.id = %s AND lp.deleted_at IS NULL
                        """,
                        (programa_id,),
                    )
                    prog = cur.fetchone()
                    if not prog:
                        raise ERR_LEALTAD_PROGRAMA_NO_ENCONTRADO

                    saldo_posterior = int(cta["saldo_puntos"]) - puntos_redimidos
                    monto_desc = round4(puntos_redimidos * float(prog["valor_punto_redencion"]))

                    cur.execute(
                        "UPDATE lealtad_cuentas SET saldo_puntos = %s, updated_at = %s WHERE id = %s",
                        (saldo_posterior, now, cuenta_id),
                    )
                    suc_id = claims.sucursal_id if claims.sucursal_id > 0 else None
                    obs = _trim_opt(observaciones)
                    cur.execute(
                        """
                        INSERT INTO lealtad_transacciones
                            (cuenta_id, programa_id, empresa_id, sucursal_id, venta_id,
                             regla_id, tipo_transaccion, puntos, saldo_posterior,
                             fecha_vencimiento, observaciones, created_by, created_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id
                        """,
                        (
                            cuenta_id,
                            programa_id,
                            claims.empresa_id,
                            suc_id,
                            venta_id,
                            None,
                            "REDENCION",
                            -puntos_redimidos,
                            saldo_posterior,
                            None,
                            obs,
                            claims.sub,
                            now,
                        ),
                    )
                    tx_id = int(cur.fetchone()["id"])

                    cur.execute(
                        """
                        INSERT INTO lealtad_redenciones
                            (cuenta_id, transaccion_id, empresa_id, sucursal_id, venta_id,
                             puntos_redimidos, monto_descontado, moneda_id, estado,
                             observaciones, created_by, created_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id
                        """,
                        (
                            cuenta_id,
                            tx_id,
                            claims.empresa_id,
                            suc_id,
                            venta_id,
                            puntos_redimidos,
                            monto_desc,
                            int(prog["moneda_referencia_id"]),
                            "APLICADA",
                            obs,
                            claims.sub,
                            now,
                        ),
                    )
                    red_id = int(cur.fetchone()["id"])
                    return {
                        "id": red_id,
                        "cuenta_id": cuenta_id,
                        "transaccion_id": tx_id,
                        "empresa_id": claims.empresa_id,
                        "sucursal_id": suc_id,
                        "venta_id": venta_id,
                        "puntos_redimidos": puntos_redimidos,
                        "monto_descontado": monto_desc,
                        "moneda_id": int(prog["moneda_referencia_id"]),
                        "moneda_codigo": str(prog.get("moneda_codigo") or "").strip(),
                        "moneda_simbolo": str(prog.get("moneda_simbolo") or ""),
                        "estado": "APLICADA",
                        "observaciones": obs,
                        "saldo_posterior": saldo_posterior,
                        "created_at": _fmt_ts(now),
                    }
