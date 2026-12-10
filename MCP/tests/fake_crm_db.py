"""Fake transaccional en memoria para pruebas del módulo CRM + Ventas."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from tests.fake_ventas_db import FakeVentasDB, _FakeVentasCursor, _TransactionalFakeConnection, build_ventas_db


@dataclass
class FakeCRMDB(FakeVentasDB):
    """Extiende FakeVentasDB con todas las tablas del módulo CRM."""

    crm_origen_lead: list[dict[str, Any]] = field(default_factory=list)
    crm_estado_lead: list[dict[str, Any]] = field(default_factory=list)
    crm_motivo_descarte: list[dict[str, Any]] = field(default_factory=list)
    crm_estado_oportunidades: list[dict[str, Any]] = field(default_factory=list)
    crm_tipos_campana: list[dict[str, Any]] = field(default_factory=list)
    crm_leads: list[dict[str, Any]] = field(default_factory=list)
    crm_lead_actividades: list[dict[str, Any]] = field(default_factory=list)
    crm_lead_interes_productos: list[dict[str, Any]] = field(default_factory=list)
    crm_oportunidades: list[dict[str, Any]] = field(default_factory=list)
    crm_oportunidad_items: list[dict[str, Any]] = field(default_factory=list)
    crm_cotizaciones: list[dict[str, Any]] = field(default_factory=list)
    crm_cotizacion_detalles: list[dict[str, Any]] = field(default_factory=list)
    crm_campanas: list[dict[str, Any]] = field(default_factory=list)
    crm_campana_leads: list[dict[str, Any]] = field(default_factory=list)
    crm_campana_gastos: list[dict[str, Any]] = field(default_factory=list)
    listas_precios: list[dict[str, Any]] = field(default_factory=list)
    lista_precios_detalle: list[dict[str, Any]] = field(default_factory=list)

    @contextmanager
    def connection(self):
        conn = _TransactionalCRMConnection(self)
        yield conn


class _TransactionalCRMConnection(_TransactionalFakeConnection):
    @contextmanager
    def cursor(self):
        yield _FakeCRMCursor(self._db)


class _FakeCRMCursor(_FakeVentasCursor):
    def __init__(self, db: FakeCRMDB) -> None:
        super().__init__(db)
        self._cdb = db

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        q = " ".join(sql.split()).lower()
        self.rowcount = 0
        now = datetime.now(timezone.utc)

        # ---- Usuarios / Monedas / Sucursales auxiliares ----
        if "select count(*) as total from usuarios where id = %s and empresa_id = %s" in q:
            uid, eid = params
            cnt = sum(
                1
                for u in self._cdb.usuarios
                if u["id"] == uid and u["empresa_id"] == eid and u.get("deleted_at") is None
            )
            self._rows = [{"total": cnt}]
            return

        if "select id, codigo_iso, nombre_moneda, simbolo from monedas" in q:
            self._rows = sorted(self._cdb.monedas, key=lambda m: m["id"])
            return

        if "select count(*) as total from monedas where id = %s" in q:
            (mid,) = params
            self._rows = [{"total": sum(1 for m in self._cdb.monedas if m["id"] == mid)}]
            return

        if "select id from sucursales where empresa_id = %s and deleted_at is null and activo = true" in q:
            (eid,) = params
            sucs = sorted(
                [s for s in self._cdb.sucursales if s["empresa_id"] == eid and s.get("activo", True) and s.get("deleted_at") is None],
                key=lambda s: s["id"],
            )
            self._rows = [{"id": sucs[0]["id"]}] if sucs else []
            return

        # ---- Resumen CRM ----
        if "count(*) as total_leads" in q and "from crm_leads" in q:
            (eid,) = params
            ls = [x for x in self._cdb.crm_leads if x["empresa_id"] == eid and x.get("deleted_at") is None]
            self._rows = [
                {
                    "total_leads": len(ls),
                    "leads_convertidos": sum(1 for x in ls if x.get("convertido")),
                    "valor_estimado_total": sum(float(x.get("valor_estimado") or 0) for x in ls),
                }
            ]
            return

        if "from crm_estado_lead e left join crm_leads l" in q:
            (eid,) = params
            ests = sorted(
                [e for e in self._cdb.crm_estado_lead if e["empresa_id"] == eid and e.get("deleted_at") is None],
                key=lambda e: (e["orden"], e["id"]),
            )
            ls = [x for x in self._cdb.crm_leads if x["empresa_id"] == eid and x.get("deleted_at") is None]
            self._rows = [
                {
                    "estado_id": e["id"],
                    "nombre": e["nombre"],
                    "orden": e["orden"],
                    "es_estado_final": e["es_estado_final"],
                    "cantidad": sum(1 for x in ls if x["estado_id"] == e["id"]),
                    "valor_estimado": sum(float(x.get("valor_estimado") or 0) for x in ls if x["estado_id"] == e["id"]),
                }
                for e in ests
            ]
            return

        if "select temperatura, count(*) as cantidad" in q and "from crm_leads" in q:
            (eid,) = params
            ls = [x for x in self._cdb.crm_leads if x["empresa_id"] == eid and x.get("deleted_at") is None]
            groups: dict[str, list[dict[str, Any]]] = {}
            for x in ls:
                groups.setdefault(x["temperatura"], []).append(x)
            self._rows = [
                {
                    "temperatura": t,
                    "cantidad": len(items),
                    "valor_estimado": sum(float(x.get("valor_estimado") or 0) for x in items),
                }
                for t, items in sorted(groups.items())
            ]
            return

        if "count(*) as pendientes" in q and "from crm_lead_actividades a" in q:
            ref_now, eid = params
            lead_ids = {x["id"] for x in self._cdb.crm_leads if x["empresa_id"] == eid and x.get("deleted_at") is None}
            acts = [
                a
                for a in self._cdb.crm_lead_actividades
                if a["lead_id"] in lead_ids and a.get("deleted_at") is None and a["estado"] == "PENDIENTE"
            ]
            venc = sum(1 for a in acts if a.get("fecha_vencimiento") and a["fecha_vencimiento"] < ref_now)
            self._rows = [{"pendientes": len(acts), "vencidas": venc}]
            return

        if "from crm_estado_oportunidades e left join crm_oportunidades o" in q:
            (eid,) = params
            ets = sorted(
                [e for e in self._cdb.crm_estado_oportunidades if e["empresa_id"] == eid and e.get("deleted_at") is None and e.get("activo", True)],
                key=lambda e: (e["orden"], e["id"]),
            )
            ops = [o for o in self._cdb.crm_oportunidades if o["empresa_id"] == eid and o.get("deleted_at") is None]
            self._rows = [
                {
                    "etapa_id": e["id"],
                    "nombre": e["nombre"],
                    "orden": e["orden"],
                    "probabilidad_pct": e["probabilidad_pct"],
                    "es_ganada": e["es_ganada"],
                    "es_perdida": e["es_perdida"],
                    "cantidad": sum(1 for o in ops if o["estado_oportunidad_id"] == e["id"]),
                    "valor_estimado": sum(float(o.get("valor_estimado") or 0) for o in ops if o["estado_oportunidad_id"] == e["id"]),
                    "valor_ponderado": sum(
                        float(o.get("valor_estimado") or 0) * float(o.get("probabilidad_pct") or 0) / 100.0
                        for o in ops
                        if o["estado_oportunidad_id"] == e["id"]
                    ),
                }
                for e in ets
            ]
            return

        if "from crm_oportunidades where empresa_id = %s and deleted_at is null and venta_id is not null" in q:
            (eid,) = params
            cnt = sum(
                1
                for o in self._cdb.crm_oportunidades
                if o["empresa_id"] == eid and o.get("deleted_at") is None and o.get("venta_id") is not None
            )
            self._rows = [{"total": cnt}]
            return

        if "from crm_cotizaciones where empresa_id = %s and deleted_at is null" in q and "aprobadas" in q:
            (eid,) = params
            cots = [c for c in self._cdb.crm_cotizaciones if c["empresa_id"] == eid and c.get("deleted_at") is None]
            self._rows = [
                {
                    "total": len(cots),
                    "aprobadas": sum(1 for c in cots if c["estado"] == "APROBADA"),
                }
            ]
            return

        # ---- Catálogos CRM ----
        if "from crm_origen_lead where" in q:
            if "count(*) as total" in q:
                eid, oid = params
                cnt = sum(1 for r in self._cdb.crm_origen_lead if r["empresa_id"] == eid and r["id"] == oid and r.get("deleted_at") is None)
                self._rows = [{"total": cnt}]
                return
            eid = params[0]
            activo = params[1] if len(params) > 1 else None
            rows = [
                r for r in self._cdb.crm_origen_lead
                if r["empresa_id"] == eid and r.get("deleted_at") is None and (activo is None or r["activo"] == activo)
            ]
            rows.sort(key=lambda r: (r["nombre"], r["id"]))
            self._rows = rows
            return

        if q.startswith("insert into crm_origen_lead"):
            eid, nombre, activo = params
            rid = self._cdb.next_id("crm_origen_lead")
            row = {"id": rid, "empresa_id": eid, "nombre": nombre, "activo": activo, "created_at": now, "updated_at": now, "deleted_at": None}
            self._cdb.crm_origen_lead.append(row)
            self._rows = [row]
            return

        if q.startswith("update crm_origen_lead set "):
            self._generic_update("crm_origen_lead", q, params)
            return

        if "from crm_estado_lead where" in q:
            if "where id = %s" in q:
                (est_id,) = params
                self._rows = [r for r in self._cdb.crm_estado_lead if r["id"] == est_id and r.get("deleted_at") is None][:1]
                return
            (eid,) = params
            rows = [r for r in self._cdb.crm_estado_lead if r["empresa_id"] == eid and r.get("deleted_at") is None]
            rows.sort(key=lambda r: (r["orden"], r["id"]))
            self._rows = rows
            return

        if q.startswith("insert into crm_estado_lead"):
            eid, nombre, orden, es_fin = params
            rid = self._cdb.next_id("crm_estado_lead")
            row = {"id": rid, "empresa_id": eid, "nombre": nombre, "orden": orden, "es_estado_final": es_fin, "created_at": now, "updated_at": now, "deleted_at": None}
            self._cdb.crm_estado_lead.append(row)
            self._rows = [row]
            return

        if q.startswith("update crm_estado_lead set "):
            self._generic_update("crm_estado_lead", q, params)
            return

        if "from crm_motivo_descarte where" in q:
            eid = params[0]
            activo = params[1] if len(params) > 1 else None
            rows = [
                r for r in self._cdb.crm_motivo_descarte
                if r["empresa_id"] == eid and r.get("deleted_at") is None and (activo is None or r["activo"] == activo)
            ]
            rows.sort(key=lambda r: (r["descripcion"], r["id"]))
            self._rows = rows
            return

        if q.startswith("insert into crm_motivo_descarte"):
            eid, desc, activo = params
            rid = self._cdb.next_id("crm_motivo_descarte")
            row = {"id": rid, "empresa_id": eid, "descripcion": desc, "activo": activo, "created_at": now, "updated_at": now, "deleted_at": None}
            self._cdb.crm_motivo_descarte.append(row)
            self._rows = [row]
            return

        if q.startswith("update crm_motivo_descarte set "):
            self._generic_update("crm_motivo_descarte", q, params)
            return

        if "from crm_estado_oportunidades where" in q:
            if "where id = %s" in q:
                (et_id,) = params
                self._rows = [r for r in self._cdb.crm_estado_oportunidades if r["id"] == et_id and r.get("deleted_at") is None][:1]
                return
            if "and es_ganada = true" in q:
                (eid,) = params
                rows = [
                    r for r in self._cdb.crm_estado_oportunidades
                    if r["empresa_id"] == eid and r.get("es_ganada") and r.get("activo", True) and r.get("deleted_at") is None
                ]
                rows.sort(key=lambda r: r["orden"], reverse=True)
                self._rows = [{"id": rows[0]["id"]}] if rows else []
                return
            if "where empresa_id = %s and id = %s" in q:
                eid, rid = params
                self._rows = [r for r in self._cdb.crm_estado_oportunidades if r["empresa_id"] == eid and r["id"] == rid and r.get("deleted_at") is None][:1]
                return
            eid = params[0]
            activo = params[1] if len(params) > 1 else None
            rows = [
                r for r in self._cdb.crm_estado_oportunidades
                if r["empresa_id"] == eid and r.get("deleted_at") is None and (activo is None or r["activo"] == activo)
            ]
            rows.sort(key=lambda r: (r["orden"], r["id"]))
            self._rows = rows
            return

        if q.startswith("insert into crm_estado_oportunidades"):
            eid, nombre, orden, prob, gan, per, activo = params
            rid = self._cdb.next_id("crm_estado_oportunidades")
            row = {
                "id": rid, "empresa_id": eid, "nombre": nombre, "orden": orden,
                "probabilidad_pct": prob, "es_ganada": gan, "es_perdida": per,
                "activo": activo, "created_at": now, "updated_at": now, "deleted_at": None,
            }
            self._cdb.crm_estado_oportunidades.append(row)
            self._rows = [row]
            return

        if q.startswith("update crm_estado_oportunidades set "):
            self._generic_update("crm_estado_oportunidades", q, params)
            return

        if "from crm_tipos_campana where" in q:
            if "where empresa_id = %s and id = %s" in q:
                eid, tid = params
                self._rows = [r for r in self._cdb.crm_tipos_campana if r["empresa_id"] == eid and r["id"] == tid and r.get("deleted_at") is None][:1]
                return
            eid = params[0]
            activo = params[1] if len(params) > 1 else None
            rows = [
                r for r in self._cdb.crm_tipos_campana
                if r["empresa_id"] == eid and r.get("deleted_at") is None and (activo is None or r["activo"] == activo)
            ]
            rows.sort(key=lambda r: (r["nombre"], r["id"]))
            self._rows = rows
            return

        if q.startswith("insert into crm_tipos_campana"):
            eid, nombre, desc, activo = params
            rid = self._cdb.next_id("crm_tipos_campana")
            row = {"id": rid, "empresa_id": eid, "nombre": nombre, "descripcion": desc, "activo": activo, "created_at": now, "updated_at": now, "deleted_at": None}
            self._cdb.crm_tipos_campana.append(row)
            self._rows = [row]
            return

        if q.startswith("update crm_tipos_campana set "):
            self._generic_update("crm_tipos_campana", q, params)
            return

        # ---- Leads ----
        if q.startswith("insert into crm_leads"):
            (eid, sid, oid, est_id, mot_id, uasig, nom, ap, nemp, cargo, email, tel, fb, temp, sc, val, mon, cby) = params
            lid = self._cdb.next_id("crm_leads")
            row = {
                "id": lid, "empresa_id": eid, "sucursal_id": sid, "origen_id": oid,
                "estado_id": est_id, "motivo_descarte_id": mot_id, "usuario_asignado_id": uasig,
                "nombre": nom, "apellido": ap, "nombre_empresa": nemp, "cargo": cargo,
                "email": email, "telefono": tel, "usuario_facebook": fb, "temperatura": temp,
                "score": sc, "valor_estimado": val, "moneda_id": mon, "convertido": False,
                "convertido_tercero_empresa_rol_id": None, "fecha_conversion": None,
                "created_by": cby, "created_at": now, "updated_at": now, "deleted_at": None,
            }
            self._cdb.crm_leads.append(row)
            self._rows = [row]
            return

        if q.startswith("update crm_leads set "):
            self._generic_update("crm_leads", q, params)
            return

        if "from crm_leads where empresa_id = %s and id = %s" in q:
            eid, lid = params
            self._rows = [r for r in self._cdb.crm_leads if r["empresa_id"] == eid and r["id"] == lid and r.get("deleted_at") is None][:1]
            return

        if "select count(*) as total from crm_leads where" in q:
            self._rows = [{"total": len(self._filter_leads(q, params))}]
            return

        if "select * from crm_leads where" in q and "order by created_at desc" in q:
            limit, offset = params[-2], params[-1]
            matched = self._filter_leads(q, params[:-2])
            matched.sort(key=lambda r: (r["created_at"], r["id"]), reverse=True)
            self._rows = matched[offset : offset + limit]
            return

        # ---- Actividades ----
        if q.startswith("insert into crm_lead_actividades"):
            lid, uid, tipo, fact, fvenc, est, asunto, obs = params
            aid = self._cdb.next_id("crm_lead_actividades")
            row = {
                "id": aid, "lead_id": lid, "usuario_id": uid, "tipo_actividad": tipo,
                "fecha_actividad": fact, "fecha_vencimiento": fvenc, "estado": est,
                "asunto": asunto, "observaciones": obs, "created_at": now, "updated_at": now, "deleted_at": None,
            }
            self._cdb.crm_lead_actividades.append(row)
            self._rows = [row]
            return

        if "from crm_lead_actividades where lead_id = %s" in q:
            (lid,) = params
            rows = [a for a in self._cdb.crm_lead_actividades if a["lead_id"] == lid and a.get("deleted_at") is None]
            rows.sort(key=lambda a: (a["fecha_actividad"], a["id"]), reverse=True)
            self._rows = rows
            return

        if "from crm_lead_actividades a join crm_leads l" in q:
            if "where l.empresa_id = %s and a.id = %s" in q:
                eid, aid = params
                lmap = {l["id"]: l for l in self._cdb.crm_leads if l["empresa_id"] == eid and l.get("deleted_at") is None}
                found = [
                    {"id": a["id"], "sucursal_id": lmap[a["lead_id"]].get("sucursal_id")}
                    for a in self._cdb.crm_lead_actividades
                    if a["id"] == aid and a.get("deleted_at") is None and a["lead_id"] in lmap
                ]
                self._rows = found[:1]
                return
            if "count(*) as total" in q:
                self._rows = [{"total": len(self._filter_actividades(q, params))}]
                return
            limit, offset = params[-2], params[-1]
            matched = self._filter_actividades(q, params[:-2])
            matched.sort(key=lambda a: (a["fecha_actividad"], a["id"]), reverse=True)
            self._rows = matched[offset : offset + limit]
            return

        if q.startswith("update crm_lead_actividades a set deleted_at"):
            del_at, upd_at, eid, aid = params
            lids = {l["id"] for l in self._cdb.crm_leads if l["empresa_id"] == eid and l.get("deleted_at") is None}
            for a in self._cdb.crm_lead_actividades:
                if a["id"] == aid and a["lead_id"] in lids and a.get("deleted_at") is None:
                    a["deleted_at"] = del_at
                    a["updated_at"] = upd_at
                    self.rowcount += 1
            self._rows = []
            return

        if q.startswith("update crm_lead_actividades set "):
            self._generic_update_by_id("crm_lead_actividades", q, params)
            return

        # ---- Intereses ----
        if "from crm_lead_interes_productos where lead_id = %s" in q:
            (lid,) = params
            self._rows = sorted([i for i in self._cdb.crm_lead_interes_productos if i["lead_id"] == lid], key=lambda i: i["id"])
            return

        if q.startswith("insert into crm_lead_interes_productos"):
            lid, epid, cid, cant, notas = params
            iid = self._cdb.next_id("crm_lead_interes_productos")
            row = {"id": iid, "lead_id": lid, "empresa_producto_id": epid, "categoria_id": cid, "cantidad_estimada": cant, "notas": notas, "created_at": now}
            self._cdb.crm_lead_interes_productos.append(row)
            self._rows = [row]
            return

        if q.startswith("delete from crm_lead_interes_productos"):
            iid, lid = params
            before = len(self._cdb.crm_lead_interes_productos)
            self._cdb.crm_lead_interes_productos = [i for i in self._cdb.crm_lead_interes_productos if not (i["id"] == iid and i["lead_id"] == lid)]
            self.rowcount = before - len(self._cdb.crm_lead_interes_productos)
            self._rows = []
            return

        # ---- Oportunidades ----
        if q.startswith("insert into crm_oportunidades"):
            (eid, sid, lid, cid, tid, lpid, est_id, mot_id, uasig, tit, desc, ncli, val, mid, prob, fest, freal, prio, cby) = params
            oid = self._cdb.next_id("crm_oportunidades")
            row = {
                "id": oid, "empresa_id": eid, "sucursal_id": sid, "lead_id": lid, "campana_id": cid,
                "tercero_id": tid, "lista_precio_id": lpid, "venta_id": None,
                "estado_oportunidad_id": est_id, "motivo_descarte_id": mot_id, "usuario_asignado_id": uasig,
                "titulo": tit, "descripcion": desc, "nombre_cliente": ncli, "valor_estimado": val,
                "moneda_id": mid, "probabilidad_pct": prob, "fecha_cierre_estimada": fest,
                "fecha_cierre_real": freal, "prioridad": prio, "created_by": cby,
                "created_at": now, "updated_at": now, "deleted_at": None,
            }
            self._cdb.crm_oportunidades.append(row)
            self._rows = [row]
            return

        if q.startswith("update crm_oportunidades set valor_estimado = %s"):
            val, upd, oid = params
            for o in self._cdb.crm_oportunidades:
                if o["id"] == oid:
                    o["valor_estimado"] = val
                    o["updated_at"] = upd
                    self.rowcount += 1
            self._rows = []
            return

        if q.startswith("update crm_oportunidades set "):
            self._generic_update("crm_oportunidades", q, params)
            return

        if "from crm_oportunidades where empresa_id = %s and id = %s" in q:
            eid, oid = params
            self._rows = [o for o in self._cdb.crm_oportunidades if o["empresa_id"] == eid and o["id"] == oid and o.get("deleted_at") is None][:1]
            return

        if "select count(*) as total from crm_oportunidades o where" in q:
            self._rows = [{"total": len(self._filter_oportunidades(q, params))}]
            return

        if "from crm_oportunidades o left join tercero_maestro t" in q:
            if "where o.empresa_id = %s and o.id = %s" in q:
                eid, oid = params
                o = next((x for x in self._cdb.crm_oportunidades if x["empresa_id"] == eid and x["id"] == oid and x.get("deleted_at") is None), None)
                self._rows = [self._hydrate_op(o)] if o else []
                return
            limit, offset = params[-2], params[-1]
            matched = self._filter_oportunidades(q, params[:-2])
            matched.sort(key=lambda o: (o["created_at"], o["id"]), reverse=True)
            self._rows = [self._hydrate_op(o) for o in matched[offset : offset + limit]]
            return

        # ---- Oportunidad ítems & stock ----
        if "select a.id, a.codigo, a.nombre, coalesce(gi.tarifa, 0) as tarifa from articulos a" in q:
            eid, aid = params
            gi = {(g["id"], g["empresa_id"]): g["tarifa"] for g in self._cdb.grupos_impuesto}
            self._rows = [
                {
                    "id": a["id"], "codigo": a["codigo"], "nombre": a["nombre"],
                    "tarifa": gi.get((a.get("grupo_impuesto_id"), a["empresa_id"]), 0.0),
                }
                for a in self._cdb.articulos
                if a["empresa_id"] == eid and a["id"] == aid and a.get("deleted_at") is None
            ][:1]
            return

        if "select s.articulo_id, coalesce(sum(s.cantidad), 0) as stock from inv_stock s" in q:
            eid = params[0]
            aids = set(params[1])
            sid = params[2] if len(params) > 2 else None
            valid_ubics = {
                u["id"] for u in self._cdb.inv_ubicaciones
                if u["empresa_id"] == eid and u.get("activo", True) and u.get("deleted_at") is None
                and (sid is None or u["sucursal_id"] == sid)
            }
            sums: dict[int, float] = {}
            for st in self._cdb.inv_stock:
                if st["empresa_id"] == eid and st["articulo_id"] in aids and st["ubicacion_id"] in valid_ubics:
                    sums[st["articulo_id"]] = sums.get(st["articulo_id"], 0.0) + float(st["cantidad"])
            self._rows = [{"articulo_id": k, "stock": v} for k, v in sums.items()]
            return

        if q.startswith("insert into crm_oportunidad_items"):
            eid, oid, aid, lpid, desc, cant, prec, dpct, ipct, sub, imp, tot, notas = params
            iid = self._cdb.next_id("crm_oportunidad_items")
            row = {
                "id": iid, "empresa_id": eid, "oportunidad_id": oid, "articulo_id": aid,
                "lista_precio_id": lpid, "descripcion": desc, "cantidad": cant,
                "precio_unitario": prec, "descuento_pct": dpct, "impuesto_pct": ipct,
                "subtotal": sub, "impuesto": imp, "total": tot, "notas": notas,
                "created_at": now, "updated_at": now,
            }
            self._cdb.crm_oportunidad_items.append(row)
            self._rows = [row]
            return

        if "select coalesce(sum(total), 0) as total from crm_oportunidad_items" in q:
            (oid,) = params
            self._rows = [{"total": sum(float(i["total"]) for i in self._cdb.crm_oportunidad_items if i["oportunidad_id"] == oid)}]
            return

        if "from crm_oportunidad_items it left join articulos a" in q:
            oid, eid = params
            amap = {a["id"]: a for a in self._cdb.articulos}
            rows = sorted([i for i in self._cdb.crm_oportunidad_items if i["oportunidad_id"] == oid and i["empresa_id"] == eid], key=lambda i: i["id"])
            self._rows = [
                {**i, "articulo_codigo": amap.get(i["articulo_id"], {}).get("codigo"), "articulo_nombre": amap.get(i["articulo_id"], {}).get("nombre")}
                for i in rows
            ]
            return

        if "from crm_oportunidad_items where oportunidad_id = %s" in q:
            (oid,) = params
            self._rows = sorted([i for i in self._cdb.crm_oportunidad_items if i["oportunidad_id"] == oid], key=lambda i: i["id"])
            return

        if "from crm_oportunidad_items where id = %s and oportunidad_id = %s" in q:
            iid, oid, eid = params
            self._rows = [i for i in self._cdb.crm_oportunidad_items if i["id"] == iid and i["oportunidad_id"] == oid and i["empresa_id"] == eid][:1]
            return

        if q.startswith("update crm_oportunidad_items set "):
            self._generic_update_by_id("crm_oportunidad_items", q, params)
            return

        if q.startswith("delete from crm_oportunidad_items"):
            iid, oid, eid = params
            before = len(self._cdb.crm_oportunidad_items)
            self._cdb.crm_oportunidad_items = [i for i in self._cdb.crm_oportunidad_items if not (i["id"] == iid and i["oportunidad_id"] == oid and i["empresa_id"] == eid)]
            self.rowcount = before - len(self._cdb.crm_oportunidad_items)
            self._rows = []
            return

        # ---- Cotizaciones ----
        if "select coalesce(max(version), 0) as max_ver from crm_cotizaciones" in q:
            (oid,) = params
            vers = [int(c["version"]) for c in self._cdb.crm_cotizaciones if c["oportunidad_id"] == oid and c.get("deleted_at") is None]
            self._rows = [{"max_ver": max(vers, default=0)}]
            return

        if q.startswith("insert into crm_cotizaciones"):
            (eid, sid, oid, tid, lpid, mid, cons, ver, femi, fval, sub, tdesc, timp, tot, cond, notas, cby) = params
            cid = self._cdb.next_id("crm_cotizaciones")
            self._cdb.crm_cotizaciones.append(
                {
                    "id": cid, "empresa_id": eid, "sucursal_id": sid, "oportunidad_id": oid,
                    "tercero_id": tid, "lista_precio_id": lpid, "moneda_id": mid,
                    "consecutivo": cons, "version": ver, "estado": "BORRADOR",
                    "fecha_emision": femi, "fecha_validez": fval, "subtotal": sub,
                    "total_descuento": tdesc, "total_impuesto": timp, "total": tot,
                    "condiciones_comerciales": cond, "notas": notas, "venta_id": None,
                    "created_by": cby, "created_at": now, "updated_at": now, "deleted_at": None,
                }
            )
            self._rows = [{"id": cid}]
            return

        if q.startswith("insert into crm_cotizacion_detalles"):
            cid, aid, desc, cant, prec, dpct, ipct, sub, imp, tot = params
            did = self._cdb.next_id("crm_cotizacion_detalles")
            self._cdb.crm_cotizacion_detalles.append(
                {
                    "id": did, "cotizacion_id": cid, "articulo_id": aid, "descripcion": desc,
                    "cantidad": cant, "precio_unitario": prec, "descuento_pct": dpct,
                    "impuesto_pct": ipct, "subtotal": sub, "impuesto": imp, "total": tot,
                }
            )
            self._rows = []
            return

        if "from crm_cotizaciones c left join tercero_maestro t" in q:
            tmap = {t["id"]: t["razon_social"] for t in self._cdb.tercero_maestro if t.get("deleted_at") is None}
            if "and c.id = %s" in q:
                eid, cid = params
                self._rows = [
                    {**c, "tercero_nombre": tmap.get(c.get("tercero_id"))}
                    for c in self._cdb.crm_cotizaciones
                    if c["empresa_id"] == eid and c["id"] == cid and c.get("deleted_at") is None
                ][:1]
                return
            eid, oid = params
            rows = [
                {**c, "tercero_nombre": tmap.get(c.get("tercero_id"))}
                for c in self._cdb.crm_cotizaciones
                if c["empresa_id"] == eid and c["oportunidad_id"] == oid and c.get("deleted_at") is None
            ]
            rows.sort(key=lambda c: (c["version"], c["id"]), reverse=True)
            self._rows = rows
            return

        if "from crm_cotizacion_detalles d left join articulos a" in q:
            (cid,) = params
            amap = {a["id"]: a for a in self._cdb.articulos}
            rows = sorted([d for d in self._cdb.crm_cotizacion_detalles if d["cotizacion_id"] == cid], key=lambda d: d["id"])
            self._rows = [
                {**d, "articulo_codigo": amap.get(d["articulo_id"], {}).get("codigo"), "articulo_nombre": amap.get(d["articulo_id"], {}).get("nombre")}
                for d in rows
            ]
            return

        if q.startswith("update crm_cotizaciones set "):
            self._generic_update("crm_cotizaciones", q, params)
            return

        # ---- Campañas, Leads de Campaña y Gastos ----
        if q.startswith("insert into crm_campanas"):
            eid, tcid, oid, mid, nom, desc, obj, fini, ffin, pres, est, cby = params
            cid = self._cdb.next_id("crm_campanas")
            row = {
                "id": cid, "empresa_id": eid, "tipo_campana_id": tcid, "origen_id": oid,
                "moneda_id": mid, "nombre": nom, "descripcion": desc, "objetivo": obj,
                "fecha_inicio": fini, "fecha_fin": ffin, "presupuesto": pres, "estado": est,
                "created_by": cby, "created_at": now, "updated_at": now, "deleted_at": None,
            }
            self._cdb.crm_campanas.append(row)
            self._rows = [row]
            return

        if "from crm_campanas where empresa_id = %s and id = %s" in q:
            eid, cid = params
            self._rows = [c for c in self._cdb.crm_campanas if c["empresa_id"] == eid and c["id"] == cid and c.get("deleted_at") is None][:1]
            return

        if "select count(*) as total from crm_campanas where" in q:
            self._rows = [{"total": len(self._filter_campanas(q, params))}]
            return

        if "select * from crm_campanas where" in q and "order by fecha_inicio desc" in q:
            limit, offset = params[-2], params[-1]
            matched = self._filter_campanas(q, params[:-2])
            matched.sort(key=lambda c: (c["fecha_inicio"], c["id"]), reverse=True)
            self._rows = matched[offset : offset + limit]
            return

        if q.startswith("update crm_campanas set "):
            self._generic_update("crm_campanas", q, params)
            return

        if "from crm_campana_leads where" in q:
            if "tipo_atribucion = 'first_touch'" in q:
                eid, lid = params
                cnt = sum(1 for x in self._cdb.crm_campana_leads if x["empresa_id"] == eid and x["lead_id"] == lid and x.get("tipo_atribucion") == "first_touch")
                self._rows = [{"total": cnt}]
                return
            if "and lead_id = %s" in q:
                eid, cid, lid = params
                cnt = sum(1 for x in self._cdb.crm_campana_leads if x["empresa_id"] == eid and x["campana_id"] == cid and x["lead_id"] == lid)
                self._rows = [{"total": cnt}]
                return
            eid, cid = params
            cnt = sum(1 for x in self._cdb.crm_campana_leads if x["empresa_id"] == eid and x["campana_id"] == cid)
            self._rows = [{"total": cnt}]
            return

        if q.startswith("insert into crm_campana_leads"):
            eid, cid, lid, fasoc, atrib, us, um, uc, uco, ut, lp, ref = params
            clid = self._cdb.next_id("crm_campana_leads")
            row = {
                "id": clid, "empresa_id": eid, "campana_id": cid, "lead_id": lid,
                "fecha_asociacion": fasoc, "tipo_atribucion": atrib, "utm_source": us,
                "utm_medium": um, "utm_campaign": uc, "utm_content": uco, "utm_term": ut,
                "landing_page": lp, "referrer_url": ref, "created_at": now,
            }
            self._cdb.crm_campana_leads.append(row)
            self._rows = [row]
            return

        if "from crm_campana_leads cl join crm_leads l" in q:
            eid, cid, limit, offset = params
            lmap = {l["id"]: l for l in self._cdb.crm_leads}
            rows = [
                {**x, "lead_nombre": lmap.get(x["lead_id"], {}).get("nombre"), "lead_apellido": lmap.get(x["lead_id"], {}).get("apellido"), "lead_email": lmap.get(x["lead_id"], {}).get("email")}
                for x in self._cdb.crm_campana_leads
                if x["empresa_id"] == eid and x["campana_id"] == cid
            ]
            rows.sort(key=lambda x: (x["fecha_asociacion"], x["id"]), reverse=True)
            self._rows = rows[offset : offset + limit]
            return

        if q.startswith("delete from crm_campana_leads"):
            eid, cid, lid = params
            before = len(self._cdb.crm_campana_leads)
            self._cdb.crm_campana_leads = [x for x in self._cdb.crm_campana_leads if not (x["empresa_id"] == eid and x["campana_id"] == cid and x["lead_id"] == lid)]
            self.rowcount = before - len(self._cdb.crm_campana_leads)
            self._rows = []
            return

        if "select moneda_id, coalesce(sum(valor), 0) as total_gastado from crm_campana_gastos" in q:
            eid, cid = params
            sums: dict[int, float] = {}
            for g in self._cdb.crm_campana_gastos:
                if g["empresa_id"] == eid and g["campana_id"] == cid and g.get("deleted_at") is None:
                    sums[g["moneda_id"]] = sums.get(g["moneda_id"], 0.0) + float(g["valor"])
            self._rows = [{"moneda_id": k, "total_gastado": v} for k, v in sorted(sums.items())]
            return

        if q.startswith("insert into crm_campana_gastos"):
            eid, cid, fecha, conc, cat, val, mid, cby = params
            gid = self._cdb.next_id("crm_campana_gastos")
            row = {
                "id": gid, "empresa_id": eid, "campana_id": cid, "fecha": fecha,
                "concepto": conc, "categoria_gasto": cat, "valor": val, "moneda_id": mid,
                "created_by": cby, "created_at": now, "updated_at": now, "deleted_at": None,
            }
            self._cdb.crm_campana_gastos.append(row)
            self._rows = [row]
            return

        if "from crm_campana_gastos where empresa_id = %s and id = %s" in q:
            eid, gid = params
            self._rows = [g for g in self._cdb.crm_campana_gastos if g["empresa_id"] == eid and g["id"] == gid and g.get("deleted_at") is None][:1]
            return

        if "select count(*) as total from crm_campana_gastos" in q:
            eid, cid = params
            cnt = sum(1 for g in self._cdb.crm_campana_gastos if g["empresa_id"] == eid and g["campana_id"] == cid and g.get("deleted_at") is None)
            self._rows = [{"total": cnt}]
            return

        if "select * from crm_campana_gastos where" in q:
            eid, cid, limit, offset = params
            rows = [g for g in self._cdb.crm_campana_gastos if g["empresa_id"] == eid and g["campana_id"] == cid and g.get("deleted_at") is None]
            rows.sort(key=lambda g: (g["fecha"], g["id"]), reverse=True)
            self._rows = rows[offset : offset + limit]
            return

        if q.startswith("update crm_campana_gastos set deleted_at"):
            del_at, upd_at, gid = params
            for g in self._cdb.crm_campana_gastos:
                if g["id"] == gid and g.get("deleted_at") is None:
                    g["deleted_at"] = del_at
                    g["updated_at"] = upd_at
                    self.rowcount += 1
            self._rows = []
            return

        super().execute(sql, params)

    def _generic_update(self, table: str, q: str, params: tuple[Any, ...]) -> None:
        prefix = f"update {table} set "
        set_part = q.split(prefix, 1)[1].split(" where ", 1)[0]
        cols = [c.split("=")[0].strip() for c in set_part.split(",")]
        vals = params[: len(cols)]
        eid, rid = params[len(cols) : len(cols) + 2]
        updated_rows = []
        for row in getattr(self._cdb, table):
            if row["empresa_id"] == eid and row["id"] == rid and row.get("deleted_at") is None:
                for c, v in zip(cols, vals):
                    row[c] = v
                self.rowcount += 1
                updated_rows.append(dict(row))
        self._rows = updated_rows

    def _generic_update_by_id(self, table: str, q: str, params: tuple[Any, ...]) -> None:
        prefix = f"update {table} set "
        set_part = q.split(prefix, 1)[1].split(" where ", 1)[0]
        cols = [c.split("=")[0].strip() for c in set_part.split(",")]
        vals = params[: len(cols)]
        rid = params[len(cols)]
        updated_rows = []
        for row in getattr(self._cdb, table):
            if row["id"] == rid and row.get("deleted_at") is None:
                for c, v in zip(cols, vals):
                    row[c] = v
                self.rowcount += 1
                updated_rows.append(dict(row))
        self._rows = updated_rows

    def _hydrate_op(self, o: dict[str, Any]) -> dict[str, Any]:
        t = next((x for x in self._cdb.tercero_maestro if x["id"] == o.get("tercero_id") and x.get("deleted_at") is None), {})
        v = next((x for x in self._cdb.ven_ventas if x["id"] == o.get("venta_id") and x.get("deleted_at") is None), {})
        return {**o, "tercero_nombre": t.get("razon_social"), "venta_consecutivo": v.get("consecutivo")}

    def _filter_leads(self, q: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        idx = 0
        eid = params[idx]; idx += 1
        items = [l for l in self._cdb.crm_leads if l["empresa_id"] == eid and l.get("deleted_at") is None]
        if "(sucursal_id is null or sucursal_id = any(%s))" in q:
            scope = set(params[idx]); idx += 1
            items = [l for l in items if l.get("sucursal_id") is None or l["sucursal_id"] in scope]
        if "sucursal_id = %s" in q:
            sid = params[idx]; idx += 1
            items = [l for l in items if l.get("sucursal_id") == sid]
        if "estado_id = %s" in q:
            val = params[idx]; idx += 1
            items = [l for l in items if l["estado_id"] == val]
        if "origen_id = %s" in q:
            val = params[idx]; idx += 1
            items = [l for l in items if l["origen_id"] == val]
        if "usuario_asignado_id = %s" in q:
            val = params[idx]; idx += 1
            items = [l for l in items if l.get("usuario_asignado_id") == val]
        if "temperatura = %s" in q:
            val = params[idx]; idx += 1
            items = [l for l in items if l["temperatura"] == val]
        if "convertido = %s" in q:
            val = params[idx]; idx += 1
            items = [l for l in items if l["convertido"] == val]
        if "nombre ilike %s" in q:
            term = str(params[idx]).strip("%").lower(); idx += 5
            items = [
                l for l in items
                if term in f"{l['nombre']} {l['apellido']} {l.get('nombre_empresa') or ''} {l.get('email') or ''} {l.get('telefono') or ''}".lower()
            ]
        return items

    def _filter_actividades(self, q: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        idx = 0
        eid = params[idx]; idx += 1
        lmap = {l["id"]: l for l in self._cdb.crm_leads if l["empresa_id"] == eid and l.get("deleted_at") is None}
        items = [a for a in self._cdb.crm_lead_actividades if a["lead_id"] in lmap and a.get("deleted_at") is None]
        if "(l.sucursal_id is null or l.sucursal_id = any(%s))" in q:
            scope = set(params[idx]); idx += 1
            items = [a for a in items if lmap[a["lead_id"]].get("sucursal_id") is None or lmap[a["lead_id"]]["sucursal_id"] in scope]
        if "a.lead_id = %s" in q:
            val = params[idx]; idx += 1
            items = [a for a in items if a["lead_id"] == val]
        if "a.usuario_id = %s" in q:
            val = params[idx]; idx += 1
            items = [a for a in items if a["usuario_id"] == val]
        if "a.estado = %s" in q:
            val = params[idx]; idx += 1
            items = [a for a in items if a["estado"] == val]
        if "a.tipo_actividad = %s" in q:
            val = params[idx]; idx += 1
            items = [a for a in items if a["tipo_actividad"] == val]
        if "a.fecha_vencimiento < %s" in q:
            ref = params[idx]; idx += 1
            items = [a for a in items if a["estado"] == "PENDIENTE" and a.get("fecha_vencimiento") and a["fecha_vencimiento"] < ref]
        return items

    def _filter_oportunidades(self, q: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        idx = 0
        eid = params[idx]; idx += 1
        items = [o for o in self._cdb.crm_oportunidades if o["empresa_id"] == eid and o.get("deleted_at") is None]
        if "(o.sucursal_id is null or o.sucursal_id = any(%s))" in q:
            scope = set(params[idx]); idx += 1
            items = [o for o in items if o.get("sucursal_id") is None or o["sucursal_id"] in scope]
        if "o.estado_oportunidad_id = %s" in q:
            val = params[idx]; idx += 1
            items = [o for o in items if o["estado_oportunidad_id"] == val]
        if "o.lead_id = %s" in q:
            val = params[idx]; idx += 1
            items = [o for o in items if o.get("lead_id") == val]
        if "o.campana_id = %s" in q:
            val = params[idx]; idx += 1
            items = [o for o in items if o.get("campana_id") == val]
        if "o.prioridad = %s" in q:
            val = params[idx]; idx += 1
            items = [o for o in items if o["prioridad"] == val]
        if "o.titulo ilike %s" in q:
            term = str(params[idx]).strip("%").lower(); idx += 3
            items = [o for o in items if term in f"{o['titulo']} {o.get('nombre_cliente') or ''} {o.get('descripcion') or ''}".lower()]
        return items

    def _filter_campanas(self, q: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        idx = 0
        eid = params[idx]; idx += 1
        items = [c for c in self._cdb.crm_campanas if c["empresa_id"] == eid and c.get("deleted_at") is None]
        if "estado = %s" in q:
            val = params[idx]; idx += 1
            items = [c for c in items if c["estado"] == val]
        if "tipo_campana_id = %s" in q:
            val = params[idx]; idx += 1
            items = [c for c in items if c["tipo_campana_id"] == val]
        if "origen_id = %s" in q:
            val = params[idx]; idx += 1
            items = [c for c in items if c.get("origen_id") == val]
        if "fecha_inicio >= %s" in q:
            val = params[idx]; idx += 1
            items = [c for c in items if c["fecha_inicio"] >= val]
        if "fecha_inicio <= %s" in q:
            val = params[idx]; idx += 1
            items = [c for c in items if c["fecha_inicio"] <= val]
        if "nombre ilike %s" in q:
            term = str(params[idx]).strip("%").lower(); idx += 3
            items = [c for c in items if term in f"{c['nombre']} {c.get('descripcion') or ''} {c.get('objetivo') or ''}".lower()]
        return items


def build_crm_db() -> FakeCRMDB:
    """Dataset completo con Ventas + catálogos CRM sembrados para Empresa 1 y Empresa 2."""
    vdb = build_ventas_db()
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    vdb.monedas.append({"id": 2, "codigo_iso": "USD", "nombre_moneda": "Dólar", "simbolo": "US$"})
    vdb.tipos_documento.append({"id": 3, "codigo": "COTIZACION", "prefijo_defecto": "COT", "activo": True})

    return FakeCRMDB(
        **{k: v for k, v in vdb.__dict__.items() if not k.startswith("_")},
        crm_origen_lead=[
            {"id": 1, "empresa_id": 1, "nombre": "Web", "activo": True, "created_at": now, "updated_at": now, "deleted_at": None},
            {"id": 2, "empresa_id": 2, "nombre": "Referido", "activo": True, "created_at": now, "updated_at": now, "deleted_at": None},
        ],
        crm_estado_lead=[
            {"id": 1, "empresa_id": 1, "nombre": "Nuevo", "orden": 1, "es_estado_final": False, "created_at": now, "updated_at": now, "deleted_at": None},
            {"id": 2, "empresa_id": 1, "nombre": "Descartado", "orden": 9, "es_estado_final": True, "created_at": now, "updated_at": now, "deleted_at": None},
            {"id": 3, "empresa_id": 2, "nombre": "Nuevo E2", "orden": 1, "es_estado_final": False, "created_at": now, "updated_at": now, "deleted_at": None},
        ],
        crm_motivo_descarte=[
            {"id": 1, "empresa_id": 1, "descripcion": "Sin presupuesto", "activo": True, "created_at": now, "updated_at": now, "deleted_at": None},
        ],
        crm_estado_oportunidades=[
            {"id": 1, "empresa_id": 1, "nombre": "Propuesta", "orden": 1, "probabilidad_pct": 40, "es_ganada": False, "es_perdida": False, "activo": True, "created_at": now, "updated_at": now, "deleted_at": None},
            {"id": 2, "empresa_id": 1, "nombre": "Ganada", "orden": 5, "probabilidad_pct": 100, "es_ganada": True, "es_perdida": False, "activo": True, "created_at": now, "updated_at": now, "deleted_at": None},
            {"id": 3, "empresa_id": 1, "nombre": "Perdida", "orden": 6, "probabilidad_pct": 0, "es_ganada": False, "es_perdida": True, "activo": True, "created_at": now, "updated_at": now, "deleted_at": None},
            {"id": 4, "empresa_id": 2, "nombre": "Inicial E2", "orden": 1, "probabilidad_pct": 25, "es_ganada": False, "es_perdida": False, "activo": True, "created_at": now, "updated_at": now, "deleted_at": None},
        ],
        crm_tipos_campana=[
            {"id": 1, "empresa_id": 1, "nombre": "Publicidad digital", "descripcion": "Ads", "activo": True, "created_at": now, "updated_at": now, "deleted_at": None},
            {"id": 2, "empresa_id": 1, "nombre": "Inactivo", "descripcion": None, "activo": False, "created_at": now, "updated_at": now, "deleted_at": None},
        ],
    )
