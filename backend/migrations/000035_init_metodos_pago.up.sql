-- =====================================================================
-- 000035 - Métodos de pago aceptados por empresa (metodos_pago)
--          + registro de metodo_pago_id en ven_ventas
--          + método por defecto "Efectivo" para empresas existentes y nuevas
-- Motor: PostgreSQL 14+
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. Tabla metodos_pago (multi-tenant con FK a empresas y soft delete)
-- ---------------------------------------------------------------------
CREATE TABLE metodos_pago (
    id          INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    empresa_id  INT          NOT NULL REFERENCES empresas (id),
    nombre      VARCHAR(100) NOT NULL,
    descripcion VARCHAR(255),
    es_defecto  BOOLEAN      NOT NULL DEFAULT FALSE,
    activo      BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    deleted_at  TIMESTAMPTZ,

    CONSTRAINT uq_metodos_pago_id_empresa UNIQUE (id, empresa_id)
);

CREATE UNIQUE INDEX ux_metodos_pago_empresa_nombre
    ON metodos_pago (empresa_id, lower(nombre))
    WHERE deleted_at IS NULL;

CREATE INDEX ix_metodos_pago_empresa_activo
    ON metodos_pago (empresa_id, activo)
    WHERE deleted_at IS NULL;

CREATE INDEX ix_metodos_pago_deleted_at
    ON metodos_pago (deleted_at);

-- ---------------------------------------------------------------------
-- 2. Backfill: crear "Efectivo" por defecto para todas las empresas existentes
-- ---------------------------------------------------------------------
INSERT INTO metodos_pago (empresa_id, nombre, descripcion, es_defecto, activo)
SELECT
    e.id,
    'Efectivo',
    'Pago en dinero en efectivo (método por defecto)',
    TRUE,
    TRUE
FROM empresas e
WHERE e.deleted_at IS NULL
  AND NOT EXISTS (
      SELECT 1
      FROM metodos_pago mp
      WHERE mp.empresa_id = e.id
        AND lower(mp.nombre) = 'efectivo'
        AND mp.deleted_at IS NULL
  )
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------
-- 3. Trigger: toda empresa nueva nace con el método de pago "Efectivo"
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_empresas_crear_metodo_pago_efectivo()
RETURNS TRIGGER AS $$
BEGIN
    INSERT INTO metodos_pago (empresa_id, nombre, descripcion, es_defecto, activo)
    SELECT NEW.id, 'Efectivo', 'Pago en dinero en efectivo (método por defecto)', TRUE, TRUE
    WHERE NOT EXISTS (
        SELECT 1
        FROM metodos_pago mp
        WHERE mp.empresa_id = NEW.id
          AND lower(mp.nombre) = 'efectivo'
          AND mp.deleted_at IS NULL
    );
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_empresas_crear_metodo_pago_efectivo ON empresas;
CREATE TRIGGER trg_empresas_crear_metodo_pago_efectivo
    AFTER INSERT ON empresas
    FOR EACH ROW
    EXECUTE FUNCTION fn_empresas_crear_metodo_pago_efectivo();

-- ---------------------------------------------------------------------
-- 4. Vincular ven_ventas con metodos_pago (FK compuesta multi-tenant)
-- ---------------------------------------------------------------------
ALTER TABLE ven_ventas
    ADD COLUMN IF NOT EXISTS metodo_pago_id INT;

ALTER TABLE ven_ventas
    ADD CONSTRAINT fk_ven_ventas_metodo_pago_empresa
        FOREIGN KEY (metodo_pago_id, empresa_id) REFERENCES metodos_pago (id, empresa_id);

CREATE INDEX ix_ven_ventas_empresa_metodo_pago
    ON ven_ventas (empresa_id, metodo_pago_id)
    WHERE deleted_at IS NULL AND metodo_pago_id IS NOT NULL;

-- Backfill ventas históricas sin método de pago al "Efectivo" de su empresa
UPDATE ven_ventas v
SET metodo_pago_id = mp.id
FROM metodos_pago mp
WHERE mp.empresa_id = v.empresa_id
  AND lower(mp.nombre) = 'efectivo'
  AND mp.deleted_at IS NULL
  AND v.metodo_pago_id IS NULL;
