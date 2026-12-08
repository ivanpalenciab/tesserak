-- =====================================================================
-- 000034 - Integración CRM <-> ERP:
--   - Tipo de documento COTIZACION en tipos_documento
--   - Vínculo de crm_oportunidades con tercero_maestro, listas_precios y ven_ventas
--   - crm_oportunidad_items (productos/servicios cotizados en oportunidad)
--   - crm_cotizaciones y crm_cotizacion_detalles (propuestas con versionado)
-- Motor: PostgreSQL 14+
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. Tipo de documento COTIZACION para generación de consecutivos
-- ---------------------------------------------------------------------
INSERT INTO tipos_documento (codigo, nombre, descripcion, prefijo_defecto, activo)
VALUES (
    'COTIZACION',
    'Cotizaciones CRM',
    'Propuestas y cotizaciones comerciales generadas desde oportunidades CRM',
    'COT',
    TRUE
)
ON CONFLICT (codigo) DO NOTHING;

-- ---------------------------------------------------------------------
-- 2. Columnas ERP en crm_oportunidades
-- ---------------------------------------------------------------------
ALTER TABLE crm_oportunidades
    ADD COLUMN IF NOT EXISTS tercero_id      BIGINT,
    ADD COLUMN IF NOT EXISTS lista_precio_id INT,
    ADD COLUMN IF NOT EXISTS venta_id        BIGINT;

ALTER TABLE crm_oportunidades
    ADD CONSTRAINT fk_crm_oportunidades_tercero_empresa
        FOREIGN KEY (tercero_id, empresa_id) REFERENCES tercero_maestro (id, empresa_id),
    ADD CONSTRAINT fk_crm_oportunidades_lista_precio_empresa
        FOREIGN KEY (lista_precio_id, empresa_id) REFERENCES listas_precios (id, empresa_id),
    ADD CONSTRAINT fk_crm_oportunidades_venta_empresa
        FOREIGN KEY (venta_id, empresa_id) REFERENCES ven_ventas (id, empresa_id);

CREATE INDEX ix_crm_oportunidades_empresa_tercero
    ON crm_oportunidades (empresa_id, tercero_id)
    WHERE deleted_at IS NULL AND tercero_id IS NOT NULL;

CREATE INDEX ix_crm_oportunidades_empresa_venta
    ON crm_oportunidades (empresa_id, venta_id)
    WHERE deleted_at IS NULL AND venta_id IS NOT NULL;

-- ---------------------------------------------------------------------
-- 3. crm_oportunidad_items
-- ---------------------------------------------------------------------
CREATE TABLE crm_oportunidad_items (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    empresa_id      INT           NOT NULL REFERENCES empresas (id),
    oportunidad_id  BIGINT        NOT NULL,
    articulo_id     INT           NOT NULL,
    lista_precio_id INT,
    descripcion     VARCHAR(255),
    cantidad        NUMERIC(14,4) NOT NULL DEFAULT 1,
    precio_unitario NUMERIC(14,4) NOT NULL DEFAULT 0,
    descuento_pct   NUMERIC(5,2)  NOT NULL DEFAULT 0,
    impuesto_pct    NUMERIC(5,2)  NOT NULL DEFAULT 0,
    subtotal        NUMERIC(14,2) NOT NULL DEFAULT 0,
    impuesto        NUMERIC(14,2) NOT NULL DEFAULT 0,
    total           NUMERIC(14,2) NOT NULL DEFAULT 0,
    notas           TEXT,
    created_at      TIMESTAMPTZ   NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ   NOT NULL DEFAULT now(),

    CONSTRAINT ck_crm_oportunidad_items_cantidad CHECK (cantidad > 0),
    CONSTRAINT ck_crm_oportunidad_items_precio CHECK (precio_unitario >= 0),
    CONSTRAINT ck_crm_oportunidad_items_descuento CHECK (descuento_pct >= 0 AND descuento_pct <= 100),
    CONSTRAINT ck_crm_oportunidad_items_impuesto CHECK (impuesto_pct >= 0 AND impuesto_pct <= 100),
    CONSTRAINT ck_crm_oportunidad_items_totales CHECK (subtotal >= 0 AND impuesto >= 0 AND total >= 0),
    CONSTRAINT fk_crm_oportunidad_items_oportunidad_empresa
        FOREIGN KEY (oportunidad_id, empresa_id) REFERENCES crm_oportunidades (id, empresa_id) ON DELETE CASCADE,
    CONSTRAINT fk_crm_oportunidad_items_articulo_empresa
        FOREIGN KEY (articulo_id, empresa_id) REFERENCES articulos (id, empresa_id),
    CONSTRAINT fk_crm_oportunidad_items_lista_precio_empresa
        FOREIGN KEY (lista_precio_id, empresa_id) REFERENCES listas_precios (id, empresa_id)
);

CREATE INDEX ix_crm_oportunidad_items_oportunidad
    ON crm_oportunidad_items (oportunidad_id, empresa_id);

CREATE INDEX ix_crm_oportunidad_items_articulo
    ON crm_oportunidad_items (empresa_id, articulo_id);

