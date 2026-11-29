-- =====================================================================
-- 000032 - Control Plane: Usuarios de Plataforma (Backoffice)
--   * plataforma_roles, plataforma_permisos, plataforma_rol_permisos
--   * plataforma_usuarios (semilla SUPER_ADMIN: ivanpalencia)
--   * plataforma_auditoria (append-only audit log)
-- Motor: PostgreSQL 14+
-- =====================================================================

-- ---------------------------------------------------------------------
-- plataforma_roles
-- ---------------------------------------------------------------------
CREATE TABLE plataforma_roles (
    id           INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    codigo       VARCHAR(40)  NOT NULL,
    nombre       VARCHAR(100) NOT NULL,
    descripcion  TEXT,
    es_sistema   BOOLEAN      NOT NULL DEFAULT TRUE,
    activo       BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX ux_plataforma_roles_codigo
    ON plataforma_roles (upper(codigo));

-- ---------------------------------------------------------------------
-- plataforma_permisos
-- ---------------------------------------------------------------------
CREATE TABLE plataforma_permisos (
    id           INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    codigo       VARCHAR(80)  NOT NULL,
    nombre       VARCHAR(120) NOT NULL,
    descripcion  TEXT,
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX ux_plataforma_permisos_codigo
    ON plataforma_permisos (lower(codigo));

-- ---------------------------------------------------------------------
-- plataforma_rol_permisos (N:M)
-- ---------------------------------------------------------------------
CREATE TABLE plataforma_rol_permisos (
    rol_id      INT NOT NULL REFERENCES plataforma_roles (id) ON DELETE CASCADE,
    permiso_id  INT NOT NULL REFERENCES plataforma_permisos (id) ON DELETE CASCADE,
    PRIMARY KEY (rol_id, permiso_id)
);

-- ---------------------------------------------------------------------
-- plataforma_usuarios
-- ---------------------------------------------------------------------
CREATE TABLE plataforma_usuarios (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    uuid            UUID         NOT NULL DEFAULT gen_random_uuid(),
    rol_id          INT          NOT NULL REFERENCES plataforma_roles (id),
    nombre_usuario  VARCHAR(50)  NOT NULL,
    nombres         VARCHAR(100) NOT NULL,
    apellidos       VARCHAR(100) NOT NULL,
    email           VARCHAR(255) NOT NULL,
    password_hash   VARCHAR(255) NOT NULL,
    mfa_habilitado  BOOLEAN      NOT NULL DEFAULT FALSE,
    mfa_secreto     VARCHAR(255),
    activo          BOOLEAN      NOT NULL DEFAULT TRUE,
    ultimo_login_at TIMESTAMPTZ,
    created_by      BIGINT       REFERENCES plataforma_usuarios (id),
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    deleted_at      TIMESTAMPTZ
);

CREATE UNIQUE INDEX ux_plataforma_usuarios_uuid
    ON plataforma_usuarios (uuid);

CREATE UNIQUE INDEX ux_plataforma_usuarios_username
    ON plataforma_usuarios (lower(nombre_usuario))
    WHERE deleted_at IS NULL;

CREATE UNIQUE INDEX ux_plataforma_usuarios_email
    ON plataforma_usuarios (lower(email))
    WHERE deleted_at IS NULL;

-- ---------------------------------------------------------------------
-- plataforma_auditoria (Append-only Audit Log)
-- ---------------------------------------------------------------------
CREATE TABLE plataforma_auditoria (
    id                     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    plataforma_usuario_id  BIGINT      NOT NULL REFERENCES plataforma_usuarios (id),
    empresa_objetivo_id    INT         REFERENCES empresas (id),
    accion                 VARCHAR(80) NOT NULL,
    entidad_tipo           VARCHAR(50) NOT NULL,
    entidad_id             BIGINT,
    detalle_json           JSONB       NOT NULL DEFAULT '{}'::jsonb,
    ip_origen              INET,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_plataforma_auditoria_fecha
    ON plataforma_auditoria (created_at DESC, id DESC);

CREATE INDEX ix_plataforma_auditoria_empresa
    ON plataforma_auditoria (empresa_objetivo_id, created_at DESC)
    WHERE empresa_objetivo_id IS NOT NULL;

CREATE INDEX ix_plataforma_auditoria_usuario
    ON plataforma_auditoria (plataforma_usuario_id, created_at DESC);

-- ---------------------------------------------------------------------
-- Semillas: Roles, Permisos y Operador inicial SUPER_ADMIN
-- ---------------------------------------------------------------------
INSERT INTO plataforma_roles (codigo, nombre, descripcion, es_sistema, activo) VALUES
    ('SUPER_ADMIN', 'Super Administrador', 'Control total sobre empresas, módulos, planes del sistema, operadores y auditoría.', TRUE, TRUE),
    ('ONBOARDING',  'Onboarding',          'Creación y configuración inicial de empresas, usuarios administradores y módulos.', TRUE, TRUE),
    ('SOPORTE',     'Soporte',             'Consulta de empresas, estado de módulos y auditoría operativa.', TRUE, TRUE),
    ('FACTURACION', 'Facturación',         'Gestión de activación de módulos y planes del sistema.', TRUE, TRUE)
ON CONFLICT DO NOTHING;

INSERT INTO plataforma_permisos (codigo, nombre, descripcion) VALUES
    ('empresas:ver',                   'Ver empresas',                  'Listar y consultar empresas registradas en la plataforma.'),
    ('empresas:crear',                 'Crear empresas',                'Crear nuevas empresas, sucursal inicial y usuario administrador.'),
    ('empresas:editar',                'Editar empresas',               'Modificar datos o activar/suspender empresas.'),
    ('modulos:administrar',            'Administrar módulos',           'Activar o desactivar módulos contratados por empresa.'),
    ('planes:administrar',             'Administrar planes',            'Administrar planes globales del sistema, reglas, conciliación y vencimientos.'),
    ('usuarios_plataforma:administrar','Administrar operadores',        'Crear, editar y suspender usuarios del backoffice.'),
    ('auditoria:ver',                  'Ver auditoría',                 'Consultar el registro inmutable de acciones del backoffice.')
ON CONFLICT DO NOTHING;

-- SUPER_ADMIN recibe todos los permisos
INSERT INTO plataforma_rol_permisos (rol_id, permiso_id)
SELECT r.id, p.id
FROM plataforma_roles r
CROSS JOIN plataforma_permisos p
WHERE r.codigo = 'SUPER_ADMIN'
ON CONFLICT DO NOTHING;

-- ONBOARDING
INSERT INTO plataforma_rol_permisos (rol_id, permiso_id)
SELECT r.id, p.id
FROM plataforma_roles r
JOIN plataforma_permisos p ON p.codigo IN ('empresas:ver', 'empresas:crear', 'empresas:editar', 'modulos:administrar')
WHERE r.codigo = 'ONBOARDING'
ON CONFLICT DO NOTHING;

-- SOPORTE
INSERT INTO plataforma_rol_permisos (rol_id, permiso_id)
SELECT r.id, p.id
FROM plataforma_roles r
JOIN plataforma_permisos p ON p.codigo IN ('empresas:ver', 'auditoria:ver')
WHERE r.codigo = 'SOPORTE'
ON CONFLICT DO NOTHING;

-- FACTURACION
INSERT INTO plataforma_rol_permisos (rol_id, permiso_id)
SELECT r.id, p.id
FROM plataforma_roles r
JOIN plataforma_permisos p ON p.codigo IN ('empresas:ver', 'modulos:administrar', 'planes:administrar')
WHERE r.codigo = 'FACTURACION'
ON CONFLICT DO NOTHING;

-- Primer operador SUPER_ADMIN: ivanpalencia (ivapabe3001@gmail.com)
INSERT INTO plataforma_usuarios (
    rol_id,
    nombre_usuario,
    nombres,
    apellidos,
    email,
    password_hash,
    activo
)
SELECT
    r.id,
    'ivanpalencia',
    'Ivan',
    'Palencia',
    'ivapabe3001@gmail.com',
    '$2a$10$QPhbVipetZ33tkl0LcMoHu4YrI44Ze.QVs.uBrHWlHBkxLV9bUMWK',
    TRUE
FROM plataforma_roles r
WHERE r.codigo = 'SUPER_ADMIN'
  AND NOT EXISTS (
      SELECT 1 FROM plataforma_usuarios
      WHERE lower(nombre_usuario) = 'ivanpalencia' AND deleted_at IS NULL
  );
