"""Servicio de Programas, Adhesiones, Reglas, Conciliación y Vencimientos de Lealtad."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from psycopg.errors import UniqueViolation

from tesserak_mcp.auth.claims import Claims
from tesserak_mcp.auth.service import DatabaseProvider
from tesserak_mcp.errors import (
    ERR_FECHA_INVALIDA,
    ERR_LEALTAD_ADHESION_NO_ENCONTRADA,
    ERR_LEALTAD_ADHESION_NO_PERMITIDA,
    ERR_LEALTAD_CODIGO_DUPLICADO,
    ERR_LEALTAD_MONEDA_INVALIDA,
    ERR_LEALTAD_PLAN_NO_DISPONIBLE,
    ERR_LEALTAD_PLAN_SISTEMA_PROTEGIDO,
    ERR_LEALTAD_PROGRAMA_NO_ENCONTRADO,
    ERR_LEALTAD_REGLA_NO_ENCONTRADA,
    ERR_LEALTAD_REQUIERE_ADHESION,
    ERR_LEALTAD_SIN_PERMISO_EMPRESA,
    ERR_LEALTAD_SIN_PERMISO_GLOBAL,
    ERR_LEALTAD_SIN_PERMISO_REGLA,
    ERR_LEALTAD_VIGENCIA_INVALIDA,
    err_validacion,
)

ALCANCE_LOCAL = "LOCAL"
ALCANCE_COALICION = "COALICION"
ALCANCE_GLOBAL = "GLOBAL"
ALCANCES_VALIDOS = frozenset({ALCANCE_LOCAL, ALCANCE_COALICION, ALCANCE_GLOBAL})

ESTADO_ACTIVO = "ACTIVO"
ESTADO_INACTIVO = "INACTIVO"
ESTADO_PAUSADO = "PAUSADO"
ESTADOS_PROGRAMA_VALIDOS = frozenset({ESTADO_ACTIVO, ESTADO_INACTIVO, ESTADO_PAUSADO})

ROL_PROPIETARIA = "PROPIETARIA"
ROL_ALIADA = "ALIADA"

TIPO_REGLA_POR_MONTO = "POR_MONTO"
TIPO_REGLA_BONO_FIJO = "BONO_FIJO"
TIPO_REGLA_MULTIPLICADOR = "MULTIPLICADOR"
TIPOS_REGLA_VALIDOS = frozenset({
    TIPO_REGLA_POR_MONTO,
    TIPO_REGLA_BONO_FIJO,
    TIPO_REGLA_MULTIPLICADOR,
})

USUARIO_ADMIN_GLOBAL = "ipalenciab"


def _trim_opt(val: str | None) -> str | None:
    if val is None:
        return None
    s = val.strip()
    return s if s else None


def _parse_ts(raw: str) -> datetime:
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


def _parse_ts_opt(raw: str | None) -> datetime | None:
    if raw is None or not raw.strip():
        return None
    return _parse_ts(raw)


def _fmt_ts(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        if val.tzinfo is None:
            val = val.replace(tzinfo=timezone.utc)
        return val.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return str(val)


def _empresa_display(row: dict[str, Any], prefix: str = "empresa") -> str:
    rs = str(row.get(f"{prefix}_razon_social") or "").strip()
    if rs:
        return rs
    return str(row.get(f"{prefix}_nombre_legal") or "").strip()


def _to_adhesion_resp(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": int(row["id"]),
        "programa_id": int(row["programa_id"]),
        "empresa_id": int(row["empresa_id"]),
        "rol_empresa": str(row["rol_empresa"]),
        "permite_acumular": bool(row["permite_acumular"]),
        "permite_redimir": bool(row["permite_redimir"]),
        "es_programa_principal": bool(row["es_programa_principal"]),
        "fecha_adhesion": _fmt_ts(row.get("fecha_adhesion")),
        "fecha_baja": _fmt_ts(row.get("fecha_baja")),
        "activo": bool(row["activo"]),
    }
    emp_nom = _empresa_display(row)
    if emp_nom:
        out["empresa_nombre"] = emp_nom
    if row.get("empresa_nit"):
        out["empresa_nit"] = str(row["empresa_nit"])
    return out


def _to_programa_resp(
    row: dict[str, Any],
    *,
    adhesion: dict[str, Any] | None,
    adheridas_count: int,
    puede_editar: bool,
    puede_eliminar: bool,
    puede_ver_empresas: bool,
    puede_adherir: bool,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": int(row["id"]),
        "codigo": str(row["codigo"]),
        "nombre": str(row["nombre"]),
        "descripcion": row.get("descripcion"),
        "alcance": str(row["alcance"]),
        "empresa_propietaria_id": (
            int(row["empresa_propietaria_id"])
            if row.get("empresa_propietaria_id") is not None
            else None
        ),
        "empresa_propietaria_nombre": _empresa_display(row, prefix="prop"),
        "usuario_administrador_id": (
            int(row["usuario_administrador_id"])
            if row.get("usuario_administrador_id") is not None
            else None
        ),
        "usuario_administrador_username": str(row.get("admin_username") or ""),
        "usuario_administrador_nombre": (
            f"{row.get('admin_nombres') or ''} {row.get('admin_apellidos') or ''}".strip()
        ),
        "es_sistema": bool(row["es_sistema"]),
        "moneda_referencia_id": int(row["moneda_referencia_id"]),
        "moneda_codigo": str(row.get("moneda_codigo") or "").strip(),
        "moneda_nombre": str(row.get("moneda_nombre") or ""),
        "moneda_simbolo": str(row.get("moneda_simbolo") or ""),
        "valor_punto_redencion": float(row["valor_punto_redencion"]),
        "dias_vencimiento": (
            int(row["dias_vencimiento"]) if row.get("dias_vencimiento") is not None else None
        ),
        "estado": str(row["estado"]),
        "fecha_inicio": _fmt_ts(row.get("fecha_inicio")),
        "fecha_fin": _fmt_ts(row.get("fecha_fin")),
        "empresas_adheridas_count": adheridas_count,
        "adhesion": adhesion,
        "puede_editar": puede_editar,
        "puede_eliminar": puede_eliminar,
        "puede_ver_empresas": puede_ver_empresas,
        "puede_adherir": puede_adherir,
        "created_at": _fmt_ts(row.get("created_at")),
        "updated_at": _fmt_ts(row.get("updated_at")),
    }
    return out


def _to_regla_resp(row: dict[str, Any], puede_editar: bool, puede_eliminar: bool) -> dict[str, Any]:
    emp_id = int(row["empresa_id"]) if row.get("empresa_id") is not None else None
    return {
        "id": int(row["id"]),
        "programa_id": int(row["programa_id"]),
        "empresa_id": emp_id,
        "empresa_nombre": _empresa_display(row),
        "es_global": emp_id is None,
        "nombre": str(row["nombre"]),
        "tipo_regla": str(row["tipo_regla"]),
        "puntos_por_monto": float(row["puntos_por_monto"]),
        "monto_base": float(row["monto_base"]),
        "compra_minima": float(row["compra_minima"]),
        "moneda_id": int(row["moneda_id"]),
        "moneda_codigo": str(row.get("moneda_codigo") or "").strip(),
        "moneda_simbolo": str(row.get("moneda_simbolo") or ""),
        "prioridad": int(row["prioridad"]),
        "fecha_inicio": _fmt_ts(row.get("fecha_inicio")),
        "fecha_fin": _fmt_ts(row.get("fecha_fin")),
        "activo": bool(row["activo"]),
        "puede_editar": puede_editar,
        "puede_eliminar": puede_eliminar,
        "created_at": _fmt_ts(row.get("created_at")),
        "updated_at": _fmt_ts(row.get("updated_at")),
    }


class ProgramasLealtadService:
    """Administración de planes de lealtad, adhesiones, reglas, conciliación y vencimientos."""

    def __init__(self, db: DatabaseProvider) -> None:
        self._db = db

    # =====================================================================
    # Helpers internos de permisos y búsqueda
    # =====================================================================

    def _is_global_admin(self, cur: Any, claims: Claims) -> bool:
        if not claims.is_admin():
            return False
        cur.execute(
            "SELECT nombre_usuario FROM usuarios WHERE id = %s AND deleted_at IS NULL LIMIT 1",
            (claims.sub,),
        )
        row = cur.fetchone()
        if not row:
            return False
        return str(row.get("nombre_usuario") or "").strip().lower() == USUARIO_ADMIN_GLOBAL

    @staticmethod
    def _can_manage_programa(claims: Claims, is_global_admin: bool, prog: dict[str, Any]) -> bool:
        if not claims.is_admin():
            return False
        if prog["alcance"] == ALCANCE_GLOBAL:
            if prog.get("usuario_administrador_id") is not None and int(prog["usuario_administrador_id"]) == claims.sub:
                return True
            return is_global_admin
        return (
            prog.get("empresa_propietaria_id") is not None
            and int(prog["empresa_propietaria_id"]) == claims.empresa_id
        )

    @staticmethod
    def _can_adherir(claims: Claims, prog: dict[str, Any]) -> bool:
        if not claims.is_admin():
            return False
        if prog["estado"] != ESTADO_ACTIVO:
            return False
        if prog["alcance"] == ALCANCE_LOCAL:
            return (
                prog.get("empresa_propietaria_id") is not None
                and int(prog["empresa_propietaria_id"]) == claims.empresa_id
            )
        return True

    @staticmethod
    def _can_manage_regla(claims: Claims, can_manage_prog: bool, regla: dict[str, Any]) -> bool:
        if not claims.is_admin():
            return False
        if regla.get("empresa_id") is None:
            return can_manage_prog
        return int(regla["empresa_id"]) == claims.empresa_id or can_manage_prog

    def _find_programa_row(self, cur: Any, programa_id: int) -> dict[str, Any]:
        cur.execute(
            """
            SELECT p.id, p.codigo, p.nombre, p.descripcion, p.alcance,
                   p.empresa_propietaria_id, p.usuario_administrador_id,
                   p.es_sistema, p.moneda_referencia_id, p.valor_punto_redencion,
                   p.dias_vencimiento, p.estado, p.fecha_inicio, p.fecha_fin,
                   p.created_at, p.updated_at,
                   m.codigo_iso AS moneda_codigo, m.nombre_moneda AS moneda_nombre,
                   m.simbolo AS moneda_simbolo,
                   ep.razon_social AS prop_razon_social, ep.nombre_legal AS prop_nombre_legal,
                   ua.nombre_usuario AS admin_username, ua.nombres AS admin_nombres,
                   ua.apellidos AS admin_apellidos
            FROM lealtad_programas p
            LEFT JOIN monedas m ON m.id = p.moneda_referencia_id
            LEFT JOIN empresas ep ON ep.id = p.empresa_propietaria_id
            LEFT JOIN usuarios ua ON ua.id = p.usuario_administrador_id
            WHERE p.id = %s AND p.deleted_at IS NULL
            """,
            (programa_id,),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_LEALTAD_PROGRAMA_NO_ENCONTRADO
        return row

    def _exists_moneda(self, cur: Any, moneda_id: int) -> bool:
        cur.execute("SELECT COUNT(*) AS total FROM monedas WHERE id = %s", (moneda_id,))
        return int(cur.fetchone()["total"]) > 0

    def _find_adhesion_row(self, cur: Any, programa_id: int, empresa_id: int) -> dict[str, Any] | None:
        cur.execute(
            """
            SELECT lpe.id, lpe.programa_id, lpe.empresa_id, lpe.rol_empresa,
                   lpe.permite_acumular, lpe.permite_redimir, lpe.es_programa_principal,
                   lpe.fecha_adhesion, lpe.fecha_baja, lpe.activo,
                   e.razon_social AS empresa_razon_social, e.nombre_legal AS empresa_nombre_legal,
                   e.identificador_fiscal AS empresa_nit
            FROM lealtad_programa_empresas lpe
            LEFT JOIN empresas e ON e.id = lpe.empresa_id
            WHERE lpe.programa_id = %s AND lpe.empresa_id = %s
            LIMIT 1
            """,
            (programa_id, empresa_id),
        )
        return cur.fetchone()

    def _active_adhesion_counts(self, cur: Any, programa_ids: list[int]) -> dict[int, int]:
        if not programa_ids:
            return {}
        cur.execute(
            """
            SELECT programa_id, COUNT(*) AS total
            FROM lealtad_programa_empresas
            WHERE programa_id = ANY(%s) AND activo = TRUE
            GROUP BY programa_id
            """,
            (programa_ids,),
        )
        return {int(r["programa_id"]): int(r["total"]) for r in cur.fetchall()}

    # =====================================================================
    # Monedas y Programas
    # =====================================================================

    def listar_monedas(self) -> list[dict[str, Any]]:
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, codigo_iso, nombre_moneda, simbolo
                    FROM monedas
                    ORDER BY CASE WHEN codigo_iso = 'COP' THEN 0 ELSE 1 END, codigo_iso ASC
                    """
                )
                return [
                    {
                        "id": int(r["id"]),
                        "codigo_iso": str(r["codigo_iso"]).strip(),
                        "nombre_moneda": str(r["nombre_moneda"]),
                        "simbolo": str(r["simbolo"]),
                    }
                    for r in cur.fetchall()
                ]

    def listar_programas(
        self,
        claims: Claims,
        *,
        search: str = "",
        alcance: str = "",
        estado: str = "",
        solo_adheridos: bool = False,
    ) -> dict[str, Any]:
        conds = [
            "p.deleted_at IS NULL",
            "(p.alcance = %s OR p.empresa_propietaria_id = %s OR (p.alcance = %s AND p.estado = %s) "
            "OR EXISTS (SELECT 1 FROM lealtad_programa_empresas lpe WHERE lpe.programa_id = p.id AND lpe.empresa_id = %s))",
        ]
        params: list[Any] = [
            ALCANCE_GLOBAL,
            claims.empresa_id,
            ALCANCE_COALICION,
            ESTADO_ACTIVO,
            claims.empresa_id,
        ]
        if search.strip():
            like = f"%{search.strip().lower()}%"
            conds.append(
                "(lower(p.nombre) LIKE %s OR lower(p.codigo) LIKE %s OR lower(COALESCE(p.descripcion, '')) LIKE %s)"
            )
            params.extend([like, like, like])
        if alcance.strip():
            conds.append("p.alcance = %s")
            params.append(alcance.strip().upper())
        if estado.strip():
            conds.append("p.estado = %s")
            params.append(estado.strip().upper())
        if solo_adheridos:
            conds.append(
                "EXISTS (SELECT 1 FROM lealtad_programa_empresas lpe "
                "WHERE lpe.programa_id = p.id AND lpe.empresa_id = %s AND lpe.activo = TRUE)"
            )
            params.append(claims.empresa_id)

        where = " AND ".join(conds)
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                is_global = self._is_global_admin(cur, claims)
                cur.execute(
                    f"""
                    SELECT p.id, p.codigo, p.nombre, p.descripcion, p.alcance,
                           p.empresa_propietaria_id, p.usuario_administrador_id,
                           p.es_sistema, p.moneda_referencia_id, p.valor_punto_redencion,
                           p.dias_vencimiento, p.estado, p.fecha_inicio, p.fecha_fin,
                           p.created_at, p.updated_at,
                           m.codigo_iso AS moneda_codigo, m.nombre_moneda AS moneda_nombre,
                           m.simbolo AS moneda_simbolo,
                           ep.razon_social AS prop_razon_social, ep.nombre_legal AS prop_nombre_legal,
                           ua.nombre_usuario AS admin_username, ua.nombres AS admin_nombres,
                           ua.apellidos AS admin_apellidos
                    FROM lealtad_programas p
                    LEFT JOIN monedas m ON m.id = p.moneda_referencia_id
                    LEFT JOIN empresas ep ON ep.id = p.empresa_propietaria_id
                    LEFT JOIN usuarios ua ON ua.id = p.usuario_administrador_id
                    WHERE {where}
                    ORDER BY p.es_sistema DESC,
                             CASE p.alcance WHEN 'GLOBAL' THEN 0 WHEN 'COALICION' THEN 1 ELSE 2 END,
                             p.id ASC
                    """,
                    tuple(params),
                )
                rows = cur.fetchall()
                pids = [int(r["id"]) for r in rows]
                counts = self._active_adhesion_counts(cur, pids)

                adh_map: dict[int, dict[str, Any]] = {}
                if pids:
                    cur.execute(
                        """
                        SELECT lpe.id, lpe.programa_id, lpe.empresa_id, lpe.rol_empresa,
                               lpe.permite_acumular, lpe.permite_redimir, lpe.es_programa_principal,
                               lpe.fecha_adhesion, lpe.fecha_baja, lpe.activo
                        FROM lealtad_programa_empresas lpe
                        WHERE lpe.empresa_id = %s AND lpe.programa_id = ANY(%s)
                        """,
                        (claims.empresa_id, pids),
                    )
                    for ar in cur.fetchall():
                        adh_map[int(ar["programa_id"])] = _to_adhesion_resp(ar)

                data = []
                for p in rows:
                    pid = int(p["id"])
                    can_manage = self._can_manage_programa(claims, is_global, p)
                    data.append(
                        _to_programa_resp(
                            p,
                            adhesion=adh_map.get(pid),
                            adheridas_count=counts.get(pid, 0),
                            puede_editar=can_manage,
                            puede_eliminar=can_manage and not bool(p["es_sistema"]),
                            puede_ver_empresas=can_manage,
                            puede_adherir=self._can_adherir(claims, p),
                        )
                    )
        return {"data": data, "es_admin_global": is_global}

    def obtener_programa(self, claims: Claims, programa_id: int) -> dict[str, Any]:
        if programa_id <= 0:
            raise err_validacion("programa_id debe ser un entero positivo")
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                p = self._find_programa_row(cur, programa_id)
                if p["alcance"] == ALCANCE_LOCAL and (
                    p.get("empresa_propietaria_id") is None
                    or int(p["empresa_propietaria_id"]) != claims.empresa_id
                ):
                    raise ERR_LEALTAD_PROGRAMA_NO_ENCONTRADO
                is_global = self._is_global_admin(cur, claims)
                adh_row = self._find_adhesion_row(cur, programa_id, claims.empresa_id)
                counts = self._active_adhesion_counts(cur, [programa_id])
                can_manage = self._can_manage_programa(claims, is_global, p)
                return _to_programa_resp(
                    p,
                    adhesion=_to_adhesion_resp(adh_row) if adh_row else None,
                    adheridas_count=counts.get(programa_id, 0),
                    puede_editar=can_manage,
                    puede_eliminar=can_manage and not bool(p["es_sistema"]),
                    puede_ver_empresas=can_manage,
                    puede_adherir=self._can_adherir(claims, p),
                )

    def crear_programa(
        self,
        claims: Claims,
        *,
        codigo: str,
        nombre: str,
        moneda_referencia_id: int,
        valor_punto_redencion: float,
        descripcion: str | None = None,
        alcance: str = ALCANCE_LOCAL,
        dias_vencimiento: int | None = None,
        estado: str = ESTADO_ACTIVO,
        fecha_inicio: str | None = None,
        fecha_fin: str | None = None,
    ) -> dict[str, Any]:
        cod = codigo.strip().upper()
        nom = nombre.strip()
        if len(cod) < 2 or len(cod) > 30:
            raise err_validacion("codigo es obligatorio (2 a 30 caracteres)")
        if len(nom) < 2 or len(nom) > 100:
            raise err_validacion("nombre es obligatorio (2 a 100 caracteres)")
        if moneda_referencia_id <= 0:
            raise err_validacion("moneda_referencia_id es obligatorio")
        if valor_punto_redencion <= 0:
            raise err_validacion("valor_punto_redencion debe ser mayor que 0")
        if dias_vencimiento is not None and dias_vencimiento <= 0:
            raise err_validacion("dias_vencimiento debe ser mayor que 0")

        alc = (alcance or ALCANCE_LOCAL).strip().upper()
        if alc not in ALCANCES_VALIDOS:
            raise err_validacion(f"alcance inválido; permitidos: {', '.join(sorted(ALCANCES_VALIDOS))}")
        est = (estado or ESTADO_ACTIVO).strip().upper()
        if est not in ESTADOS_PROGRAMA_VALIDOS:
            raise err_validacion(
                f"estado inválido; permitidos: {', '.join(sorted(ESTADOS_PROGRAMA_VALIDOS))}"
            )

        now = datetime.now(timezone.utc)
        fi = _parse_ts(fecha_inicio) if (fecha_inicio and fecha_inicio.strip()) else now
        ff = _parse_ts_opt(fecha_fin)
        if ff is not None and ff < fi:
            raise ERR_LEALTAD_VIGENCIA_INVALIDA

        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        is_global = self._is_global_admin(cur, claims)
                        if alc == ALCANCE_GLOBAL and not is_global:
                            raise ERR_LEALTAD_SIN_PERMISO_GLOBAL
                        if not self._exists_moneda(cur, moneda_referencia_id):
                            raise ERR_LEALTAD_MONEDA_INVALIDA

                        emp_prop_id = None if alc == ALCANCE_GLOBAL else claims.empresa_id
                        cur.execute(
                            """
                            INSERT INTO lealtad_programas
                                (codigo, nombre, descripcion, alcance, empresa_propietaria_id,
                                 usuario_administrador_id, es_sistema, moneda_referencia_id,
                                 valor_punto_redencion, dias_vencimiento, estado,
                                 fecha_inicio, fecha_fin, created_at, updated_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            RETURNING id
                            """,
                            (
                                cod,
                                nom,
                                _trim_opt(descripcion),
                                alc,
                                emp_prop_id,
                                claims.sub,
                                False,
                                moneda_referencia_id,
                                valor_punto_redencion,
                                dias_vencimiento,
                                est,
                                fi,
                                ff,
                                now,
                                now,
                            ),
                        )
                        new_id = int(cur.fetchone()["id"])

                        if emp_prop_id is not None:
                            cur.execute(
                                """
                                INSERT INTO lealtad_programa_empresas
                                    (programa_id, empresa_id, rol_empresa, permite_acumular,
                                     permite_redimir, es_programa_principal, fecha_adhesion,
                                     activo, created_at, updated_at)
                                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                                """,
                                (
                                    new_id,
                                    emp_prop_id,
                                    ROL_PROPIETARIA,
                                    True,
                                    True,
                                    False,
                                    now,
                                    True,
                                    now,
                                    now,
                                ),
                            )
        except UniqueViolation as exc:
            raise ERR_LEALTAD_CODIGO_DUPLICADO from exc

        return self.obtener_programa(claims, new_id)

    def actualizar_programa(
        self,
        claims: Claims,
        programa_id: int,
        *,
        codigo: str | None = None,
        nombre: str | None = None,
        descripcion: str | None = None,
        moneda_referencia_id: int | None = None,
        valor_punto_redencion: float | None = None,
        dias_vencimiento: int | None = None,
        limpiar_dias_vencimiento: bool = False,
        estado: str | None = None,
        fecha_inicio: str | None = None,
        fecha_fin: str | None = None,
        limpiar_fecha_fin: bool = False,
    ) -> dict[str, Any]:
        if programa_id <= 0:
            raise err_validacion("programa_id debe ser un entero positivo")
        now = datetime.now(timezone.utc)
        try:
            with self._db.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        p = self._find_programa_row(cur, programa_id)
                        is_global = self._is_global_admin(cur, claims)
                        if not self._can_manage_programa(claims, is_global, p):
                            if p["alcance"] == ALCANCE_GLOBAL:
                                raise ERR_LEALTAD_SIN_PERMISO_GLOBAL
                            raise ERR_LEALTAD_SIN_PERMISO_EMPRESA

                        sets: list[str] = ["updated_at = %s"]
                        params: list[Any] = [now]

                        if codigo is not None:
                            cod = codigo.strip().upper()
                            if bool(p["es_sistema"]) and cod.lower() != str(p["codigo"]).lower():
                                raise ERR_LEALTAD_PLAN_SISTEMA_PROTEGIDO
                            if cod:
                                sets.append("codigo = %s")
                                params.append(cod)
                        if nombre is not None:
                            nom = nombre.strip()
                            if nom:
                                sets.append("nombre = %s")
                                params.append(nom)
                        if descripcion is not None:
                            sets.append("descripcion = %s")
                            params.append(_trim_opt(descripcion))
                        if moneda_referencia_id is not None:
                            if not self._exists_moneda(cur, moneda_referencia_id):
                                raise ERR_LEALTAD_MONEDA_INVALIDA
                            sets.append("moneda_referencia_id = %s")
                            params.append(moneda_referencia_id)
                        if valor_punto_redencion is not None:
                            if valor_punto_redencion <= 0:
                                raise err_validacion("valor_punto_redencion debe ser mayor que 0")
                            sets.append("valor_punto_redencion = %s")
                            params.append(valor_punto_redencion)
                        if limpiar_dias_vencimiento:
                            sets.append("dias_vencimiento = %s")
                            params.append(None)
                        elif dias_vencimiento is not None:
                            if dias_vencimiento <= 0:
                                raise err_validacion("dias_vencimiento debe ser mayor que 0")
                            sets.append("dias_vencimiento = %s")
                            params.append(dias_vencimiento)
                        if estado is not None:
                            est = estado.strip().upper()
                            if est not in ESTADOS_PROGRAMA_VALIDOS:
                                raise err_validacion("estado inválido")
                            sets.append("estado = %s")
                            params.append(est)

                        eff_fi = p["fecha_inicio"]
                        if isinstance(eff_fi, str):
                            eff_fi = _parse_ts(eff_fi)
                        if fecha_inicio is not None:
                            eff_fi = _parse_ts(fecha_inicio)
                            sets.append("fecha_inicio = %s")
                            params.append(eff_fi)

                        eff_ff = p.get("fecha_fin")
                        if isinstance(eff_ff, str):
                            eff_ff = _parse_ts(eff_ff)
                        if limpiar_fecha_fin:
                            eff_ff = None
                            sets.append("fecha_fin = %s")
                            params.append(None)
                        elif fecha_fin is not None:
                            eff_ff = _parse_ts_opt(fecha_fin)
                            sets.append("fecha_fin = %s")
                            params.append(eff_ff)
                        if eff_ff is not None and eff_fi is not None and eff_ff < eff_fi:
                            raise ERR_LEALTAD_VIGENCIA_INVALIDA

                        if p["alcance"] == ALCANCE_GLOBAL and p.get("usuario_administrador_id") is None and is_global:
                            sets.append("usuario_administrador_id = %s")
                            params.append(claims.sub)

                        params.append(programa_id)
                        cur.execute(
                            f"""
                            UPDATE lealtad_programas
                            SET {', '.join(sets)}
                            WHERE id = %s AND deleted_at IS NULL
                            """,
                            tuple(params),
                        )
        except UniqueViolation as exc:
            raise ERR_LEALTAD_CODIGO_DUPLICADO from exc

        return self.obtener_programa(claims, programa_id)

    def eliminar_programa(self, claims: Claims, programa_id: int) -> None:
        if programa_id <= 0:
            raise err_validacion("programa_id debe ser un entero positivo")
        now = datetime.now(timezone.utc)
        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    p = self._find_programa_row(cur, programa_id)
                    if bool(p["es_sistema"]):
                        raise ERR_LEALTAD_PLAN_SISTEMA_PROTEGIDO
                    is_global = self._is_global_admin(cur, claims)
                    if not self._can_manage_programa(claims, is_global, p):
                        if p["alcance"] == ALCANCE_GLOBAL:
                            raise ERR_LEALTAD_SIN_PERMISO_GLOBAL
                        raise ERR_LEALTAD_SIN_PERMISO_EMPRESA

                    cur.execute(
                        """
                        UPDATE lealtad_programas
                        SET estado = %s, deleted_at = %s, updated_at = %s
                        WHERE id = %s AND deleted_at IS NULL
                        """,
                        (ESTADO_INACTIVO, now, now, programa_id),
                    )
                    cur.execute(
                        """
                        UPDATE lealtad_programa_empresas
                        SET activo = %s, es_programa_principal = %s, fecha_baja = %s, updated_at = %s
                        WHERE programa_id = %s AND activo = TRUE
                        """,
                        (False, False, now, now, programa_id),
                    )

    # =====================================================================
    # Adhesiones de empresas
    # =====================================================================

    def adherir_empresa(
        self,
        claims: Claims,
        programa_id: int,
        *,
        permite_acumular: bool = True,
        permite_redimir: bool = True,
        es_programa_principal: bool = False,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    p = self._find_programa_row(cur, programa_id)
                    if p["estado"] != ESTADO_ACTIVO:
                        raise ERR_LEALTAD_PLAN_NO_DISPONIBLE
                    if p["alcance"] == ALCANCE_LOCAL and (
                        p.get("empresa_propietaria_id") is None
                        or int(p["empresa_propietaria_id"]) != claims.empresa_id
                    ):
                        raise ERR_LEALTAD_ADHESION_NO_PERMITIDA

                    rol = (
                        ROL_PROPIETARIA
                        if (
                            p.get("empresa_propietaria_id") is not None
                            and int(p["empresa_propietaria_id"]) == claims.empresa_id
                        )
                        else ROL_ALIADA
                    )
                    if es_programa_principal:
                        cur.execute(
                            """
                            UPDATE lealtad_programa_empresas
                            SET es_programa_principal = %s, updated_at = %s
                            WHERE empresa_id = %s AND es_programa_principal = TRUE AND activo = TRUE AND programa_id <> %s
                            """,
                            (False, now, claims.empresa_id, programa_id),
                        )

                    cur.execute(
                        """
                        INSERT INTO lealtad_programa_empresas
                            (programa_id, empresa_id, rol_empresa, permite_acumular,
                             permite_redimir, es_programa_principal, fecha_adhesion,
                             fecha_baja, activo, created_at, updated_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (programa_id, empresa_id) DO UPDATE SET
                            rol_empresa = EXCLUDED.rol_empresa,
                            permite_acumular = EXCLUDED.permite_acumular,
                            permite_redimir = EXCLUDED.permite_redimir,
                            es_programa_principal = EXCLUDED.es_programa_principal,
                            fecha_adhesion = EXCLUDED.fecha_adhesion,
                            fecha_baja = NULL,
                            activo = TRUE,
                            updated_at = EXCLUDED.updated_at
                        """,
                        (
                            programa_id,
                            claims.empresa_id,
                            rol,
                            permite_acumular,
                            permite_redimir,
                            es_programa_principal,
                            now,
                            None,
                            True,
                            now,
                            now,
                        ),
                    )
                    row = self._find_adhesion_row(cur, programa_id, claims.empresa_id)
                    return _to_adhesion_resp(row)

    def actualizar_adhesion(
        self,
        claims: Claims,
        programa_id: int,
        *,
        permite_acumular: bool | None = None,
        permite_redimir: bool | None = None,
        es_programa_principal: bool | None = None,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    self._find_programa_row(cur, programa_id)
                    if es_programa_principal:
                        cur.execute(
                            """
                            UPDATE lealtad_programa_empresas
                            SET es_programa_principal = %s, updated_at = %s
                            WHERE empresa_id = %s AND es_programa_principal = TRUE AND activo = TRUE AND programa_id <> %s
                            """,
                            (False, now, claims.empresa_id, programa_id),
                        )

                    sets: list[str] = ["updated_at = %s"]
                    params: list[Any] = [now]
                    if permite_acumular is not None:
                        sets.append("permite_acumular = %s")
                        params.append(permite_acumular)
                    if permite_redimir is not None:
                        sets.append("permite_redimir = %s")
                        params.append(permite_redimir)
                    if es_programa_principal is not None:
                        sets.append("es_programa_principal = %s")
                        params.append(es_programa_principal)

                    params.extend([programa_id, claims.empresa_id])
                    cur.execute(
                        f"""
                        UPDATE lealtad_programa_empresas
                        SET {', '.join(sets)}
                        WHERE programa_id = %s AND empresa_id = %s AND activo = TRUE
                        """,
                        tuple(params),
                    )
                    if cur.rowcount == 0:
                        raise ERR_LEALTAD_ADHESION_NO_ENCONTRADA
                    row = self._find_adhesion_row(cur, programa_id, claims.empresa_id)
                    return _to_adhesion_resp(row)

    def desadherir_empresa(self, claims: Claims, programa_id: int) -> None:
        now = datetime.now(timezone.utc)
        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    self._find_programa_row(cur, programa_id)
                    cur.execute(
                        """
                        UPDATE lealtad_programa_empresas
                        SET activo = %s, es_programa_principal = %s, fecha_baja = %s, updated_at = %s
                        WHERE programa_id = %s AND empresa_id = %s AND activo = TRUE
                        """,
                        (False, False, now, now, programa_id, claims.empresa_id),
                    )
                    if cur.rowcount == 0:
                        raise ERR_LEALTAD_ADHESION_NO_ENCONTRADA

    def listar_empresas_adheridas(self, claims: Claims, programa_id: int) -> list[dict[str, Any]]:
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                p = self._find_programa_row(cur, programa_id)
                is_global = self._is_global_admin(cur, claims)
                if not self._can_manage_programa(claims, is_global, p):
                    if p["alcance"] == ALCANCE_GLOBAL:
                        raise ERR_LEALTAD_SIN_PERMISO_GLOBAL
                    raise ERR_LEALTAD_SIN_PERMISO_EMPRESA

                cur.execute(
                    """
                    SELECT lpe.id, lpe.programa_id, lpe.empresa_id, lpe.rol_empresa,
                           lpe.permite_acumular, lpe.permite_redimir, lpe.es_programa_principal,
                           lpe.fecha_adhesion, lpe.fecha_baja, lpe.activo,
                           e.razon_social AS empresa_razon_social, e.nombre_legal AS empresa_nombre_legal,
                           e.identificador_fiscal AS empresa_nit
                    FROM lealtad_programa_empresas lpe
                    LEFT JOIN empresas e ON e.id = lpe.empresa_id
                    WHERE lpe.programa_id = %s
                    ORDER BY lpe.activo DESC, lpe.rol_empresa DESC, lpe.fecha_adhesion ASC
                    """,
                    (programa_id,),
                )
                return [_to_adhesion_resp(r) for r in cur.fetchall()]

    # =====================================================================
    # Reglas de acumulación
    # =====================================================================

    def _find_regla_row(self, cur: Any, programa_id: int, regla_id: int) -> dict[str, Any]:
        cur.execute(
            """
            SELECT r.id, r.programa_id, r.empresa_id, r.nombre, r.tipo_regla,
                   r.puntos_por_monto, r.monto_base, r.compra_minima, r.moneda_id,
                   r.prioridad, r.fecha_inicio, r.fecha_fin, r.activo,
                   r.created_at, r.updated_at,
                   m.codigo_iso AS moneda_codigo, m.simbolo AS moneda_simbolo,
                   e.razon_social AS empresa_razon_social, e.nombre_legal AS empresa_nombre_legal
            FROM lealtad_reglas r
            LEFT JOIN monedas m ON m.id = r.moneda_id
            LEFT JOIN empresas e ON e.id = r.empresa_id
            WHERE r.id = %s AND r.programa_id = %s AND r.deleted_at IS NULL
            """,
            (regla_id, programa_id),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_LEALTAD_REGLA_NO_ENCONTRADA
        return row

    def listar_reglas(self, claims: Claims, programa_id: int) -> dict[str, Any]:
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                p = self._find_programa_row(cur, programa_id)
                if p["alcance"] == ALCANCE_LOCAL and (
                    p.get("empresa_propietaria_id") is None
                    or int(p["empresa_propietaria_id"]) != claims.empresa_id
                ):
                    raise ERR_LEALTAD_PROGRAMA_NO_ENCONTRADO

                is_global = self._is_global_admin(cur, claims)
                can_manage_prog = self._can_manage_programa(claims, is_global, p)
                adh = self._find_adhesion_row(cur, programa_id, claims.empresa_id)
                is_active_adh = bool(adh and adh.get("activo"))
                is_owner = (
                    p.get("empresa_propietaria_id") is not None
                    and int(p["empresa_propietaria_id"]) == claims.empresa_id
                )

                conds = ["r.programa_id = %s", "r.deleted_at IS NULL"]
                params: list[Any] = [programa_id]
                if not can_manage_prog:
                    conds.append("(r.empresa_id IS NULL OR r.empresa_id = %s)")
                    params.append(claims.empresa_id)

                cur.execute(
                    f"""
                    SELECT r.id, r.programa_id, r.empresa_id, r.nombre, r.tipo_regla,
                           r.puntos_por_monto, r.monto_base, r.compra_minima, r.moneda_id,
                           r.prioridad, r.fecha_inicio, r.fecha_fin, r.activo,
                           r.created_at, r.updated_at,
                           m.codigo_iso AS moneda_codigo, m.simbolo AS moneda_simbolo,
                           e.razon_social AS empresa_razon_social, e.nombre_legal AS empresa_nombre_legal
                    FROM lealtad_reglas r
                    LEFT JOIN monedas m ON m.id = r.moneda_id
                    LEFT JOIN empresas e ON e.id = r.empresa_id
                    WHERE {' AND '.join(conds)}
                    ORDER BY CASE WHEN r.empresa_id IS NULL THEN 0 ELSE 1 END, r.prioridad ASC, r.id ASC
                    """,
                    tuple(params),
                )
                rows = cur.fetchall()
                data = []
                for r in rows:
                    ce = self._can_manage_regla(claims, can_manage_prog, r)
                    data.append(_to_regla_resp(r, ce, ce))
        return {
            "data": data,
            "puede_crear_global": can_manage_prog,
            "puede_crear_empresa": is_active_adh or is_owner,
        }

    def crear_regla(
        self,
        claims: Claims,
        programa_id: int,
        *,
        nombre: str,
        puntos_por_monto: float,
        es_global: bool = False,
        tipo_regla: str = TIPO_REGLA_POR_MONTO,
        monto_base: float | None = None,
        compra_minima: float = 0.0,
        moneda_id: int | None = None,
        prioridad: int = 100,
        fecha_inicio: str | None = None,
        fecha_fin: str | None = None,
        activo: bool = True,
    ) -> dict[str, Any]:
        nom = nombre.strip()
        if len(nom) < 2 or len(nom) > 100:
            raise err_validacion("nombre de regla es obligatorio (2 a 100 caracteres)")
        if puntos_por_monto <= 0:
            raise err_validacion("puntos_por_monto debe ser mayor que 0")
        if compra_minima < 0:
            raise err_validacion("compra_minima debe ser >= 0")
        if prioridad < 1:
            raise err_validacion("prioridad debe ser >= 1")

        tr = (tipo_regla or TIPO_REGLA_POR_MONTO).strip().upper()
        if tr not in TIPOS_REGLA_VALIDOS:
            raise err_validacion(
                f"tipo_regla inválido; permitidos: {', '.join(sorted(TIPOS_REGLA_VALIDOS))}"
            )
        mb = monto_base if monto_base is not None else (1000.0 if tr == TIPO_REGLA_POR_MONTO else 1.0)
        if mb <= 0:
            raise err_validacion("monto_base debe ser mayor que 0")

        now = datetime.now(timezone.utc)
        fi = _parse_ts(fecha_inicio) if (fecha_inicio and fecha_inicio.strip()) else now
        ff = _parse_ts_opt(fecha_fin)
        if ff is not None and ff < fi:
            raise ERR_LEALTAD_VIGENCIA_INVALIDA

        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    p = self._find_programa_row(cur, programa_id)
                    if p["alcance"] == ALCANCE_LOCAL and (
                        p.get("empresa_propietaria_id") is None
                        or int(p["empresa_propietaria_id"]) != claims.empresa_id
                    ):
                        raise ERR_LEALTAD_PROGRAMA_NO_ENCONTRADO

                    is_global = self._is_global_admin(cur, claims)
                    can_manage_prog = self._can_manage_programa(claims, is_global, p)

                    emp_id: int | None = None
                    if es_global:
                        if not can_manage_prog:
                            if p["alcance"] == ALCANCE_GLOBAL:
                                raise ERR_LEALTAD_SIN_PERMISO_GLOBAL
                            raise ERR_LEALTAD_SIN_PERMISO_EMPRESA
                    else:
                        is_owner = (
                            p.get("empresa_propietaria_id") is not None
                            and int(p["empresa_propietaria_id"]) == claims.empresa_id
                        )
                        if not is_owner:
                            adh = self._find_adhesion_row(cur, programa_id, claims.empresa_id)
                            if not adh or not adh.get("activo"):
                                raise ERR_LEALTAD_REQUIERE_ADHESION
                        emp_id = claims.empresa_id

                    mid = int(p["moneda_referencia_id"])
                    if moneda_id is not None:
                        if not self._exists_moneda(cur, moneda_id):
                            raise ERR_LEALTAD_MONEDA_INVALIDA
                        mid = moneda_id

                    cur.execute(
                        """
                        INSERT INTO lealtad_reglas
                            (programa_id, empresa_id, nombre, tipo_regla, puntos_por_monto,
                             monto_base, compra_minima, moneda_id, prioridad,
                             fecha_inicio, fecha_fin, activo, created_at, updated_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id
                        """,
                        (
                            programa_id,
                            emp_id,
                            nom,
                            tr,
                            puntos_por_monto,
                            mb,
                            compra_minima,
                            mid,
                            prioridad,
                            fi,
                            ff,
                            activo,
                            now,
                            now,
                        ),
                    )
                    new_id = int(cur.fetchone()["id"])
                    row = self._find_regla_row(cur, programa_id, new_id)
                    return _to_regla_resp(row, True, True)

    def actualizar_regla(
        self,
        claims: Claims,
        programa_id: int,
        regla_id: int,
        *,
        nombre: str | None = None,
        tipo_regla: str | None = None,
        puntos_por_monto: float | None = None,
        monto_base: float | None = None,
        compra_minima: float | None = None,
        moneda_id: int | None = None,
        prioridad: int | None = None,
        fecha_inicio: str | None = None,
        fecha_fin: str | None = None,
        limpiar_fecha_fin: bool = False,
        activo: bool | None = None,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    p = self._find_programa_row(cur, programa_id)
                    r = self._find_regla_row(cur, programa_id, regla_id)
                    is_global = self._is_global_admin(cur, claims)
                    can_manage_prog = self._can_manage_programa(claims, is_global, p)
                    if not self._can_manage_regla(claims, can_manage_prog, r):
                        raise ERR_LEALTAD_SIN_PERMISO_REGLA

                    sets: list[str] = ["updated_at = %s"]
                    params: list[Any] = [now]

                    if nombre is not None and nombre.strip():
                        sets.append("nombre = %s")
                        params.append(nombre.strip())
                    if tipo_regla is not None:
                        tr = tipo_regla.strip().upper()
                        if tr not in TIPOS_REGLA_VALIDOS:
                            raise err_validacion("tipo_regla inválido")
                        sets.append("tipo_regla = %s")
                        params.append(tr)
                    if puntos_por_monto is not None:
                        if puntos_por_monto <= 0:
                            raise err_validacion("puntos_por_monto debe ser > 0")
                        sets.append("puntos_por_monto = %s")
                        params.append(puntos_por_monto)
                    if monto_base is not None:
                        if monto_base <= 0:
                            raise err_validacion("monto_base debe ser > 0")
                        sets.append("monto_base = %s")
                        params.append(monto_base)
                    if compra_minima is not None:
                        if compra_minima < 0:
                            raise err_validacion("compra_minima debe ser >= 0")
                        sets.append("compra_minima = %s")
                        params.append(compra_minima)
                    if moneda_id is not None:
                        if not self._exists_moneda(cur, moneda_id):
                            raise ERR_LEALTAD_MONEDA_INVALIDA
                        sets.append("moneda_id = %s")
                        params.append(moneda_id)
                    if prioridad is not None:
                        if prioridad < 1:
                            raise err_validacion("prioridad debe ser >= 1")
                        sets.append("prioridad = %s")
                        params.append(prioridad)
                    if activo is not None:
                        sets.append("activo = %s")
                        params.append(activo)

                    eff_fi = r["fecha_inicio"]
                    if isinstance(eff_fi, str):
                        eff_fi = _parse_ts(eff_fi)
                    if fecha_inicio is not None:
                        eff_fi = _parse_ts(fecha_inicio)
                        sets.append("fecha_inicio = %s")
                        params.append(eff_fi)

                    eff_ff = r.get("fecha_fin")
                    if isinstance(eff_ff, str):
                        eff_ff = _parse_ts(eff_ff)
                    if limpiar_fecha_fin:
                        eff_ff = None
                        sets.append("fecha_fin = %s")
                        params.append(None)
                    elif fecha_fin is not None:
                        eff_ff = _parse_ts_opt(fecha_fin)
                        sets.append("fecha_fin = %s")
                        params.append(eff_ff)
                    if eff_ff is not None and eff_fi is not None and eff_ff < eff_fi:
                        raise ERR_LEALTAD_VIGENCIA_INVALIDA

                    params.extend([regla_id, programa_id])
                    cur.execute(
                        f"""
                        UPDATE lealtad_reglas
                        SET {', '.join(sets)}
                        WHERE id = %s AND programa_id = %s AND deleted_at IS NULL
                        """,
                        tuple(params),
                    )
                    updated = self._find_regla_row(cur, programa_id, regla_id)
                    return _to_regla_resp(updated, True, True)

    def eliminar_regla(self, claims: Claims, programa_id: int, regla_id: int) -> None:
        now = datetime.now(timezone.utc)
        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    p = self._find_programa_row(cur, programa_id)
                    r = self._find_regla_row(cur, programa_id, regla_id)
                    is_global = self._is_global_admin(cur, claims)
                    can_manage_prog = self._can_manage_programa(claims, is_global, p)
                    if not self._can_manage_regla(claims, can_manage_prog, r):
                        raise ERR_LEALTAD_SIN_PERMISO_REGLA

                    cur.execute(
                        """
                        UPDATE lealtad_reglas
                        SET activo = %s, deleted_at = %s, updated_at = %s
                        WHERE id = %s AND programa_id = %s AND deleted_at IS NULL
                        """,
                        (False, now, now, regla_id, programa_id),
                    )

    # =====================================================================
    # Conciliación y Vencimientos
    # =====================================================================

    def obtener_conciliacion(
        self,
        claims: Claims,
        programa_id: int,
        *,
        fecha_desde: str = "",
        fecha_hasta: str = "",
    ) -> dict[str, Any]:
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                p = self._find_programa_row(cur, programa_id)
                is_global = self._is_global_admin(cur, claims)
                if not self._can_manage_programa(claims, is_global, p):
                    if p["alcance"] == ALCANCE_GLOBAL:
                        raise ERR_LEALTAD_SIN_PERMISO_GLOBAL
                    raise ERR_LEALTAD_SIN_PERMISO_EMPRESA

                conds = ["lt.programa_id = %s"]
                params: list[Any] = [programa_id]
                if fecha_desde.strip():
                    conds.append("lt.created_at >= %s")
                    params.append(_parse_ts(fecha_desde))
                if fecha_hasta.strip():
                    conds.append("lt.created_at < %s")
                    params.append(_parse_ts(fecha_hasta) + timedelta(days=1))

                cur.execute(
                    f"""
                    SELECT lt.empresa_id,
                           COALESCE(NULLIF(trim(e.razon_social), ''), e.nombre_legal) AS empresa_nombre,
                           e.identificador_fiscal AS empresa_nit,
                           COALESCE(SUM(CASE WHEN lt.tipo_transaccion IN ('ACUMULACION', 'AJUSTE_POSITIVO') THEN lt.puntos ELSE 0 END), 0) AS puntos_emitidos,
                           COALESCE(SUM(CASE WHEN lt.tipo_transaccion = 'REDENCION' THEN -lt.puntos ELSE 0 END), 0) AS puntos_redimidos,
                           COALESCE(SUM(CASE WHEN lt.tipo_transaccion = 'REVERSO' THEN lt.puntos ELSE 0 END), 0) AS puntos_reversados,
                           COALESCE(SUM(CASE WHEN lt.tipo_transaccion = 'VENCIMIENTO' THEN -lt.puntos ELSE 0 END), 0) AS puntos_vencidos,
                           COUNT(*) AS total_transacciones
                    FROM lealtad_transacciones lt
                    JOIN empresas e ON e.id = lt.empresa_id
                    WHERE {' AND '.join(conds)}
                    GROUP BY lt.empresa_id, e.razon_social, e.nombre_legal, e.identificador_fiscal
                    ORDER BY puntos_emitidos DESC, empresa_nombre ASC
                    """,
                    tuple(params),
                )
                rows = cur.fetchall()

        vpr = float(p["valor_punto_redencion"])
        total_em = 0
        total_red = 0
        total_venc = 0
        empresas = []
        for r in rows:
            em = int(r["puntos_emitidos"])
            red = int(r["puntos_redimidos"])
            rev = int(r["puntos_reversados"])
            venc = int(r["puntos_vencidos"])
            bal = em - red
            total_em += em
            total_red += red
            total_venc += venc
            empresas.append(
                {
                    "empresa_id": int(r["empresa_id"]),
                    "empresa_nombre": str(r["empresa_nombre"]),
                    "empresa_nit": str(r["empresa_nit"]),
                    "puntos_emitidos": em,
                    "puntos_redimidos": red,
                    "puntos_reversados": rev,
                    "puntos_vencidos": venc,
                    "balance_neto_puntos": bal,
                    "valor_neto": round(bal * vpr, 2),
                    "total_transacciones": int(r["total_transacciones"]),
                }
            )
        return {
            "programa_id": int(p["id"]),
            "programa_codigo": str(p["codigo"]),
            "programa_nombre": str(p["nombre"]),
            "valor_punto_redencion": vpr,
            "moneda_codigo": str(p.get("moneda_codigo") or "").strip(),
            "moneda_simbolo": str(p.get("moneda_simbolo") or ""),
            "total_emitidos": total_em,
            "total_redimidos": total_red,
            "total_vencidos": total_venc,
            "empresas": empresas,
        }

    def procesar_vencimientos(self, claims: Claims, programa_id: int) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        cuentas_afectadas = 0
        lotes_procesados = 0
        puntos_vencidos_total = 0

        with self._db.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    p = self._find_programa_row(cur, programa_id)
                    is_global = self._is_global_admin(cur, claims)
                    if not self._can_manage_programa(claims, is_global, p):
                        if p["alcance"] == ALCANCE_GLOBAL:
                            raise ERR_LEALTAD_SIN_PERMISO_GLOBAL
                        raise ERR_LEALTAD_SIN_PERMISO_EMPRESA

                    cur.execute(
                        """
                        SELECT id, cuenta_id, puntos
                        FROM lealtad_transacciones
                        WHERE programa_id = %s
                          AND puntos > 0
                          AND fecha_vencimiento IS NOT NULL
                          AND fecha_vencimiento <= %s
                          AND COALESCE(vencimiento_procesado, FALSE) = FALSE
                        ORDER BY cuenta_id ASC, id ASC
                        """,
                        (programa_id, now),
                    )
                    lotes = cur.fetchall()
                    if lotes:
                        lotes_procesados = len(lotes)
                        por_cuenta: dict[int, int] = {}
                        lote_ids: list[int] = []
                        for lote in lotes:
                            cid = int(lote["cuenta_id"])
                            por_cuenta[cid] = por_cuenta.get(cid, 0) + int(lote["puntos"])
                            lote_ids.append(int(lote["id"]))

                        cur.execute(
                            """
                            UPDATE lealtad_transacciones
                            SET vencimiento_procesado = %s
                            WHERE id = ANY(%s)
                            """,
                            (True, lote_ids),
                        )

                        for cid, pts_exp in por_cuenta.items():
                            cur.execute(
                                "SELECT id, saldo_puntos FROM lealtad_cuentas WHERE id = %s FOR UPDATE",
                                (cid,),
                            )
                            cta = cur.fetchone()
                            if not cta:
                                continue
                            saldo_actual = int(cta["saldo_puntos"])
                            descontar = min(pts_exp, saldo_actual)
                            if descontar <= 0:
                                continue
                            nuevo_saldo = saldo_actual - descontar
                            cur.execute(
                                """
                                UPDATE lealtad_cuentas
                                SET saldo_puntos = %s, updated_at = %s
                                WHERE id = %s
                                """,
                                (nuevo_saldo, now, cid),
                            )
                            cur.execute(
                                """
                                INSERT INTO lealtad_transacciones
                                    (cuenta_id, programa_id, empresa_id, sucursal_id, venta_id,
                                     regla_id, tipo_transaccion, puntos, saldo_posterior,
                                     fecha_vencimiento, observaciones, created_by, created_at)
                                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                                """,
                                (
                                    cid,
                                    programa_id,
                                    claims.empresa_id,
                                    None,
                                    None,
                                    None,
                                    "VENCIMIENTO",
                                    -descontar,
                                    nuevo_saldo,
                                    None,
                                    f"Vencimiento automático de {descontar} puntos expirados",
                                    claims.sub,
                                    now,
                                ),
                            )
                            cuentas_afectadas += 1
                            puntos_vencidos_total += descontar

        return {
            "programa_id": programa_id,
            "cuentas_afectadas": cuentas_afectadas,
            "lotes_procesados": lotes_procesados,
            "puntos_vencidos_total": puntos_vencidos_total,
            "procesado_at": _fmt_ts(now),
        }
