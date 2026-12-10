"""Fake transaccional en memoria (con rollback real) para pruebas del módulo de Ventas."""

from __future__ import annotations

import copy
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from tests.fake_db import FakeDB, _FakeCursor, build_sample_db


@dataclass
class FakeVentasDB(FakeDB):
    """Extiende FakeDB con todas las tablas involucradas en Ventas, Inventario, Lealtad y Entregas."""

    paises: list[dict[str, Any]] = field(default_factory=list)
    monedas: list[dict[str, Any]] = field(default_factory=list)
    roles_tercero: list[dict[str, Any]] = field(default_factory=list)
    tercero_maestro: list[dict[str, Any]] = field(default_factory=list)
    tercero_empresa_roles: list[dict[str, Any]] = field(default_factory=list)
    metodos_pago: list[dict[str, Any]] = field(default_factory=list)
    grupos_impuesto: list[dict[str, Any]] = field(default_factory=list)
    tipos_articulo: list[dict[str, Any]] = field(default_factory=list)
    articulos: list[dict[str, Any]] = field(default_factory=list)
    productos: list[dict[str, Any]] = field(default_factory=list)
    tipos_documento: list[dict[str, Any]] = field(default_factory=list)
    secuencias_documento: list[dict[str, Any]] = field(default_factory=list)
    inv_ubicaciones: list[dict[str, Any]] = field(default_factory=list)
    inv_tipos_movimiento: list[dict[str, Any]] = field(default_factory=list)
    inv_documentos: list[dict[str, Any]] = field(default_factory=list)
    inv_movimientos_detalle: list[dict[str, Any]] = field(default_factory=list)
    inv_stock: list[dict[str, Any]] = field(default_factory=list)
    ven_ventas: list[dict[str, Any]] = field(default_factory=list)
    ven_ventas_detalle: list[dict[str, Any]] = field(default_factory=list)
    ven_entregas: list[dict[str, Any]] = field(default_factory=list)
    ven_entrega_historial: list[dict[str, Any]] = field(default_factory=list)
    lealtad_programas: list[dict[str, Any]] = field(default_factory=list)
    lealtad_programa_empresas: list[dict[str, Any]] = field(default_factory=list)
    lealtad_reglas: list[dict[str, Any]] = field(default_factory=list)
    lealtad_miembros: list[dict[str, Any]] = field(default_factory=list)
    lealtad_cuentas: list[dict[str, Any]] = field(default_factory=list)
    lealtad_transacciones: list[dict[str, Any]] = field(default_factory=list)
    lealtad_redenciones: list[dict[str, Any]] = field(default_factory=list)

    _seqs: dict[str, int] = field(default_factory=dict)

    def next_id(self, table: str) -> int:
        rows = getattr(self, table)
        max_existing = max((int(r["id"]) for r in rows), default=0)
        nxt = max(max_existing, self._seqs.get(table, 0)) + 1
        self._seqs[table] = nxt
        return nxt

    def _snapshot(self) -> dict[str, Any]:
        return copy.deepcopy(self.__dict__)

    def _restore(self, snap: dict[str, Any]) -> None:
        self.__dict__.clear()
        self.__dict__.update(snap)

    @contextmanager
    def connection(self):
        conn = _TransactionalFakeConnection(self)
        yield conn


class _TransactionalFakeConnection:
    def __init__(self, db: FakeVentasDB) -> None:
        self._db = db
        self._snap = db._snapshot()

    @contextmanager
    def cursor(self):
        yield _FakeVentasCursor(self._db)

    def commit(self) -> None:
        self._snap = self._db._snapshot()

    def rollback(self) -> None:
        self._db._restore(self._snap)

    @contextmanager
    def transaction(self):
        snap = self._db._snapshot()
        try:
            yield self
            self._snap = self._db._snapshot()
        except Exception:
            self._db._restore(snap)
            raise