-- ---------------------------------------------------------------------
-- 4. crm_cotizaciones
-- ---------------------------------------------------------------------
CREATE TABLE crm_cotizaciones (
    id                      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    empresa_id              INT           NOT NULL REFERENCES empresas (id),
    sucursal_id             INT,
    oportunidad_id          BIGINT        NOT NULL,
    tercero_id              BIGINT,
    lista_precio_id         INT,
    moneda_id               INT           REFERENCES monedas (id),
    consecutivo             VARCHAR(50)   NOT NULL,
    version                 INT           NOT NULL DEFAULT 1,
    estado                  VARCHAR(20)   NOT NULL DEFAULT 'BORRADOR',
    fecha_emision           DATE          NOT NULL DEFAULT CURRENT_DATE,
    fecha_validez           DATE,
    subtotal                NUMERIC(14,2) NOT NULL DEFAULT 0,
    total_descuento         NUMERIC(14,2) NOT NULL DEFAULT 0,
    total_impuesto          NUMERIC(14,2) NOT NULL DEFAULT 0,
    total                   NUMERIC(14,2) NOT NULL DEFAULT 0,
    condiciones_comerciales TEXT,
    notas                   TEXT,
    venta_id                BIGINT,
    created_by              BIGINT        NOT NULL REFERENCES usuarios (id),
    created_at              TIMESTAMPTZ   NOT NULL DEFAULT now(),
    updated_at              TIMESTAMPTZ   NOT NULL DEFAULT now(),
    deleted_at              TIMESTAMPTZ,

    CONSTRAINT uq_crm_cotizaciones_id_empresa UNIQUE (id, empresa_id),
    CONSTRAINT ck_crm_cotizaciones_version CHECK (version >= 1),
    CONSTRAINT ck_crm_cotizaciones_estado
        CHECK (estado IN ('BORRADOR', 'ENVIADA', 'APROBADA', 'RECHAZADA', 'VENCIDA')),
    CONSTRAINT ck_crm_cotizaciones_fechas
        CHECK (fecha_validez IS NULL OR fecha_validez >= fecha_emision),
    CONSTRAINT ck_crm_cotizaciones_totales
        CHECK (subtotal >= 0 AND total_descuento >= 0 AND total_impuesto >= 0 AND total >= 0),
    CONSTRAINT fk_crm_cotizaciones_sucursal_empresa
        FOREIGN KEY (sucursal_id, empresa_id) REFERENCES sucursales (id, empresa_id),
    CONSTRAINT fk_crm_cotizaciones_oportunidad_empresa
        FOREIGN KEY (oportunidad_id, empresa_id) REFERENCES crm_oportunidades (id, empresa_id),
    CONSTRAINT fk_crm_cotizaciones_tercero_empresa
        FOREIGN KEY (tercero_id, empresa_id) REFERENCES tercero_maestro (id, empresa_id),
    CONSTRAINT fk_crm_cotizaciones_lista_precio_empresa
        FOREIGN KEY (lista_precio_id, empresa_id) REFERENCES listas_precios (id, empresa_id),
    CONSTRAINT fk_crm_cotizaciones_venta_empresa
        FOREIGN KEY (venta_id, empresa_id) REFERENCES ven_ventas (id, empresa_id)
);

CREATE UNIQUE INDEX ux_crm_cotizaciones_empresa_consecutivo
    ON crm_cotizaciones (empresa_id, lower(consecutivo))
    WHERE deleted_at IS NULL;

CREATE INDEX ix_crm_cotizaciones_oportunidad
    ON crm_cotizaciones (empresa_id, oportunidad_id, version DESC)
    WHERE deleted_at IS NULL;

CREATE INDEX ix_crm_cotizaciones_estado
    ON crm_cotizaciones (empresa_id, estado)
    WHERE deleted_at IS NULL;

CREATE INDEX ix_crm_cotizaciones_deleted_at
    ON crm_cotizaciones (deleted_at);

-- ---------------------------------------------------------------------
-- 5. crm_cotizacion_detalles
-- ---------------------------------------------------------------------
CREATE TABLE crm_cotizacion_detalles (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    cotizacion_id   BIGINT        NOT NULL REFERENCES crm_cotizaciones (id) ON DELETE CASCADE,
    articulo_id     INT           NOT NULL REFERENCES articulos (id),
    descripcion     VARCHAR(255),
    cantidad        NUMERIC(14,4) NOT NULL,
    precio_unitario NUMERIC(14,4) NOT NULL,
    descuento_pct   NUMERIC(5,2)  NOT NULL DEFAULT 0,
    impuesto_pct    NUMERIC(5,2)  NOT NULL DEFAULT 0,
    subtotal        NUMERIC(14,2) NOT NULL DEFAULT 0,
    impuesto        NUMERIC(14,2) NOT NULL DEFAULT 0,
    total           NUMERIC(14,2) NOT NULL DEFAULT 0,

    CONSTRAINT ck_crm_cotizacion_detalles_cantidad CHECK (cantidad > 0),
    CONSTRAINT ck_crm_cotizacion_detalles_precio CHECK (precio_unitario >= 0),
    CONSTRAINT ck_crm_cotizacion_detalles_descuento CHECK (descuento_pct >= 0 AND descuento_pct <= 100),
    CONSTRAINT ck_crm_cotizacion_detalles_impuesto CHECK (impuesto_pct >= 0 AND impuesto_pct <= 100),
    CONSTRAINT ck_crm_cotizacion_detalles_totales CHECK (subtotal >= 0 AND impuesto >= 0 AND total >= 0)
);

CREATE INDEX ix_crm_cotizacion_detalles_cotizacion
    ON crm_cotizacion_detalles (cotizacion_id);
