-- =====================================================================
-- 000036 - Control de entregas y despacho de ventas
--          (ven_entregas y ven_entrega_historial)
-- Motor: PostgreSQL 14+
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. Cabecera: ven_entregas
-- ---------------------------------------------------------------------
CREATE TABLE ven_entregas (
    id                     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    empresa_id             INT          NOT NULL REFERENCES empresas (id),
    venta_id               BIGINT       NOT NULL,
    sucursal_id            INT          NOT NULL,
    estado_entrega         VARCHAR(30)  NOT NULL DEFAULT 'PENDIENTE',
    tipo_entrega           VARCHAR(30)  NOT NULL DEFAULT 'RETIRO_TIENDA',
    direccion_entrega      VARCHAR(255),
    receptor_nombre        VARCHAR(150),
    receptor_telefono      VARCHAR(50),
    transportadora         VARCHAR(100),
    numero_guia            VARCHAR(100),
    fecha_estimada_entrega TIMESTAMPTZ,
    fecha_entrega_real     TIMESTAMPTZ,
    usuario_responsable_id BIGINT       REFERENCES usuarios (id),
    observaciones          TEXT,
    created_at             TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at             TIMESTAMPTZ  NOT NULL DEFAULT now(),
    deleted_at             TIMESTAMPTZ,

    CONSTRAINT uq_ven_entregas_id_empresa UNIQUE (id, empresa_id),
    CONSTRAINT fk_ven_entregas_venta_empresa
        FOREIGN KEY (venta_id, empresa_id) REFERENCES ven_ventas (id, empresa_id),
    CONSTRAINT fk_ven_entregas_sucursal_empresa
        FOREIGN KEY (sucursal_id, empresa_id) REFERENCES sucursales (id, empresa_id),
    CONSTRAINT ck_ven_entregas_estado
        CHECK (estado_entrega IN (
            'PENDIENTE',
            'CONFIRMADO',
            'EMPACANDO',
            'LISTO_PARA_ENVIO',
            'EN_CAMINO',
            'ENTREGADO',
            'ENTREGA_PARCIAL',
            'DEVUELTO',
            'CANCELADO'
        )),
    CONSTRAINT ck_ven_entregas_tipo
        CHECK (tipo_entrega IN ('RETIRO_TIENDA', 'DOMICILIO', 'TRANSPORTADORA'))
);

CREATE INDEX ix_ven_entregas_empresa_estado
    ON ven_entregas (empresa_id, estado_entrega)
    WHERE deleted_at IS NULL;

CREATE INDEX ix_ven_entregas_empresa_venta
    ON ven_entregas (empresa_id, venta_id)
    WHERE deleted_at IS NULL;

CREATE INDEX ix_ven_entregas_empresa_sucursal
    ON ven_entregas (empresa_id, sucursal_id)
    WHERE deleted_at IS NULL;

CREATE INDEX ix_ven_entregas_deleted_at
    ON ven_entregas (deleted_at);

-- ---------------------------------------------------------------------
-- 2. Bitácora inmutable: ven_entrega_historial
-- ---------------------------------------------------------------------
CREATE TABLE ven_entrega_historial (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    empresa_id      INT         NOT NULL REFERENCES empresas (id),
    entrega_id      BIGINT      NOT NULL,
    estado_anterior VARCHAR(30),
    estado_nuevo    VARCHAR(30) NOT NULL,
    observaciones   TEXT,
    usuario_id      BIGINT      NOT NULL REFERENCES usuarios (id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT fk_ven_entrega_historial_entrega_empresa
        FOREIGN KEY (entrega_id, empresa_id) REFERENCES ven_entregas (id, empresa_id) ON DELETE CASCADE,
    CONSTRAINT ck_ven_entrega_historial_estado_nuevo
        CHECK (estado_nuevo IN (
            'PENDIENTE',
            'CONFIRMADO',
            'EMPACANDO',
            'LISTO_PARA_ENVIO',
            'EN_CAMINO',
            'ENTREGADO',
            'ENTREGA_PARCIAL',
            'DEVUELTO',
            'CANCELADO'
        ))
);

CREATE INDEX ix_ven_entrega_historial_entrega
    ON ven_entrega_historial (entrega_id, created_at DESC);

-- ---------------------------------------------------------------------
-- 3. Backfill: crear registro de entrega PENDIENTE para ventas activas existentes
-- ---------------------------------------------------------------------
INSERT INTO ven_entregas (
    empresa_id,
    venta_id,
    sucursal_id,
    estado_entrega,
    tipo_entrega,
    usuario_responsable_id,
    observaciones
)
SELECT
    v.empresa_id,
    v.id,
    v.sucursal_id,
    'PENDIENTE',
    'RETIRO_TIENDA',
    v.usuario_id,
    'Registro inicial de entrega generado automáticamente'
FROM ven_ventas v
WHERE v.deleted_at IS NULL
  AND v.estado <> 'ANULADA'
  AND NOT EXISTS (
      SELECT 1
      FROM ven_entregas e
      WHERE e.venta_id = v.id
        AND e.empresa_id = v.empresa_id
        AND e.deleted_at IS NULL
  );

INSERT INTO ven_entrega_historial (
    empresa_id,
    entrega_id,
    estado_anterior,
    estado_nuevo,
    observaciones,
    usuario_id
)
SELECT
    e.empresa_id,
    e.id,
    NULL,
    e.estado_entrega,
    'Estado inicial de entrega',
    COALESCE(e.usuario_responsable_id, v.usuario_id)
FROM ven_entregas e
JOIN ven_ventas v ON v.id = e.venta_id AND v.empresa_id = e.empresa_id
WHERE NOT EXISTS (
    SELECT 1
    FROM ven_entrega_historial h
    WHERE h.entrega_id = e.id
);
