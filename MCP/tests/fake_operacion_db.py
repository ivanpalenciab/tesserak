"""Fake transaccional en memoria para Terceros, Productos, Precios e Inventario."""

from __future__ import annotations

import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

from psycopg.errors import UniqueViolation

from tests.fake_crm_db import FakeCRMDB, _FakeCRMCursor, _TransactionalCRMConnection, build_crm_db


def _match_ilike(value: Any, pattern: str) -> bool:
    if value is None:
        return False
    needle = pattern.strip("%").replace("\\%", "%").replace("\\_", "_").lower()
    return needle in str(value).lower()


def _parse_set_clause(sql: str) -> list[str]:
    m = re.search(r"\bset\s+(.*?)\s+where\b", sql, flags=re.IGNORECASE | re.DOTALL)
    if not m:
        return []
    parts = [p.strip() for p in m.group(1).split(",")]
    return [p.split("=")[0].strip() for p in parts if "=" in p]


@dataclass
class FakeOperacionDB(FakeCRMDB):
    """Extiende FakeCRMDB con catálogos de Productos, Servicios, Precios e Inventario."""

    metodos_valoracion: list[dict[str, Any]] = field(default_factory=list)
    modalidades_servicio: list[dict[str, Any]] = field(default_factory=list)
    unidades_medida: list[dict[str, Any]] = field(default_factory=list)
    categorias_producto: list[dict[str, Any]] = field(default_factory=list)
    marcas: list[dict[str, Any]] = field(default_factory=list)
    servicios: list[dict[str, Any]] = field(default_factory=list)
    com_compras: list[dict[str, Any]] = field(default_factory=list)
    com_compras_detalle: list[dict[str, Any]] = field(default_factory=list)

    @contextmanager
    def connection(self):
        conn = _TransactionalOperacionConnection(self)
        yield conn


class _TransactionalOperacionConnection(_TransactionalCRMConnection):
    @contextmanager
    def cursor(self):
        yield _FakeOperacionCursor(self._db)


