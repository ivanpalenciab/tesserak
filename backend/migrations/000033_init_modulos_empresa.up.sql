-- =====================================================================
-- 000033 - Catálogo de Módulos (modulos) y Feature Flags por Empresa
--          (modulo_empresa) administrados desde el Backoffice
-- Motor: PostgreSQL 14+
-- =====================================================================

CREATE TABLE modulos (
    id           INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    codigo       VARCHAR(40)  NOT NULL,
    nombre       VARCHAR(100) NOT NULL,
    descripcion  TEXT,
    orden        INT          NOT NULL DEFAULT 100,
    activo       BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX ux_modulos_codigo
    ON modulos (upper(codigo));

CREATE TABLE modulo_empresa (
    id                        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    empresa_id                INT          NOT NULL REFERENCES empresas (id) ON DELETE CASCADE,
    modulo_id                 INT          NOT NULL REFERENCES modulos (id) ON DELETE RESTRICT,
    activo                    BOOLEAN      NOT NULL DEFAULT TRUE,
    fecha_activacion          TIMESTAMPTZ  NOT NULL DEFAULT now(),
    fecha_desactivacion       TIMESTAMPTZ,
    updated_by_plataforma_id  BIGINT       REFERENCES plataforma_usuarios (id),
    created_at                TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at                TIMESTAMPTZ  NOT NULL DEFAULT now(),

    CONSTRAINT uq_modulo_empresa UNIQUE (empresa_id, modulo_id)
);

CREATE INDEX ix_modulo_empresa_empresa_activo
    ON modulo_empresa (empresa_id, activo);

-- Semilla de módulos funcionales de Tesserak
INSERT INTO modulos (codigo, nombre, descripcion, orden, activo) VALUES
    ('CRM',        'CRM',               'Gestión de leads, oportunidades, campañas y seguimiento comercial.', 10, TRUE),
    ('VENTAS',     'Ventas',            'Facturación, salidas de inventario y redención de puntos.',          20, TRUE),
    ('LEALTAD',    'Lealtad',           'Planes de fidelización, miembros, cuentas de puntos y redenciones.', 30, TRUE),
    ('TERCEROS',   'Terceros',          'Maestro de clientes, proveedores y empleados.',                      40, TRUE),
    ('PRODUCTOS',  'Productos',         'Catálogo de productos, servicios, categorías, marcas e impuestos.',  50, TRUE),
    ('PRECIOS',    'Listas de precios', 'Esquemas comerciales de precios con vigencias y escalas.',           60, TRUE),
    ('COMPRAS',    'Compras',           'Registro de compras a proveedores y entradas de inventario.',        70, TRUE),
    ('INVENTARIO', 'Inventario',        'Ubicaciones, stock materializado, ajustes y traslados.',            80, TRUE)
ON CONFLICT DO NOTHING;

-- Backfill: activar todos los módulos para las empresas existentes
INSERT INTO modulo_empresa (empresa_id, modulo_id, activo, fecha_activacion)
SELECT e.id, m.id, TRUE, now()
FROM empresas e
CROSS JOIN modulos m
WHERE e.deleted_at IS NULL
ON CONFLICT (empresa_id, modulo_id) DO NOTHING;