class _FakeVentasCursor(_FakeCursor):
    def __init__(self, db: FakeVentasDB) -> None:
        super().__init__(db)
        self._vdb = db
        self.rowcount = 0

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        q = " ".join(sql.split()).lower()
        self.rowcount = 0
        now = datetime.now(timezone.utc)

        # 1. Artículos pertenecen a empresa
        if "select count(*) as total from articulos where empresa_id = %s" in q:
            empresa_id, ids = params
            id_set = set(ids)
            cnt = sum(
                1
                for a in self._vdb.articulos
                if a["empresa_id"] == empresa_id
                and a.get("deleted_at") is None
                and a["id"] in id_set
            )
            self._rows = [{"total": cnt}]
            return

        # 2. Tarifas de impuesto por artículo
        if "from articulos a left join grupos_impuesto gi" in q:
            empresa_id, ids = params
            id_set = set(ids)
            gi_map = {
                (g["id"], g["empresa_id"]): g["tarifa"] for g in self._vdb.grupos_impuesto
            }
            self._rows = [
                {
                    "articulo_id": a["id"],
                    "tarifa": gi_map.get((a.get("grupo_impuesto_id"), a["empresa_id"]), 0.0),
                }
                for a in self._vdb.articulos
                if a["empresa_id"] == empresa_id
                and a.get("deleted_at") is None
                and a["id"] in id_set
            ]
            return

        # 3. Validar cliente pertenece a empresa con rol CLIENTE
        if "from tercero_maestro t join tercero_empresa_roles ter" in q:
            empresa_id, cliente_id = params
            rol_cli = next((r["id"] for r in self._vdb.roles_tercero if r["codigo"] == "CLIENTE"), None)
            has_rol = any(
                tr["tercero_id"] == cliente_id and tr["rol_id"] == rol_cli
                for tr in self._vdb.tercero_empresa_roles
            )
            valid = has_rol and any(
                t["id"] == cliente_id
                and t["empresa_id"] == empresa_id
                and t.get("deleted_at") is None
                and t.get("activo", True)
                for t in self._vdb.tercero_maestro
            )
            self._rows = [{"total": 1 if valid else 0}]
            return

        # 4. Consumidor final lookup / insert
        if "from tercero_maestro where empresa_id = %s and lower(numero_identificacion) = %s" in q:
            empresa_id, num_id = params
            found = [
                {"id": t["id"]}
                for t in self._vdb.tercero_maestro
                if t["empresa_id"] == empresa_id
                and t["numero_identificacion"].lower() == num_id
                and t.get("deleted_at") is None
            ]
            self._rows = found[:1]
            return

        if q.startswith("insert into tercero_maestro"):
            empresa_id, tipo_id, num_id, razon, nat = params
            tid = self._vdb.next_id("tercero_maestro")
            self._vdb.tercero_maestro.append(
                {
                    "id": tid,
                    "empresa_id": empresa_id,
                    "pais_id": 1,
                    "tipo_identificacion": tipo_id,
                    "numero_identificacion": num_id,
                    "razon_social": razon,
                    "naturaleza_juridica": nat,
                    "activo": True,
                    "deleted_at": None,
                }
            )
            self._rows = [{"id": tid}]
            return

        if "from roles_tercero where codigo = 'cliente'" in q:
            self._rows = [
                {"id": r["id"]} for r in self._vdb.roles_tercero if r["codigo"] == "CLIENTE"
            ][:1]
            return

        if q.startswith("insert into tercero_empresa_roles"):
            tercero_id, rol_id = params
            if not any(
                x["tercero_id"] == tercero_id and x["rol_id"] == rol_id
                for x in self._vdb.tercero_empresa_roles
            ):
                self._vdb.tercero_empresa_roles.append({"tercero_id": tercero_id, "rol_id": rol_id})
            self._rows = []
            return

        # 5. Ubicación default / validación
        if "select id from inv_ubicaciones where empresa_id = %s and sucursal_id = %s" in q:
            empresa_id, sucursal_id = params
            items = sorted(
                [
                    u
                    for u in self._vdb.inv_ubicaciones
                    if u["empresa_id"] == empresa_id
                    and u["sucursal_id"] == sucursal_id
                    and u.get("activo", True)
                    and u.get("deleted_at") is None
                ],
                key=lambda x: x["id"],
            )
            self._rows = [{"id": items[0]["id"]}] if items else []
            return

        if "select id from inv_ubicaciones where empresa_id = %s and activo = true" in q:
            (empresa_id,) = params
            items = sorted(
                [
                    u
                    for u in self._vdb.inv_ubicaciones
                    if u["empresa_id"] == empresa_id
                    and u.get("activo", True)
                    and u.get("deleted_at") is None
                ],
                key=lambda x: x["id"],
            )
            self._rows = [{"id": items[0]["id"]}] if items else []
            return

        if "select count(*) as total from inv_ubicaciones where empresa_id = %s" in q:
            empresa_id, ubicacion_id = params
            cnt = sum(
                1
                for u in self._vdb.inv_ubicaciones
                if u["empresa_id"] == empresa_id
                and u["id"] == ubicacion_id
                and u.get("deleted_at") is None
            )
            self._rows = [{"total": cnt}]
            return

        # 6. Métodos de pago
        if "select count(*) as total from metodos_pago" in q:
            mp_id, empresa_id = params
            cnt = sum(
                1
                for m in self._vdb.metodos_pago
                if m["id"] == mp_id
                and m["empresa_id"] == empresa_id
                and m.get("activo", True)
                and m.get("deleted_at") is None
            )
            self._rows = [{"total": cnt}]
            return

        if "select id from metodos_pago where empresa_id = %s and lower(nombre) = lower(%s)" in q:
            empresa_id, nombre = params
            found = [
                {"id": m["id"]}
                for m in self._vdb.metodos_pago
                if m["empresa_id"] == empresa_id
                and m["nombre"].lower() == nombre.lower()
                and m.get("deleted_at") is None
            ]
            self._rows = found[:1]
            return

        if q.startswith("insert into metodos_pago"):
            empresa_id, nombre, desc = params
            mid = self._vdb.next_id("metodos_pago")
            self._vdb.metodos_pago.append(
                {
                    "id": mid,
                    "empresa_id": empresa_id,
                    "nombre": nombre,
                    "descripcion": desc,
                    "es_defecto": True,
                    "activo": True,
                    "created_at": now,
                    "updated_at": now,
                    "deleted_at": None,
                }
            )
            self._rows = [{"id": mid}]
            return

        if "from metodos_pago where" in q and "order by es_defecto desc" in q:
            empresa_id = params[0]
            solo_activos = params[1] if len(params) > 1 else None
            items = [
                m
                for m in self._vdb.metodos_pago
                if m["empresa_id"] == empresa_id
                and m.get("deleted_at") is None
                and (solo_activos is None or m["activo"] == solo_activos)
            ]
            items.sort(key=lambda m: (not m["es_defecto"], m["nombre"], m["id"]))
            self._rows = items
            return

        # 7. Consecutivos
        if "from tipos_documento where codigo = %s" in q:
            (codigo,) = params
            self._rows = [
                {"id": t["id"], "prefijo_defecto": t["prefijo_defecto"]}
                for t in self._vdb.tipos_documento
                if t["codigo"] == codigo and t.get("activo", True)
            ][:1]
            return

        if q.startswith("insert into secuencias_documento"):
            empresa_id, tipo_id, prefijo = params
            if not any(
                s["empresa_id"] == empresa_id and s["tipo_documento_id"] == tipo_id
                for s in self._vdb.secuencias_documento
            ):
                self._vdb.secuencias_documento.append(
                    {
                        "id": self._vdb.next_id("secuencias_documento"),
                        "empresa_id": empresa_id,
                        "tipo_documento_id": tipo_id,
                        "prefijo": prefijo,
                        "siguiente_numero": 1,
                        "longitud_relleno": 6,
                        "frecuencia_reinicio": "NUNCA",
                        "clave_periodo": None,
                        "activo": True,
                    }
                )
            self._rows = []
            return

        if "from secuencias_documento where empresa_id = %s and tipo_documento_id = %s" in q:
            empresa_id, tipo_id = params
            self._rows = [
                dict(s)
                for s in self._vdb.secuencias_documento
                if s["empresa_id"] == empresa_id and s["tipo_documento_id"] == tipo_id
            ][:1]
            return

        if q.startswith("update secuencias_documento set siguiente_numero"):
            sig, clave, updated_at, seq_id = params
            for s in self._vdb.secuencias_documento:
                if s["id"] == seq_id:
                    s["siguiente_numero"] = sig
                    s["clave_periodo"] = clave
                    s["updated_at"] = updated_at
            self._rows = []
            return

        # 8. ven_ventas INSERT / UPDATE / SELECT
        if q.startswith("insert into ven_ventas ("):
            (
                empresa_id,
                sucursal_id,
                ubicacion_id,
                cliente_id,
                consecutivo,
                moneda_id,
                metodo_pago_id,
                estado,
                fecha_venta,
                fecha_vencimiento,
                subtotal,
                total_iva,
                total,
                observaciones,
                usuario_id,
            ) = params
            vid = self._vdb.next_id("ven_ventas")
            self._vdb.ven_ventas.append(
                {
                    "id": vid,
                    "empresa_id": empresa_id,
                    "sucursal_id": sucursal_id,
                    "ubicacion_id": ubicacion_id,
                    "cliente_id": cliente_id,
                    "consecutivo": consecutivo,
                    "moneda_id": moneda_id,
                    "metodo_pago_id": metodo_pago_id,
                    "estado": estado,
                    "fecha_venta": fecha_venta,
                    "fecha_vencimiento": fecha_vencimiento,
                    "subtotal": subtotal,
                    "total_iva": total_iva,
                    "puntos_redimidos": 0,
                    "descuento_lealtad": 0.0,
                    "total": total,
                    "observaciones": observaciones,
                    "usuario_id": usuario_id,
                    "created_at": now,
                    "updated_at": now,
                    "deleted_at": None,
                }
            )
            self._rows = [{"id": vid}]
            return

        if q.startswith("insert into ven_ventas_detalle"):
            venta_id, art_id, desc, cant, precio, sub, imp, tot = params
            did = self._vdb.next_id("ven_ventas_detalle")
            self._vdb.ven_ventas_detalle.append(
                {
                    "id": did,
                    "venta_id": venta_id,
                    "articulo_id": art_id,
                    "descripcion": desc,
                    "cantidad": cant,
                    "precio_unitario": precio,
                    "subtotal": sub,
                    "impuesto": imp,
                    "total": tot,
                }
            )
            self._rows = []
            return

        if q.startswith("delete from ven_ventas_detalle where venta_id = %s"):
            (venta_id,) = params
            self._vdb.ven_ventas_detalle = [
                d for d in self._vdb.ven_ventas_detalle if d["venta_id"] != venta_id
            ]
            self._rows = []
            return

        if q.startswith("update ven_ventas set "):
            # Parse generic `UPDATE ven_ventas SET col1 = %s, col2 = %s WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL`
            set_part = q.split("update ven_ventas set ", 1)[1].split(" where ", 1)[0]
            cols = [c.split("=")[0].strip() for c in set_part.split(",")]
            vals = params[: len(cols)]
            empresa_id, venta_id = params[len(cols) :]
            for v in self._vdb.ven_ventas:
                if (
                    v["empresa_id"] == empresa_id
                    and v["id"] == venta_id
                    and v.get("deleted_at") is None
                ):
                    for col, val in zip(cols, vals):
                        v[col] = val
                    self.rowcount += 1
            self._rows = []
            return

        if "from ven_ventas where empresa_id = %s and id = %s and deleted_at is null" in q:
            empresa_id, venta_id = params
            self._rows = [
                dict(v)
                for v in self._vdb.ven_ventas
                if v["empresa_id"] == empresa_id
                and v["id"] == venta_id
                and v.get("deleted_at") is None
            ][:1]
            return

        if "from ven_ventas_detalle d left join articulos a" in q:
            (venta_id,) = params
            art_map = {a["id"]: a for a in self._vdb.articulos}
            rows = []
            for d in sorted(
                [x for x in self._vdb.ven_ventas_detalle if x["venta_id"] == venta_id],
                key=lambda x: x["id"],
            ):
                art = art_map.get(d["articulo_id"], {})
                rows.append(
                    {
                        **d,
                        "articulo_codigo": art.get("codigo"),
                        "articulo_nombre": art.get("nombre"),
                    }
                )
            self._rows = rows
            return

        if "from ven_ventas v left join sucursales s" in q and "where v.empresa_id = %s and v.id = %s" in q:
            empresa_id, venta_id = params
            v = next(
                (
                    x
                    for x in self._vdb.ven_ventas
                    if x["empresa_id"] == empresa_id
                    and x["id"] == venta_id
                    and x.get("deleted_at") is None
                ),
                None,
            )
            self._rows = [self._hydrate_venta(v)] if v else []
            return

        if "select count(*) as total from ven_ventas v left join tercero_maestro cli" in q:
            matched = self._filter_ventas(q, params)
            self._rows = [{"total": len(matched)}]
            return

        if "from ven_ventas v left join sucursales s" in q and "order by v.fecha_venta desc" in q:
            limit, offset = params[-2], params[-1]
            matched = self._filter_ventas(q, params[:-2])
            matched.sort(key=lambda x: (x["fecha_venta"], x["id"]), reverse=True)
            self._rows = [self._hydrate_venta(v) for v in matched[offset : offset + limit]]
            return

        # 9. Inventario hooks
        if "from articulos a join tipos_articulo ta" in q:
            empresa_id, art_ids = params
            id_set = set(art_ids)
            ta_map = {t["id"]: t["codigo"] for t in self._vdb.tipos_articulo}
            pr_map = {p["articulo_id"]: p["control_inventario"] for p in self._vdb.productos}
            self._rows = [
                {"id": a["id"]}
                for a in self._vdb.articulos
                if a["empresa_id"] == empresa_id
                and a.get("deleted_at") is None
                and a["id"] in id_set
                and ta_map.get(a["tipo_articulo_id"]) == "PRODUCTO"
                and pr_map.get(a["id"], True) is True
            ]
            return

        if "select count(*) as total from inv_documentos" in q:
            empresa_id, venta_id = params
            cnt = sum(
                1
                for d in self._vdb.inv_documentos
                if d["empresa_id"] == empresa_id
                and d["documento_origen_tipo"] == "VENTA"
                and d["documento_origen_id"] == venta_id
            )
            self._rows = [{"total": cnt}]
            return

        if "from inv_tipos_movimiento where codigo = 'salida_venta'" in q:
            self._rows = [
                {"id": t["id"]}
                for t in self._vdb.inv_tipos_movimiento
                if t["codigo"] == "SALIDA_VENTA" and t.get("activo", True)
            ][:1]
            return

        if q.startswith("insert into inv_documentos"):
            (
                empresa_id,
                sucursal_id,
                tipo_mov_id,
                consecutivo,
                fecha,
                tercero_id,
                motivo,
                obs,
                venta_id,
                usuario_id,
            ) = params
            doc_id = self._vdb.next_id("inv_documentos")
            self._vdb.inv_documentos.append(
                {
                    "id": doc_id,
                    "empresa_id": empresa_id,
                    "sucursal_id": sucursal_id,
                    "tipo_movimiento_id": tipo_mov_id,
                    "consecutivo": consecutivo,
                    "fecha": fecha,
                    "tercero_id": tercero_id,
                    "motivo": motivo,
                    "observaciones": obs,
                    "documento_origen_tipo": "VENTA",
                    "documento_origen_id": venta_id,
                    "usuario_id": usuario_id,
                    "estado": "APLICADO",
                }
            )
            self._rows = [{"id": doc_id}]
            return

        if "from inv_stock where empresa_id = %s and articulo_id = %s and ubicacion_id = %s" in q:
            empresa_id, art_id, ubic_id = params
            self._rows = [
                dict(s)
                for s in self._vdb.inv_stock
                if s["empresa_id"] == empresa_id
                and s["articulo_id"] == art_id
                and s["ubicacion_id"] == ubic_id
            ][:1]
            return

        if q.startswith("update inv_stock set cantidad"):
            cant, updated_at, stock_id = params
            for s in self._vdb.inv_stock:
                if s["id"] == stock_id:
                    s["cantidad"] = cant
                    s["updated_at"] = updated_at
            self._rows = []
            return

        if q.startswith("insert into inv_movimientos_detalle"):
            doc_id, art_id, ubic_id, cant, costo = params
            mid = self._vdb.next_id("inv_movimientos_detalle")
            self._vdb.inv_movimientos_detalle.append(
                {
                    "id": mid,
                    "documento_id": doc_id,
                    "articulo_id": art_id,
                    "ubicacion_origen_id": ubic_id,
                    "ubicacion_destino_id": None,
                    "cantidad": cant,
                    "costo_unitario": costo,
                }
            )
            self._rows = []
            return

        # 10. Entregas
        if q.startswith("insert into ven_entregas"):
            eid = self._vdb.next_id("ven_entregas")
            if len(params) == 7:
                emp_id, venta_id, suc_id, est, tipo, resp_id, obs = params
                row = {
                    "id": eid,
                    "empresa_id": emp_id,
                    "venta_id": venta_id,
                    "sucursal_id": suc_id,
                    "estado_entrega": est,
                    "tipo_entrega": tipo,
                    "direccion_entrega": None,
                    "receptor_nombre": None,
                    "receptor_telefono": None,
                    "transportadora": None,
                    "numero_guia": None,
                    "fecha_estimada_entrega": None,
                    "fecha_entrega_real": None,
                    "usuario_responsable_id": resp_id,
                    "observaciones": obs,
                    "created_at": now,
                    "updated_at": now,
                    "deleted_at": None,
                }
            else:
                (
                    emp_id,
                    venta_id,
                    suc_id,
                    est,
                    tipo,
                    dir_e,
                    rec_nom,
                    rec_tel,
                    transp,
                    guia,
                    f_est,
                    resp_id,
                    obs,
                ) = params
                row = {
                    "id": eid,
                    "empresa_id": emp_id,
                    "venta_id": venta_id,
                    "sucursal_id": suc_id,
                    "estado_entrega": est,
                    "tipo_entrega": tipo,
                    "direccion_entrega": dir_e,
                    "receptor_nombre": rec_nom,
                    "receptor_telefono": rec_tel,
                    "transportadora": transp,
                    "numero_guia": guia,
                    "fecha_estimada_entrega": f_est,
                    "fecha_entrega_real": None,
                    "usuario_responsable_id": resp_id,
                    "observaciones": obs,
                    "created_at": now,
                    "updated_at": now,
                    "deleted_at": None,
                }
            self._vdb.ven_entregas.append(row)
            self._rows = [{"id": eid}]
            return

        if q.startswith("insert into ven_entrega_historial"):
            hid = self._vdb.next_id("ven_entrega_historial")
            if len(params) == 5:
                emp_id, ent_id, est_nuevo, obs, uid = params
                est_ant = None
            else:
                emp_id, ent_id, est_ant, est_nuevo, obs, uid = params
            self._vdb.ven_entrega_historial.append(
                {
                    "id": hid,
                    "empresa_id": emp_id,
                    "entrega_id": ent_id,
                    "estado_anterior": est_ant,
                    "estado_nuevo": est_nuevo,
                    "observaciones": obs,
                    "usuario_id": uid,
                    "created_at": now,
                }
            )
            self._rows = []
            return

        if q.startswith("update ven_entregas set "):
            set_part = q.split("update ven_entregas set ", 1)[1].split(" where ", 1)[0]
            cols = [c.split("=")[0].strip() for c in set_part.split(",")]
            vals = params[: len(cols)]
            empresa_id, entrega_id = params[len(cols) :]
            for e in self._vdb.ven_entregas:
                if (
                    e["empresa_id"] == empresa_id
                    and e["id"] == entrega_id
                    and e.get("deleted_at") is None
                ):
                    for col, val in zip(cols, vals):
                        e[col] = val
                    self.rowcount += 1
            self._rows = []
            return

        if "select id, estado_entrega, sucursal_id from ven_entregas" in q:
            empresa_id, entrega_id = params
            self._rows = [
                {
                    "id": e["id"],
                    "estado_entrega": e["estado_entrega"],
                    "sucursal_id": e["sucursal_id"],
                }
                for e in self._vdb.ven_entregas
                if e["empresa_id"] == empresa_id
                and e["id"] == entrega_id
                and e.get("deleted_at") is None
            ][:1]
            return

        if "select e.estado_entrega, count(*) as total from ven_entregas e" in q:
            matched = self._filter_entregas(q, params)
            counts: dict[str, int] = {}
            for e in matched:
                counts[e["estado_entrega"]] = counts.get(e["estado_entrega"], 0) + 1
            self._rows = [{"estado_entrega": k, "total": v} for k, v in counts.items()]
            return

        if "select count(*) as total from ven_entregas e" in q:
            matched = self._filter_entregas(q, params)
            self._rows = [{"total": len(matched)}]
            return

        if "from ven_entregas e left join ven_ventas v" in q and "where e.empresa_id = %s and e.id = %s" in q:
            empresa_id, entrega_id = params
            e = next(
                (
                    x
                    for x in self._vdb.ven_entregas
                    if x["empresa_id"] == empresa_id
                    and x["id"] == entrega_id
                    and x.get("deleted_at") is None
                ),
                None,
            )
            self._rows = [self._hydrate_entrega(e)] if e else []
            return

        if "from ven_entregas e join ven_ventas v" in q and "order by e.updated_at desc" in q:
            limit, offset = params[-2], params[-1]
            matched = self._filter_entregas(q, params[:-2])
            matched.sort(key=lambda x: (x["updated_at"], x["id"]), reverse=True)
            self._rows = [self._hydrate_entrega(e) for e in matched[offset : offset + limit]]
            return

        if "from ven_entrega_historial h left join usuarios u" in q:
            (entrega_id,) = params
            u_map = {u["id"]: u for u in self._vdb.usuarios}
            hist = [h for h in self._vdb.ven_entrega_historial if h["entrega_id"] == entrega_id]
            hist.sort(key=lambda h: (h["created_at"], h["id"]), reverse=True)
            self._rows = [
                {
                    **h,
                    "usuario_nombres": u_map.get(h["usuario_id"], {}).get("nombres"),
                    "usuario_apellidos": u_map.get(h["usuario_id"], {}).get("apellidos"),
                }
                for h in hist
            ]
            return

        # 11. Lealtad
        if "select id, pais_id, tipo_identificacion, numero_identificacion from tercero_maestro" in q:
            cliente_id, empresa_id = params
            self._rows = [
                dict(t)
                for t in self._vdb.tercero_maestro
                if t["id"] == cliente_id
                and t["empresa_id"] == empresa_id
                and t.get("deleted_at") is None
            ][:1]
            return

        if "select id from paises order by case when iso_alpha_2 = 'co'" in q:
            ps = sorted(
                self._vdb.paises,
                key=lambda p: (0 if p["iso_alpha_2"] == "CO" else 1, p["id"]),
            )
            self._rows = [{"id": ps[0]["id"]}] if ps else []
            return

        if "from lealtad_miembros where pais_id = %s" in q:
            pais_id, tipo_id, num_id = params
            self._rows = [
                {"id": m["id"]}
                for m in self._vdb.lealtad_miembros
                if m["pais_id"] == pais_id
                and m["tipo_identificacion"].strip().upper() == tipo_id
                and m["numero_identificacion"].strip().lower() == num_id
            ][:1]
            return

        if "from lealtad_cuentas lc join lealtad_programa_empresas lpe" in q:
            empresa_id, miembro_id = params
            need_redimir = "lpe.permite_redimir = true" in q
            need_acumular = "lpe.permite_acumular = true" in q
            progs = {
                p["id"]: p
                for p in self._vdb.lealtad_programas
                if p["estado"] == "ACTIVO" and p.get("deleted_at") is None
            }
            lpes = {
                lpe["programa_id"]: lpe
                for lpe in self._vdb.lealtad_programa_empresas
                if lpe["empresa_id"] == empresa_id
                and lpe.get("activo", True)
                and (not need_redimir or lpe.get("permite_redimir"))
                and (not need_acumular or lpe.get("permite_acumular"))
            }
            matches = []
            for c in self._vdb.lealtad_cuentas:
                if c["miembro_id"] == miembro_id and c["estado"] == "ACTIVA":
                    pid = c["programa_id"]
                    if pid in progs and pid in lpes:
                        p = progs[pid]
                        lpe = lpes[pid]
                        matches.append(
                            (
                                (not lpe.get("es_programa_principal", False), not p.get("es_sistema", False), c["id"]),
                                {
                                    "id": c["id"],
                                    "programa_id": pid,
                                    "saldo_puntos": c["saldo_puntos"],
                                    "valor_punto_redencion": p["valor_punto_redencion"],
                                    "moneda_referencia_id": p["moneda_referencia_id"],
                                    "dias_vencimiento": p.get("dias_vencimiento"),
                                },
                            )
                        )
            matches.sort(key=lambda x: x[0])
            self._rows = [matches[0][1]] if matches else []
            return

        if "from lealtad_reglas where programa_id = %s" in q:
            prog_id, empresa_id = params
            regs = [
                r
                for r in self._vdb.lealtad_reglas
                if r["programa_id"] == prog_id
                and r.get("activo", True)
                and r.get("deleted_at") is None
                and (r.get("empresa_id") is None or r["empresa_id"] == empresa_id)
            ]
            regs.sort(key=lambda r: (r.get("prioridad", 100), r["id"]))
            self._rows = regs
            return

        if q.startswith("update lealtad_cuentas set saldo_puntos"):
            saldo, updated_at, cuenta_id = params
            for c in self._vdb.lealtad_cuentas:
                if c["id"] == cuenta_id:
                    c["saldo_puntos"] = saldo
                    c["updated_at"] = updated_at
            self._rows = []
            return

        if q.startswith("insert into lealtad_transacciones"):
            tx_id = self._vdb.next_id("lealtad_transacciones")
            if "'redencion'" in q:
                cid, pid, eid, sid, vid, pts, saldo, obs, uid, cat = params
                tipo = "REDENCION"
                regla_id = None
            elif "'acumulacion'" in q:
                cid, pid, eid, sid, vid, regla_id, pts, saldo, _fv, obs, uid, cat = params
                tipo = "ACUMULACION"
            else:
                cid, pid, eid, sid, vid, pts, saldo, obs, uid, cat = params
                tipo = "REVERSO"
                regla_id = None
            self._vdb.lealtad_transacciones.append(
                {
                    "id": tx_id,
                    "cuenta_id": cid,
                    "programa_id": pid,
                    "empresa_id": eid,
                    "sucursal_id": sid,
                    "venta_id": vid,
                    "regla_id": regla_id,
                    "tipo_transaccion": tipo,
                    "puntos": pts,
                    "saldo_posterior": saldo,
                    "observaciones": obs,
                    "created_by": uid,
                    "created_at": cat,
                }
            )
            self._rows = [{"id": tx_id}]
            return

        if q.startswith("insert into lealtad_redenciones"):
            cid, tx_id, eid, sid, vid, pts, monto, mon_id, obs, uid, cat = params
            rid = self._vdb.next_id("lealtad_redenciones")
            self._vdb.lealtad_redenciones.append(
                {
                    "id": rid,
                    "cuenta_id": cid,
                    "transaccion_id": tx_id,
                    "empresa_id": eid,
                    "sucursal_id": sid,
                    "venta_id": vid,
                    "puntos_redimidos": pts,
                    "monto_descontado": monto,
                    "moneda_id": mon_id,
                    "estado": "APLICADA",
                    "observaciones": obs,
                    "created_by": uid,
                    "created_at": cat,
                }
            )
            self._rows = []
            return

        if "select count(*) as total from lealtad_transacciones where venta_id = %s and tipo_transaccion = 'reverso'" in q:
            (venta_id,) = params
            cnt = sum(
                1
                for t in self._vdb.lealtad_transacciones
                if t["venta_id"] == venta_id and t["tipo_transaccion"] == "REVERSO"
            )
            self._rows = [{"total": cnt}]
            return

        if "from lealtad_transacciones where venta_id = %s and tipo_transaccion in" in q:
            (venta_id,) = params
            self._rows = sorted(
                [
                    dict(t)
                    for t in self._vdb.lealtad_transacciones
                    if t["venta_id"] == venta_id
                    and t["tipo_transaccion"] in ("ACUMULACION", "REDENCION")
                ],
                key=lambda t: t["id"],
            )
            return

        if q.startswith("update lealtad_redenciones set estado = 'anulada'"):
            (venta_id,) = params
            for r in self._vdb.lealtad_redenciones:
                if r["venta_id"] == venta_id and r["estado"] == "APLICADA":
                    r["estado"] = "ANULADA"
            self._rows = []
            return

        if "select id, saldo_puntos from lealtad_cuentas where id = %s" in q:
            (cuenta_id,) = params
            self._rows = [
                {"id": c["id"], "saldo_puntos": c["saldo_puntos"]}
                for c in self._vdb.lealtad_cuentas
                if c["id"] == cuenta_id
            ][:1]
            return

        # Fallback a consultas de autenticación en FakeDB base
        super().execute(sql, params)

    def _hydrate_venta(self, v: dict[str, Any]) -> dict[str, Any]:
        suc = next((s for s in self._vdb.sucursales if s["id"] == v["sucursal_id"]), {})
        ub = next((u for u in self._vdb.inv_ubicaciones if u["id"] == v["ubicacion_id"]), {})
        cli = next((c for c in self._vdb.tercero_maestro if c["id"] == v["cliente_id"]), {})
        mon = next((m for m in self._vdb.monedas if m["id"] == v.get("moneda_id")), {})
        mp = next((m for m in self._vdb.metodos_pago if m["id"] == v.get("metodo_pago_id")), {})
        usr = next((u for u in self._vdb.usuarios if u["id"] == v["usuario_id"]), {})
        return {
            **v,
            "sucursal_nombre": suc.get("nombre"),
            "ubicacion_nombre": ub.get("nombre"),
            "cliente_nombre": cli.get("razon_social"),
            "cliente_tipo_id": cli.get("tipo_identificacion"),
            "cliente_num_id": cli.get("numero_identificacion"),
            "moneda_codigo": mon.get("codigo_iso"),
            "metodo_pago_nombre": mp.get("nombre"),
            "usuario_nombres": usr.get("nombres"),
            "usuario_apellidos": usr.get("apellidos"),
        }

    def _hydrate_entrega(self, e: dict[str, Any]) -> dict[str, Any]:
        suc = next((s for s in self._vdb.sucursales if s["id"] == e["sucursal_id"]), {})
        usr = next(
            (u for u in self._vdb.usuarios if u["id"] == e.get("usuario_responsable_id")), {}
        )
        v = next((x for x in self._vdb.ven_ventas if x["id"] == e["venta_id"]), {})
        cli = next((c for c in self._vdb.tercero_maestro if c["id"] == v.get("cliente_id")), {})
        return {
            **e,
            "sucursal_nombre": suc.get("nombre"),
            "resp_nombres": usr.get("nombres"),
            "resp_apellidos": usr.get("apellidos"),
            "venta_consecutivo": v.get("consecutivo"),
            "venta_fecha": v.get("fecha_venta"),
            "venta_total": v.get("total"),
            "venta_estado": v.get("estado"),
            "cliente_id": v.get("cliente_id"),
            "cliente_nombre": cli.get("razon_social"),
            "cliente_tipo_id": cli.get("tipo_identificacion"),
            "cliente_num_id": cli.get("numero_identificacion"),
        }

    def _filter_ventas(self, q: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        idx = 0
        empresa_id = params[idx]
        idx += 1
        items = [
            v
            for v in self._vdb.ven_ventas
            if v["empresa_id"] == empresa_id and v.get("deleted_at") is None
        ]
        if "v.sucursal_id = %s" in q:
            sid = params[idx]
            idx += 1
            items = [v for v in items if v["sucursal_id"] == sid]
        if "v.sucursal_id = any(%s)" in q:
            scope = set(params[idx])
            idx += 1
            items = [v for v in items if v["sucursal_id"] in scope]
        if "v.ubicacion_id = %s" in q:
            uid = params[idx]
            idx += 1
            items = [v for v in items if v["ubicacion_id"] == uid]
        if "v.cliente_id = %s" in q:
            cid = params[idx]
            idx += 1
            items = [v for v in items if v["cliente_id"] == cid]
        if "v.estado = %s" in q:
            est = params[idx]
            idx += 1
            items = [v for v in items if v["estado"] == est]
        if "v.fecha_venta >= %s" in q:
            fd = params[idx]
            idx += 1
            items = [v for v in items if v["fecha_venta"] >= fd]
        if "v.fecha_venta < %s" in q:
            fh = params[idx]
            idx += 1
            items = [v for v in items if v["fecha_venta"] < fh]
        if "v.consecutivo ilike %s" in q:
            term = str(params[idx]).strip("%").lower()
            idx += 4
            cli_map = {c["id"]: c for c in self._vdb.tercero_maestro}
            items = [
                v
                for v in items
                if term in v["consecutivo"].lower()
                or term in (v.get("observaciones") or "").lower()
                or term in cli_map.get(v["cliente_id"], {}).get("razon_social", "").lower()
                or term in cli_map.get(v["cliente_id"], {}).get("numero_identificacion", "").lower()
            ]
        return items

    def _filter_entregas(self, q: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        idx = 0
        empresa_id = params[idx]
        idx += 1
        ventas_map = {
            v["id"]: v for v in self._vdb.ven_ventas if v.get("deleted_at") is None
        }
        items = [
            e
            for e in self._vdb.ven_entregas
            if e["empresa_id"] == empresa_id
            and e.get("deleted_at") is None
            and e["venta_id"] in ventas_map
        ]
        if "e.sucursal_id = any(%s)" in q:
            scope = set(params[idx])
            idx += 1
            items = [e for e in items if e["sucursal_id"] in scope]
        if "e.sucursal_id = %s" in q:
            sid = params[idx]
            idx += 1
            items = [e for e in items if e["sucursal_id"] == sid]
        if "e.estado_entrega = %s" in q:
            est = params[idx]
            idx += 1
            items = [e for e in items if e["estado_entrega"] == est]
        if "e.tipo_entrega = %s" in q:
            tipo = params[idx]
            idx += 1
            items = [e for e in items if e["tipo_entrega"] == tipo]
        if "e.venta_id = %s" in q:
            vid = params[idx]
            idx += 1
            items = [e for e in items if e["venta_id"] == vid]
        if "v.consecutivo ilike %s" in q:
            term = str(params[idx]).strip("%").lower()
            idx += 6
            cli_map = {c["id"]: c for c in self._vdb.tercero_maestro}
            filtered = []
            for e in items:
                v = ventas_map[e["venta_id"]]
                cli = cli_map.get(v["cliente_id"], {})
                haystack = " ".join(
                    [
                        v["consecutivo"],
                        cli.get("razon_social", ""),
                        cli.get("numero_identificacion", ""),
                        e.get("numero_guia") or "",
                        e.get("transportadora") or "",
                        e.get("receptor_nombre") or "",
                    ]
                ).lower()
                if term in haystack:
                    filtered.append(e)
            items = filtered
        return items


def build_ventas_db() -> FakeVentasDB:
    """Construye un dataset completo listo para pruebas de Ventas, Inventario, Lealtad y Entregas."""
    base = build_sample_db()
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return FakeVentasDB(
        empresas=base.empresas,
        sucursales=base.sucursales,
        usuarios=base.usuarios,
        roles_sistema=base.roles_sistema,
        usuario_roles=base.usuario_roles,
        usuario_sucursales=base.usuario_sucursales,
        modulos=base.modulos,
        modulo_empresa=base.modulo_empresa,
        paises=[{"id": 1, "iso_alpha_2": "CO", "nombre": "Colombia"}],
        monedas=[{"id": 1, "codigo_iso": "COP", "nombre_moneda": "Peso Colombiano", "simbolo": "$"}],
        roles_tercero=[
            {"id": 1, "codigo": "CLIENTE"},
            {"id": 2, "codigo": "PROVEEDOR"},
        ],
        tercero_maestro=[
            {
                "id": 500,
                "empresa_id": 1,
                "pais_id": 1,
                "tipo_identificacion": "CC",
                "numero_identificacion": "1010101010",
                "razon_social": "María Cliente VIP",
                "naturaleza_juridica": "NATURAL",
                "activo": True,
                "deleted_at": None,
            },
            {
                "id": 501,
                "empresa_id": 1,
                "pais_id": 1,
                "tipo_identificacion": "NIT",
                "numero_identificacion": "800111222",
                "razon_social": "Proveedor Solo",
                "naturaleza_juridica": "JURIDICA",
                "activo": True,
                "deleted_at": None,
            },
        ],
        tercero_empresa_roles=[
            {"tercero_id": 500, "rol_id": 1},
            {"tercero_id": 501, "rol_id": 2},
        ],
        metodos_pago=[
            {
                "id": 1,
                "empresa_id": 1,
                "nombre": "Efectivo",
                "descripcion": "Pago en efectivo",
                "es_defecto": True,
                "activo": True,
                "created_at": now,
                "updated_at": now,
                "deleted_at": None,
            },
            {
                "id": 2,
                "empresa_id": 1,
                "nombre": "Tarjeta Crédito",
                "descripcion": "Datáfono",
                "es_defecto": False,
                "activo": True,
                "created_at": now,
                "updated_at": now,
                "deleted_at": None,
            },
        ],
        grupos_impuesto=[
            {"id": 1, "empresa_id": 1, "nombre": "IVA 19%", "tarifa": 19.0},
            {"id": 2, "empresa_id": 1, "nombre": "Excluido 0%", "tarifa": 0.0},
        ],
        tipos_articulo=[
            {"id": 1, "codigo": "PRODUCTO"},
            {"id": 2, "codigo": "SERVICIO"},
        ],
        articulos=[
            {
                "id": 1,
                "empresa_id": 1,
                "tipo_articulo_id": 1,
                "grupo_impuesto_id": 1,
                "codigo": "PROD-001",
                "nombre": "Laptop Pro",
                "deleted_at": None,
            },
            {
                "id": 2,
                "empresa_id": 1,
                "tipo_articulo_id": 2,
                "grupo_impuesto_id": 2,
                "codigo": "SERV-001",
                "nombre": "Soporte Técnico",
                "deleted_at": None,
            },
        ],
        productos=[
            {"articulo_id": 1, "control_inventario": True},
        ],
        tipos_documento=[
            {"id": 1, "codigo": "VENTA", "prefijo_defecto": "VEN", "activo": True},
            {"id": 2, "codigo": "INVENTARIO", "prefijo_defecto": "INV", "activo": True},
        ],
        secuencias_documento=[],
        inv_ubicaciones=[
            {
                "id": 100,
                "empresa_id": 1,
                "sucursal_id": 10,
                "codigo": "BOD-10",
                "nombre": "Bodega Norte",
                "activo": True,
                "deleted_at": None,
            },
            {
                "id": 101,
                "empresa_id": 1,
                "sucursal_id": 11,
                "codigo": "BOD-11",
                "nombre": "Bodega Sur",
                "activo": True,
                "deleted_at": None,
            },
        ],
        inv_tipos_movimiento=[
            {"id": 8, "codigo": "SALIDA_VENTA", "naturaleza": "SALIDA", "activo": True},
        ],
        inv_stock=[
            {
                "id": 1,
                "empresa_id": 1,
                "articulo_id": 1,
                "ubicacion_id": 100,
                "cantidad": 10.0,
                "costo_promedio": 500.0,
                "updated_at": now,
            },
            {
                "id": 2,
                "empresa_id": 1,
                "articulo_id": 1,
                "ubicacion_id": 101,
                "cantidad": 5.0,
                "costo_promedio": 500.0,
                "updated_at": now,
            },
        ],
        lealtad_programas=[
            {
                "id": 1,
                "codigo": "TESSERAK",
                "nombre": "Lealtad Tesserak",
                "valor_punto_redencion": 10.0,
                "moneda_referencia_id": 1,
                "dias_vencimiento": 365,
                "es_sistema": True,
                "estado": "ACTIVO",
                "deleted_at": None,
            }
        ],
        lealtad_programa_empresas=[
            {
                "programa_id": 1,
                "empresa_id": 1,
                "es_programa_principal": True,
                "permite_acumular": True,
                "permite_redimir": True,
                "activo": True,
            }
        ],
        lealtad_reglas=[
            {
                "id": 1,
                "programa_id": 1,
                "empresa_id": None,
                "tipo_regla": "POR_MONTO",
                "monto_base": 1000.0,
                "puntos_por_monto": 1.0,
                "compra_minima": 0.0,
                "fecha_inicio": datetime(2025, 1, 1, tzinfo=timezone.utc),
                "fecha_fin": None,
                "prioridad": 1,
                "activo": True,
                "deleted_at": None,
            }
        ],
        lealtad_miembros=[
            {
                "id": 1,
                "pais_id": 1,
                "tipo_identificacion": "CC",
                "numero_identificacion": "1010101010",
            }
        ],
        lealtad_cuentas=[
            {
                "id": 1,
                "miembro_id": 1,
                "programa_id": 1,
                "saldo_puntos": 200,
                "estado": "ACTIVA",
                "updated_at": now,
            }
        ],
    )
