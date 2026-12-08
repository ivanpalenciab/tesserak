"""Hooks transaccionales usados por Ventas (consecutivos, inventario, lealtad, terceros, entregas)."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from typing import Any

from tesserak_mcp.errors import (
    ERR_CONSUMIDOR_FINAL_SIN_LEALTAD,
    ERR_DESCUENTO_EXCEDE_TOTAL,
    ERR_MIEMBRO_LEALTAD_NO_ENCONTRADO,
    ERR_REDENCION_NO_PERMITIDA,
    ERR_REFERENCIA_INVALIDA,
    ERR_SALDO_PUNTOS_INSUFICIENTE,
    ERR_SECUENCIA_INACTIVA,
    ERR_SECUENCIA_NO_ENCONTRADA,
    ERR_TIPO_DOCUMENTO_NO_ENCONTRADO,
    err_stock_insuficiente,
)
from tesserak_mcp.ventas.models import (
    ENTREGA_PENDIENTE,
    ESTADO_ANULADA,
    TIPO_ENTREGA_RETIRO_TIENDA,
    round4,
    to_float,
)

CONSUMIDOR_FINAL_TIPO_ID = "CC"
CONSUMIDOR_FINAL_NUMERO_ID = "222222222222"
CONSUMIDOR_FINAL_NOMBRE = "Consumidor Final"
CONSUMIDOR_FINAL_NATURALEZA = "NATURAL"

METODO_PAGO_EFECTIVO = "Efectivo"

TIPO_DOC_VENTA = "VENTA"
TIPO_DOC_INVENTARIO = "INVENTARIO"


# =====================================================================
# 1. Terceros: Consumidor Final (222222222222)
# =====================================================================


def asegurar_consumidor_final_tx(cur: Any, empresa_id: int) -> int:
    """Garantiza que la empresa tenga Consumidor Final con rol CLIENTE y retorna su ID."""
    cur.execute(
        """
        SELECT id
        FROM tercero_maestro
        WHERE empresa_id = %s
          AND lower(numero_identificacion) = %s
          AND deleted_at IS NULL
        LIMIT 1
        """,
        (empresa_id, CONSUMIDOR_FINAL_NUMERO_ID),
    )
    row = cur.fetchone()
    if row:
        tercero_id = int(row["id"])
    else:
        cur.execute(
            """
            INSERT INTO tercero_maestro (
                empresa_id, tipo_identificacion, numero_identificacion,
                razon_social, naturaleza_juridica, activo
            )
            VALUES (%s, %s, %s, %s, %s, TRUE)
            RETURNING id
            """,
            (
                empresa_id,
                CONSUMIDOR_FINAL_TIPO_ID,
                CONSUMIDOR_FINAL_NUMERO_ID,
                CONSUMIDOR_FINAL_NOMBRE,
                CONSUMIDOR_FINAL_NATURALEZA,
            ),
        )
        tercero_id = int(cur.fetchone()["id"])

    cur.execute(
        "SELECT id FROM roles_tercero WHERE codigo = 'CLIENTE' LIMIT 1",
    )
    rol = cur.fetchone()
    if rol:
        cur.execute(
            """
            INSERT INTO tercero_empresa_roles (tercero_id, rol_id)
            VALUES (%s, %s)
            ON CONFLICT (tercero_id, rol_id) DO NOTHING
            """,
            (tercero_id, int(rol["id"])),
        )
    return tercero_id


# =====================================================================
# 2. Empresas: Método de pago Efectivo por defecto
# =====================================================================


def asegurar_metodo_pago_efectivo_tx(cur: Any, empresa_id: int) -> int:
    """Garantiza que la empresa tenga el método de pago 'Efectivo' y retorna su ID."""
    cur.execute(
        """
        SELECT id
        FROM metodos_pago
        WHERE empresa_id = %s
          AND lower(nombre) = lower(%s)
          AND deleted_at IS NULL
        LIMIT 1
        """,
        (empresa_id, METODO_PAGO_EFECTIVO),
    )
    row = cur.fetchone()
    if row:
        return int(row["id"])

    cur.execute(
        """
        INSERT INTO metodos_pago (empresa_id, nombre, descripcion, es_defecto, activo)
        VALUES (%s, %s, %s, TRUE, TRUE)
        RETURNING id
        """,
        (
            empresa_id,
            METODO_PAGO_EFECTIVO,
            "Pago en dinero en efectivo (método por defecto)",
        ),
    )
    return int(cur.fetchone()["id"])


# =====================================================================
# 3. Consecutivos: generación atómica con bloqueo FOR UPDATE
# =====================================================================


def calcular_clave_periodo(frecuencia: str, ref: datetime) -> str | None:
    t = ref.astimezone(timezone.utc) if ref.tzinfo else ref.replace(tzinfo=timezone.utc)
    freq = (frecuencia or "").strip().upper()
    if freq == "ANUAL":
        return t.strftime("%Y")
    if freq == "MENSUAL":
        return t.strftime("%Y-%m")
    return None


def formatear_consecutivo(
    prefijo: str,
    clave_periodo: str | None,
    longitud_relleno: int,
    numero: int,
) -> str:
    p = (prefijo or "").strip()
    padding = longitud_relleno if longitud_relleno >= 1 else 6
    num_str = str(numero).zfill(padding)
    if clave_periodo and clave_periodo.strip():
        return f"{p}-{clave_periodo.strip()}-{num_str}"
    return f"{p}-{num_str}"


def generar_consecutivo_tx(
    cur: Any,
    empresa_id: int,
    codigo_tipo: str,
    fecha_ref: datetime | None = None,
) -> str:
    """Reserva atómicamente el siguiente consecutivo con FOR UPDATE (paridad con Go)."""
    codigo = (codigo_tipo or "").strip().upper()
    cur.execute(
        """
        SELECT id, prefijo_defecto
        FROM tipos_documento
        WHERE codigo = %s AND activo = TRUE
        LIMIT 1
        """,
        (codigo,),
    )
    tipo = cur.fetchone()
    if not tipo:
        raise ERR_TIPO_DOCUMENTO_NO_ENCONTRADO

    tipo_id = int(tipo["id"])
    prefijo_defecto = str(tipo["prefijo_defecto"])

    cur.execute(
        """
        INSERT INTO secuencias_documento (
            empresa_id, tipo_documento_id, prefijo, siguiente_numero,
            longitud_relleno, frecuencia_reinicio, activo
        )
        VALUES (%s, %s, %s, 1, 6, 'NUNCA', TRUE)
        ON CONFLICT (empresa_id, tipo_documento_id) DO NOTHING
        """,
        (empresa_id, tipo_id, prefijo_defecto),
    )

    cur.execute(
        """
        SELECT id, prefijo, siguiente_numero, longitud_relleno,
               frecuencia_reinicio, clave_periodo, activo
        FROM secuencias_documento
        WHERE empresa_id = %s AND tipo_documento_id = %s
        FOR UPDATE
        """,
        (empresa_id, tipo_id),
    )
    seq = cur.fetchone()
    if not seq:
        raise ERR_SECUENCIA_NO_ENCONTRADA
    if not seq["activo"]:
        raise ERR_SECUENCIA_INACTIVA

    now = datetime.now(timezone.utc)
    ref = fecha_ref or now
    periodo_actual = calcular_clave_periodo(str(seq["frecuencia_reinicio"]), ref)
    numero_a_usar = int(seq["siguiente_numero"])
    if periodo_actual is not None and seq["clave_periodo"] != periodo_actual:
        numero_a_usar = 1

    cur.execute(
        """
        UPDATE secuencias_documento
        SET siguiente_numero = %s,
            clave_periodo = %s,
            updated_at = %s
        WHERE id = %s
        """,
        (numero_a_usar + 1, periodo_actual, now, int(seq["id"])),
    )

    return formatear_consecutivo(
        str(seq["prefijo"]),
        periodo_actual,
        int(seq["longitud_relleno"]),
        numero_a_usar,
    )


# =====================================================================
# 4. Inventario: salida automática SALIDA_VENTA (idempotente)
# =====================================================================


def registrar_salida_venta_tx(
    cur: Any,
    *,
    empresa_id: int,
    sucursal_id: int,
    ubicacion_id: int,
    cliente_id: int,
    usuario_id: int,
    venta_id: int,
    consecutivo: str,
    fecha: datetime,
    observaciones: str | None,
    detalles: list[dict[str, Any]],
) -> None:
    """Descuenta inv_stock y registra SALIDA_VENTA de forma idempotente en la transacción."""
    if not detalles:
        return

    art_ids = list(dict.fromkeys(int(d["articulo_id"]) for d in detalles))
    cur.execute(
        """
        SELECT a.id
        FROM articulos a
        JOIN tipos_articulo ta ON ta.id = a.tipo_articulo_id
        LEFT JOIN productos pr ON pr.articulo_id = a.id
        WHERE a.empresa_id = %s
          AND a.deleted_at IS NULL
          AND a.id = ANY(%s)
          AND ta.codigo = 'PRODUCTO'
          AND COALESCE(pr.control_inventario, TRUE) = TRUE
        """,
        (empresa_id, art_ids),
    )
    inv_set = {int(row["id"]) for row in cur.fetchall()}
    lineas_inv = [d for d in detalles if int(d["articulo_id"]) in inv_set]
    if not lineas_inv:
        return

    # Idempotencia: no duplicar salida si la venta ya generó documento de inventario
    cur.execute(
        """
        SELECT COUNT(*) AS total
        FROM inv_documentos
        WHERE empresa_id = %s
          AND documento_origen_tipo = 'VENTA'
          AND documento_origen_id = %s
        """,
        (empresa_id, venta_id),
    )
    if int(cur.fetchone()["total"]) > 0:
        return

    cur.execute(
        """
        SELECT id
        FROM inv_tipos_movimiento
        WHERE codigo = 'SALIDA_VENTA' AND activo = TRUE
        LIMIT 1
        """
    )
    tipo_mov = cur.fetchone()
    if not tipo_mov:
        raise ERR_REFERENCIA_INVALIDA

    # Validar ubicación de la empresa
    cur.execute(
        """
        SELECT COUNT(*) AS total
        FROM inv_ubicaciones
        WHERE empresa_id = %s AND deleted_at IS NULL AND id = %s
        """,
        (empresa_id, ubicacion_id),
    )
    if int(cur.fetchone()["total"]) == 0:
        raise ERR_REFERENCIA_INVALIDA

    consecutivo_inv = generar_consecutivo_tx(cur, empresa_id, TIPO_DOC_INVENTARIO, fecha)

    cur.execute(
        """
        INSERT INTO inv_documentos (
            empresa_id, sucursal_id, tipo_movimiento_id, consecutivo, fecha,
            tercero_id, motivo, observaciones, documento_origen_tipo,
            documento_origen_id, usuario_id, estado
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'VENTA', %s, %s, 'APLICADO')
        RETURNING id
        """,
        (
            empresa_id,
            sucursal_id,
            int(tipo_mov["id"]),
            consecutivo_inv,
            fecha,
            cliente_id,
            f"Salida automática por venta {consecutivo}",
            observaciones,
            venta_id,
            usuario_id,
        ),
    )
    doc_id = int(cur.fetchone()["id"])

    now = datetime.now(timezone.utc)
    for line in lineas_inv:
        articulo_id = int(line["articulo_id"])
        cantidad = float(line["cantidad"])

        cur.execute(
            """
            SELECT id, cantidad, costo_promedio
            FROM inv_stock
            WHERE empresa_id = %s AND articulo_id = %s AND ubicacion_id = %s
            FOR UPDATE
            """,
            (empresa_id, articulo_id, ubicacion_id),
        )
        stock = cur.fetchone()
        disponible = to_float(stock["cantidad"]) if stock else 0.0
        if disponible < cantidad:
            raise err_stock_insuficiente(articulo_id, ubicacion_id, disponible, cantidad)

        costo_aplicado = to_float(stock["costo_promedio"])
        nueva_cantidad = round4(disponible - cantidad)
        cur.execute(
            """
            UPDATE inv_stock
            SET cantidad = %s, updated_at = %s
            WHERE id = %s
            """,
            (nueva_cantidad, now, int(stock["id"])),
        )

        cur.execute(
            """
            INSERT INTO inv_movimientos_detalle (
                documento_id, articulo_id, ubicacion_origen_id,
                ubicacion_destino_id, cantidad, costo_unitario
            )
            VALUES (%s, %s, %s, NULL, %s, %s)
            """,
            (doc_id, articulo_id, ubicacion_id, cantidad, costo_aplicado),
        )


# =====================================================================
# 5. Entregas: creación automática al registrar una venta
# =====================================================================


def crear_entrega_inicial_tx(
    cur: Any,
    *,
    empresa_id: int,
    venta_id: int,
    sucursal_id: int,
    estado_venta: str,
    usuario_id: int,
) -> None:
    """Crea la entrega PENDIENTE inicial y su primera entrada en ven_entrega_historial."""
    if estado_venta == ESTADO_ANULADA:
        return

    cur.execute(
        """
        INSERT INTO ven_entregas (
            empresa_id, venta_id, sucursal_id, estado_entrega, tipo_entrega,
            usuario_responsable_id, observaciones
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            empresa_id,
            venta_id,
            sucursal_id,
            ENTREGA_PENDIENTE,
            TIPO_ENTREGA_RETIRO_TIENDA,
            usuario_id,
            "Pedido registrado, pendiente de alistamiento y entrega",
        ),
    )
    entrega_id = int(cur.fetchone()["id"])

    cur.execute(
        """
        INSERT INTO ven_entrega_historial (
            empresa_id, entrega_id, estado_anterior, estado_nuevo,
            observaciones, usuario_id
        )
        VALUES (%s, %s, NULL, %s, %s, %s)
        """,
        (
            empresa_id,
            entrega_id,
            ENTREGA_PENDIENTE,
            "Entrega creada automáticamente al registrar la venta",
            usuario_id,
        ),
    )


