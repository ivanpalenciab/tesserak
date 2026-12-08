-- =====================================================================
-- 000035 - Rollback metodos_pago y metodo_pago_id en ven_ventas
-- =====================================================================

DROP INDEX IF EXISTS ix_ven_ventas_empresa_metodo_pago;

ALTER TABLE ven_ventas
    DROP CONSTRAINT IF EXISTS fk_ven_ventas_metodo_pago_empresa;

ALTER TABLE ven_ventas
    DROP COLUMN IF EXISTS metodo_pago_id;

DROP TRIGGER IF EXISTS trg_empresas_crear_metodo_pago_efectivo ON empresas;
DROP FUNCTION IF EXISTS fn_empresas_crear_metodo_pago_efectivo();

DROP TABLE IF EXISTS metodos_pago;
