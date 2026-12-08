"""Servicio del módulo de Ventas y Entregas con paridad respecto a backend/internal/ventas."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from psycopg import errors as pg_errors

from tesserak_mcp.auth.service import DatabaseProvider
from tesserak_mcp.errors import (
    ERR_ARTICULOS_INVALIDOS,
    ERR_CLIENTE_INVALIDO,
    ERR_CONSECUTIVO_DUPLICADO,
    ERR_ENTREGA_NO_ENCONTRADA,
    ERR_FECHAS_INVALIDAS,
    ERR_METODO_PAGO_INVALIDO,
    ERR_REFERENCIA_INVALIDA,
    ERR_UBICACION_REQUERIDA,
    ERR_VENTA_NO_ENCONTRADA,
    AppError,
    err_validacion,
)
from tesserak_mcp.ventas.hooks import (
    TIPO_DOC_VENTA,
    acumular_por_venta_tx,
    asegurar_consumidor_final_tx,
    asegurar_metodo_pago_efectivo_tx,
    crear_entrega_inicial_tx,
    generar_consecutivo_tx,
    redimir_por_venta_tx,
    registrar_salida_venta_tx,
    revertir_por_venta_tx,
)
from tesserak_mcp.ventas.models import (
    DEFAULT_PAGE_SIZE,
    ENTREGA_ENTREGADO,
    ENTREGA_PENDIENTE,
    ESTADO_ANULADA,
    ESTADO_PAGADA,
    ESTADO_REGISTRADA,
    ESTADOS_ENTREGA,
    ESTADOS_VENTA,
    MAX_PAGE_SIZE,
    TIPO_ENTREGA_RETIRO_TIENDA,
    TIPOS_ENTREGA,
    ActualizarEntregaRequest,
    ActualizarVentaRequest,
    CambiarEstadoEntregaRequest,
    CrearEntregaRequest,
    CrearVentaRequest,
    ListarEntregasQuery,
    ListarVentasQuery,
    build_detalles_calculados,
    escape_like,
    format_iso,
    parse_timestamp,
    parse_timestamp_opt,
    round4,
    to_float,
    trim_opt,
    validate_detalles_input,
)


class VentasService:
    """Operaciones CRUD de ventas, entregas y consultas auxiliares acotadas por empresa y sucursal."""

    def __init__(self, db: DatabaseProvider) -> None:
        self._db = db

    # =====================================================================
    # VENTAS
    # =====================================================================

    def crear(
        self,
        empresa_id: int,
        sucursal_default_id: int,
        usuario_id: int,
        req: CrearVentaRequest,
    ) -> dict[str, Any]:
        """Crea una venta con IVA automático, salida de inventario, entrega inicial y lealtad."""
        fecha_venta = parse_timestamp(req.fecha_venta)
        fecha_vencimiento = parse_timestamp_opt(req.fecha_vencimiento)
        if fecha_vencimiento is not None and fecha_vencimiento < fecha_venta:
            raise ERR_FECHAS_INVALIDAS

        validate_detalles_input(req.detalles)

        if req.consecutivo and len(req.consecutivo.strip()) > 50:
            raise err_validacion("consecutivo no puede superar 50 caracteres")
        if req.observaciones is not None and len(req.observaciones) > 5000:
            raise err_validacion("observaciones no puede superar 5000 caracteres")
        if req.puntos_redimir is not None and req.puntos_redimir < 0:
            raise err_validacion("puntos_redimir debe ser mayor o igual a 0")

        estado = ESTADO_REGISTRADA
        if req.estado is not None:
            estado_clean = req.estado.strip().upper()
            if estado_clean not in ESTADOS_VENTA:
                raise err_validacion(
                    f"estado inválido: {req.estado!r}. Valores permitidos: {sorted(ESTADOS_VENTA)}"
                )
            estado = estado_clean

        sucursal_id = req.sucursal_id if req.sucursal_id is not None else sucursal_default_id
        if sucursal_id <= 0:
            raise err_validacion("sucursal_id debe ser un entero positivo")

        articulo_ids = list(dict.fromkeys(d.articulo_id for d in req.detalles))

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    if not self._articulos_belong_to_empresa(cur, empresa_id, articulo_ids):
                        raise ERR_ARTICULOS_INVALIDOS

                    tarifas = self._get_tarifas_impuesto_articulos(cur, empresa_id, articulo_ids)
                    detalles, subtotal, total_iva, total = build_detalles_calculados(
                        req.detalles, tarifas
                    )

                    # Cliente: especificado o Consumidor Final por defecto
                    if req.cliente_id is not None:
                        if req.cliente_id <= 0 or not self._cliente_belongs_to_empresa(
                            cur, empresa_id, req.cliente_id
                        ):
                            raise ERR_CLIENTE_INVALIDO
                        cliente_id = req.cliente_id
                    else:
                        cliente_id = asegurar_consumidor_final_tx(cur, empresa_id)

                    # Ubicación para descontar inventario
                    if req.ubicacion_id is not None:
                        if req.ubicacion_id <= 0:
                            raise ERR_REFERENCIA_INVALIDA
                        ubicacion_id = req.ubicacion_id
                    else:
                        ubicacion_id = self._resolve_ubicacion_default(cur, empresa_id, sucursal_id)

                    # Método de pago: validado o "Efectivo" por defecto
                    if req.metodo_pago_id is not None:
                        if req.metodo_pago_id <= 0 or not self._metodo_pago_belongs_to_empresa(
                            cur, empresa_id, req.metodo_pago_id
                        ):
                            raise ERR_METODO_PAGO_INVALIDO
                        metodo_pago_id = req.metodo_pago_id
                    else:
                        metodo_pago_id = asegurar_metodo_pago_efectivo_tx(cur, empresa_id)

                    consecutivo = req.consecutivo.strip()
                    if not consecutivo:
                        consecutivo = generar_consecutivo_tx(
                            cur, empresa_id, TIPO_DOC_VENTA, fecha_venta
                        )

                    observaciones = trim_opt(req.observaciones)
                    cur.execute(
                        """
                        INSERT INTO ven_ventas (
                            empresa_id, sucursal_id, ubicacion_id, cliente_id, consecutivo,
                            moneda_id, metodo_pago_id, estado, fecha_venta, fecha_vencimiento,
                            subtotal, total_iva, puntos_redimidos, descuento_lealtad, total,
                            observaciones, usuario_id
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 0, 0, %s, %s, %s)
                        RETURNING id
                        """,
                        (
                            empresa_id,
                            sucursal_id,
                            ubicacion_id,
                            cliente_id,
                            consecutivo,
                            req.moneda_id,
                            metodo_pago_id,
                            estado,
                            fecha_venta,
                            fecha_vencimiento,
                            subtotal,
                            total_iva,
                            total,
                            observaciones,
                            usuario_id,
                        ),
                    )
                    venta_id = int(cur.fetchone()["id"])

                    for det in detalles:
                        cur.execute(
                            """
                            INSERT INTO ven_ventas_detalle (
                                venta_id, articulo_id, descripcion, cantidad,
                                precio_unitario, subtotal, impuesto, total
                            )
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            (
                                venta_id,
                                det["articulo_id"],
                                det["descripcion"],
                                det["cantidad"],
                                det["precio_unitario"],
                                det["subtotal"],
                                det["impuesto"],
                                det["total"],
                            ),
                        )

                    # Entrega inicial automática (salvo estado ANULADA)
                    crear_entrega_inicial_tx(
                        cur,
                        empresa_id=empresa_id,
                        venta_id=venta_id,
                        sucursal_id=sucursal_id,
                        estado_venta=estado,
                        usuario_id=usuario_id,
                    )

                    # Salida de inventario + redención/acumulación de lealtad
                    if estado in (ESTADO_REGISTRADA, ESTADO_PAGADA):
                        registrar_salida_venta_tx(
                            cur,
                            empresa_id=empresa_id,
                            sucursal_id=sucursal_id,
                            ubicacion_id=ubicacion_id,
                            cliente_id=cliente_id,
                            usuario_id=usuario_id,
                            venta_id=venta_id,
                            consecutivo=consecutivo,
                            fecha=fecha_venta,
                            observaciones=observaciones,
                            detalles=detalles,
                        )

                        total_neto = total
                        if req.puntos_redimir is not None and req.puntos_redimir > 0:
                            descuento = redimir_por_venta_tx(
                                cur,
                                empresa_id=empresa_id,
                                sucursal_id=sucursal_id,
                                cliente_id=cliente_id,
                                usuario_id=usuario_id,
                                venta_id=venta_id,
                                consecutivo=consecutivo,
                                puntos_redimir=req.puntos_redimir,
                                total_antes_desc=total,
                            )
                            total_neto = round4(total - descuento)
                            cur.execute(
                                """
                                UPDATE ven_ventas
                                SET puntos_redimidos = %s,
                                    descuento_lealtad = %s,
                                    total = %s,
                                    updated_at = %s
                                WHERE empresa_id = %s AND id = %s
                                """,
                                (
                                    req.puntos_redimir,
                                    descuento,
                                    total_neto,
                                    datetime.now(timezone.utc),
                                    empresa_id,
                                    venta_id,
                                ),
                            )

                        acumular_por_venta_tx(
                            cur,
                            empresa_id=empresa_id,
                            sucursal_id=sucursal_id,
                            cliente_id=cliente_id,
                            usuario_id=usuario_id,
                            venta_id=venta_id,
                            consecutivo=consecutivo,
                            total_venta=total_neto,
                            fecha=fecha_venta,
                        )

                    result = self._find_venta_by_id_cur(cur, empresa_id, venta_id, include_detalles=True)
                conn.commit()
                return result
            except Exception as exc:
                conn.rollback()
                raise _map_db_error(exc) from exc

    def obtener(self, empresa_id: int, venta_id: int) -> dict[str, Any]:
        """Obtiene una venta por ID con todos sus ítems de detalle."""
        if venta_id <= 0:
            raise err_validacion("venta_id debe ser un entero positivo")
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                return self._find_venta_by_id_cur(cur, empresa_id, venta_id, include_detalles=True)

    def listar(self, empresa_id: int, q: ListarVentasQuery) -> dict[str, Any]:
        """Lista ventas con paginación y filtros, respetando el alcance de sucursales."""
        fecha_desde = parse_timestamp(q.fecha_desde) if q.fecha_desde.strip() else None
        fecha_hasta = parse_timestamp(q.fecha_hasta) if q.fecha_hasta.strip() else None
        if fecha_desde is not None and fecha_hasta is not None and fecha_hasta < fecha_desde:
            raise ERR_FECHAS_INVALIDAS

        estado_clean = q.estado.strip().upper() if q.estado else ""
        if estado_clean and estado_clean not in ESTADOS_VENTA:
            raise err_validacion(
                f"estado inválido: {q.estado!r}. Valores permitidos: {sorted(ESTADOS_VENTA)}"
            )

        page = max(1, q.page)
        page_size = DEFAULT_PAGE_SIZE if q.page_size < 1 else min(MAX_PAGE_SIZE, q.page_size)

        where_clauses = ["v.empresa_id = %s", "v.deleted_at IS NULL"]
        params: list[Any] = [empresa_id]

        if q.sucursal_id > 0:
            where_clauses.append("v.sucursal_id = %s")
            params.append(q.sucursal_id)
        if q.sucursal_ids_scope is not None:
            where_clauses.append("v.sucursal_id = ANY(%s)")
            params.append(list(q.sucursal_ids_scope))
        if q.ubicacion_id > 0:
            where_clauses.append("v.ubicacion_id = %s")
            params.append(q.ubicacion_id)
        if q.cliente_id > 0:
            where_clauses.append("v.cliente_id = %s")
            params.append(q.cliente_id)
        if estado_clean:
            where_clauses.append("v.estado = %s")
            params.append(estado_clean)
        if fecha_desde is not None:
            where_clauses.append("v.fecha_venta >= %s")
            params.append(fecha_desde)
        if fecha_hasta is not None:
            where_clauses.append("v.fecha_venta < %s")
            params.append(fecha_hasta + timedelta(days=1))
        if q.q.strip():
            like = f"%{escape_like(q.q.strip())}%"
            where_clauses.append(
                "(v.consecutivo ILIKE %s OR v.observaciones ILIKE %s "
                "OR cli.razon_social ILIKE %s OR cli.numero_identificacion ILIKE %s)"
            )
            params.extend([like, like, like, like])

        where_sql = " AND ".join(where_clauses)

        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT COUNT(*) AS total
                    FROM ven_ventas v
                    LEFT JOIN tercero_maestro cli ON cli.id = v.cliente_id
                    WHERE {where_sql}
                    """,
                    tuple(params),
                )
                total = int(cur.fetchone()["total"])

                offset = (page - 1) * page_size
                cur.execute(
                    f"""
                    SELECT v.id, v.empresa_id, v.sucursal_id, s.nombre AS sucursal_nombre,
                           v.ubicacion_id, u.nombre AS ubicacion_nombre,
                           v.cliente_id, cli.razon_social AS cliente_nombre,
                           cli.tipo_identificacion AS cliente_tipo_id,
                           cli.numero_identificacion AS cliente_num_id,
                           v.consecutivo, v.moneda_id, m.codigo_iso AS moneda_codigo,
                           v.metodo_pago_id, mp.nombre AS metodo_pago_nombre,
                           v.estado, v.fecha_venta, v.fecha_vencimiento,
                           v.subtotal, v.total_iva, v.puntos_redimidos,
                           v.descuento_lealtad, v.total, v.observaciones,
                           v.usuario_id, usr.nombres AS usuario_nombres,
                           usr.apellidos AS usuario_apellidos,
                           v.created_at, v.updated_at
                    FROM ven_ventas v
                    LEFT JOIN sucursales s ON s.id = v.sucursal_id
                    LEFT JOIN inv_ubicaciones u ON u.id = v.ubicacion_id
                    LEFT JOIN tercero_maestro cli ON cli.id = v.cliente_id
                    LEFT JOIN monedas m ON m.id = v.moneda_id
                    LEFT JOIN metodos_pago mp ON mp.id = v.metodo_pago_id
                    LEFT JOIN usuarios usr ON usr.id = v.usuario_id
                    WHERE {where_sql}
                    ORDER BY v.fecha_venta DESC, v.id DESC
                    LIMIT %s OFFSET %s
                    """,
                    tuple([*params, page_size, offset]),
                )
                rows = cur.fetchall()

        return {
            "data": [_format_venta_row(row, detalles=None) for row in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    def actualizar(
        self,
        empresa_id: int,
        venta_id: int,
        req: ActualizarVentaRequest,
    ) -> dict[str, Any]:
        """Actualiza una venta y dispara salida de inventario o reverso de lealtad según estado."""
        if venta_id <= 0:
            raise err_validacion("venta_id debe ser un entero positivo")

        parsed_fecha_venta = (
            parse_timestamp(req.fecha_venta) if req.fecha_venta is not None else None
        )
        parsed_fecha_venc = (
            parse_timestamp_opt(req.fecha_vencimiento)
            if not req.limpiar_fecha_vencimiento and req.fecha_vencimiento is not None
            else None
        )

        estado_clean: str | None = None
        if req.estado is not None:
            estado_clean = req.estado.strip().upper()
            if estado_clean not in ESTADOS_VENTA:
                raise err_validacion(
                    f"estado inválido: {req.estado!r}. Valores permitidos: {sorted(ESTADOS_VENTA)}"
                )

        if req.consecutivo is not None:
            c = req.consecutivo.strip()
            if not c or len(c) > 50:
                raise err_validacion("consecutivo debe tener entre 1 y 50 caracteres")
        if req.observaciones is not None and len(req.observaciones) > 5000:
            raise err_validacion("observaciones no puede superar 5000 caracteres")
        if req.detalles is not None:
            validate_detalles_input(req.detalles)

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    actual = self._find_venta_raw_cur(cur, empresa_id, venta_id)
                    eff_venta = actual["fecha_venta"]
                    eff_venc = actual["fecha_vencimiento"]

                    cambios: dict[str, Any] = {}
                    if req.sucursal_id is not None:
                        if req.sucursal_id <= 0:
                            raise err_validacion("sucursal_id debe ser un entero positivo")
                        cambios["sucursal_id"] = req.sucursal_id
                    if req.ubicacion_id is not None:
                        if req.ubicacion_id <= 0:
                            raise err_validacion("ubicacion_id debe ser un entero positivo")
                        cambios["ubicacion_id"] = req.ubicacion_id
                    if req.cliente_id is not None:
                        if req.cliente_id <= 0 or not self._cliente_belongs_to_empresa(
                            cur, empresa_id, req.cliente_id
                        ):
                            raise ERR_CLIENTE_INVALIDO
                        cambios["cliente_id"] = req.cliente_id
                    if req.consecutivo is not None:
                        cambios["consecutivo"] = req.consecutivo.strip()
                    if req.moneda_id is not None:
                        if req.moneda_id <= 0:
                            raise err_validacion("moneda_id debe ser un entero positivo")
                        cambios["moneda_id"] = req.moneda_id
                    if req.metodo_pago_id is not None:
                        if req.metodo_pago_id <= 0 or not self._metodo_pago_belongs_to_empresa(
                            cur, empresa_id, req.metodo_pago_id
                        ):
                            raise ERR_METODO_PAGO_INVALIDO
                        cambios["metodo_pago_id"] = req.metodo_pago_id
                    if estado_clean is not None:
                        cambios["estado"] = estado_clean
                    if parsed_fecha_venta is not None:
                        eff_venta = parsed_fecha_venta
                        cambios["fecha_venta"] = parsed_fecha_venta
                    if req.limpiar_fecha_vencimiento:
                        eff_venc = None
                        cambios["fecha_vencimiento"] = None
                    elif req.fecha_vencimiento is not None:
                        eff_venc = parsed_fecha_venc
                        cambios["fecha_vencimiento"] = parsed_fecha_venc

                    if eff_venc is not None and eff_venc < eff_venta:
                        raise ERR_FECHAS_INVALIDAS

                    if req.observaciones is not None:
                        cambios["observaciones"] = trim_opt(req.observaciones)

                    if req.detalles is not None:
                        art_ids = list(dict.fromkeys(d.articulo_id for d in req.detalles))
                        if not self._articulos_belong_to_empresa(cur, empresa_id, art_ids):
                            raise ERR_ARTICULOS_INVALIDOS
                        tarifas = self._get_tarifas_impuesto_articulos(cur, empresa_id, art_ids)
                        nuevos_detalles, subtotal, total_iva, total = build_detalles_calculados(
                            req.detalles, tarifas
                        )
                        cur.execute("DELETE FROM ven_ventas_detalle WHERE venta_id = %s", (venta_id,))
                        for det in nuevos_detalles:
                            cur.execute(
                                """
                                INSERT INTO ven_ventas_detalle (
                                    venta_id, articulo_id, descripcion, cantidad,
                                    precio_unitario, subtotal, impuesto, total
                                )
                                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                                """,
                                (
                                    venta_id,
                                    det["articulo_id"],
                                    det["descripcion"],
                                    det["cantidad"],
                                    det["precio_unitario"],
                                    det["subtotal"],
                                    det["impuesto"],
                                    det["total"],
                                ),
                            )
                        cambios["subtotal"] = subtotal
                        cambios["total_iva"] = total_iva
                        cambios["total"] = total

                    if cambios:
                        cambios["updated_at"] = datetime.now(timezone.utc)
                        set_sql = ", ".join(f"{col} = %s" for col in cambios)
                        cur.execute(
                            f"UPDATE ven_ventas SET {set_sql} "
                            "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL",
                            tuple([*cambios.values(), empresa_id, venta_id]),
                        )

                    actualizada = self._find_venta_raw_cur(cur, empresa_id, venta_id)
                    detalles_actuales = self._find_detalles_cur(cur, venta_id)

                    if actualizada["estado"] in (ESTADO_REGISTRADA, ESTADO_PAGADA):
                        registrar_salida_venta_tx(
                            cur,
                            empresa_id=empresa_id,
                            sucursal_id=int(actualizada["sucursal_id"]),
                            ubicacion_id=int(actualizada["ubicacion_id"]),
                            cliente_id=int(actualizada["cliente_id"]),
                            usuario_id=int(actualizada["usuario_id"]),
                            venta_id=venta_id,
                            consecutivo=str(actualizada["consecutivo"]),
                            fecha=actualizada["fecha_venta"],
                            observaciones=actualizada["observaciones"],
                            detalles=detalles_actuales,
                        )
                    elif actualizada["estado"] == ESTADO_ANULADA:
                        revertir_por_venta_tx(
                            cur,
                            empresa_id=empresa_id,
                            sucursal_id=int(actualizada["sucursal_id"]),
                            usuario_id=int(actualizada["usuario_id"]),
                            venta_id=venta_id,
                            consecutivo=str(actualizada["consecutivo"]),
                            motivo="anulación",
                        )

                    result = self._find_venta_by_id_cur(
                        cur, empresa_id, venta_id, include_detalles=True
                    )
                conn.commit()
                return result
            except Exception as exc:
                conn.rollback()
                raise _map_db_error(exc) from exc

    def eliminar(self, empresa_id: int, venta_id: int) -> None:
        """Elimina (soft delete) una venta y revierte de forma idempotente puntos de lealtad."""
        if venta_id <= 0:
            raise err_validacion("venta_id debe ser un entero positivo")
        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    v = self._find_venta_raw_cur(cur, empresa_id, venta_id)
                    revertir_por_venta_tx(
                        cur,
                        empresa_id=empresa_id,
                        sucursal_id=int(v["sucursal_id"]),
                        usuario_id=int(v["usuario_id"]),
                        venta_id=venta_id,
                        consecutivo=str(v["consecutivo"]),
                        motivo="eliminación",
                    )
                    now = datetime.now(timezone.utc)
                    cur.execute(
                        """
                        UPDATE ven_ventas
                        SET deleted_at = %s, updated_at = %s
                        WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
                        """,
                        (now, now, empresa_id, venta_id),
                    )
                    if cur.rowcount == 0:
                        raise ERR_VENTA_NO_ENCONTRADA
                conn.commit()
            except Exception as exc:
                conn.rollback()
                raise _map_db_error(exc) from exc

    # =====================================================================
    # ENTREGAS (ven_entregas + ven_entrega_historial)
    # =====================================================================

    def listar_entregas(self, empresa_id: int, q: ListarEntregasQuery) -> dict[str, Any]:
        """Lista entregas de ventas con resumen de conteo por estado."""
        estado_clean = q.estado_entrega.strip().upper() if q.estado_entrega else ""
        if estado_clean and estado_clean not in ESTADOS_ENTREGA:
            raise err_validacion(
                f"estado_entrega inválido: {q.estado_entrega!r}. "
                f"Valores permitidos: {sorted(ESTADOS_ENTREGA)}"
            )

        tipo_clean = q.tipo_entrega.strip().upper() if q.tipo_entrega else ""
        if tipo_clean and tipo_clean not in TIPOS_ENTREGA:
            raise err_validacion(
                f"tipo_entrega inválido: {q.tipo_entrega!r}. "
                f"Valores permitidos: {sorted(TIPOS_ENTREGA)}"
            )

        page = max(1, q.page)
        page_size = DEFAULT_PAGE_SIZE if q.page_size < 1 else min(MAX_PAGE_SIZE, q.page_size)

        base_where = [
            "e.empresa_id = %s",
            "e.deleted_at IS NULL",
            "v.deleted_at IS NULL",
        ]
        base_params: list[Any] = [empresa_id]
        if q.sucursal_ids_scope is not None:
            base_where.append("e.sucursal_id = ANY(%s)")
            base_params.append(list(q.sucursal_ids_scope))
        if q.sucursal_id > 0:
            base_where.append("e.sucursal_id = %s")
            base_params.append(q.sucursal_id)

        base_where_sql = " AND ".join(base_where)

        filt_where = list(base_where)
        filt_params = list(base_params)
        if estado_clean:
            filt_where.append("e.estado_entrega = %s")
            filt_params.append(estado_clean)
        if tipo_clean:
            filt_where.append("e.tipo_entrega = %s")
            filt_params.append(tipo_clean)
        if q.venta_id > 0:
            filt_where.append("e.venta_id = %s")
            filt_params.append(q.venta_id)
        if q.q.strip():
            like = f"%{escape_like(q.q.strip())}%"
            filt_where.append(
                "(v.consecutivo ILIKE %s OR cli.razon_social ILIKE %s "
                "OR cli.numero_identificacion ILIKE %s OR e.numero_guia ILIKE %s "
                "OR e.transportadora ILIKE %s OR e.receptor_nombre ILIKE %s)"
            )
            filt_params.extend([like, like, like, like, like, like])
        filt_where_sql = " AND ".join(filt_where)

        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT e.estado_entrega, COUNT(*) AS total
                    FROM ven_entregas e
                    JOIN ven_ventas v ON v.id = e.venta_id AND v.empresa_id = e.empresa_id
                    LEFT JOIN tercero_maestro cli ON cli.id = v.cliente_id
                    WHERE {base_where_sql}
                    GROUP BY e.estado_entrega
                    """,
                    tuple(base_params),
                )
                resumen = {str(r["estado_entrega"]): int(r["total"]) for r in cur.fetchall()}

                cur.execute(
                    f"""
                    SELECT COUNT(*) AS total
                    FROM ven_entregas e
                    JOIN ven_ventas v ON v.id = e.venta_id AND v.empresa_id = e.empresa_id
                    LEFT JOIN tercero_maestro cli ON cli.id = v.cliente_id
                    WHERE {filt_where_sql}
                    """,
                    tuple(filt_params),
                )
                total = int(cur.fetchone()["total"])

                offset = (page - 1) * page_size
                cur.execute(
                    f"""
                    SELECT e.id, e.empresa_id, e.venta_id, e.sucursal_id,
                           s.nombre AS sucursal_nombre,
                           e.estado_entrega, e.tipo_entrega,
                           e.direccion_entrega, e.receptor_nombre, e.receptor_telefono,
                           e.transportadora, e.numero_guia,
                           e.fecha_estimada_entrega, e.fecha_entrega_real,
                           e.usuario_responsable_id,
                           usr.nombres AS resp_nombres, usr.apellidos AS resp_apellidos,
                           e.observaciones, e.created_at, e.updated_at,
                           v.consecutivo AS venta_consecutivo, v.fecha_venta AS venta_fecha,
                           v.total AS venta_total, v.estado AS venta_estado,
                           v.cliente_id, cli.razon_social AS cliente_nombre,
                           cli.tipo_identificacion AS cliente_tipo_id,
                           cli.numero_identificacion AS cliente_num_id
                    FROM ven_entregas e
                    JOIN ven_ventas v ON v.id = e.venta_id AND v.empresa_id = e.empresa_id
                    LEFT JOIN sucursales s ON s.id = e.sucursal_id
                    LEFT JOIN usuarios usr ON usr.id = e.usuario_responsable_id
                    LEFT JOIN tercero_maestro cli ON cli.id = v.cliente_id
                    WHERE {filt_where_sql}
                    ORDER BY e.updated_at DESC, e.id DESC
                    LIMIT %s OFFSET %s
                    """,
                    tuple([*filt_params, page_size, offset]),
                )
                rows = cur.fetchall()

        return {
            "data": [_format_entrega_row(row) for row in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
            "resumen_estados": resumen,
        }

    def obtener_entrega(self, empresa_id: int, entrega_id: int) -> dict[str, Any]:
        """Obtiene una entrega con los artículos de la venta y su historial completo."""
        if entrega_id <= 0:
            raise err_validacion("entrega_id debe ser un entero positivo")
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                return self._find_entrega_by_id_cur(cur, empresa_id, entrega_id, include_detalle=True)

    def crear_entrega(
        self,
        empresa_id: int,
        usuario_id: int,
        req: CrearEntregaRequest,
    ) -> dict[str, Any]:
        """Crea un registro de entrega manual para una venta existente."""
        if req.venta_id <= 0:
            raise err_validacion("venta_id debe ser un entero positivo")
        fecha_est = parse_timestamp_opt(req.fecha_estimada_entrega)
        tipo = TIPO_ENTREGA_RETIRO_TIENDA
        if req.tipo_entrega is not None:
            tipo = req.tipo_entrega.strip().upper()
            if tipo not in TIPOS_ENTREGA:
                raise err_validacion(
                    f"tipo_entrega inválido: {req.tipo_entrega!r}. "
                    f"Valores permitidos: {sorted(TIPOS_ENTREGA)}"
                )
        _validate_entrega_lengths(
            req.direccion_entrega,
            req.receptor_nombre,
            req.receptor_telefono,
            req.transportadora,
            req.numero_guia,
            req.observaciones,
        )

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    v = self._find_venta_raw_cur(cur, empresa_id, req.venta_id)
                    obs_clean = trim_opt(req.observaciones)
                    cur.execute(
                        """
                        INSERT INTO ven_entregas (
                            empresa_id, venta_id, sucursal_id, estado_entrega, tipo_entrega,
                            direccion_entrega, receptor_nombre, receptor_telefono,
                            transportadora, numero_guia, fecha_estimada_entrega,
                            usuario_responsable_id, observaciones
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id
                        """,
                        (
                            empresa_id,
                            int(v["id"]),
                            int(v["sucursal_id"]),
                            ENTREGA_PENDIENTE,
                            tipo,
                            trim_opt(req.direccion_entrega),
                            trim_opt(req.receptor_nombre),
                            trim_opt(req.receptor_telefono),
                            trim_opt(req.transportadora),
                            trim_opt(req.numero_guia),
                            fecha_est,
                            usuario_id,
                            obs_clean,
                        ),
                    )
                    entrega_id = int(cur.fetchone()["id"])

                    hist_obs = obs_clean or "Entrega creada manualmente"
                    cur.execute(
                        """
                        INSERT INTO ven_entrega_historial (
                            empresa_id, entrega_id, estado_anterior, estado_nuevo,
                            observaciones, usuario_id
                        )
                        VALUES (%s, %s, NULL, %s, %s, %s)
                        """,
                        (empresa_id, entrega_id, ENTREGA_PENDIENTE, hist_obs, usuario_id),
                    )
                    result = self._find_entrega_by_id_cur(
                        cur, empresa_id, entrega_id, include_detalle=True
                    )
                conn.commit()
                return result
            except Exception as exc:
                conn.rollback()
                raise _map_db_error(exc) from exc

    def actualizar_entrega(
        self,
        empresa_id: int,
        entrega_id: int,
        usuario_id: int,
        req: ActualizarEntregaRequest,
    ) -> dict[str, Any]:
        """Actualiza los datos logísticos de una entrega."""
        if entrega_id <= 0:
            raise err_validacion("entrega_id debe ser un entero positivo")
        fecha_est = parse_timestamp_opt(req.fecha_estimada_entrega)
        _validate_entrega_lengths(
            req.direccion_entrega,
            req.receptor_nombre,
            req.receptor_telefono,
            req.transportadora,
            req.numero_guia,
            req.observaciones,
        )

        cambios: dict[str, Any] = {
            "usuario_responsable_id": usuario_id,
            "updated_at": datetime.now(timezone.utc),
        }
        if req.tipo_entrega is not None:
            tipo = req.tipo_entrega.strip().upper()
            if tipo not in TIPOS_ENTREGA:
                raise err_validacion(
                    f"tipo_entrega inválido: {req.tipo_entrega!r}. "
                    f"Valores permitidos: {sorted(TIPOS_ENTREGA)}"
                )
            cambios["tipo_entrega"] = tipo
        if req.direccion_entrega is not None:
            cambios["direccion_entrega"] = trim_opt(req.direccion_entrega)
        if req.receptor_nombre is not None:
            cambios["receptor_nombre"] = trim_opt(req.receptor_nombre)
        if req.receptor_telefono is not None:
            cambios["receptor_telefono"] = trim_opt(req.receptor_telefono)
        if req.transportadora is not None:
            cambios["transportadora"] = trim_opt(req.transportadora)
        if req.numero_guia is not None:
            cambios["numero_guia"] = trim_opt(req.numero_guia)
        if req.fecha_estimada_entrega is not None:
            cambios["fecha_estimada_entrega"] = fecha_est
        if req.observaciones is not None:
            cambios["observaciones"] = trim_opt(req.observaciones)

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    set_sql = ", ".join(f"{col} = %s" for col in cambios)
                    cur.execute(
                        f"UPDATE ven_entregas SET {set_sql} "
                        "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL",
                        tuple([*cambios.values(), empresa_id, entrega_id]),
                    )
                    if cur.rowcount == 0:
                        raise ERR_ENTREGA_NO_ENCONTRADA
                    result = self._find_entrega_by_id_cur(
                        cur, empresa_id, entrega_id, include_detalle=True
                    )
                conn.commit()
                return result
            except Exception as exc:
                conn.rollback()
                raise _map_db_error(exc) from exc

    def cambiar_estado_entrega(
        self,
        empresa_id: int,
        entrega_id: int,
        usuario_id: int,
        req: CambiarEstadoEntregaRequest,
    ) -> dict[str, Any]:
        """Cambia el estado de entrega, marca fecha_entrega_real si es ENTREGADO y guarda historial."""
        if entrega_id <= 0:
            raise err_validacion("entrega_id debe ser un entero positivo")
        estado_nuevo = (req.estado_entrega or "").strip().upper()
        if estado_nuevo not in ESTADOS_ENTREGA:
            raise err_validacion(
                f"estado_entrega inválido: {req.estado_entrega!r}. "
                f"Valores permitidos: {sorted(ESTADOS_ENTREGA)}"
            )
        if req.observaciones is not None and len(req.observaciones) > 5000:
            raise err_validacion("observaciones no puede superar 5000 caracteres")

        with self._db.connection() as conn:
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT id, estado_entrega, sucursal_id
                        FROM ven_entregas
                        WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
                        LIMIT 1
                        """,
                        (empresa_id, entrega_id),
                    )
                    actual = cur.fetchone()
                    if not actual:
                        raise ERR_ENTREGA_NO_ENCONTRADA

                    now = datetime.now(timezone.utc)
                    prev = str(actual["estado_entrega"])
                    obs_clean = trim_opt(req.observaciones)
                    cambios: dict[str, Any] = {
                        "estado_entrega": estado_nuevo,
                        "usuario_responsable_id": usuario_id,
                        "updated_at": now,
                    }
                    if estado_nuevo == ENTREGA_ENTREGADO:
                        cambios["fecha_entrega_real"] = now
                    if obs_clean is not None:
                        cambios["observaciones"] = obs_clean

                    set_sql = ", ".join(f"{col} = %s" for col in cambios)
                    cur.execute(
                        f"UPDATE ven_entregas SET {set_sql} "
                        "WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL",
                        tuple([*cambios.values(), empresa_id, entrega_id]),
                    )

                    cur.execute(
                        """
                        INSERT INTO ven_entrega_historial (
                            empresa_id, entrega_id, estado_anterior, estado_nuevo,
                            observaciones, usuario_id
                        )
                        VALUES (%s, %s, %s, %s, %s, %s)
                        """,
                        (empresa_id, entrega_id, prev, estado_nuevo, obs_clean, usuario_id),
                    )
                    result = self._find_entrega_by_id_cur(
                        cur, empresa_id, entrega_id, include_detalle=True
                    )
                conn.commit()
                return result
            except Exception as exc:
                conn.rollback()
                raise _map_db_error(exc) from exc

    # =====================================================================
    # AUXILIARES: Métodos de pago de la empresa
    # =====================================================================

    def listar_metodos_pago(
        self,
        empresa_id: int,
        *,
        solo_activos: bool | None = True,
    ) -> dict[str, Any]:
        """Lista los métodos de pago configurados para la empresa."""
        where = ["empresa_id = %s", "deleted_at IS NULL"]
        params: list[Any] = [empresa_id]
        if solo_activos is not None:
            where.append("activo = %s")
            params.append(solo_activos)

        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT id, empresa_id, nombre, descripcion, es_defecto, activo,
                           created_at, updated_at
                    FROM metodos_pago
                    WHERE {' AND '.join(where)}
                    ORDER BY es_defecto DESC, nombre ASC, id ASC
                    """,
                    tuple(params),
                )
                rows = cur.fetchall()

        return {
            "data": [
                {
                    "id": int(r["id"]),
                    "empresa_id": int(r["empresa_id"]),
                    "nombre": str(r["nombre"]),
                    "descripcion": r["descripcion"],
                    "es_defecto": bool(r["es_defecto"]),
                    "activo": bool(r["activo"]),
                    "created_at": format_iso(r.get("created_at")),
                    "updated_at": format_iso(r.get("updated_at")),
                }
                for r in rows
            ]
        }

    # =====================================================================
    # HELPERS INTERNOS DE REPOSITORIO
    # =====================================================================

    @staticmethod
    def _articulos_belong_to_empresa(cur: Any, empresa_id: int, articulo_ids: list[int]) -> bool:
        if not articulo_ids:
            return True
        uniq = list(dict.fromkeys(articulo_ids))
        cur.execute(
            """
            SELECT COUNT(*) AS total
            FROM articulos
            WHERE empresa_id = %s AND deleted_at IS NULL AND id = ANY(%s)
            """,
            (empresa_id, uniq),
        )
        return int(cur.fetchone()["total"]) == len(uniq)

    @staticmethod
    def _get_tarifas_impuesto_articulos(
        cur: Any, empresa_id: int, articulo_ids: list[int]
    ) -> dict[int, float]:
        if not articulo_ids:
            return {}
        uniq = list(dict.fromkeys(articulo_ids))
        cur.execute(
            """
            SELECT a.id AS articulo_id, COALESCE(gi.tarifa, 0) AS tarifa
            FROM articulos a
            LEFT JOIN grupos_impuesto gi
              ON gi.id = a.grupo_impuesto_id AND gi.empresa_id = a.empresa_id
            WHERE a.empresa_id = %s AND a.deleted_at IS NULL AND a.id = ANY(%s)
            """,
            (empresa_id, uniq),
        )
        return {int(r["articulo_id"]): to_float(r["tarifa"]) for r in cur.fetchall()}

    @staticmethod
    def _cliente_belongs_to_empresa(cur: Any, empresa_id: int, cliente_id: int) -> bool:
        cur.execute(
            """
            SELECT COUNT(*) AS total
            FROM tercero_maestro t
            JOIN tercero_empresa_roles ter ON ter.tercero_id = t.id
            JOIN roles_tercero r ON r.id = ter.rol_id AND r.codigo = 'CLIENTE'
            WHERE t.empresa_id = %s
              AND t.id = %s
              AND t.deleted_at IS NULL
              AND t.activo = TRUE
            """,
            (empresa_id, cliente_id),
        )
        return int(cur.fetchone()["total"]) > 0

    @staticmethod
    def _metodo_pago_belongs_to_empresa(cur: Any, empresa_id: int, metodo_pago_id: int) -> bool:
        cur.execute(
            """
            SELECT COUNT(*) AS total
            FROM metodos_pago
            WHERE id = %s AND empresa_id = %s AND activo = TRUE AND deleted_at IS NULL
            """,
            (metodo_pago_id, empresa_id),
        )
        return int(cur.fetchone()["total"]) > 0

    @staticmethod
    def _resolve_ubicacion_default(cur: Any, empresa_id: int, sucursal_id: int) -> int:
        cur.execute(
            """
            SELECT id
            FROM inv_ubicaciones
            WHERE empresa_id = %s AND sucursal_id = %s AND activo = TRUE AND deleted_at IS NULL
            ORDER BY id ASC
            LIMIT 1
            """,
            (empresa_id, sucursal_id),
        )
        row = cur.fetchone()
        if row:
            return int(row["id"])

        cur.execute(
            """
            SELECT id
            FROM inv_ubicaciones
            WHERE empresa_id = %s AND activo = TRUE AND deleted_at IS NULL
            ORDER BY id ASC
            LIMIT 1
            """,
            (empresa_id,),
        )
        row = cur.fetchone()
        if row:
            return int(row["id"])
        raise ERR_UBICACION_REQUERIDA

    @staticmethod
    def _find_venta_raw_cur(cur: Any, empresa_id: int, venta_id: int) -> dict[str, Any]:
        cur.execute(
            """
            SELECT id, empresa_id, sucursal_id, ubicacion_id, cliente_id, consecutivo,
                   moneda_id, metodo_pago_id, estado, fecha_venta, fecha_vencimiento,
                   subtotal, total_iva, puntos_redimidos, descuento_lealtad, total,
                   observaciones, usuario_id, created_at, updated_at
            FROM ven_ventas
            WHERE empresa_id = %s AND id = %s AND deleted_at IS NULL
            LIMIT 1
            """,
            (empresa_id, venta_id),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_VENTA_NO_ENCONTRADA
        return row

    @staticmethod
    def _find_detalles_cur(cur: Any, venta_id: int) -> list[dict[str, Any]]:
        cur.execute(
            """
            SELECT d.id, d.venta_id, d.articulo_id,
                   a.codigo AS articulo_codigo, a.nombre AS articulo_nombre,
                   d.descripcion, d.cantidad, d.precio_unitario,
                   d.subtotal, d.impuesto, d.total
            FROM ven_ventas_detalle d
            LEFT JOIN articulos a ON a.id = d.articulo_id
            WHERE d.venta_id = %s
            ORDER BY d.id ASC
            """,
            (venta_id,),
        )
        return list(cur.fetchall())

    def _find_venta_by_id_cur(
        self,
        cur: Any,
        empresa_id: int,
        venta_id: int,
        *,
        include_detalles: bool,
    ) -> dict[str, Any]:
        cur.execute(
            """
            SELECT v.id, v.empresa_id, v.sucursal_id, s.nombre AS sucursal_nombre,
                   v.ubicacion_id, u.nombre AS ubicacion_nombre,
                   v.cliente_id, cli.razon_social AS cliente_nombre,
                   cli.tipo_identificacion AS cliente_tipo_id,
                   cli.numero_identificacion AS cliente_num_id,
                   v.consecutivo, v.moneda_id, m.codigo_iso AS moneda_codigo,
                   v.metodo_pago_id, mp.nombre AS metodo_pago_nombre,
                   v.estado, v.fecha_venta, v.fecha_vencimiento,
                   v.subtotal, v.total_iva, v.puntos_redimidos,
                   v.descuento_lealtad, v.total, v.observaciones,
                   v.usuario_id, usr.nombres AS usuario_nombres,
                   usr.apellidos AS usuario_apellidos,
                   v.created_at, v.updated_at
            FROM ven_ventas v
            LEFT JOIN sucursales s ON s.id = v.sucursal_id
            LEFT JOIN inv_ubicaciones u ON u.id = v.ubicacion_id
            LEFT JOIN tercero_maestro cli ON cli.id = v.cliente_id
            LEFT JOIN monedas m ON m.id = v.moneda_id
            LEFT JOIN metodos_pago mp ON mp.id = v.metodo_pago_id
            LEFT JOIN usuarios usr ON usr.id = v.usuario_id
            WHERE v.empresa_id = %s AND v.id = %s AND v.deleted_at IS NULL
            LIMIT 1
            """,
            (empresa_id, venta_id),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_VENTA_NO_ENCONTRADA
        detalles = self._find_detalles_cur(cur, venta_id) if include_detalles else None
        return _format_venta_row(row, detalles=detalles)

    def _find_entrega_by_id_cur(
        self,
        cur: Any,
        empresa_id: int,
        entrega_id: int,
        *,
        include_detalle: bool,
    ) -> dict[str, Any]:
        cur.execute(
            """
            SELECT e.id, e.empresa_id, e.venta_id, e.sucursal_id,
                   s.nombre AS sucursal_nombre,
                   e.estado_entrega, e.tipo_entrega,
                   e.direccion_entrega, e.receptor_nombre, e.receptor_telefono,
                   e.transportadora, e.numero_guia,
                   e.fecha_estimada_entrega, e.fecha_entrega_real,
                   e.usuario_responsable_id,
                   usr.nombres AS resp_nombres, usr.apellidos AS resp_apellidos,
                   e.observaciones, e.created_at, e.updated_at,
                   v.consecutivo AS venta_consecutivo, v.fecha_venta AS venta_fecha,
                   v.total AS venta_total, v.estado AS venta_estado,
                   v.cliente_id, cli.razon_social AS cliente_nombre,
                   cli.tipo_identificacion AS cliente_tipo_id,
                   cli.numero_identificacion AS cliente_num_id
            FROM ven_entregas e
            LEFT JOIN ven_ventas v ON v.id = e.venta_id AND v.empresa_id = e.empresa_id
            LEFT JOIN sucursales s ON s.id = e.sucursal_id
            LEFT JOIN usuarios usr ON usr.id = e.usuario_responsable_id
            LEFT JOIN tercero_maestro cli ON cli.id = v.cliente_id
            WHERE e.empresa_id = %s AND e.id = %s AND e.deleted_at IS NULL
            LIMIT 1
            """,
            (empresa_id, entrega_id),
        )
        row = cur.fetchone()
        if not row:
            raise ERR_ENTREGA_NO_ENCONTRADA

        detalles_venta: list[dict[str, Any]] | None = None
        historial: list[dict[str, Any]] | None = None
        if include_detalle:
            detalles_venta = self._find_detalles_cur(cur, int(row["venta_id"]))
            cur.execute(
                """
                SELECT h.id, h.estado_anterior, h.estado_nuevo, h.observaciones,
                       h.usuario_id, u.nombres AS usuario_nombres, u.apellidos AS usuario_apellidos,
                       h.created_at
                FROM ven_entrega_historial h
                LEFT JOIN usuarios u ON u.id = h.usuario_id
                WHERE h.entrega_id = %s
                ORDER BY h.created_at DESC, h.id DESC
                """,
                (entrega_id,),
            )
            historial = list(cur.fetchall())

        return _format_entrega_row(row, detalles_venta=detalles_venta, historial=historial)


def _validate_entrega_lengths(
    direccion: str | None,
    receptor_nombre: str | None,
    receptor_telefono: str | None,
    transportadora: str | None,
    numero_guia: str | None,
    observaciones: str | None,
) -> None:
    if direccion is not None and len(direccion) > 255:
        raise err_validacion("direccion_entrega no puede superar 255 caracteres")
    if receptor_nombre is not None and len(receptor_nombre) > 150:
        raise err_validacion("receptor_nombre no puede superar 150 caracteres")
    if receptor_telefono is not None and len(receptor_telefono) > 50:
        raise err_validacion("receptor_telefono no puede superar 50 caracteres")
    if transportadora is not None and len(transportadora) > 100:
        raise err_validacion("transportadora no puede superar 100 caracteres")
    if numero_guia is not None and len(numero_guia) > 100:
        raise err_validacion("numero_guia no puede superar 100 caracteres")
    if observaciones is not None and len(observaciones) > 5000:
        raise err_validacion("observaciones no puede superar 5000 caracteres")


def _format_detalle_row(d: dict[str, Any]) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": int(d["id"]),
        "articulo_id": int(d["articulo_id"]),
        "descripcion": d.get("descripcion"),
        "cantidad": to_float(d["cantidad"]),
        "precio_unitario": to_float(d["precio_unitario"]),
        "subtotal": to_float(d["subtotal"]),
        "impuesto": to_float(d["impuesto"]),
        "total": to_float(d["total"]),
    }
    if d.get("articulo_codigo"):
        item["articulo_codigo"] = str(d["articulo_codigo"])
    if d.get("articulo_nombre"):
        item["articulo_nombre"] = str(d["articulo_nombre"])
    return item


def _format_venta_row(
    row: dict[str, Any],
    *,
    detalles: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    resp: dict[str, Any] = {
        "id": int(row["id"]),
        "empresa_id": int(row["empresa_id"]),
        "sucursal_id": int(row["sucursal_id"]),
        "ubicacion_id": int(row["ubicacion_id"]),
        "cliente_id": int(row["cliente_id"]),
        "consecutivo": str(row["consecutivo"]),
        "moneda_id": int(row["moneda_id"]) if row.get("moneda_id") is not None else None,
        "metodo_pago_id": (
            int(row["metodo_pago_id"]) if row.get("metodo_pago_id") is not None else None
        ),
        "estado": str(row["estado"]),
        "fecha_venta": format_iso(row.get("fecha_venta")),
        "fecha_vencimiento": format_iso(row.get("fecha_vencimiento")),
        "subtotal": to_float(row["subtotal"]),
        "total_iva": to_float(row["total_iva"]),
        "puntos_redimidos": int(row.get("puntos_redimidos") or 0),
        "descuento_lealtad": to_float(row.get("descuento_lealtad")),
        "total": to_float(row["total"]),
        "observaciones": row.get("observaciones"),
        "usuario_id": int(row["usuario_id"]),
        "created_at": format_iso(row.get("created_at")),
        "updated_at": format_iso(row.get("updated_at")),
    }
    if row.get("sucursal_nombre"):
        resp["sucursal_nombre"] = str(row["sucursal_nombre"])
    if row.get("ubicacion_nombre"):
        resp["ubicacion_nombre"] = str(row["ubicacion_nombre"])
    if row.get("cliente_nombre"):
        resp["cliente_nombre"] = str(row["cliente_nombre"])
    cli_id = " ".join(
        part for part in (row.get("cliente_tipo_id") or "", row.get("cliente_num_id") or "") if part
    ).strip()
    if cli_id:
        resp["cliente_identificacion"] = cli_id
    if row.get("moneda_codigo"):
        resp["moneda_codigo"] = str(row["moneda_codigo"]).strip()
    if row.get("metodo_pago_nombre"):
        resp["metodo_pago_nombre"] = str(row["metodo_pago_nombre"])
    usr_name = " ".join(
        part
        for part in (row.get("usuario_nombres") or "", row.get("usuario_apellidos") or "")
        if part
    ).strip()
    if usr_name:
        resp["usuario_nombre"] = usr_name
    if detalles is not None:
        resp["detalles"] = [_format_detalle_row(d) for d in detalles]
    return resp


def _format_entrega_row(
    row: dict[str, Any],
    *,
    detalles_venta: list[dict[str, Any]] | None = None,
    historial: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    resp: dict[str, Any] = {
        "id": int(row["id"]),
        "empresa_id": int(row["empresa_id"]),
        "venta_id": int(row["venta_id"]),
        "sucursal_id": int(row["sucursal_id"]),
        "estado_entrega": str(row["estado_entrega"]),
        "tipo_entrega": str(row["tipo_entrega"]),
        "direccion_entrega": row.get("direccion_entrega"),
        "receptor_nombre": row.get("receptor_nombre"),
        "receptor_telefono": row.get("receptor_telefono"),
        "transportadora": row.get("transportadora"),
        "numero_guia": row.get("numero_guia"),
        "fecha_estimada_entrega": format_iso(row.get("fecha_estimada_entrega")),
        "fecha_entrega_real": format_iso(row.get("fecha_entrega_real")),
        "usuario_responsable_id": (
            int(row["usuario_responsable_id"])
            if row.get("usuario_responsable_id") is not None
            else None
        ),
        "observaciones": row.get("observaciones"),
        "created_at": format_iso(row.get("created_at")),
        "updated_at": format_iso(row.get("updated_at")),
    }
    if row.get("venta_consecutivo"):
        resp["venta_consecutivo"] = str(row["venta_consecutivo"])
    if row.get("venta_fecha") is not None:
        resp["venta_fecha"] = format_iso(row["venta_fecha"])
    if row.get("venta_total") is not None:
        resp["venta_total"] = to_float(row["venta_total"])
    if row.get("venta_estado"):
        resp["venta_estado"] = str(row["venta_estado"])
    if row.get("cliente_id") is not None:
        resp["cliente_id"] = int(row["cliente_id"])
    if row.get("cliente_nombre"):
        resp["cliente_nombre"] = str(row["cliente_nombre"])
    cli_id = " ".join(
        part for part in (row.get("cliente_tipo_id") or "", row.get("cliente_num_id") or "") if part
    ).strip()
    if cli_id:
        resp["cliente_identificacion"] = cli_id
    if row.get("sucursal_nombre"):
        resp["sucursal_nombre"] = str(row["sucursal_nombre"])
    resp_name = " ".join(
        part for part in (row.get("resp_nombres") or "", row.get("resp_apellidos") or "") if part
    ).strip()
    if resp_name:
        resp["usuario_responsable_nombre"] = resp_name

    if detalles_venta is not None:
        resp["detalles_venta"] = [_format_detalle_row(d) for d in detalles_venta]
    if historial is not None:
        formatted_hist: list[dict[str, Any]] = []
        for h in historial:
            item: dict[str, Any] = {
                "id": int(h["id"]),
                "estado_anterior": h.get("estado_anterior"),
                "estado_nuevo": str(h["estado_nuevo"]),
                "observaciones": h.get("observaciones"),
                "usuario_id": int(h["usuario_id"]),
                "created_at": format_iso(h.get("created_at")),
            }
            u_name = " ".join(
                part
                for part in (h.get("usuario_nombres") or "", h.get("usuario_apellidos") or "")
                if part
            ).strip()
            if u_name:
                item["usuario_nombre"] = u_name
            formatted_hist.append(item)
        resp["historial"] = formatted_hist
    return resp


def _map_db_error(exc: Exception) -> Exception:
    if isinstance(exc, AppError):
        return exc
    if isinstance(exc, pg_errors.UniqueViolation):
        return ERR_CONSECUTIVO_DUPLICADO
    if isinstance(exc, pg_errors.ForeignKeyViolation):
        return ERR_REFERENCIA_INVALIDA
    if isinstance(exc, pg_errors.CheckViolation):
        return ERR_FECHAS_INVALIDAS
    return exc