# =====================================================================
# 6. Lealtad: redención, acumulación y reverso transaccional
# =====================================================================


def _resolve_cliente_pais_id(cur: Any, tercero: dict[str, Any]) -> int | None:
    pais_id = tercero.get("pais_id")
    if pais_id and int(pais_id) > 0:
        return int(pais_id)
    cur.execute(
        """
        SELECT id
        FROM paises
        ORDER BY CASE WHEN iso_alpha_2 = 'CO' THEN 0 ELSE 1 END, id ASC
        LIMIT 1
        """
    )
    row = cur.fetchone()
    return int(row["id"]) if row else None


def _to_utc_date(val: Any) -> date:
    if isinstance(val, datetime):
        return (val.astimezone(timezone.utc) if val.tzinfo else val.replace(tzinfo=timezone.utc)).date()
    if isinstance(val, date):
        return val
    return datetime.fromisoformat(str(val)).date()


def calcular_puntos_por_reglas(
    monto: float,
    reglas: list[dict[str, Any]],
    ahora: datetime,
) -> tuple[int, int | None]:
    """Evalúa reglas activas de lealtad (paridad con lealtad.CalcularPuntosPorReglas)."""
    if monto <= 0 or not reglas:
        return 0, None

    dia_ahora = _to_utc_date(ahora)
    emp_reglas: list[dict[str, Any]] = []
    global_reglas: list[dict[str, Any]] = []

    for r in reglas:
        if not r.get("activo", True) or r.get("deleted_at") is not None:
            continue
        if _to_utc_date(r["fecha_inicio"]) > dia_ahora:
            continue
        if r.get("fecha_fin") is not None and _to_utc_date(r["fecha_fin"]) < dia_ahora:
            continue
        if monto < to_float(r.get("compra_minima", 0)):
            continue
        if r.get("empresa_id") is not None:
            emp_reglas.append(r)
        else:
            global_reglas.append(r)

    candidatas = emp_reglas if emp_reglas else global_reglas
    if not candidatas:
        return 0, None

    base_puntos = 0.0
    regla_usada_id: int | None = None
    for r in candidatas:
        tipo = str(r["tipo_regla"])
        puntos_por_monto = to_float(r.get("puntos_por_monto", 0))
        if tipo == "POR_MONTO":
            monto_base = to_float(r.get("monto_base", 0))
            if monto_base > 0:
                pts = math.floor(monto / monto_base) * puntos_por_monto
                if pts > 0:
                    base_puntos = pts
                    regla_usada_id = int(r["id"])
        elif tipo == "BONO_FIJO":
            if puntos_por_monto > 0:
                base_puntos = puntos_por_monto
                regla_usada_id = int(r["id"])
        if regla_usada_id is not None:
            break

    if base_puntos <= 0:
        return 0, None

    for r in candidatas:
        if str(r["tipo_regla"]) == "MULTIPLICADOR":
            mult = to_float(r.get("puntos_por_monto", 0))
            if mult > 0:
                base_puntos = base_puntos * mult
                break

    total = int(math.floor(base_puntos))
    if total <= 0:
        return 0, None
    return total, regla_usada_id


