"""Fake transaccional en memoria para pruebas del módulo de Lealtad."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from psycopg.errors import UniqueViolation

from tests.fake_operacion_db import (
    FakeOperacionDB,
    _FakeOperacionCursor,
    _TransactionalOperacionConnection,
    _parse_set_clause,
    build_operacion_db,
)


def _match_like(val: Any, pattern: str) -> bool:
    if val is None:
        return False
    return pattern.strip("%").lower() in str(val).lower()


@dataclass
class FakeLealtadDB(FakeOperacionDB):
    """Extiende FakeOperacionDB con manejadores SQL completos para Lealtad."""

    @contextmanager
    def connection(self):
        conn = _TransactionalLealtadConnection(self)
        yield conn


class _TransactionalLealtadConnection(_TransactionalOperacionConnection):
    @contextmanager
    def cursor(self):
        yield _FakeLealtadCursor(self._db)


class _FakeLealtadCursor(_FakeOperacionCursor):
    def __init__(self, db: FakeLealtadDB) -> None:
        super().__init__(db)
        self._ldb = db

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        q = " ".join(sql.split()).lower()
        self.rowcount = 0
        now = datetime.now(timezone.utc)

        # ---- Usuarios username lookup (admin global check) ----
        if "select nombre_usuario from usuarios where id = %s" in q:
            (uid,) = params
            row = next(
                (u for u in self._ldb.usuarios if u["id"] == uid and u.get("deleted_at") is None),
                None,
            )
            self._rows = [{"nombre_usuario": row["nombre_usuario"]}] if row else []
            return

        # ---- Monedas & Países ----
        if "from monedas order by case when codigo_iso = 'cop'" in q:
            rows = sorted(
                self._ldb.monedas,
                key=lambda m: (0 if str(m["codigo_iso"]).upper() == "COP" else 1, str(m["codigo_iso"])),
            )
            self._rows = [dict(r) for r in rows]
            return

        if "select count(*) as total from paises where id = %s" in q:
            (pid,) = params
            self._rows = [{"total": sum(1 for p in self._ldb.paises if p["id"] == pid)}]
            return

        if "from paises order by case when iso_alpha_2 = 'co'" in q:
            rows = sorted(
                self._ldb.paises,
                key=lambda p: (0 if str(p.get("iso_alpha_2", "")).upper() == "CO" else 1, p["nombre"]),
            )
            if "limit 1" in q:
                self._rows = [{"id": rows[0]["id"]}] if rows else []
            else:
                self._rows = [dict(r) for r in rows]
            return

        # ---- lealtad_programas ----
        if "from lealtad_programas p" in q and q.startswith("select"):
            mon_map = {m["id"]: m for m in self._ldb.monedas}
            emp_map = {e["id"]: e for e in self._ldb.empresas}
            us_map = {u["id"]: u for u in self._ldb.usuarios}

            def enrich_p(p: dict[str, Any]) -> dict[str, Any]:
                m = mon_map.get(p["moneda_referencia_id"], {})
                ep = emp_map.get(p.get("empresa_propietaria_id"), {})
                ua = us_map.get(p.get("usuario_administrador_id"), {})
                out = dict(p)
                out["moneda_codigo"] = m.get("codigo_iso")
                out["moneda_nombre"] = m.get("nombre_moneda")
                out["moneda_simbolo"] = m.get("simbolo")
                out["prop_razon_social"] = ep.get("razon_social")
                out["prop_nombre_legal"] = ep.get("nombre_legal")
                out["admin_username"] = ua.get("nombre_usuario")
                out["admin_nombres"] = ua.get("nombres")
                out["admin_apellidos"] = ua.get("apellidos")
                return out

            if "where p.id = %s and p.deleted_at is null" in q:
                (pid,) = params
                row = next(
                    (p for p in self._ldb.lealtad_programas if p["id"] == pid and p.get("deleted_at") is None),
                    None,
                )
                self._rows = [enrich_p(row)] if row else []
                return

            # Listar programas visibles para empresa
            idx = 0
            alc_global, eid, alc_coal, est_act, eid2 = params[0:5]
            idx = 5
            adheridos_emp = {
                a["programa_id"]
                for a in self._ldb.lealtad_programa_empresas
                if a["empresa_id"] == eid2
            }
            adheridos_act = {
                a["programa_id"]
                for a in self._ldb.lealtad_programa_empresas
                if a["empresa_id"] == eid and a.get("activo", True)
            }
            rows = [
                p
                for p in self._ldb.lealtad_programas
                if p.get("deleted_at") is None
                and (
                    p["alcance"] == alc_global
                    or p.get("empresa_propietaria_id") == eid
                    or (p["alcance"] == alc_coal and p["estado"] == est_act)
                    or p["id"] in adheridos_emp
                )
            ]
            if "lower(p.nombre) like %s" in q:
                pat = params[idx]
                idx += 3
                rows = [
                    p
                    for p in rows
                    if _match_like(p.get("nombre"), pat)
                    or _match_like(p.get("codigo"), pat)
                    or _match_like(p.get("descripcion"), pat)
                ]
            if q.count("p.alcance = %s") > 2:
                v = params[idx]
                idx += 1
                rows = [p for p in rows if p["alcance"] == v]
            if q.count("p.estado = %s") > 1:
                v = params[idx]
                idx += 1
                rows = [p for p in rows if p["estado"] == v]
            if "lpe.activo = true" in q:
                rows = [p for p in rows if p["id"] in adheridos_act]

            order_alc = {"GLOBAL": 0, "COALICION": 1, "LOCAL": 2}
            rows.sort(
                key=lambda p: (
                    not bool(p.get("es_sistema", False)),
                    order_alc.get(p["alcance"], 3),
                    p["id"],
                )
            )
            self._rows = [enrich_p(p) for p in rows]
            return

        if "from lealtad_programas where id = %s and deleted_at is null" in q:
            (pid,) = params
            row = next(
                (p for p in self._ldb.lealtad_programas if p["id"] == pid and p.get("deleted_at") is None),
                None,
            )
            self._rows = [dict(row)] if row else []
            return

        if "from lealtad_programas lp left join monedas m" in q:
            (pid,) = params
            mon_map = {m["id"]: m for m in self._ldb.monedas}
            row = next(
                (p for p in self._ldb.lealtad_programas if p["id"] == pid and p.get("deleted_at") is None),
                None,
            )
            if row:
                m = mon_map.get(row["moneda_referencia_id"], {})
                out = dict(row)
                out["moneda_codigo"] = m.get("codigo_iso")
                out["moneda_simbolo"] = m.get("simbolo")
                self._rows = [out]
            else:
                self._rows = []
            return

        if q.startswith("insert into lealtad_programas"):
            (
                cod, nom, desc, alc, emp_prop, user_adm, es_sis, mon_id,
                vpr, dias_v, est, fi, ff, c_at, u_at
            ) = params
            if any(
                p["codigo"].upper() == cod.upper() and p.get("deleted_at") is None
                for p in self._ldb.lealtad_programas
            ):
                raise UniqueViolation("duplicate programa codigo")
            new_p = {
                "id": self._ldb.next_id("lealtad_programas"),
                "codigo": cod,
                "nombre": nom,
                "descripcion": desc,
                "alcance": alc,
                "empresa_propietaria_id": emp_prop,
                "usuario_administrador_id": user_adm,
                "es_sistema": es_sis,
                "moneda_referencia_id": mon_id,
                "valor_punto_redencion": vpr,
                "dias_vencimiento": dias_v,
                "estado": est,
                "fecha_inicio": fi,
                "fecha_fin": ff,
                "created_at": c_at,
                "updated_at": u_at,
                "deleted_at": None,
            }
            self._ldb.lealtad_programas.append(new_p)
            self._rows = [{"id": new_p["id"]}]
            self.rowcount = 1
            return

        if q.startswith("update lealtad_programas set"):
            cols = _parse_set_clause(sql)
            pid = params[-1]
            vals = params[:-1]
            for p in self._ldb.lealtad_programas:
                if p["id"] == pid and p.get("deleted_at") is None:
                    for c, v in zip(cols, vals):
                        if c == "codigo" and any(
                            o["id"] != pid and o["codigo"].upper() == str(v).upper() and o.get("deleted_at") is None
                            for o in self._ldb.lealtad_programas
                        ):
                            raise UniqueViolation("duplicate programa codigo")
                        p[c] = v
                    self.rowcount = 1
                    break
            self._rows = []
            return

        # ---- lealtad_programa_empresas ----
        if "from lealtad_programa_empresas" in q and q.startswith("select"):
            if "group by programa_id" in q:
                (pids,) = params
                pid_set = set(pids)
                counts: dict[int, int] = {}
                for a in self._ldb.lealtad_programa_empresas:
                    if a["programa_id"] in pid_set and a.get("activo", True):
                        counts[a["programa_id"]] = counts.get(a["programa_id"], 0) + 1
                self._rows = [{"programa_id": k, "total": v} for k, v in counts.items()]
                return
            if "count(*) as total" in q and "empresa_id = %s and programa_id = %s" in q:
                eid, pid = params
                cnt = sum(
                    1
                    for a in self._ldb.lealtad_programa_empresas
                    if a["empresa_id"] == eid and a["programa_id"] == pid and a.get("activo", True)
                )
                self._rows = [{"total": cnt}]
                return
            if "join lealtad_programas lp" in q and "lpe.empresa_id = %s" in q:
                (eid,) = params
                prog_map = {p["id"]: p for p in self._ldb.lealtad_programas if p.get("deleted_at") is None}
                mon_map = {m["id"]: m for m in self._ldb.monedas}
                out = []
                for a in self._ldb.lealtad_programa_empresas:
                    if a["empresa_id"] == eid and a.get("activo", True) and a["programa_id"] in prog_map:
                        p = prog_map[a["programa_id"]]
                        m = mon_map.get(p["moneda_referencia_id"], {})
                        out.append(
                            {
                                "id": p["id"],
                                "codigo": p["codigo"],
                                "nombre": p["nombre"],
                                "alcance": p["alcance"],
                                "estado": p["estado"],
                                "valor_punto_redencion": p["valor_punto_redencion"],
                                "moneda_codigo": m.get("codigo_iso", ""),
                                "moneda_simbolo": m.get("simbolo", ""),
                                "es_programa_principal": a["es_programa_principal"],
                                "permite_acumular": a["permite_acumular"],
                                "permite_redimir": a["permite_redimir"],
                                "_es_sistema": p.get("es_sistema", False),
                            }
                        )
                out.sort(key=lambda x: (not x["es_programa_principal"], not x["_es_sistema"], x["nombre"]))
                self._rows = out
                return
            if "where lpe.empresa_id = %s and lpe.programa_id = any(%s)" in q:
                eid, pids = params
                pid_set = set(pids)
                self._rows = [
                    dict(a)
                    for a in self._ldb.lealtad_programa_empresas
                    if a["empresa_id"] == eid and a["programa_id"] in pid_set
                ]
                return
            if "where lpe.programa_id = %s and lpe.empresa_id = %s" in q:
                pid, eid = params
                emp_map = {e["id"]: e for e in self._ldb.empresas}
                row = next(
                    (
                        a
                        for a in self._ldb.lealtad_programa_empresas
                        if a["programa_id"] == pid and a["empresa_id"] == eid
                    ),
                    None,
                )
                if row:
                    e = emp_map.get(row["empresa_id"], {})
                    out = dict(row)
                    out["empresa_razon_social"] = e.get("razon_social")
                    out["empresa_nombre_legal"] = e.get("nombre_legal")
                    out["empresa_nit"] = e.get("identificador_fiscal")
                    self._rows = [out]
                else:
                    self._rows = []
                return
            if "where lpe.programa_id = %s" in q:
                (pid,) = params
                emp_map = {e["id"]: e for e in self._ldb.empresas}
                rows = [a for a in self._ldb.lealtad_programa_empresas if a["programa_id"] == pid]
                out = []
                for a in rows:
                    e = emp_map.get(a["empresa_id"], {})
                    item = dict(a)
                    item["empresa_razon_social"] = e.get("razon_social")
                    item["empresa_nombre_legal"] = e.get("nombre_legal")
                    item["empresa_nit"] = e.get("identificador_fiscal")
                    out.append(item)
                self._rows = out
                return
            if "where programa_id = %s and empresa_id = %s and activo = true" in q:
                pid, eid = params
                row = next(
                    (
                        a
                        for a in self._ldb.lealtad_programa_empresas
                        if a["programa_id"] == pid and a["empresa_id"] == eid and a.get("activo", True)
                    ),
                    None,
                )
                self._rows = [dict(row)] if row else []
                return

        if q.startswith("insert into lealtad_programa_empresas"):
            if len(params) == 10:
                pid, eid, rol, pac, pred, es_p, fa, act, c_at, u_at = params
                fb = None
            else:
                pid, eid, rol, pac, pred, es_p, fa, fb, act, c_at, u_at = params
            existing = next(
                (
                    a
                    for a in self._ldb.lealtad_programa_empresas
                    if a["programa_id"] == pid and a["empresa_id"] == eid
                ),
                None,
            )
            if existing:
                existing.update(
                    {
                        "rol_empresa": rol,
                        "permite_acumular": pac,
                        "permite_redimir": pred,
                        "es_programa_principal": es_p,
                        "fecha_adhesion": fa,
                        "fecha_baja": None,
                        "activo": True,
                        "updated_at": u_at,
                    }
                )
            else:
                self._ldb.lealtad_programa_empresas.append(
                    {
                        "id": self._ldb.next_id("lealtad_programa_empresas"),
                        "programa_id": pid,
                        "empresa_id": eid,
                        "rol_empresa": rol,
                        "permite_acumular": pac,
                        "permite_redimir": pred,
                        "es_programa_principal": es_p,
                        "fecha_adhesion": fa,
                        "fecha_baja": fb,
                        "activo": act,
                        "created_at": c_at,
                        "updated_at": u_at,
                    }
                )
            self.rowcount = 1
            self._rows = []
            return

        if q.startswith("update lealtad_programa_empresas set"):
            if "programa_id <> %s" in q:
                es_p, u_at, eid, pid = params
                for a in self._ldb.lealtad_programa_empresas:
                    if a["empresa_id"] == eid and a.get("es_programa_principal") and a.get("activo") and a["programa_id"] != pid:
                        a["es_programa_principal"] = es_p
                        a["updated_at"] = u_at
                        self.rowcount += 1
                self._rows = []
                return
            if "where programa_id = %s and activo = true" in q:
                act, es_p, fb, u_at, pid = params
                for a in self._ldb.lealtad_programa_empresas:
                    if a["programa_id"] == pid and a.get("activo"):
                        a["activo"] = act
                        a["es_programa_principal"] = es_p
                        a["fecha_baja"] = fb
                        a["updated_at"] = u_at
                        self.rowcount += 1
                self._rows = []
                return
            cols = _parse_set_clause(sql)
            pid, eid = params[-2], params[-1]
            vals = params[:-2]
            for a in self._ldb.lealtad_programa_empresas:
                if a["programa_id"] == pid and a["empresa_id"] == eid and a.get("activo"):
                    for c, v in zip(cols, vals):
                        a[c] = v
                    self.rowcount = 1
                    break
            self._rows = []
            return

        # ---- lealtad_reglas ----
        if "from lealtad_reglas r" in q and q.startswith("select"):
            mon_map = {m["id"]: m for m in self._ldb.monedas}
            emp_map = {e["id"]: e for e in self._ldb.empresas}

            def enrich_r(r: dict[str, Any]) -> dict[str, Any]:
                m = mon_map.get(r["moneda_id"], {})
                e = emp_map.get(r.get("empresa_id"), {})
                out = dict(r)
                out["moneda_codigo"] = m.get("codigo_iso")
                out["moneda_simbolo"] = m.get("simbolo")
                out["empresa_razon_social"] = e.get("razon_social")
                out["empresa_nombre_legal"] = e.get("nombre_legal")
                return out

            if "where r.id = %s and r.programa_id = %s" in q:
                rid, pid = params
                row = next(
                    (
                        r
                        for r in self._ldb.lealtad_reglas
                        if r["id"] == rid and r["programa_id"] == pid and r.get("deleted_at") is None
                    ),
                    None,
                )
                self._rows = [enrich_r(row)] if row else []
                return

            pid = params[0]
            rows = [
                r
                for r in self._ldb.lealtad_reglas
                if r["programa_id"] == pid and r.get("deleted_at") is None
            ]
            if "r.empresa_id is null or r.empresa_id = %s" in q:
                eid = params[1]
                rows = [r for r in rows if r.get("empresa_id") is None or r.get("empresa_id") == eid]
            rows.sort(key=lambda r: (0 if r.get("empresa_id") is None else 1, r["prioridad"], r["id"]))
            self._rows = [enrich_r(r) for r in rows]
            return

        if "from lealtad_reglas where programa_id = %s and activo = true" in q:
            pid, eid = params
            rows = [
                dict(r)
                for r in self._ldb.lealtad_reglas
                if r["programa_id"] == pid
                and r.get("activo", True)
                and r.get("deleted_at") is None
                and (r.get("empresa_id") is None or r.get("empresa_id") == eid)
            ]
            rows.sort(key=lambda r: (r["prioridad"], r["id"]))
            self._rows = rows
            return

        if q.startswith("insert into lealtad_reglas"):
            pid, eid, nom, tr, ppm, mb, cmin, mid, prio, fi, ff, act, c_at, u_at = params
            new_r = {
                "id": self._ldb.next_id("lealtad_reglas"),
                "programa_id": pid,
                "empresa_id": eid,
                "nombre": nom,
                "tipo_regla": tr,
                "puntos_por_monto": ppm,
                "monto_base": mb,
                "compra_minima": cmin,
                "moneda_id": mid,
                "prioridad": prio,
                "fecha_inicio": fi,
                "fecha_fin": ff,
                "activo": act,
                "created_at": c_at,
                "updated_at": u_at,
                "deleted_at": None,
            }
            self._ldb.lealtad_reglas.append(new_r)
            self._rows = [{"id": new_r["id"]}]
            self.rowcount = 1
            return

        if q.startswith("update lealtad_reglas set"):
            cols = _parse_set_clause(sql)
            rid, pid = params[-2], params[-1]
            vals = params[:-2]
            for r in self._ldb.lealtad_reglas:
                if r["id"] == rid and r["programa_id"] == pid and r.get("deleted_at") is None:
                    for c, v in zip(cols, vals):
                        r[c] = v
                    self.rowcount = 1
                    break
            self._rows = []
            return

        # ---- tercero_maestro helpers de Lealtad ----
        if "from tercero_maestro where id = %s and empresa_id = %s and deleted_at is null" in q:
            tid, eid = params
            row = next(
                (
                    t
                    for t in self._ldb.tercero_maestro
                    if t["id"] == tid and t["empresa_id"] == eid and t.get("deleted_at") is None
                ),
                None,
            )
            self._rows = [dict(row)] if row else []
            return

        if "from tercero_maestro tm join tercero_empresa_roles ter" in q:
            eid = params[0]
            cli_rids = {
                r["id"]
                for r in self._ldb.roles_tercero
                if r["codigo"].upper() == "CLIENTE" and r.get("deleted_at") is None
            }
            cli_tids = {
                x["tercero_id"] for x in self._ldb.tercero_empresa_roles if x["rol_id"] in cli_rids
            }
            rows = [
                t
                for t in self._ldb.tercero_maestro
                if t["empresa_id"] == eid
                and t.get("activo", True)
                and t.get("deleted_at") is None
                and t["id"] in cli_tids
            ]
            if "lower(tm.razon_social) like %s" in q:
                pat = params[1]
                rows = [
                    t
                    for t in rows
                    if _match_like(t.get("razon_social"), pat)
                    or _match_like(t.get("numero_identificacion"), pat)
                    or _match_like(t.get("email"), pat)
                ]
            rows.sort(key=lambda t: str(t["razon_social"]).lower())
            self._rows = [dict(t) for t in rows[:50]]
            return

        # ---- lealtad_miembros ----
        if "from lealtad_miembros" in q and q.startswith("select"):
            pa_map = {p["id"]: p for p in self._ldb.paises}

            def enrich_m(m: dict[str, Any]) -> dict[str, Any]:
                pa = pa_map.get(m["pais_id"], {})
                out = dict(m)
                out["pais_nombre"] = pa.get("nombre")
                out["pais_iso"] = pa.get("iso_alpha_2")
                return out

            if "where id = %s" in q or "where lm.id = %s" in q:
                (mid,) = params
                row = next((m for m in self._ldb.lealtad_miembros if m["id"] == mid), None)
                self._rows = [enrich_m(row)] if row else []
                return

            pid, td, nd = params
            row = next(
                (
                    m
                    for m in self._ldb.lealtad_miembros
                    if m["pais_id"] == pid
                    and str(m["tipo_identificacion"]).strip().upper() == td.upper()
                    and str(m["numero_identificacion"]).strip().lower() == nd.lower()
                ),
                None,
            )
            self._rows = [enrich_m(row)] if row else []
            return

        if q.startswith("insert into lealtad_miembros"):
            pid, td, nd, nom, email, tel, c_at, u_at = params
            new_m = {
                "id": self._ldb.next_id("lealtad_miembros"),
                "pais_id": pid,
                "tipo_identificacion": td,
                "numero_identificacion": nd,
                "nombre_completo": nom,
                "email": email,
                "telefono": tel,
                "created_at": c_at,
                "updated_at": u_at,
            }
            self._ldb.lealtad_miembros.append(new_m)
            self._rows = [{"id": new_m["id"]}]
            self.rowcount = 1
            return

        if q.startswith("update lealtad_miembros set"):
            cols = _parse_set_clause(sql)
            mid = params[-1]
            vals = params[:-1]
            for m in self._ldb.lealtad_miembros:
                if m["id"] == mid:
                    for c, v in zip(cols, vals):
                        m[c] = v
                    self.rowcount = 1
                    break
            self._rows = []
            return

        # ---- lealtad_cuentas ----
        if "from lealtad_cuentas" in q and q.startswith("select"):
            prog_map = {p["id"]: p for p in self._ldb.lealtad_programas if p.get("deleted_at") is None}
            mon_map = {m["id"]: m for m in self._ldb.monedas}
            mem_map = {m["id"]: m for m in self._ldb.lealtad_miembros}
            pa_map = {p["id"]: p for p in self._ldb.paises}

            def enrich_c(c: dict[str, Any]) -> dict[str, Any]:
                p = prog_map.get(c["programa_id"], {})
                mo = mon_map.get(p.get("moneda_referencia_id"), {})
                me = mem_map.get(c["miembro_id"], {})
                pa = pa_map.get(me.get("pais_id"), {})
                out = dict(c)
                out["programa_codigo"] = p.get("codigo")
                out["programa_nombre"] = p.get("nombre")
                out["programa_alcance"] = p.get("alcance")
                out["valor_punto_redencion"] = p.get("valor_punto_redencion")
                out["moneda_codigo"] = mo.get("codigo_iso")
                out["moneda_simbolo"] = mo.get("simbolo")
                out["miembro_nombre"] = me.get("nombre_completo")
                out["miembro_tipo_doc"] = me.get("tipo_identificacion")
                out["miembro_num_doc"] = me.get("numero_identificacion")
                out["miembro_email"] = me.get("email")
                out["miembro_telefono"] = me.get("telefono")
                out["miembro_pais_iso"] = pa.get("iso_alpha_2")
                return out

            if "where id = %s for update" in q:
                (cid,) = params
                row = next((c for c in self._ldb.lealtad_cuentas if c["id"] == cid), None)
                self._rows = [dict(row)] if row else []
                return
            if "where programa_id = %s and miembro_id = %s" in q:
                pid, mid = params
                row = next(
                    (c for c in self._ldb.lealtad_cuentas if c["programa_id"] == pid and c["miembro_id"] == mid),
                    None,
                )
                self._rows = [{"id": row["id"]}] if row else []
                return
            if "where lc.id = %s" in q and "lpe.empresa_id = %s" in q:
                eid, cid = params
                adh_pids = {
                    a["programa_id"]
                    for a in self._ldb.lealtad_programa_empresas
                    if a["empresa_id"] == eid and a.get("activo", True)
                }
                row = next(
                    (c for c in self._ldb.lealtad_cuentas if c["id"] == cid and c["programa_id"] in adh_pids),
                    None,
                )
                self._rows = [{"id": row["id"]}] if row else []
                return
            if "where lc.id = %s" in q:
                (cid,) = params
                row = next((c for c in self._ldb.lealtad_cuentas if c["id"] == cid), None)
                self._rows = [enrich_c(row)] if row else []
                return
            if "where lc.miembro_id = %s and lc.estado = %s" in q:
                eid, est_prog, mid, est_cta = params
                adh_map = {
                    a["programa_id"]: a
                    for a in self._ldb.lealtad_programa_empresas
                    if a["empresa_id"] == eid and a.get("activo", True)
                }
                cands = []
                for c in self._ldb.lealtad_cuentas:
                    if c["miembro_id"] == mid and c["estado"] == est_cta and c["programa_id"] in adh_map:
                        p = prog_map.get(c["programa_id"])
                        if p and p["estado"] == est_prog:
                            a = adh_map[c["programa_id"]]
                            mo = mon_map.get(p["moneda_referencia_id"], {})
                            cands.append(
                                (
                                    not a.get("es_programa_principal", False),
                                    not p.get("es_sistema", False),
                                    c["id"],
                                    {
                                        "cuenta_id": c["id"],
                                        "programa_id": p["id"],
                                        "programa_codigo": p["codigo"],
                                        "programa_nombre": p["nombre"],
                                        "saldo_puntos": c["saldo_puntos"],
                                        "valor_punto_redencion": p["valor_punto_redencion"],
                                        "moneda_codigo": mo.get("codigo_iso", ""),
                                        "moneda_simbolo": mo.get("simbolo", ""),
                                        "permite_acumular": a["permite_acumular"],
                                        "permite_redimir": a["permite_redimir"],
                                    },
                                )
                            )
                cands.sort(key=lambda x: x[:3])
                self._rows = [cands[0][3]] if cands else []
                return

            # Listar cuentas para empresa
            idx = 0
            eid = params[idx]
            idx += 1
            adh_pids = {
                a["programa_id"]
                for a in self._ldb.lealtad_programa_empresas
                if a["empresa_id"] == eid and a.get("activo", True)
            }
            rows = [c for c in self._ldb.lealtad_cuentas if c["programa_id"] in adh_pids]
            if "lc.programa_id = %s" in q:
                v = params[idx]
                idx += 1
                rows = [c for c in rows if c["programa_id"] == v]
            if "lc.estado = %s" in q:
                v = params[idx]
                idx += 1
                rows = [c for c in rows if c["estado"] == v]
            if "lower(lm.nombre_completo) like %s" in q:
                pat = params[idx]
                rows = [
                    c
                    for c in rows
                    if _match_like(mem_map.get(c["miembro_id"], {}).get("nombre_completo"), pat)
                    or _match_like(mem_map.get(c["miembro_id"], {}).get("numero_identificacion"), pat)
                    or _match_like(mem_map.get(c["miembro_id"], {}).get("email"), pat)
                ]
            rows.sort(key=lambda c: (c.get("updated_at") or now, c["id"]), reverse=True)
            self._rows = [enrich_c(c) for c in rows]
            return

        if q.startswith("insert into lealtad_cuentas"):
            pid, mid, saldo, est, c_at, u_at = params
            exists = any(
                c["programa_id"] == pid and c["miembro_id"] == mid
                for c in self._ldb.lealtad_cuentas
            )
            if exists:
                if "on conflict" in q:
                    self._rows = []
                    return
                raise UniqueViolation("duplicate cuenta")
            new_c = {
                "id": self._ldb.next_id("lealtad_cuentas"),
                "programa_id": pid,
                "miembro_id": mid,
                "saldo_puntos": saldo,
                "estado": est,
                "created_at": c_at,
                "updated_at": u_at,
            }
            self._ldb.lealtad_cuentas.append(new_c)
            self._rows = [{"id": new_c["id"]}]
            self.rowcount = 1
            return

        if q.startswith("update lealtad_cuentas set"):
            cols = _parse_set_clause(sql)
            cid = params[-1]
            vals = params[:-1]
            for c in self._ldb.lealtad_cuentas:
                if c["id"] == cid:
                    for col, v in zip(cols, vals):
                        c[col] = v
                    self.rowcount = 1
                    break
            self._rows = []
            return

        # ---- lealtad_transacciones & lealtad_redenciones ----
        if "from lealtad_transacciones lt join empresas e" in q:
            idx = 0
            pid = params[idx]
            idx += 1
            rows = [t for t in self._ldb.lealtad_transacciones if t["programa_id"] == pid]
            if "lt.created_at >= %s" in q:
                dt = params[idx]
                idx += 1
                rows = [t for t in rows if t["created_at"] >= dt]
            if "lt.created_at < %s" in q:
                dt = params[idx]
                idx += 1
                rows = [t for t in rows if t["created_at"] < dt]
            emp_map = {e["id"]: e for e in self._ldb.empresas}
            groups: dict[int, list[dict[str, Any]]] = {}
            for t in rows:
                groups.setdefault(t["empresa_id"], []).append(t)
            out = []
            for eid, items in groups.items():
                e = emp_map.get(eid, {})
                em = sum(int(x["puntos"]) for x in items if x["tipo_transaccion"] in ("ACUMULACION", "AJUSTE_POSITIVO"))
                red = sum(-int(x["puntos"]) for x in items if x["tipo_transaccion"] == "REDENCION")
                rev = sum(int(x["puntos"]) for x in items if x["tipo_transaccion"] == "REVERSO")
                venc = sum(-int(x["puntos"]) for x in items if x["tipo_transaccion"] == "VENCIMIENTO")
                out.append(
                    {
                        "empresa_id": eid,
                        "empresa_nombre": e.get("razon_social") or e.get("nombre_legal") or "",
                        "empresa_nit": e.get("identificador_fiscal") or "",
                        "puntos_emitidos": em,
                        "puntos_redimidos": red,
                        "puntos_reversados": rev,
                        "puntos_vencidos": venc,
                        "total_transacciones": len(items),
                    }
                )
            out.sort(key=lambda x: (-x["puntos_emitidos"], x["empresa_nombre"]))
            self._rows = out
            return

        if "from lealtad_transacciones where programa_id = %s and puntos > 0" in q:
            pid, cutoff = params
            rows = [
                {"id": t["id"], "cuenta_id": t["cuenta_id"], "puntos": t["puntos"]}
                for t in self._ldb.lealtad_transacciones
                if t["programa_id"] == pid
                and int(t["puntos"]) > 0
                and t.get("fecha_vencimiento") is not None
                and t["fecha_vencimiento"] <= cutoff
                and not bool(t.get("vencimiento_procesado", False))
            ]
            rows.sort(key=lambda x: (x["cuenta_id"], x["id"]))
            self._rows = rows
            return

        if "from lealtad_transacciones lt" in q and q.startswith("select"):
            emp_map = {e["id"]: e for e in self._ldb.empresas}
            reg_map = {r["id"]: r for r in self._ldb.lealtad_reglas}
            us_map = {u["id"]: u for u in self._ldb.usuarios}

            def enrich_tx(t: dict[str, Any]) -> dict[str, Any]:
                e = emp_map.get(t["empresa_id"], {})
                r = reg_map.get(t.get("regla_id"), {})
                u = us_map.get(t["created_by"], {})
                out = dict(t)
                out["empresa_razon_social"] = e.get("razon_social")
                out["empresa_nombre_legal"] = e.get("nombre_legal")
                out["regla_nombre"] = r.get("nombre")
                out["usuario_nombres"] = u.get("nombres")
                out["usuario_apellidos"] = u.get("apellidos")
                out["usuario_username"] = u.get("nombre_usuario")
                return out

            if "where lt.id = %s" in q:
                (tid,) = params
                row = next((t for t in self._ldb.lealtad_transacciones if t["id"] == tid), None)
                self._rows = [enrich_tx(row)] if row else []
                return
            if "where lt.cuenta_id = %s" in q:
                (cid,) = params
                rows = [t for t in self._ldb.lealtad_transacciones if t["cuenta_id"] == cid]
                rows.sort(key=lambda t: (t["created_at"], t["id"]), reverse=True)
                self._rows = [enrich_tx(t) for t in rows[:100]]
                return

        if q.startswith("update lealtad_transacciones set vencimiento_procesado"):
            val, ids = params
            id_set = set(ids)
            for t in self._ldb.lealtad_transacciones:
                if t["id"] in id_set:
                    t["vencimiento_procesado"] = val
                    self.rowcount += 1
            self._rows = []
            return

        if q.startswith("insert into lealtad_transacciones") and len(params) == 13:
            cid, pid, eid, sid, vid, rid, tipo, pts, sp, fv, obs, cby, c_at = params
            new_t = {
                "id": self._ldb.next_id("lealtad_transacciones"),
                "cuenta_id": cid,
                "programa_id": pid,
                "empresa_id": eid,
                "sucursal_id": sid,
                "venta_id": vid,
                "regla_id": rid,
                "tipo_transaccion": tipo,
                "puntos": pts,
                "saldo_posterior": sp,
                "fecha_vencimiento": fv,
                "vencimiento_procesado": False,
                "observaciones": obs,
                "created_by": cby,
                "created_at": c_at,
            }
            self._ldb.lealtad_transacciones.append(new_t)
            self._rows = [{"id": new_t["id"]}]
            self.rowcount = 1
            return

        if q.startswith("insert into lealtad_redenciones") and len(params) == 12:
            cid, tx_id, eid, sid, vid, pts, monto, mid, est, obs, cby, c_at = params
            new_red = {
                "id": self._ldb.next_id("lealtad_redenciones"),
                "cuenta_id": cid,
                "transaccion_id": tx_id,
                "empresa_id": eid,
                "sucursal_id": sid,
                "venta_id": vid,
                "puntos_redimidos": pts,
                "monto_descontado": monto,
                "moneda_id": mid,
                "estado": est,
                "observaciones": obs,
                "created_by": cby,
                "created_at": c_at,
            }
            self._ldb.lealtad_redenciones.append(new_red)
            self._rows = [{"id": new_red["id"]}]
            self.rowcount = 1
            return

        super().execute(sql, params)


def build_lealtad_db() -> FakeLealtadDB:
    """Construye un FakeLealtadDB completo con plan global sistema, adhesiones, reglas y miembro."""
    base = build_operacion_db()
    now = datetime.now(timezone.utc)
    db = FakeLealtadDB(**base.__dict__)

    db.paises = [
        {"id": 1, "nombre": "Colombia", "iso_alpha_2": "CO"},
        {"id": 2, "nombre": "México", "iso_alpha_2": "MX"},
    ]
    for e in db.empresas:
        e.setdefault("nombre_legal", e["razon_social"])

    db.lealtad_programas = [
        {
            "id": 1,
            "codigo": "LEALTAD_TESSERAK",
            "nombre": "Lealtad Tesserak",
            "descripcion": "Plan de coalición global de la plataforma",
            "alcance": "GLOBAL",
            "empresa_propietaria_id": None,
            "usuario_administrador_id": None,
            "es_sistema": True,
            "moneda_referencia_id": 1,
            "valor_punto_redencion": 10.0,
            "dias_vencimiento": 365,
            "estado": "ACTIVO",
            "fecha_inicio": datetime(2025, 1, 1, tzinfo=timezone.utc),
            "fecha_fin": None,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
    ]
    db.lealtad_programa_empresas = [
        {
            "id": 1,
            "programa_id": 1,
            "empresa_id": 1,
            "rol_empresa": "ALIADA",
            "permite_acumular": True,
            "permite_redimir": True,
            "es_programa_principal": True,
            "fecha_adhesion": now,
            "fecha_baja": None,
            "activo": True,
            "created_at": now,
            "updated_at": now,
        }
    ]
    db.lealtad_reglas = [
        {
            "id": 1,
            "programa_id": 1,
            "empresa_id": None,
            "nombre": "Regla Base Global",
            "tipo_regla": "POR_MONTO",
            "puntos_por_monto": 1.0,
            "monto_base": 1000.0,
            "compra_minima": 0.0,
            "moneda_id": 1,
            "prioridad": 10,
            "fecha_inicio": datetime(2025, 1, 1, tzinfo=timezone.utc),
            "fecha_fin": None,
            "activo": True,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
    ]
    db.lealtad_miembros = [
        {
            "id": 1,
            "pais_id": 1,
            "tipo_identificacion": "CC",
            "numero_identificacion": "1010101010",
            "nombre_completo": "Cliente Frecuente",
            "email": "cliente@demo.co",
            "telefono": "3001234567",
            "created_at": now,
            "updated_at": now,
        }
    ]
    db.lealtad_cuentas = [
        {
            "id": 1,
            "programa_id": 1,
            "miembro_id": 1,
            "saldo_puntos": 100,
            "estado": "ACTIVA",
            "created_at": now,
            "updated_at": now,
        }
    ]
    db.lealtad_transacciones = []
    db.lealtad_redenciones = []

    # Usuario admin global (ipalenciab) para pruebas de plan GLOBAL
    pw_hash = db.usuarios[0]["password_hash"]
    db.usuarios.append(
        {
            "id": 103,
            "key": "55555555-5555-4555-8555-555555555555",
            "empresa_id": 1,
            "nombre_usuario": "ipalenciab",
            "nombres": "Iván",
            "apellidos": "Palencia",
            "email": "ipalenciab@tesserak.co",
            "password_hash": pw_hash,
            "activo": True,
            "deleted_at": None,
            "ultimo_login_at": None,
        }
    )
    db.usuario_roles.append({"usuario_id": 103, "rol_id": 1})
    db.usuario_sucursales.append(
        {"usuario_id": 103, "sucursal_id": 10, "empresa_id": 1, "es_principal": True}
    )
    return db
