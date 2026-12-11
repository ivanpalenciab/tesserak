"""Fake transaccional en memoria para Empresas, Usuarios y Consecutivos."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from psycopg.errors import UniqueViolation

from tests.fake_lealtad_db import (
    FakeLealtadDB,
    _FakeLealtadCursor,
    _TransactionalLealtadConnection,
    build_lealtad_db,
)
from tests.fake_operacion_db import _match_ilike, _parse_set_clause


@dataclass
class FakeAdminDB(FakeLealtadDB):
    """Extiende FakeLealtadDB con soporte SQL completo para Empresas, Usuarios y Consecutivos."""

    @contextmanager
    def connection(self):
        conn = _TransactionalAdminConnection(self)
        yield conn


class _TransactionalAdminConnection(_TransactionalLealtadConnection):
    @contextmanager
    def cursor(self):
        yield _FakeAdminCursor(self._db)


class _FakeAdminCursor(_FakeLealtadCursor):
    def __init__(self, db: FakeAdminDB) -> None:
        super().__init__(db)
        self._adb = db

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        q = " ".join(sql.split()).lower()
        self.rowcount = 0
        now = datetime.now(timezone.utc)

        # =====================================================================
        # EMPRESAS, SUCURSALES Y MÉTODOS DE PAGO
        # =====================================================================
        if "from empresas where id = %s and deleted_at is null" in q:
            (eid,) = params
            row = next(
                (e for e in self._adb.empresas if e["id"] == eid and e.get("deleted_at") is None),
                None,
            )
            self._rows = [dict(row)] if row else []
            return

        if q.startswith("update empresas set"):
            cols = _parse_set_clause(sql)
            eid = params[-1]
            vals = params[:-1]
            for e in self._adb.empresas:
                if e["id"] == eid and e.get("deleted_at") is None:
                    for c, v in zip(cols, vals):
                        if c == "identificador_fiscal" and any(
                            o["id"] != eid
                            and o["identificador_fiscal"].lower() == str(v).lower()
                            and o.get("deleted_at") is None
                            for o in self._adb.empresas
                        ):
                            raise UniqueViolation("ux_empresas_identificador_fiscal")
                        e[c] = v
                    self.rowcount = 1
                    break
            self._rows = []
            return

        if "from sucursales where" in q and q.startswith("select"):
            if "count(*) as total" in q:
                (eid,) = params
                cnt = sum(
                    1 for s in self._adb.sucursales if s["empresa_id"] == eid and s.get("deleted_at") is None
                )
                self._rows = [{"total": cnt}]
                return
            if "id = any(%s) and deleted_at is null" in q and "empresa_id = %s" in q:
                eid, ids = params
                id_set = set(ids)
                rows = [
                    dict(s)
                    for s in self._adb.sucursales
                    if s["empresa_id"] == eid
                    and s["id"] in id_set
                    and s.get("deleted_at") is None
                    and s.get("activo", True)
                ]
                rows.sort(key=lambda s: s["id"])
                self._rows = rows
                return
            if "where id = any(%s) and deleted_at is null" in q:
                (ids,) = params
                id_set = set(ids)
                self._rows = [
                    {"id": s["id"], "empresa_id": s["empresa_id"]}
                    for s in self._adb.sucursales
                    if s["id"] in id_set and s.get("deleted_at") is None
                ]
                return
            if "where empresa_id = %s and id = %s and deleted_at is null" in q:
                eid, sid = params
                row = next(
                    (
                        s
                        for s in self._adb.sucursales
                        if s["empresa_id"] == eid and s["id"] == sid and s.get("deleted_at") is None
                    ),
                    None,
                )
                self._rows = [dict(row)] if row else []
                return
            if "select id, nombre from sucursales where empresa_id = %s" in q:
                (eid,) = params
                rows = [
                    {"id": s["id"], "nombre": s["nombre"]}
                    for s in self._adb.sucursales
                    if s["empresa_id"] == eid and s.get("deleted_at") is None and s.get("activo", True)
                ]
                rows.sort(key=lambda s: s["id"])
                self._rows = rows
                return
            if "select id, empresa_id, ciudad_id, nombre" in q:
                (eid,) = params
                rows = [
                    dict(s)
                    for s in self._adb.sucursales
                    if s["empresa_id"] == eid and s.get("deleted_at") is None
                ]
                rows.sort(key=lambda s: s["id"])
                self._rows = rows
                return

        if q.startswith("insert into sucursales"):
            eid, cid, nom, desc, act, c_at, u_at = params
            new_s = {
                "id": self._adb.next_id("sucursales"),
                "empresa_id": eid,
                "ciudad_id": cid,
                "nombre": nom,
                "direccion": desc,
                "activo": act,
                "created_at": c_at,
                "updated_at": u_at,
                "deleted_at": None,
            }
            self._adb.sucursales.append(new_s)
            self._rows = [{"id": new_s["id"]}]
            self.rowcount = 1
            return

        if q.startswith("update sucursales set"):
            cols = _parse_set_clause(sql)
            eid, sid = params[-2], params[-1]
            vals = params[:-2]
            for s in self._adb.sucursales:
                if s["empresa_id"] == eid and s["id"] == sid and s.get("deleted_at") is None:
                    for c, v in zip(cols, vals):
                        s[c] = v
                    self.rowcount = 1
                    break
            self._rows = []
            return

        if "from metodos_pago where" in q and q.startswith("select"):
            if "where empresa_id = %s and id = %s and deleted_at is null" in q:
                eid, mid = params
                row = next(
                    (
                        m
                        for m in self._adb.metodos_pago
                        if m["empresa_id"] == eid and m["id"] == mid and m.get("deleted_at") is None
                    ),
                    None,
                )
                self._rows = [dict(row)] if row else []
                return
            if "lower(nombre) = lower(%s)" not in q:
                eid = params[0]
                rows = [
                    dict(m)
                    for m in self._adb.metodos_pago
                    if m["empresa_id"] == eid and m.get("deleted_at") is None
                ]
                if "activo = %s" in q:
                    act = params[1]
                    rows = [m for m in rows if bool(m["activo"]) == bool(act)]
                rows.sort(key=lambda m: (not bool(m.get("es_defecto")), m["nombre"].lower(), m["id"]))
                self._rows = rows
                return

        if q.startswith("insert into metodos_pago") and len(params) == 7:
            eid, nom, desc, es_def, act, c_at, u_at = params
            if any(
                m["empresa_id"] == eid
                and m["nombre"].lower() == nom.lower()
                and m.get("deleted_at") is None
                for m in self._adb.metodos_pago
            ):
                raise UniqueViolation("duplicate metodo_pago")
            new_m = {
                "id": self._adb.next_id("metodos_pago"),
                "empresa_id": eid,
                "nombre": nom,
                "descripcion": desc,
                "es_defecto": es_def,
                "activo": act,
                "created_at": c_at,
                "updated_at": u_at,
                "deleted_at": None,
            }
            self._adb.metodos_pago.append(new_m)
            self._rows = [{"id": new_m["id"]}]
            self.rowcount = 1
            return

        if q.startswith("update metodos_pago set"):
            cols = _parse_set_clause(sql)
            eid, mid = params[-2], params[-1]
            vals = params[:-2]
            for m in self._adb.metodos_pago:
                if m["empresa_id"] == eid and m["id"] == mid and m.get("deleted_at") is None:
                    for c, v in zip(cols, vals):
                        if c == "nombre" and any(
                            o["id"] != mid
                            and o["empresa_id"] == eid
                            and o["nombre"].lower() == str(v).lower()
                            and o.get("deleted_at") is None
                            for o in self._adb.metodos_pago
                        ):
                            raise UniqueViolation("duplicate metodo_pago")
                        m[c] = v
                    self.rowcount = 1
                    break
            self._rows = []
            return

        # =====================================================================
        # USUARIOS, ROLES_SISTEMA, USUARIO_ROLES Y USUARIO_SUCURSALES
        # =====================================================================
        if "from roles_sistema" in q and q.startswith("select"):
            if "join usuario_roles ur" in q and "rs.nombre" in q:
                (uid,) = params
                rids = {ur["rol_id"] for ur in self._adb.usuario_roles if ur["usuario_id"] == uid}
                rows = [
                    dict(r)
                    for r in self._adb.roles_sistema
                    if r["id"] in rids and r.get("activo", True)
                ]
                rows.sort(key=lambda r: r["id"])
                self._rows = rows
                return
            if "where id = any(%s) and activo = true" in q:
                (rids,) = params
                id_set = set(rids)
                rows = [
                    dict(r)
                    for r in self._adb.roles_sistema
                    if r["id"] in id_set and r.get("activo", True)
                ]
                rows.sort(key=lambda r: r["id"])
                self._rows = rows
                return
            if "where upper(codigo) = %s and activo = true" in q:
                (cod,) = params
                row = next(
                    (
                        r
                        for r in self._adb.roles_sistema
                        if r["codigo"].upper() == cod.upper() and r.get("activo", True)
                    ),
                    None,
                )
                self._rows = [dict(row)] if row else []
                return
            if "where activo = true order by id asc" in q:
                rows = [dict(r) for r in self._adb.roles_sistema if r.get("activo", True)]
                rows.sort(key=lambda r: r["id"])
                self._rows = rows
                return

        if "select us.sucursal_id from usuario_sucursales us join sucursales s" in q:
            (uid,) = params
            act_sucs = {
                s["id"] for s in self._adb.sucursales if s.get("deleted_at") is None and s.get("activo", True)
            }
            rows = [
                us
                for us in self._adb.usuario_sucursales
                if us["usuario_id"] == uid and us["sucursal_id"] in act_sucs
            ]
            rows.sort(key=lambda us: (not bool(us.get("es_principal")), us["sucursal_id"]))
            self._rows = [{"sucursal_id": us["sucursal_id"]} for us in rows]
            return

        if q.startswith("delete from usuario_sucursales where usuario_id = %s"):
            (uid,) = params
            self._adb.usuario_sucursales = [
                x for x in self._adb.usuario_sucursales if x["usuario_id"] != uid
            ]
            self._rows = []
            return

        if q.startswith("insert into usuario_sucursales"):
            uid, sid, eid, es_p = params
            self._adb.usuario_sucursales.append(
                {"usuario_id": uid, "sucursal_id": sid, "empresa_id": eid, "es_principal": es_p}
            )
            self.rowcount = 1
            self._rows = []
            return

        if q.startswith("delete from usuario_roles where usuario_id = %s"):
            (uid,) = params
            self._adb.usuario_roles = [x for x in self._adb.usuario_roles if x["usuario_id"] != uid]
            self._rows = []
            return

        if q.startswith("insert into usuario_roles"):
            uid, rid = params
            self._adb.usuario_roles.append({"usuario_id": uid, "rol_id": rid})
            self.rowcount = 1
            self._rows = []
            return

        if "from usuarios where id = %s and deleted_at is null" in q and "password_hash" in q:
            (uid,) = params
            row = next(
                (u for u in self._adb.usuarios if u["id"] == uid and u.get("deleted_at") is None),
                None,
            )
            self._rows = [dict(row)] if row else []
            return

        if "from usuarios u where u.empresa_id = %s" in q and q.startswith("select"):
            is_count = "count(*) as total" in q
            idx = 0
            eid = params[idx]
            idx += 1
            rows = [
                u for u in self._adb.usuarios if u["empresa_id"] == eid and u.get("deleted_at") is None
            ]
            if "us.sucursal_id = any(%s)" in q:
                allowed = set(params[idx])
                idx += 1
                allowed_uids = {
                    us["usuario_id"] for us in self._adb.usuario_sucursales if us["sucursal_id"] in allowed
                }
                rows = [u for u in rows if u["id"] in allowed_uids]
            if "us.sucursal_id = %s" in q:
                sid = params[idx]
                idx += 1
                uids = {us["usuario_id"] for us in self._adb.usuario_sucursales if us["sucursal_id"] == sid}
                rows = [u for u in rows if u["id"] in uids]
            if "u.activo = %s" in q:
                act = params[idx]
                idx += 1
                rows = [u for u in rows if bool(u["activo"]) == bool(act)]
            if "u.nombre_usuario ilike %s" in q:
                pat = params[idx]
                idx += 4
                rows = [
                    u
                    for u in rows
                    if _match_ilike(u.get("nombre_usuario"), pat)
                    or _match_ilike(u.get("nombres"), pat)
                    or _match_ilike(u.get("apellidos"), pat)
                    or _match_ilike(u.get("email"), pat)
                ]
            if is_count:
                self._rows = [{"total": len(rows)}]
                return
            limit, offset = params[idx], params[idx + 1]
            rows.sort(key=lambda u: u["id"], reverse=True)
            self._rows = [dict(u) for u in rows[offset : offset + limit]]
            return

        if q.startswith("insert into usuarios"):
            key_val, eid, nu, nom, ap, em, pwh, act, c_at, u_at = params
            if any(
                u["empresa_id"] == eid
                and u["email"].lower() == em.lower()
                and u.get("deleted_at") is None
                for u in self._adb.usuarios
            ):
                raise UniqueViolation("ux_usuarios_email")
            if any(
                u["empresa_id"] == eid
                and u["nombre_usuario"].lower() == nu.lower()
                and u.get("deleted_at") is None
                for u in self._adb.usuarios
            ):
                raise UniqueViolation("ux_usuarios_nombre_usuario")
            new_u = {
                "id": self._adb.next_id("usuarios"),
                "key": key_val,
                "empresa_id": eid,
                "nombre_usuario": nu,
                "nombres": nom,
                "apellidos": ap,
                "email": em,
                "password_hash": pwh,
                "activo": act,
                "ultimo_login_at": None,
                "created_at": c_at,
                "updated_at": u_at,
                "deleted_at": None,
            }
            self._adb.usuarios.append(new_u)
            self._rows = [{"id": new_u["id"]}]
            self.rowcount = 1
            return

        if q.startswith("update usuarios set") and "ultimo_login_at" not in q:
            cols = _parse_set_clause(sql)
            uid = params[-1]
            vals = params[:-1]
            for u in self._adb.usuarios:
                if u["id"] == uid and u.get("deleted_at") is None:
                    for c, v in zip(cols, vals):
                        if c == "email" and any(
                            o["id"] != uid
                            and o["empresa_id"] == u["empresa_id"]
                            and o["email"].lower() == str(v).lower()
                            and o.get("deleted_at") is None
                            for o in self._adb.usuarios
                        ):
                            raise UniqueViolation("ux_usuarios_email")
                        if c == "nombre_usuario" and any(
                            o["id"] != uid
                            and o["empresa_id"] == u["empresa_id"]
                            and o["nombre_usuario"].lower() == str(v).lower()
                            and o.get("deleted_at") is None
                            for o in self._adb.usuarios
                        ):
                            raise UniqueViolation("ux_usuarios_nombre_usuario")
                        u[c] = v
                    self.rowcount = 1
                    break
            self._rows = []
            return

        # =====================================================================
        # CONSECUTIVOS (tipos_documento & secuencias_documento)
        # =====================================================================
        if "from tipos_documento" in q and q.startswith("select"):
            if "where id = %s" in q:
                (tid,) = params
                row = next((t for t in self._adb.tipos_documento if t["id"] == tid), None)
                self._rows = [dict(row)] if row else []
                return
            if "order by id asc" in q:
                rows = sorted(self._adb.tipos_documento, key=lambda t: t["id"])
                self._rows = [dict(r) for r in rows]
                return

        if q.startswith("insert into tipos_documento"):
            cod, nom, desc, pref, act, c_at, u_at = params
            if any(t["codigo"].upper() == cod.upper() for t in self._adb.tipos_documento):
                raise UniqueViolation("uq_tipos_documento_codigo")
            new_td = {
                "id": self._adb.next_id("tipos_documento"),
                "codigo": cod,
                "nombre": nom,
                "descripcion": desc,
                "prefijo_defecto": pref,
                "activo": act,
                "created_at": c_at,
                "updated_at": u_at,
            }
            self._adb.tipos_documento.append(new_td)
            self._rows = [{"id": new_td["id"]}]
            self.rowcount = 1
            return

        if "from secuencias_documento s" in q and q.startswith("select"):
            td_map = {t["id"]: t for t in self._adb.tipos_documento}

            def enrich_seq(s: dict[str, Any]) -> dict[str, Any]:
                td = td_map.get(s["tipo_documento_id"], {})
                out = dict(s)
                out["tipo_codigo"] = td.get("codigo", "")
                out["tipo_nombre"] = td.get("nombre", td.get("codigo", ""))
                return out

            if "where s.empresa_id = %s and s.id = %s" in q:
                eid, sid = params
                row = next(
                    (s for s in self._adb.secuencias_documento if s["empresa_id"] == eid and s["id"] == sid),
                    None,
                )
                self._rows = [enrich_seq(row)] if row else []
                return
            (eid,) = params
            rows = [s for s in self._adb.secuencias_documento if s["empresa_id"] == eid]
            rows.sort(key=lambda s: (s["tipo_documento_id"], s["id"]))
            self._rows = [enrich_seq(s) for s in rows]
            return

        if q.startswith("insert into secuencias_documento") and len(params) == 10:
            eid, td_id, pref, sig, rel, frec, clave, act, c_at, u_at = params
            if any(
                s["empresa_id"] == eid and s["tipo_documento_id"] == td_id
                for s in self._adb.secuencias_documento
            ):
                raise UniqueViolation("uq_secuencias_empresa_tipo")
            new_seq = {
                "id": self._adb.next_id("secuencias_documento"),
                "empresa_id": eid,
                "tipo_documento_id": td_id,
                "prefijo": pref,
                "siguiente_numero": sig,
                "longitud_relleno": rel,
                "frecuencia_reinicio": frec,
                "clave_periodo": clave,
                "activo": act,
                "created_at": c_at,
                "updated_at": u_at,
            }
            self._adb.secuencias_documento.append(new_seq)
            self._rows = [{"id": new_seq["id"]}]
            self.rowcount = 1
            return

        if q.startswith("update secuencias_documento set"):
            cols = _parse_set_clause(sql)
            eid, sid = params[-2], params[-1]
            vals = params[:-2]
            for s in self._adb.secuencias_documento:
                if s["empresa_id"] == eid and s["id"] == sid:
                    for c, v in zip(cols, vals):
                        s[c] = v
                    self.rowcount = 1
                    break
            self._rows = []
            return

        super().execute(sql, params)


def build_admin_db() -> FakeAdminDB:
    """Construye FakeAdminDB con ADMINISTRADOR_SUCURSAL (sucursal 10) y secuencias base."""
    base = build_lealtad_db()
    now = datetime.now(timezone.utc)
    db = FakeAdminDB(**base.__dict__)

    for r in db.roles_sistema:
        r.setdefault("nombre", r["codigo"].replace("_", " ").title())
        r.setdefault("descripcion", None)

    for td in db.tipos_documento:
        td.setdefault("nombre", td["codigo"].title())
        td.setdefault("descripcion", None)
        td.setdefault("created_at", now)
        td.setdefault("updated_at", now)

    # Agregar usuario ADMINISTRADOR_SUCURSAL en sucursal 10
    pw_hash = db.usuarios[0]["password_hash"]
    db.usuarios.append(
        {
            "id": 104,
            "key": "66666666-6666-4666-8666-666666666666",
            "empresa_id": 1,
            "nombre_usuario": "admin_suc10",
            "nombres": "Sandra",
            "apellidos": "Sucursal",
            "email": "admin_suc10@demo.co",
            "password_hash": pw_hash,
            "activo": True,
            "deleted_at": None,
            "ultimo_login_at": None,
            "created_at": now,
            "updated_at": now,
        }
    )
    db.usuario_roles.append({"usuario_id": 104, "rol_id": 3})  # ADMINISTRADOR_SUCURSAL
    db.usuario_sucursales.append(
        {"usuario_id": 104, "sucursal_id": 10, "empresa_id": 1, "es_principal": True}
    )
    return db