def redimir_por_venta_tx(
    cur: Any,
    *,
    empresa_id: int,
    sucursal_id: int,
    cliente_id: int,
    usuario_id: int,
    venta_id: int,
    consecutivo: str,
    puntos_redimir: int,
    total_antes_desc: float,
) -> float:
    """Descuenta puntos de lealtad del cliente dentro de la transacción y retorna el descuento."""
    if puntos_redimir <= 0:
        return 0.0

    cur.execute(
        """
        SELECT id, pais_id, tipo_identificacion, numero_identificacion
        FROM tercero_maestro
        WHERE id = %s AND empresa_id = %s AND deleted_at IS NULL
        LIMIT 1
        """,
        (cliente_id, empresa_id),
    )
    tercero = cur.fetchone()
    if not tercero:
        raise ERR_MIEMBRO_LEALTAD_NO_ENCONTRADO
    if str(tercero["numero_identificacion"]).strip() == CONSUMIDOR_FINAL_NUMERO_ID:
        raise ERR_CONSUMIDOR_FINAL_SIN_LEALTAD

    pais_id = _resolve_cliente_pais_id(cur, tercero)
    if pais_id is None:
        raise ERR_MIEMBRO_LEALTAD_NO_ENCONTRADO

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
            str(tercero["tipo_identificacion"]).strip().upper(),
            str(tercero["numero_identificacion"]).strip().lower(),
        ),
    )
    miembro = cur.fetchone()
    if not miembro:
        raise ERR_MIEMBRO_LEALTAD_NO_ENCONTRADO

    cur.execute(
        """
        SELECT lc.id, lc.programa_id, lc.saldo_puntos,
               lp.valor_punto_redencion, lp.moneda_referencia_id
        FROM lealtad_cuentas lc
        JOIN lealtad_programa_empresas lpe
          ON lpe.programa_id = lc.programa_id
         AND lpe.empresa_id = %s
         AND lpe.activo = TRUE
         AND lpe.permite_redimir = TRUE
        JOIN lealtad_programas lp
          ON lp.id = lc.programa_id
         AND lp.estado = 'ACTIVO'
         AND lp.deleted_at IS NULL
        WHERE lc.miembro_id = %s AND lc.estado = 'ACTIVA'
        ORDER BY lpe.es_programa_principal DESC, lp.es_sistema DESC, lc.id ASC
        LIMIT 1
        FOR UPDATE OF lc
        """,
        (empresa_id, int(miembro["id"])),
    )
    cuenta = cur.fetchone()
    if not cuenta:
        raise ERR_REDENCION_NO_PERMITIDA

    saldo_actual = int(cuenta["saldo_puntos"])
    if saldo_actual < puntos_redimir:
        raise ERR_SALDO_PUNTOS_INSUFICIENTE

    valor_punto = to_float(cuenta["valor_punto_redencion"])
    monto_descontado = round4(puntos_redimir * valor_punto)
    if monto_descontado > total_antes_desc:
        raise ERR_DESCUENTO_EXCEDE_TOTAL

    now = datetime.now(timezone.utc)
    saldo_posterior = saldo_actual - puntos_redimir
    cur.execute(
        """
        UPDATE lealtad_cuentas
        SET saldo_puntos = %s, updated_at = %s
        WHERE id = %s
        """,
        (saldo_posterior, now, int(cuenta["id"])),
    )

    suc_val = sucursal_id if sucursal_id > 0 else None
    obs = f"Redención aplicada a venta {consecutivo}"

    cur.execute(
        """
        INSERT INTO lealtad_transacciones (
            cuenta_id, programa_id, empresa_id, sucursal_id, venta_id,
            tipo_transaccion, puntos, saldo_posterior, observaciones, created_by, created_at
        )
        VALUES (%s, %s, %s, %s, %s, 'REDENCION', %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            int(cuenta["id"]),
            int(cuenta["programa_id"]),
            empresa_id,
            suc_val,
            venta_id,
            -puntos_redimir,
            saldo_posterior,
            obs,
            usuario_id,
            now,
        ),
    )
    tx_id = int(cur.fetchone()["id"])

    cur.execute(
        """
        INSERT INTO lealtad_redenciones (
            cuenta_id, transaccion_id, empresa_id, sucursal_id, venta_id,
            puntos_redimidos, monto_descontado, moneda_id, estado,
            observaciones, created_by, created_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'APLICADA', %s, %s, %s)
        """,
        (
            int(cuenta["id"]),
            tx_id,
            empresa_id,
            suc_val,
            venta_id,
            puntos_redimir,
            monto_descontado,
            int(cuenta["moneda_referencia_id"]),
            obs,
            usuario_id,
            now,
        ),
    )
    return monto_descontado


def acumular_por_venta_tx(
    cur: Any,
    *,
    empresa_id: int,
    sucursal_id: int,
    cliente_id: int,
    usuario_id: int,
    venta_id: int,
    consecutivo: str,
    total_venta: float,
    fecha: datetime,
) -> None:
    """Acumula puntos automáticamente si el cliente es miembro de lealtad y aplica una regla."""
    if total_venta <= 0 or cliente_id <= 0 or empresa_id <= 0:
        return

    cur.execute(
        """
        SELECT id, pais_id, tipo_identificacion, numero_identificacion
        FROM tercero_maestro
        WHERE id = %s AND empresa_id = %s AND deleted_at IS NULL
        LIMIT 1
        """,
        (cliente_id, empresa_id),
    )
    tercero = cur.fetchone()
    if not tercero or str(tercero["numero_identificacion"]).strip() == CONSUMIDOR_FINAL_NUMERO_ID:
        return

    pais_id = _resolve_cliente_pais_id(cur, tercero)
    if pais_id is None:
        return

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
            str(tercero["tipo_identificacion"]).strip().upper(),
            str(tercero["numero_identificacion"]).strip().lower(),
        ),
    )
    miembro = cur.fetchone()
    if not miembro:
        return

    cur.execute(
        """
        SELECT lc.id, lc.programa_id, lc.saldo_puntos, lp.dias_vencimiento
        FROM lealtad_cuentas lc
        JOIN lealtad_programa_empresas lpe
          ON lpe.programa_id = lc.programa_id
         AND lpe.empresa_id = %s
         AND lpe.activo = TRUE
         AND lpe.permite_acumular = TRUE
        JOIN lealtad_programas lp
          ON lp.id = lc.programa_id
         AND lp.estado = 'ACTIVO'
         AND lp.deleted_at IS NULL
        WHERE lc.miembro_id = %s AND lc.estado = 'ACTIVA'
        ORDER BY lpe.es_programa_principal DESC, lp.es_sistema DESC, lc.id ASC
        LIMIT 1
        FOR UPDATE OF lc
        """,
        (empresa_id, int(miembro["id"])),
    )
    cuenta = cur.fetchone()
    if not cuenta:
        return

    cur.execute(
        """
        SELECT id, empresa_id, tipo_regla, monto_base, puntos_por_monto,
               compra_minima, fecha_inicio, fecha_fin, activo, deleted_at
        FROM lealtad_reglas
        WHERE programa_id = %s
          AND activo = TRUE
          AND deleted_at IS NULL
          AND (empresa_id IS NULL OR empresa_id = %s)
        ORDER BY prioridad ASC, id ASC
        """,
        (int(cuenta["programa_id"]), empresa_id),
    )
    reglas = cur.fetchall()

    ahora = fecha.astimezone(timezone.utc) if fecha.tzinfo else fecha.replace(tzinfo=timezone.utc)
    puntos, regla_id = calcular_puntos_por_reglas(total_venta, reglas, ahora)
    if puntos <= 0:
        return

    now = datetime.now(timezone.utc)
    nuevo_saldo = int(cuenta["saldo_puntos"]) + puntos
    cur.execute(
        """
        UPDATE lealtad_cuentas
        SET saldo_puntos = %s, updated_at = %s
        WHERE id = %s
        """,
        (nuevo_saldo, now, int(cuenta["id"])),
    )

    dias_venc = cuenta.get("dias_vencimiento")
    fecha_venc = ahora + timedelta(days=int(dias_venc)) if dias_venc and int(dias_venc) > 0 else None
    suc_val = sucursal_id if sucursal_id > 0 else None
    obs = f"Acumulación automática por venta {consecutivo}"

    cur.execute(
        """
        INSERT INTO lealtad_transacciones (
            cuenta_id, programa_id, empresa_id, sucursal_id, venta_id, regla_id,
            tipo_transaccion, puntos, saldo_posterior, fecha_vencimiento,
            observaciones, created_by, created_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, 'ACUMULACION', %s, %s, %s, %s, %s, %s)
        """,
        (
            int(cuenta["id"]),
            int(cuenta["programa_id"]),
            empresa_id,
            suc_val,
            venta_id,
            regla_id,
            puntos,
            nuevo_saldo,
            fecha_venc,
            obs,
            usuario_id,
            now,
        ),
    )


def revertir_por_venta_tx(
    cur: Any,
    *,
    empresa_id: int,
    sucursal_id: int,
    usuario_id: int,
    venta_id: int,
    consecutivo: str,
    motivo: str,
) -> None:
    """Revierte de forma idempotente puntos acumulados/redimidos al anular o eliminar una venta."""
    if venta_id <= 0:
        return

    cur.execute(
        """
        SELECT COUNT(*) AS total
        FROM lealtad_transacciones
        WHERE venta_id = %s AND tipo_transaccion = 'REVERSO'
        """,
        (venta_id,),
    )
    if int(cur.fetchone()["total"]) > 0:
        return

    cur.execute(
        """
        SELECT id, cuenta_id, programa_id, puntos
        FROM lealtad_transacciones
        WHERE venta_id = %s
          AND tipo_transaccion IN ('ACUMULACION', 'REDENCION')
        ORDER BY id ASC
        """,
        (venta_id,),
    )
    origs = cur.fetchall()
    if not origs:
        return

    now = datetime.now(timezone.utc)
    suc_val = sucursal_id if sucursal_id > 0 else None

    delta_por_cuenta: dict[int, int] = {}
    prog_por_cuenta: dict[int, int] = {}
    for row in origs:
        cid = int(row["cuenta_id"])
        delta_por_cuenta[cid] = delta_por_cuenta.get(cid, 0) + (-int(row["puntos"]))
        prog_por_cuenta[cid] = int(row["programa_id"])

    cur.execute(
        """
        UPDATE lealtad_redenciones
        SET estado = 'ANULADA'
        WHERE venta_id = %s AND estado = 'APLICADA'
        """,
        (venta_id,),
    )

    for cuenta_id, delta in delta_por_cuenta.items():
        if delta == 0:
            continue
        cur.execute(
            """
            SELECT id, saldo_puntos
            FROM lealtad_cuentas
            WHERE id = %s
            FOR UPDATE
            """,
            (cuenta_id,),
        )
        cuenta = cur.fetchone()
        if not cuenta:
            continue

        saldo_actual = int(cuenta["saldo_puntos"])
        nuevo_saldo = saldo_actual + delta
        puntos_reverso = delta
        if nuevo_saldo < 0:
            puntos_reverso = -saldo_actual
            nuevo_saldo = 0
        if puntos_reverso == 0:
            continue

        cur.execute(
            """
            UPDATE lealtad_cuentas
            SET saldo_puntos = %s, updated_at = %s
            WHERE id = %s
            """,
            (nuevo_saldo, now, cuenta_id),
        )

        obs = f"Reverso automático por {motivo} de venta {consecutivo}"
        cur.execute(
            """
            INSERT INTO lealtad_transacciones (
                cuenta_id, programa_id, empresa_id, sucursal_id, venta_id,
                tipo_transaccion, puntos, saldo_posterior, observaciones,
                created_by, created_at
            )
            VALUES (%s, %s, %s, %s, %s, 'REVERSO', %s, %s, %s, %s, %s)
            """,
            (
                cuenta_id,
                prog_por_cuenta[cuenta_id],
                empresa_id,
                suc_val,
                venta_id,
                puntos_reverso,
                nuevo_saldo,
                obs,
                usuario_id,
                now,
            ),
        )