class _FakeOperacionCursor(_FakeCRMCursor):
    def __init__(self, db: FakeOperacionDB) -> None:
        super().__init__(db)
        self._odb = db

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        q = " ".join(sql.split()).lower()
        self.rowcount = 0
        now = datetime.now(timezone.utc)

        # =====================================================================
        # TERCEROS & ROLES_TERCERO
        # =====================================================================
        if "from roles_tercero" in q and q.startswith("select"):
            if "count(*) as total" in q and "id = any(%s)" in q:
                (rids,) = params
                id_set = set(rids)
                cnt = sum(
                    1
                    for r in self._odb.roles_tercero
                    if r["id"] in id_set and r.get("activo", True) and r.get("deleted_at") is None
                )
                self._rows = [{"total": cnt}]
                return
            if "where upper(codigo) = %s" in q:
                (cod,) = params
                row = next(
                    (
                        r
                        for r in self._odb.roles_tercero
                        if r["codigo"].upper() == cod.upper() and r.get("deleted_at") is None
                    ),
                    None,
                )
                self._rows = [{"id": row["id"]}] if row else []
                return
            if "where id = %s and deleted_at is null" in q:
                (rid,) = params
                row = next(
                    (r for r in self._odb.roles_tercero if r["id"] == rid and r.get("deleted_at") is None),
                    None,
                )
                self._rows = [dict(row)] if row else []
                return
            # Listar roles
            rows = [r for r in self._odb.roles_tercero if r.get("deleted_at") is None]
            idx = 0
            if "activo = %s" in q:
                act = params[idx]
                idx += 1
                rows = [r for r in rows if bool(r.get("activo", True)) == bool(act)]
            if "codigo ilike %s" in q:
                pat = params[idx]
                rows = [
                    r
                    for r in rows
                    if _match_ilike(r.get("codigo"), pat)
                    or _match_ilike(r.get("nombre_rol"), pat)
                    or _match_ilike(r.get("descripcion"), pat)
                ]
            rows.sort(key=lambda r: (not bool(r.get("es_sistema", False)), int(r["id"])))
            self._rows = [dict(r) for r in rows]
            return

        if q.startswith("insert into roles_tercero"):
            cod, nom, desc, act = params
            if any(
                r["codigo"].upper() == cod.upper() and r.get("deleted_at") is None
                for r in self._odb.roles_tercero
            ):
                raise UniqueViolation("duplicate codigo")
            new_row = {
                "id": self._odb.next_id("roles_tercero"),
                "codigo": cod,
                "nombre_rol": nom,
                "descripcion": desc,
                "activo": act,
                "es_sistema": False,
                "created_at": now,
                "updated_at": now,
                "deleted_at": None,
            }
            self._odb.roles_tercero.append(new_row)
            self._rows = [dict(new_row)]
            self.rowcount = 1
            return

        if q.startswith("update roles_tercero set"):
            if "deleted_at = %s" in q:
                del_at, upd_at, rid = params
                for r in self._odb.roles_tercero:
                    if r["id"] == rid and r.get("deleted_at") is None:
                        r["deleted_at"] = del_at
                        r["updated_at"] = upd_at
                        self.rowcount = 1
                        break
                self._rows = []
                return
            cols = _parse_set_clause(sql)
            rid = params[-1]
            vals = params[:-1]
            for r in self._odb.roles_tercero:
                if r["id"] == rid and r.get("deleted_at") is None:
                    for c, v in zip(cols, vals):
                        r[c] = v
                    self.rowcount = 1
                    self._rows = [dict(r)]
                    return
            self._rows = []
            return

        if "from tercero_empresa_roles ter join roles_tercero r" in q:
            (tids,) = params
            tid_set = set(tids)
            rmap = {r["id"]: r for r in self._odb.roles_tercero if r.get("deleted_at") is None}
            out = []
            for link in self._odb.tercero_empresa_roles:
                if link["tercero_id"] in tid_set and link["rol_id"] in rmap:
                    r = rmap[link["rol_id"]]
                    out.append(
                        {
                            "tercero_id": link["tercero_id"],
                            "id": r["id"],
                            "codigo": r["codigo"],
                            "nombre_rol": r["nombre_rol"],
                        }
                    )
            out.sort(key=lambda x: x["id"])
            self._rows = out
            return

        if q.startswith("delete from tercero_empresa_roles where tercero_id = %s"):
            (tid,) = params
            before = len(self._odb.tercero_empresa_roles)
            self._odb.tercero_empresa_roles = [
                x for x in self._odb.tercero_empresa_roles if x["tercero_id"] != tid
            ]
            self.rowcount = before - len(self._odb.tercero_empresa_roles)
            self._rows = []
            return

        if q.startswith("insert into tercero_empresa_roles"):
            tid, rid = params
            if not any(
                x["tercero_id"] == tid and x["rol_id"] == rid
                for x in self._odb.tercero_empresa_roles
            ):
                self._odb.tercero_empresa_roles.append({"tercero_id": tid, "rol_id": rid})
                self.rowcount = 1
            self._rows = []
            return

        if "from tercero_maestro" in q and q.startswith("select") and "join tercero_empresa_roles" not in q:
            if "where empresa_id = %s and id = %s and deleted_at is null" in q:
                eid, tid = params
                row = next(
                    (
                        t
                        for t in self._odb.tercero_maestro
                        if t["empresa_id"] == eid and t["id"] == tid and t.get("deleted_at") is None
                    ),
                    None,
                )
                self._rows = [dict(row)] if row else []
                return
            if "select 1 from tercero_maestro where empresa_id = %s and deleted_at is null and id = %s" in q:
                eid, tid = params
                found = any(
                    t["empresa_id"] == eid and t["id"] == tid and t.get("deleted_at") is None
                    for t in self._odb.tercero_maestro
                )
                self._rows = [{"?column?": 1}] if found else []
                return
            if "from tercero_maestro t where" in q:
                is_count = "count(*) as total" in q
                idx = 0
                eid = params[idx]
                idx += 1
                rows = [
                    t
                    for t in self._odb.tercero_maestro
                    if t["empresa_id"] == eid and t.get("deleted_at") is None
                ]
                if "t.tipo_identificacion = %s" in q:
                    val = params[idx]
                    idx += 1
                    rows = [t for t in rows if t.get("tipo_identificacion") == val]
                if "t.naturaleza_juridica = %s" in q:
                    val = params[idx]
                    idx += 1
                    rows = [t for t in rows if t.get("naturaleza_juridica") == val]
                if "t.activo = %s" in q:
                    val = params[idx]
                    idx += 1
                    rows = [t for t in rows if bool(t.get("activo", True)) == bool(val)]
                if "ter.rol_id = %s" in q:
                    rid = params[idx]
                    idx += 1
                    allowed_tids = {
                        x["tercero_id"] for x in self._odb.tercero_empresa_roles if x["rol_id"] == rid
                    }
                    rows = [t for t in rows if t["id"] in allowed_tids]
                if "upper(r.codigo) = %s" in q:
                    rcod = params[idx]
                    idx += 1
                    rids = {
                        r["id"]
                        for r in self._odb.roles_tercero
                        if r["codigo"].upper() == rcod.upper() and r.get("deleted_at") is None
                    }
                    allowed_tids = {
                        x["tercero_id"] for x in self._odb.tercero_empresa_roles if x["rol_id"] in rids
                    }
                    rows = [t for t in rows if t["id"] in allowed_tids]
                if "t.razon_social ilike %s" in q:
                    pat = params[idx]
                    idx += 4
                    rows = [
                        t
                        for t in rows
                        if _match_ilike(t.get("razon_social"), pat)
                        or _match_ilike(t.get("numero_identificacion"), pat)
                        or _match_ilike(t.get("email"), pat)
                        or _match_ilike(t.get("telefono"), pat)
                    ]
                if is_count:
                    self._rows = [{"total": len(rows)}]
                    return
                limit, offset = params[idx], params[idx + 1]
                rows.sort(key=lambda t: (str(t.get("razon_social") or "").lower(), -int(t["id"])))
                self._rows = [dict(r) for r in rows[offset : offset + limit]]
                return

        if q.startswith("insert into tercero_maestro") and "pais_id" in q:
            eid, tipo_id, num_id, razon, pais_id, nat, email, tel, dir_, act = params
            if any(
                t["empresa_id"] == eid
                and t["tipo_identificacion"] == tipo_id
                and t["numero_identificacion"].lower() == num_id.lower()
                and t.get("deleted_at") is None
                for t in self._odb.tercero_maestro
            ):
                raise UniqueViolation("duplicate tercero")
            new_t = {
                "id": self._odb.next_id("tercero_maestro"),
                "empresa_id": eid,
                "tipo_identificacion": tipo_id,
                "numero_identificacion": num_id,
                "razon_social": razon,
                "pais_id": pais_id,
                "naturaleza_juridica": nat,
                "email": email,
                "telefono": tel,
                "direccion": dir_,
                "activo": act,
                "created_at": now,
                "updated_at": now,
                "deleted_at": None,
            }
            self._odb.tercero_maestro.append(new_t)
            self._rows = [{"id": new_t["id"]}]
            self.rowcount = 1
            return

        if q.startswith("update tercero_maestro set"):
            if "deleted_at = %s" in q:
                del_at, upd_at, eid, tid = params
                for t in self._odb.tercero_maestro:
                    if t["empresa_id"] == eid and t["id"] == tid and t.get("deleted_at") is None:
                        t["deleted_at"] = del_at
                        t["updated_at"] = upd_at
                        self.rowcount = 1
                        break
                self._rows = []
                return
            cols = _parse_set_clause(sql)
            eid, tid = params[-2], params[-1]
            vals = params[:-2]
            for t in self._odb.tercero_maestro:
                if t["empresa_id"] == eid and t["id"] == tid and t.get("deleted_at") is None:
                    for c, v in zip(cols, vals):
                        t[c] = v
                    self.rowcount = 1
                    break
            self._rows = []
            return

        # =====================================================================
        # PRODUCTOS & CATÁLOGOS DE PRODUCTOS
        # =====================================================================
        if q.startswith("select id, codigo, nombre from tipos_articulo"):
            self._rows = [dict(r) for r in sorted(self._odb.tipos_articulo, key=lambda x: x["id"])]
            return
        if q.startswith("select id, codigo from tipos_articulo where id = %s"):
            (tid,) = params
            row = next((r for r in self._odb.tipos_articulo if r["id"] == tid), None)
            self._rows = [dict(row)] if row else []
            return
        if q.startswith("select id, codigo, nombre from metodos_valoracion"):
            self._rows = [dict(r) for r in sorted(self._odb.metodos_valoracion, key=lambda x: x["id"])]
            return
        if q.startswith("select id, codigo, nombre from modalidades_servicio"):
            self._rows = [dict(r) for r in sorted(self._odb.modalidades_servicio, key=lambda x: x["id"])]
            return
        if q.startswith("select id, nombre, descripcion from unidades_medida"):
            self._rows = [dict(r) for r in sorted(self._odb.unidades_medida, key=lambda x: x["id"])]
            return

        for tbl in ("categorias_producto", "marcas", "grupos_impuesto"):
            if f"from {tbl} where" in q and q.startswith("select"):
                eid = params[0]
                rows = [
                    r for r in getattr(self._odb, tbl) if r["empresa_id"] == eid and r.get("deleted_at") is None
                ]
                if "activo = %s" in q:
                    act = params[1]
                    rows = [r for r in rows if bool(r.get("activo", True)) == bool(act)]
                rows.sort(key=lambda r: (r["nombre"].lower(), r["id"]))
                self._rows = [dict(r) for r in rows]
                return
            if q.startswith(f"insert into {tbl}"):
                rows_list = getattr(self._odb, tbl)
                if tbl == "grupos_impuesto":
                    eid, nom, tar, act = params
                    new_r = {
                        "id": self._odb.next_id(tbl),
                        "empresa_id": eid,
                        "nombre": nom,
                        "tarifa": tar,
                        "activo": act,
                        "created_at": now,
                        "updated_at": now,
                        "deleted_at": None,
                    }
                else:
                    eid, nom, act = params
                    new_r = {
                        "id": self._odb.next_id(tbl),
                        "empresa_id": eid,
                        "nombre": nom,
                        "activo": act,
                        "created_at": now,
                        "updated_at": now,
                        "deleted_at": None,
                    }
                rows_list.append(new_r)
                self._rows = [dict(new_r)]
                self.rowcount = 1
                return
            if q.startswith(f"update {tbl} set"):
                rows_list = getattr(self._odb, tbl)
                if "deleted_at = %s" in q:
                    del_at, upd_at, eid, rid = params
                    for r in rows_list:
                        if r["empresa_id"] == eid and r["id"] == rid and r.get("deleted_at") is None:
                            r["deleted_at"] = del_at
                            r["updated_at"] = upd_at
                            self.rowcount = 1
                            break
                    self._rows = []
                    return
                cols = _parse_set_clause(sql)
                eid, rid = params[-2], params[-1]
                vals = params[:-2]
                for r in rows_list:
                    if r["empresa_id"] == eid and r["id"] == rid and r.get("deleted_at") is None:
                        for c, v in zip(cols, vals):
                            r[c] = v
                        self.rowcount = 1
                        self._rows = [dict(r)]
                        return
                self._rows = []
                return

        if "from articulos a join tipos_articulo ta" in q:
            if "coalesce(pr.control_inventario, true) = true" in q:
                eid, aid_list = params
                id_set = set(aid_list)
                ta_map_inv = {t["id"]: t["codigo"] for t in self._odb.tipos_articulo}
                pr_map_inv = {p["articulo_id"]: p for p in self._odb.productos}
                self._rows = [
                    {"id": a["id"]}
                    for a in self._odb.articulos
                    if a["empresa_id"] == eid
                    and a.get("deleted_at") is None
                    and a["id"] in id_set
                    and str(ta_map_inv.get(a["tipo_articulo_id"], "")).upper() == "PRODUCTO"
                    and bool(pr_map_inv.get(a["id"], {}).get("control_inventario", True))
                ]
                return

            ta_map = {t["id"]: t for t in self._odb.tipos_articulo}
            um_map = {u["id"]: u for u in self._odb.unidades_medida}
            cat_map = {c["id"]: c for c in self._odb.categorias_producto}
            mar_map = {m["id"]: m for m in self._odb.marcas}
            gi_map = {g["id"]: g for g in self._odb.grupos_impuesto}
            pr_map = {p["articulo_id"]: p for p in self._odb.productos}
            mv_map = {m["id"]: m for m in self._odb.metodos_valoracion}
            sv_map = {s["articulo_id"]: s for s in self._odb.servicios}
            ms_map = {m["id"]: m for m in self._odb.modalidades_servicio}

            def enrich_art(a: dict[str, Any]) -> dict[str, Any]:
                ta = ta_map.get(a["tipo_articulo_id"], {})
                um = um_map.get(a.get("unidad_medida_id"), {})
                cat = cat_map.get(a.get("categoria_id"), {})
                mar = mar_map.get(a.get("marca_id"), {})
                gi = gi_map.get(a.get("grupo_impuesto_id"), {})
                pr = pr_map.get(a["id"])
                sv = sv_map.get(a["id"])
                out = dict(a)
                out["tipo_codigo"] = ta.get("codigo", "")
                out["tipo_nombre"] = ta.get("nombre", ta.get("codigo", ""))
                out["unidad_nombre"] = um.get("nombre", "")
                out["categoria_nombre"] = cat.get("nombre", "")
                out["marca_nombre"] = mar.get("nombre", "")
                out["impuesto_nombre"] = gi.get("nombre", "")
                out["impuesto_tarifa"] = gi.get("tarifa", 0.0)
                if pr:
                    out["control_inventario"] = pr.get("control_inventario")
                    out["metodo_valoracion_id"] = pr.get("metodo_valoracion_id")
                    out["metodo_valoracion_codigo"] = mv_map.get(pr.get("metodo_valoracion_id"), {}).get("codigo", "")
                    out["permite_compra"] = pr.get("permite_compra", True)
                    out["permite_venta"] = pr.get("permite_venta", True)
                if sv:
                    out["modalidad_id"] = sv.get("modalidad_id")
                    out["modalidad_codigo"] = ms_map.get(sv.get("modalidad_id"), {}).get("codigo", "")
                    out["duracion_estimada"] = sv.get("duracion_estimada")
                    out["requiere_programacion"] = sv.get("requiere_programacion", False)
                    out["control_consumos"] = sv.get("control_consumos", False)
                return out

            if "where a.empresa_id = %s and a.id = %s and a.deleted_at is null" in q:
                eid, aid = params
                row = next(
                    (
                        a
                        for a in self._odb.articulos
                        if a["empresa_id"] == eid and a["id"] == aid and a.get("deleted_at") is None
                    ),
                    None,
                )
                self._rows = [enrich_art(row)] if row else []
                return

            is_count = "count(*) as total" in q
            idx = 0
            eid = params[idx]
            idx += 1
            rows = [
                a for a in self._odb.articulos if a["empresa_id"] == eid and a.get("deleted_at") is None
            ]
            if "a.tipo_articulo_id = %s" in q:
                v = params[idx]
                idx += 1
                rows = [a for a in rows if a["tipo_articulo_id"] == v]
            if "upper(ta.codigo) = %s" in q:
                v = params[idx]
                idx += 1
                rows = [a for a in rows if ta_map.get(a["tipo_articulo_id"], {}).get("codigo", "").upper() == v]
            if "a.categoria_id = %s" in q:
                v = params[idx]
                idx += 1
                rows = [a for a in rows if a.get("categoria_id") == v]
            if "a.marca_id = %s" in q:
                v = params[idx]
                idx += 1
                rows = [a for a in rows if a.get("marca_id") == v]
            if "a.estado = %s" in q:
                v = params[idx]
                idx += 1
                rows = [a for a in rows if bool(a.get("estado", True)) == bool(v)]
            if "a.codigo ilike %s" in q:
                pat = params[idx]
                idx += 3
                rows = [
                    a
                    for a in rows
                    if _match_ilike(a.get("codigo"), pat)
                    or _match_ilike(a.get("nombre"), pat)
                    or _match_ilike(a.get("descripcion"), pat)
                ]
            if is_count:
                self._rows = [{"total": len(rows)}]
                return
            limit, offset = params[idx], params[idx + 1]
            rows.sort(key=lambda a: (a["nombre"].lower(), -int(a["id"])))
            self._rows = [enrich_art(a) for a in rows[offset : offset + limit]]
            return

        if q.startswith("insert into articulos"):
            eid, cod, nom, desc, ta_id, um_id, cat_id, mar_id, gi_id, est = params
            if any(
                a["empresa_id"] == eid
                and a["codigo"].lower() == cod.lower()
                and a.get("deleted_at") is None
                for a in self._odb.articulos
            ):
                raise UniqueViolation("duplicate articulo codigo")
            new_a = {
                "id": self._odb.next_id("articulos"),
                "empresa_id": eid,
                "codigo": cod,
                "nombre": nom,
                "descripcion": desc,
                "tipo_articulo_id": ta_id,
                "unidad_medida_id": um_id,
                "categoria_id": cat_id,
                "marca_id": mar_id,
                "grupo_impuesto_id": gi_id,
                "estado": est,
                "created_at": now,
                "updated_at": now,
                "deleted_at": None,
            }
            self._odb.articulos.append(new_a)
            self._rows = [{"id": new_a["id"]}]
            self.rowcount = 1
            return

        if q.startswith("insert into productos"):
            aid, ctrl, met_id, pc, pv = params
            self._odb.productos.append(
                {
                    "articulo_id": aid,
                    "control_inventario": ctrl,
                    "metodo_valoracion_id": met_id,
                    "permite_compra": pc,
                    "permite_venta": pv,
                }
            )
            self.rowcount = 1
            self._rows = []
            return

        if q.startswith("insert into servicios"):
            aid, mod_id, dur, req_prog, ctrl_cons = params
            self._odb.servicios.append(
                {
                    "articulo_id": aid,
                    "modalidad_id": mod_id,
                    "duracion_estimada": dur,
                    "requiere_programacion": req_prog,
                    "control_consumos": ctrl_cons,
                }
            )
            self.rowcount = 1
            self._rows = []
            return

        if q.startswith("update articulos set"):
            if "deleted_at = %s" in q:
                del_at, upd_at, eid, aid = params
                for a in self._odb.articulos:
                    if a["empresa_id"] == eid and a["id"] == aid and a.get("deleted_at") is None:
                        a["deleted_at"] = del_at
                        a["updated_at"] = upd_at
                        self.rowcount = 1
                        break
                self._rows = []
                return
            cols = _parse_set_clause(sql)
            eid, aid = params[-2], params[-1]
            vals = params[:-2]
            for a in self._odb.articulos:
                if a["empresa_id"] == eid and a["id"] == aid and a.get("deleted_at") is None:
                    for c, v in zip(cols, vals):
                        a[c] = v
                    self.rowcount = 1
                    break
            self._rows = []
            return

        if q.startswith("update productos set"):
            cols = _parse_set_clause(sql)
            aid = params[-1]
            vals = params[:-1]
            for p in self._odb.productos:
                if p["articulo_id"] == aid:
                    for c, v in zip(cols, vals):
                        p[c] = v
                    self.rowcount = 1
                    break
            self._rows = []
            return

        if q.startswith("update servicios set"):
            cols = _parse_set_clause(sql)
            aid = params[-1]
            vals = params[:-1]
            for s in self._odb.servicios:
                if s["articulo_id"] == aid:
                    for c, v in zip(cols, vals):
                        s[c] = v
                    self.rowcount = 1
                    break
            self._rows = []
            return

        # =====================================================================
        # PRECIOS (listas_precios & lista_precios_detalle)
        # =====================================================================
        if "from listas_precios lp" in q and q.startswith("select"):
            mon_map = {m["id"]: m for m in self._odb.monedas}

            def enrich_lp(lp: dict[str, Any]) -> dict[str, Any]:
                m = mon_map.get(lp["moneda_id"], {})
                out = dict(lp)
                out["moneda_codigo_iso"] = m.get("codigo_iso")
                out["moneda_nombre"] = m.get("nombre_moneda")
                out["moneda_simbolo"] = m.get("simbolo")
                return out

            if "where lp.empresa_id = %s and lp.id = %s and lp.deleted_at is null" in q:
                eid, lid = params
                row = next(
                    (
                        lp
                        for lp in self._odb.listas_precios
                        if lp["empresa_id"] == eid and lp["id"] == lid and lp.get("deleted_at") is None
                    ),
                    None,
                )
                self._rows = [enrich_lp(row)] if row else []
                return

            is_count = "count(*) as total" in q
            idx = 0
            eid = params[idx]
            idx += 1
            rows = [
                lp
                for lp in self._odb.listas_precios
                if lp["empresa_id"] == eid and lp.get("deleted_at") is None
            ]
            if "lp.tipo_lista = %s" in q:
                v = params[idx]
                idx += 1
                rows = [lp for lp in rows if lp["tipo_lista"] == v]
            if "lp.moneda_id = %s" in q:
                v = params[idx]
                idx += 1
                rows = [lp for lp in rows if lp["moneda_id"] == v]
            if "lp.estado = %s" in q:
                v = params[idx]
                idx += 1
                rows = [lp for lp in rows if bool(lp["estado"]) == bool(v)]
            if "lp.nombre ilike %s" in q:
                pat = params[idx]
                idx += 1
                rows = [lp for lp in rows if _match_ilike(lp["nombre"], pat)]
            if is_count:
                self._rows = [{"total": len(rows)}]
                return
            limit, offset = params[idx], params[idx + 1]
            rows.sort(key=lambda lp: (lp["nombre"].lower(), -int(lp["id"])))
            self._rows = [enrich_lp(lp) for lp in rows[offset : offset + limit]]
            return

        if q.startswith("insert into listas_precios"):
            eid, nom, mid, tl, vd, vh, est, c_at, u_at = params
            if any(
                lp["empresa_id"] == eid
                and lp["nombre"].lower() == nom.lower()
                and lp.get("deleted_at") is None
                for lp in self._odb.listas_precios
            ):
                raise UniqueViolation("duplicate lista precio")
            new_lp = {
                "id": self._odb.next_id("listas_precios"),
                "empresa_id": eid,
                "nombre": nom,
                "moneda_id": mid,
                "tipo_lista": tl,
                "vigencia_desde": vd,
                "vigencia_hasta": vh,
                "estado": est,
                "created_at": c_at,
                "updated_at": u_at,
                "deleted_at": None,
            }
            self._odb.listas_precios.append(new_lp)
            self._rows = [{"id": new_lp["id"]}]
            self.rowcount = 1
            return

        if q.startswith("update listas_precios set"):
            if "deleted_at = %s" in q:
                del_at, upd_at, eid, lid = params
                for lp in self._odb.listas_precios:
                    if lp["empresa_id"] == eid and lp["id"] == lid and lp.get("deleted_at") is None:
                        lp["deleted_at"] = del_at
                        lp["updated_at"] = upd_at
                        self.rowcount = 1
                        break
                self._rows = []
                return
            cols = _parse_set_clause(sql)
            eid, lid = params[-2], params[-1]
            vals = params[:-2]
            for lp in self._odb.listas_precios:
                if lp["empresa_id"] == eid and lp["id"] == lid and lp.get("deleted_at") is None:
                    for c, v in zip(cols, vals):
                        lp[c] = v
                    self.rowcount = 1
                    break
            self._rows = []
            return

        if "select 1 from articulos where id = %s and empresa_id = %s and deleted_at is null" in q:
            aid, eid = params
            ok = any(
                a["id"] == aid and a["empresa_id"] == eid and a.get("deleted_at") is None
                for a in self._odb.articulos
            )
            self._rows = [{"?column?": 1}] if ok else []
            return

        if "from lista_precios_detalle d" in q and q.startswith("select"):
            art_map = {a["id"]: a for a in self._odb.articulos}
            um_map = {u["id"]: u for u in self._odb.unidades_medida}

            def enrich_det(d: dict[str, Any]) -> dict[str, Any]:
                a = art_map.get(d["articulo_id"], {})
                u = um_map.get(d["unidad_medida_id"], {})
                out = dict(d)
                out["articulo_codigo"] = a.get("codigo")
                out["articulo_nombre"] = a.get("nombre")
                out["unidad_nombre"] = u.get("nombre")
                out["unidad_descripcion"] = u.get("descripcion")
                return out

            if "where d.lista_precio_id = %s and d.id = %s" in q:
                lid, did = params
                row = next(
                    (
                        d
                        for d in self._odb.lista_precios_detalle
                        if d["lista_precio_id"] == lid and d["id"] == did
                    ),
                    None,
                )
                self._rows = [enrich_det(row)] if row else []
                return

            is_count = "count(*) as total" in q
            idx = 0
            lid = params[idx]
            idx += 1
            rows = [d for d in self._odb.lista_precios_detalle if d["lista_precio_id"] == lid]
            if "d.articulo_id = %s" in q:
                v = params[idx]
                idx += 1
                rows = [d for d in rows if d["articulo_id"] == v]
            if "d.unidad_medida_id = %s" in q:
                v = params[idx]
                idx += 1
                rows = [d for d in rows if d["unidad_medida_id"] == v]
            if "a.codigo ilike %s" in q:
                pat = params[idx]
                idx += 2
                rows = [
                    d
                    for d in rows
                    if _match_ilike(art_map.get(d["articulo_id"], {}).get("codigo"), pat)
                    or _match_ilike(art_map.get(d["articulo_id"], {}).get("nombre"), pat)
                ]
            if is_count:
                self._rows = [{"total": len(rows)}]
                return
            limit, offset = params[idx], params[idx + 1]
            rows.sort(key=lambda d: (d["articulo_id"], d["cantidad_minima"], -int(d["id"])))
            self._rows = [enrich_det(d) for d in rows[offset : offset + limit]]
            return

        if q.startswith("insert into lista_precios_detalle"):
            lid, aid, precio, um_id, cmin, vd, vh, c_at, u_at = params
            new_d = {
                "id": self._odb.next_id("lista_precios_detalle"),
                "lista_precio_id": lid,
                "articulo_id": aid,
                "precio": precio,
                "unidad_medida_id": um_id,
                "cantidad_minima": cmin,
                "vigencia_desde": vd,
                "vigencia_hasta": vh,
                "created_at": c_at,
                "updated_at": u_at,
            }
            self._odb.lista_precios_detalle.append(new_d)
            self._rows = [{"id": new_d["id"]}]
            self.rowcount = 1
            return

        if q.startswith("update lista_precios_detalle set"):
            cols = _parse_set_clause(sql)
            lid, did = params[-2], params[-1]
            vals = params[:-2]
            for d in self._odb.lista_precios_detalle:
                if d["lista_precio_id"] == lid and d["id"] == did:
                    for c, v in zip(cols, vals):
                        d[c] = v
                    self.rowcount = 1
                    break
            self._rows = []
            return

        if q.startswith("delete from lista_precios_detalle where lista_precio_id = %s and id = %s"):
            lid, did = params
            before = len(self._odb.lista_precios_detalle)
            self._odb.lista_precios_detalle = [
                d
                for d in self._odb.lista_precios_detalle
                if not (d["lista_precio_id"] == lid and d["id"] == did)
            ]
            self.rowcount = before - len(self._odb.lista_precios_detalle)
            self._rows = []
            return

        # =====================================================================
        # INVENTARIO (sucursales, tipos, ubicaciones, stock, documentos, detalles)
        # =====================================================================
        if "select id, nombre, activo from sucursales where empresa_id = %s" in q:
            (eid,) = params
            rows = [
                s
                for s in self._odb.sucursales
                if s["empresa_id"] == eid and s.get("activo", True) and s.get("deleted_at") is None
            ]
            rows.sort(key=lambda s: (s["nombre"].lower(), s["id"]))
            self._rows = [dict(s) for s in rows]
            return

        if "from inv_tipos_movimiento" in q and q.startswith("select"):
            if "where codigo = %s and activo = true" in q:
                (cod,) = params
                row = next(
                    (
                        t
                        for t in self._odb.inv_tipos_movimiento
                        if t["codigo"].upper() == cod.upper() and t.get("activo", True)
                    ),
                    None,
                )
                self._rows = [dict(row)] if row else []
                return
            if "where id = %s and activo = true" in q:
                (tid,) = params
                row = next(
                    (t for t in self._odb.inv_tipos_movimiento if t["id"] == tid and t.get("activo", True)),
                    None,
                )
                self._rows = [dict(row)] if row else []
                return
            if "where activo = true" in q:
                rows = [t for t in self._odb.inv_tipos_movimiento if t.get("activo", True)]
                rows.sort(key=lambda t: t["id"])
                self._rows = [dict(t) for t in rows]
                return

        if "select count(*) as total from inv_ubicaciones" in q:
            eid, uids = params
            uid_set = set(uids)
            cnt = sum(
                1
                for u in self._odb.inv_ubicaciones
                if u["empresa_id"] == eid
                and u.get("deleted_at") is None
                and u.get("activo", True)
                and u["id"] in uid_set
            )
            self._rows = [{"total": cnt}]
            return

        if "select id from inv_ubicaciones where empresa_id = %s and sucursal_id = %s and activo = true" in q:
            eid, sid = params
            rows = sorted(
                [
                    u
                    for u in self._odb.inv_ubicaciones
                    if u["empresa_id"] == eid
                    and u["sucursal_id"] == sid
                    and u.get("activo", True)
                    and u.get("deleted_at") is None
                ],
                key=lambda u: u["id"],
            )
            self._rows = [{"id": rows[0]["id"]}] if rows else []
            return

        if "select id from inv_ubicaciones where empresa_id = %s and activo = true" in q:
            (eid,) = params
            rows = sorted(
                [
                    u
                    for u in self._odb.inv_ubicaciones
                    if u["empresa_id"] == eid
                    and u.get("activo", True)
                    and u.get("deleted_at") is None
                ],
                key=lambda u: u["id"],
            )
            self._rows = [{"id": rows[0]["id"]}] if rows else []
            return

        if "select count(*) as total from inv_documentos where empresa_id = %s and documento_origen_tipo = %s" in q:
            eid, orig_tipo, orig_id = params
            cnt = sum(
                1
                for d in self._odb.inv_documentos
                if d["empresa_id"] == eid
                and d.get("documento_origen_tipo") == orig_tipo
                and d.get("documento_origen_id") == orig_id
            )
            self._rows = [{"total": cnt}]
            return

        # =====================================================================
        # COMPRAS (com_compras & com_compras_detalle)
        # =====================================================================
        if "from com_compras c" in q and q.startswith("select"):
            suc_map = {s["id"]: s for s in self._odb.sucursales}
            mon_map = {m["id"]: m for m in self._odb.monedas}
            us_map = {u["id"]: u for u in self._odb.usuarios}

            def enrich_comp(c: dict[str, Any]) -> dict[str, Any]:
                s = suc_map.get(c["sucursal_id"], {})
                m = mon_map.get(c.get("moneda_id"), {})
                u = us_map.get(c["usuario_id"], {})
                out = dict(c)
                out["sucursal_nombre"] = s.get("nombre")
                out["moneda_codigo"] = m.get("codigo_iso")
                out["moneda_simbolo"] = m.get("simbolo")
                out["usuario_nombres"] = u.get("nombres")
                out["usuario_apellidos"] = u.get("apellidos")
                return out

            if "where c.empresa_id = %s and c.id = %s and c.deleted_at is null" in q:
                eid, cid = params
                row = next(
                    (
                        c
                        for c in self._odb.com_compras
                        if c["empresa_id"] == eid and c["id"] == cid and c.get("deleted_at") is None
                    ),
                    None,
                )
                self._rows = [enrich_comp(row)] if row else []
                return

            is_count = "count(*) as total" in q
            idx = 0
            eid = params[idx]
            idx += 1
            rows = [
                c
                for c in self._odb.com_compras
                if c["empresa_id"] == eid and c.get("deleted_at") is None
            ]
            if "c.sucursal_id = %s" in q:
                v = params[idx]
                idx += 1
                rows = [c for c in rows if c["sucursal_id"] == v]
            if "c.sucursal_id = any(%s)" in q:
                allowed = set(params[idx])
                idx += 1
                rows = [c for c in rows if c["sucursal_id"] in allowed]
            if "c.estado = %s" in q:
                v = params[idx]
                idx += 1
                rows = [c for c in rows if c["estado"] == v]
            if "c.moneda_id = %s" in q:
                v = params[idx]
                idx += 1
                rows = [c for c in rows if c.get("moneda_id") == v]
            if "c.fecha_compra >= %s" in q:
                dt = params[idx]
                idx += 1
                rows = [c for c in rows if c["fecha_compra"] >= dt]
            if "c.fecha_compra < %s" in q:
                dt = params[idx]
                idx += 1
                rows = [c for c in rows if c["fecha_compra"] < dt]
            if "c.consecutivo ilike %s" in q:
                pat = params[idx]
                idx += 4
                rows = [
                    c
                    for c in rows
                    if _match_ilike(c.get("consecutivo"), pat)
                    or _match_ilike(c.get("numero_factura_proveedor"), pat)
                    or _match_ilike(c.get("proveedor_nombre"), pat)
                    or _match_ilike(c.get("observaciones"), pat)
                ]
            if is_count:
                self._rows = [{"total": len(rows)}]
                return
            limit, offset = params[idx], params[idx + 1]
            rows.sort(key=lambda c: (c["fecha_compra"], c["id"]), reverse=True)
            self._rows = [enrich_comp(c) for c in rows[offset : offset + limit]]
            return

        if "from com_compras_detalle d" in q and q.startswith("select"):
            (cid,) = params
            art_map = {a["id"]: a for a in self._odb.articulos}
            rows = sorted(
                [d for d in self._odb.com_compras_detalle if d["compra_id"] == cid],
                key=lambda d: d["id"],
            )
            out = []
            for d in rows:
                a = art_map.get(d["articulo_id"], {})
                item = dict(d)
                item["articulo_codigo"] = a.get("codigo")
                item["articulo_nombre"] = a.get("nombre")
                out.append(item)
            self._rows = out
            return

        if q.startswith("insert into com_compras_detalle"):
            cid, aid, desc, cant, costo, sub, imp, tot = params
            self._odb.com_compras_detalle.append(
                {
                    "id": self._odb.next_id("com_compras_detalle"),
                    "compra_id": cid,
                    "articulo_id": aid,
                    "descripcion": desc,
                    "cantidad": cant,
                    "costo_unitario": costo,
                    "subtotal": sub,
                    "impuesto": imp,
                    "total": tot,
                }
            )
            self.rowcount = 1
            self._rows = []
            return

        if q.startswith("insert into com_compras"):
            (
                eid,
                sid,
                ter_rol_id,
                prov_nom,
                consec,
                num_fac,
                mon_id,
                est,
                fc,
                fv,
                sub,
                tiva,
                tot,
                obs,
                uid,
                c_at,
                u_at,
            ) = params
            if any(
                c["empresa_id"] == eid
                and c["consecutivo"].lower() == consec.lower()
                and c.get("deleted_at") is None
                for c in self._odb.com_compras
            ):
                raise UniqueViolation("duplicate compra consecutivo")
            new_c = {
                "id": self._odb.next_id("com_compras"),
                "empresa_id": eid,
                "sucursal_id": sid,
                "tercero_empresa_rol_id": ter_rol_id,
                "proveedor_nombre": prov_nom,
                "consecutivo": consec,
                "numero_factura_proveedor": num_fac,
                "moneda_id": mon_id,
                "estado": est,
                "fecha_compra": fc,
                "fecha_vencimiento": fv,
                "subtotal": sub,
                "total_iva": tiva,
                "total": tot,
                "observaciones": obs,
                "usuario_id": uid,
                "created_at": c_at,
                "updated_at": u_at,
                "deleted_at": None,
            }
            self._odb.com_compras.append(new_c)
            self._rows = [{"id": new_c["id"]}]
            self.rowcount = 1
            return

        if q.startswith("delete from com_compras_detalle where compra_id = %s"):
            (cid,) = params
            before = len(self._odb.com_compras_detalle)
            self._odb.com_compras_detalle = [
                d for d in self._odb.com_compras_detalle if d["compra_id"] != cid
            ]
            self.rowcount = before - len(self._odb.com_compras_detalle)
            self._rows = []
            return

        if q.startswith("update com_compras set"):
            if "deleted_at = %s" in q:
                del_at, upd_at, eid, cid = params
                for c in self._odb.com_compras:
                    if c["empresa_id"] == eid and c["id"] == cid and c.get("deleted_at") is None:
                        c["deleted_at"] = del_at
                        c["updated_at"] = upd_at
                        self.rowcount = 1
                        break
                self._rows = []
                return
            cols = _parse_set_clause(sql)
            eid, cid = params[-2], params[-1]
            vals = params[:-2]
            for c in self._odb.com_compras:
                if c["empresa_id"] == eid and c["id"] == cid and c.get("deleted_at") is None:
                    for col, v in zip(cols, vals):
                        c[col] = v
                    self.rowcount = 1
                    break
            self._rows = []
            return

        if "from inv_ubicaciones u left join sucursales s" in q:
            suc_map = {s["id"]: s for s in self._odb.sucursales}

            def enrich_u(u: dict[str, Any]) -> dict[str, Any]:
                s = suc_map.get(u["sucursal_id"], {})
                out = dict(u)
                out["sucursal_nombre"] = s.get("nombre")
                out["sucursal_activo"] = s.get("activo", True)
                return out

            if "where u.empresa_id = %s and u.id = %s and u.deleted_at is null" in q:
                eid, uid = params
                row = next(
                    (
                        u
                        for u in self._odb.inv_ubicaciones
                        if u["empresa_id"] == eid and u["id"] == uid and u.get("deleted_at") is None
                    ),
                    None,
                )
                self._rows = [enrich_u(row)] if row else []
                return

            idx = 0
            eid = params[idx]
            idx += 1
            rows = [
                u
                for u in self._odb.inv_ubicaciones
                if u["empresa_id"] == eid and u.get("deleted_at") is None
            ]
            if "u.sucursal_id = %s" in q:
                v = params[idx]
                idx += 1
                rows = [u for u in rows if u["sucursal_id"] == v]
            if "u.activo = %s" in q:
                v = params[idx]
                idx += 1
                rows = [u for u in rows if bool(u.get("activo", True)) == bool(v)]
            if "u.codigo ilike %s" in q:
                pat = params[idx]
                rows = [
                    u
                    for u in rows
                    if _match_ilike(u.get("codigo"), pat)
                    or _match_ilike(u.get("nombre"), pat)
                    or _match_ilike(u.get("descripcion"), pat)
                ]
            rows.sort(key=lambda u: (u["nombre"].lower(), u["id"]))
            self._rows = [enrich_u(u) for u in rows]
            return

        if q.startswith("insert into inv_ubicaciones"):
            eid, sid, cod, nom, desc, act, c_at, u_at = params
            if any(
                u["empresa_id"] == eid
                and u["codigo"].upper() == cod.upper()
                and u.get("deleted_at") is None
                for u in self._odb.inv_ubicaciones
            ):
                raise UniqueViolation("duplicate ubicacion codigo")
            new_u = {
                "id": self._odb.next_id("inv_ubicaciones"),
                "empresa_id": eid,
                "sucursal_id": sid,
                "codigo": cod,
                "nombre": nom,
                "descripcion": desc,
                "activo": act,
                "created_at": c_at,
                "updated_at": u_at,
                "deleted_at": None,
            }
            self._odb.inv_ubicaciones.append(new_u)
            self._rows = [{"id": new_u["id"]}]
            self.rowcount = 1
            return

        if q.startswith("update inv_ubicaciones set"):
            if "deleted_at = %s" in q:
                del_at, upd_at, eid, uid = params
                for u in self._odb.inv_ubicaciones:
                    if u["empresa_id"] == eid and u["id"] == uid and u.get("deleted_at") is None:
                        u["deleted_at"] = del_at
                        u["updated_at"] = upd_at
                        self.rowcount = 1
                        break
                self._rows = []
                return
            cols = _parse_set_clause(sql)
            eid, uid = params[-2], params[-1]
            vals = params[:-2]
            for u in self._odb.inv_ubicaciones:
                if u["empresa_id"] == eid and u["id"] == uid and u.get("deleted_at") is None:
                    for c, v in zip(cols, vals):
                        u[c] = v
                    self.rowcount = 1
                    break
            self._rows = []
            return

        if "from inv_stock st join articulos a" in q:
            art_map = {a["id"]: a for a in self._odb.articulos if a.get("deleted_at") is None}
            ub_map = {u["id"]: u for u in self._odb.inv_ubicaciones if u.get("deleted_at") is None}

            is_count = "count(*) as total" in q
            idx = 0
            eid = params[idx]
            idx += 1
            rows = [
                st
                for st in self._odb.inv_stock
                if st["empresa_id"] == eid
                and st["articulo_id"] in art_map
                and st["ubicacion_id"] in ub_map
            ]
            if "st.ubicacion_id = %s" in q:
                v = params[idx]
                idx += 1
                rows = [st for st in rows if st["ubicacion_id"] == v]
            if "u.sucursal_id = any(%s)" in q:
                allowed = set(params[idx])
                idx += 1
                rows = [st for st in rows if ub_map[st["ubicacion_id"]]["sucursal_id"] in allowed]
            if "st.articulo_id = %s" in q:
                v = params[idx]
                idx += 1
                rows = [st for st in rows if st["articulo_id"] == v]
            if "st.cantidad > 0" in q:
                rows = [st for st in rows if float(st["cantidad"]) > 0]
            if "a.codigo ilike %s" in q:
                pat = params[idx]
                idx += 4
                rows = [
                    st
                    for st in rows
                    if _match_ilike(art_map[st["articulo_id"]].get("codigo"), pat)
                    or _match_ilike(art_map[st["articulo_id"]].get("nombre"), pat)
                    or _match_ilike(ub_map[st["ubicacion_id"]].get("codigo"), pat)
                    or _match_ilike(ub_map[st["ubicacion_id"]].get("nombre"), pat)
                ]
            if is_count:
                self._rows = [{"total": len(rows)}]
                return
            limit, offset = params[idx], params[idx + 1]
            rows.sort(
                key=lambda st: (
                    ub_map[st["ubicacion_id"]]["nombre"].lower(),
                    art_map[st["articulo_id"]]["nombre"].lower(),
                )
            )
            out = []
            for st in rows[offset : offset + limit]:
                a = art_map[st["articulo_id"]]
                u = ub_map[st["ubicacion_id"]]
                item = dict(st)
                item["articulo_codigo"] = a["codigo"]
                item["articulo_nombre"] = a["nombre"]
                item["ubicacion_sucursal_id"] = u["sucursal_id"]
                item["ubicacion_codigo"] = u["codigo"]
                item["ubicacion_nombre"] = u["nombre"]
                out.append(item)
            self._rows = out
            return

        if q.startswith("insert into inv_stock"):
            eid, aid, uid, cant, costo, u_at = params
            self._odb.inv_stock.append(
                {
                    "id": self._odb.next_id("inv_stock"),
                    "empresa_id": eid,
                    "articulo_id": aid,
                    "ubicacion_id": uid,
                    "cantidad": cant,
                    "costo_promedio": costo,
                    "updated_at": u_at,
                }
            )
            self.rowcount = 1
            self._rows = []
            return

        if q.startswith("update inv_stock set cantidad = %s, costo_promedio = %s"):
            cant, costo, u_at, sid = params
            for st in self._odb.inv_stock:
                if st["id"] == sid:
                    st["cantidad"] = cant
                    st["costo_promedio"] = costo
                    st["updated_at"] = u_at
                    self.rowcount = 1
                    break
            self._rows = []
            return

        if q.startswith("update inv_stock set cantidad = %s, updated_at = %s"):
            cant, u_at, sid = params
            for st in self._odb.inv_stock:
                if st["id"] == sid:
                    st["cantidad"] = cant
                    st["updated_at"] = u_at
                    self.rowcount = 1
                    break
            self._rows = []
            return

        if q.startswith("insert into inv_documentos") and "documento_origen_tipo" in q and len(params) == 14:
            (
                eid,
                sid,
                tm_id,
                consec,
                fecha,
                ter_id,
                motivo,
                obs,
                doc_orig_tipo,
                doc_orig_id,
                uid,
                estado,
                c_at,
                u_at,
            ) = params
            new_doc = {
                "id": self._odb.next_id("inv_documentos"),
                "empresa_id": eid,
                "sucursal_id": sid,
                "tipo_movimiento_id": tm_id,
                "consecutivo": consec,
                "fecha": fecha,
                "tercero_id": ter_id,
                "motivo": motivo,
                "observaciones": obs,
                "documento_origen_tipo": doc_orig_tipo,
                "documento_origen_id": doc_orig_id,
                "usuario_id": uid,
                "estado": estado,
                "created_at": c_at,
                "updated_at": u_at,
            }
            self._odb.inv_documentos.append(new_doc)
            self._rows = [{"id": new_doc["id"]}]
            self.rowcount = 1
            return

        if q.startswith("insert into inv_movimientos_detalle") and len(params) == 7:
            doc_id, aid, uo_id, ud_id, cant, costo, c_at = params
            self._odb.inv_movimientos_detalle.append(
                {
                    "id": self._odb.next_id("inv_movimientos_detalle"),
                    "documento_id": doc_id,
                    "articulo_id": aid,
                    "ubicacion_origen_id": uo_id,
                    "ubicacion_destino_id": ud_id,
                    "cantidad": cant,
                    "costo_unitario": costo,
                    "created_at": c_at,
                }
            )
            self.rowcount = 1
            self._rows = []
            return

        if "from inv_movimientos_detalle m" in q and q.startswith("select"):
            (doc_id,) = params
            art_map = {a["id"]: a for a in self._odb.articulos}
            ub_map = {u["id"]: u for u in self._odb.inv_ubicaciones}
            rows = [m for m in self._odb.inv_movimientos_detalle if m["documento_id"] == doc_id]
            rows.sort(key=lambda m: m["id"])
            out = []
            for m in rows:
                a = art_map.get(m["articulo_id"], {})
                uo = ub_map.get(m.get("ubicacion_origen_id"), {})
                ud = ub_map.get(m.get("ubicacion_destino_id"), {})
                item = dict(m)
                item["articulo_codigo"] = a.get("codigo")
                item["articulo_nombre"] = a.get("nombre")
                item["origen_codigo"] = uo.get("codigo")
                item["origen_nombre"] = uo.get("nombre")
                item["destino_codigo"] = ud.get("codigo")
                item["destino_nombre"] = ud.get("nombre")
                out.append(item)
            self._rows = out
            return

        if "from inv_documentos d" in q and q.startswith("select"):
            suc_map = {s["id"]: s for s in self._odb.sucursales}
            tm_map = {t["id"]: t for t in self._odb.inv_tipos_movimiento}
            ter_map = {t["id"]: t for t in self._odb.tercero_maestro}
            us_map = {u["id"]: u for u in self._odb.usuarios}

            def enrich_doc(d: dict[str, Any]) -> dict[str, Any]:
                s = suc_map.get(d["sucursal_id"], {})
                tm = tm_map.get(d["tipo_movimiento_id"], {})
                ter = ter_map.get(d.get("tercero_id"), {})
                us = us_map.get(d["usuario_id"], {})
                out = dict(d)
                out["sucursal_nombre"] = s.get("nombre")
                out["tipo_mov_codigo"] = tm.get("codigo")
                out["tipo_mov_nombre"] = tm.get("nombre", tm.get("codigo", ""))
                out["tipo_mov_naturaleza"] = tm.get("naturaleza")
                out["tercero_razon_social"] = ter.get("razon_social")
                out["usuario_nombres"] = us.get("nombres")
                out["usuario_apellidos"] = us.get("apellidos")
                return out

            if "where d.empresa_id = %s and d.id = %s" in q:
                eid, did = params
                row = next(
                    (d for d in self._odb.inv_documentos if d["empresa_id"] == eid and d["id"] == did),
                    None,
                )
                self._rows = [enrich_doc(row)] if row else []
                return

            is_count = "count(*) as total" in q
            idx = 0
            eid = params[idx]
            idx += 1
            rows = [d for d in self._odb.inv_documentos if d["empresa_id"] == eid]
            if "d.tipo_movimiento_id = %s" in q:
                v = params[idx]
                idx += 1
                rows = [d for d in rows if d["tipo_movimiento_id"] == v]
            if "d.sucursal_id = any(%s)" in q:
                allowed = set(params[idx])
                idx += 1
                rows = [d for d in rows if d["sucursal_id"] in allowed]
            if "m.ubicacion_origen_id = %s" in q:
                uid1, uid2 = params[idx], params[idx + 1]
                idx += 2
                doc_ids = {
                    m["documento_id"]
                    for m in self._odb.inv_movimientos_detalle
                    if m.get("ubicacion_origen_id") == uid1 or m.get("ubicacion_destino_id") == uid2
                }
                rows = [d for d in rows if d["id"] in doc_ids]
            if "m.articulo_id = %s" in q:
                aid = params[idx]
                idx += 1
                doc_ids = {
                    m["documento_id"]
                    for m in self._odb.inv_movimientos_detalle
                    if m["articulo_id"] == aid
                }
                rows = [d for d in rows if d["id"] in doc_ids]
            if "d.fecha >= %s" in q:
                dt = params[idx]
                idx += 1
                rows = [d for d in rows if d["fecha"] >= dt]
            if "d.fecha < %s" in q:
                dt = params[idx]
                idx += 1
                rows = [d for d in rows if d["fecha"] < dt]
            if "d.consecutivo ilike %s" in q:
                pat = params[idx]
                idx += 3
                rows = [
                    d
                    for d in rows
                    if _match_ilike(d.get("consecutivo"), pat)
                    or _match_ilike(d.get("motivo"), pat)
                    or _match_ilike(d.get("observaciones"), pat)
                ]
            if is_count:
                self._rows = [{"total": len(rows)}]
                return
            limit, offset = params[idx], params[idx + 1]
            rows.sort(key=lambda d: (d["fecha"], d["id"]), reverse=True)
            self._rows = [enrich_doc(d) for d in rows[offset : offset + limit]]
            return

        super().execute(sql, params)


