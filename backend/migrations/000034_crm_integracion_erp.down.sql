-- =====================================================================
-- 000034 - Rollback integración CRM <-> ERP
-- =====================================================================

DROP TABLE IF EXISTS crm_cotizacion_detalles;
DROP TABLE IF EXISTS crm_cotizaciones;
DROP TABLE IF EXISTS crm_oportunidad_items;

DROP INDEX IF EXISTS ix_crm_oportunidades_empresa_venta;
DROP INDEX IF EXISTS ix_crm_oportunidades_empresa_tercero;

ALTER TABLE crm_oportunidades
    DROP CONSTRAINT IF EXISTS fk_crm_oportunidades_venta_empresa,
    DROP CONSTRAINT IF EXISTS fk_crm_oportunidades_lista_precio_empresa,
    DROP CONSTRAINT IF EXISTS fk_crm_oportunidades_tercero_empresa;

ALTER TABLE crm_oportunidades
    DROP COLUMN IF EXISTS venta_id,
    DROP COLUMN IF EXISTS lista_precio_id,
    DROP COLUMN IF EXISTS tercero_id;

DELETE FROM tipos_documento WHERE codigo = 'COTIZACION';