def build_operacion_db() -> FakeOperacionDB:
    """Construye un FakeOperacionDB completo con catálogos base de Terceros, Productos, Precios e Inventario."""
    base = build_crm_db()
    now = datetime.now(timezone.utc)
    db = FakeOperacionDB(**base.__dict__)

    # Enriquecer roles_tercero con es_sistema, activo, nombre_rol
    db.roles_tercero = [
        {
            "id": 1,
            "codigo": "CLIENTE",
            "nombre_rol": "Cliente",
            "descripcion": "Cliente comercial",
            "activo": True,
            "es_sistema": True,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        },
        {
            "id": 2,
            "codigo": "PROVEEDOR",
            "nombre_rol": "Proveedor",
            "descripcion": "Proveedor de bienes o servicios",
            "activo": True,
            "es_sistema": True,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        },
    ]

    # Enriquecer catálogos de productos
    db.tipos_articulo = [
        {"id": 1, "codigo": "PRODUCTO", "nombre": "Producto Físico"},
        {"id": 2, "codigo": "SERVICIO", "nombre": "Servicio"},
    ]
    db.metodos_valoracion = [
        {"id": 1, "codigo": "PROMEDIO_PONDERADO", "nombre": "Promedio Ponderado"},
        {"id": 2, "codigo": "FIFO", "nombre": "PEPS / FIFO"},
    ]
    db.modalidades_servicio = [
        {"id": 1, "codigo": "PRESENCIAL", "nombre": "Presencial"},
        {"id": 2, "codigo": "REMOTO", "nombre": "Remoto"},
    ]
    db.unidades_medida = [
        {"id": 1, "nombre": "Unidad", "descripcion": "Unidad individual"},
        {"id": 2, "nombre": "Hora", "descripcion": "Hora de servicio"},
    ]
    db.categorias_producto = [
        {
            "id": 1,
            "empresa_id": 1,
            "nombre": "Tecnología",
            "activo": True,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        },
    ]
    db.marcas = [
        {
            "id": 1,
            "empresa_id": 1,
            "nombre": "Tesserak Hardware",
            "activo": True,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        },
    ]
    db.grupos_impuesto = [
        {
            "id": 1,
            "empresa_id": 1,
            "nombre": "IVA 19%",
            "tarifa": 19.0,
            "activo": True,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        },
        {
            "id": 2,
            "empresa_id": 1,
            "nombre": "Excluido 0%",
            "tarifa": 0.0,
            "activo": True,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        },
    ]

    # Enriquecer artículos semilla con campos completos
    for a in db.articulos:
        a.setdefault("unidad_medida_id", 1)
        a.setdefault("categoria_id", 1)
        a.setdefault("marca_id", 1 if a["tipo_articulo_id"] == 1 else None)
        a.setdefault("descripcion", None)
        a.setdefault("estado", True)
        a.setdefault("created_at", now)
        a.setdefault("updated_at", now)
    db.productos = [
        {
            "articulo_id": 1,
            "control_inventario": True,
            "metodo_valoracion_id": 1,
            "permite_compra": True,
            "permite_venta": True,
        }
    ]
    db.servicios = [
        {
            "articulo_id": 2,
            "modalidad_id": 2,
            "duracion_estimada": 2.0,
            "requiere_programacion": True,
            "control_consumos": False,
        }
    ]

    # Tipos de movimiento completos (ENTRADA, SALIDA, TRASLADO)
    db.inv_tipos_movimiento = [
        {
            "id": 1,
            "codigo": "ENTRADA_COMPRA",
            "nombre": "Entrada por compra",
            "naturaleza": "ENTRADA",
            "descripcion": "Ingreso por compra a proveedor",
            "activo": True,
        },
        {
            "id": 2,
            "codigo": "SALIDA_AJUSTE",
            "nombre": "Salida por ajuste",
            "naturaleza": "SALIDA",
            "descripcion": "Ajuste negativo de inventario",
            "activo": True,
        },
        {
            "id": 3,
            "codigo": "TRASLADO_BODEGA",
            "nombre": "Traslado entre bodegas",
            "naturaleza": "TRASLADO",
            "descripcion": "Transferencia entre ubicaciones",
            "activo": True,
        },
        {
            "id": 8,
            "codigo": "SALIDA_VENTA",
            "nombre": "Salida por venta",
            "naturaleza": "SALIDA",
            "descripcion": "Descuento automático de venta",
            "activo": True,
        },
    ]

    # Lista de precios inicial
    db.listas_precios = [
        {
            "id": 1,
            "empresa_id": 1,
            "nombre": "Lista General 2026",
            "moneda_id": 1,
            "tipo_lista": "GENERAL",
            "vigencia_desde": date(2026, 1, 1),
            "vigencia_hasta": None,
            "estado": True,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
    ]
    db.lista_precios_detalle = [
        {
            "id": 1,
            "lista_precio_id": 1,
            "articulo_id": 1,
            "precio": 2500.0,
            "unidad_medida_id": 1,
            "cantidad_minima": 1.0,
            "vigencia_desde": None,
            "vigencia_hasta": None,
            "created_at": now,
            "updated_at": now,
        }
    ]

    # Tipo de documento COMPRA para consecutivos automáticos
    if not any(td["codigo"] == "COMPRA" for td in db.tipos_documento):
        db.tipos_documento.append(
            {"id": 3, "codigo": "COMPRA", "prefijo_defecto": "COM", "activo": True}
        )

    # Usuario GESTOR_COMPRAS (solo sucursal 10, sin permiso de eliminar compras)
    pw_hash = db.usuarios[0]["password_hash"]
    db.usuarios.append(
        {
            "id": 102,
            "key": "44444444-4444-4444-8444-444444444444",
            "empresa_id": 1,
            "nombre_usuario": "comprador",
            "nombres": "Camilo",
            "apellidos": "Compras",
            "email": "comprador@demo.co",
            "password_hash": pw_hash,
            "activo": True,
            "deleted_at": None,
            "ultimo_login_at": None,
        }
    )
    db.usuario_roles.append({"usuario_id": 102, "rol_id": 6})
    db.usuario_sucursales.append(
        {"usuario_id": 102, "sucursal_id": 10, "empresa_id": 1, "es_principal": True}
    )
    return db
