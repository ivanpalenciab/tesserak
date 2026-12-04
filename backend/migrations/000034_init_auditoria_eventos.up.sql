-- =====================================================================
-- 000034 - Auditoría Unificada de Eventos (Plataforma Interna + API Externa)
-- Tabla append-only (inmutable) para diferenciar cambios realizados desde
-- la plataforma web interna vs. integraciones externas (API, Shopify, WooCommerce).
-- Motor: PostgreSQL 14+
-- =====================================================================

CREATE TABLE auditoria_eventos (
    id                 BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    empresa_id         INT          REFERENCES empresas (id),
    sucursal_id        INT,
    usuario_id         BIGINT       REFERENCES usuarios (id),
    origen             VARCHAR(30)  NOT NULL,
    canal_detalle      VARCHAR(60),
    accion             VARCHAR(30)  NOT NULL,
    entidad_tipo       VARCHAR(60)  NOT NULL,
    entidad_id         BIGINT,
    referencia_externa VARCHAR(120),
    idempotency_key    VARCHAR(120),
    request_id         VARCHAR(64)  NOT NULL,
    metodo_http        VARCHAR(10)  NOT NULL,
    ruta               VARCHAR(255) NOT NULL,
    status_code        SMALLINT     NOT NULL,
    exitoso            BOOLEAN      NOT NULL DEFAULT TRUE,
    error_code         VARCHAR(80),
    duracion_ms        INT          NOT NULL DEFAULT 0,
    ip_origen          VARCHAR(64),
    user_agent         VARCHAR(255),
    detalle_json       JSONB        NOT NULL DEFAULT '{}'::jsonb,
    created_at         TIMESTAMPTZ  NOT NULL DEFAULT now(),

    CONSTRAINT ck_auditoria_eventos_origen
        CHECK (origen IN (
            'PLATAFORMA_WEB',
            'API_EXTERNA',
            'WEBHOOK_SHOPIFY',
            'WEBHOOK_WOOCOMMERCE',
            'SISTEMA'
        )),
    CONSTRAINT ck_auditoria_eventos_accion
        CHECK (accion IN ('CREATE', 'UPDATE', 'DELETE', 'AUTH', 'REQUEST_ERROR')),
    CONSTRAINT ck_auditoria_eventos_duracion
        CHECK (duracion_ms >= 0)
);

CREATE INDEX ix_auditoria_eventos_empresa_fecha
    ON auditoria_eventos (empresa_id, created_at DESC, id DESC);

CREATE INDEX ix_auditoria_eventos_empresa_origen
    ON auditoria_eventos (empresa_id, origen, created_at DESC);

CREATE INDEX ix_auditoria_eventos_entidad
    ON auditoria_eventos (empresa_id, entidad_tipo, entidad_id)
    WHERE entidad_id IS NOT NULL;

CREATE INDEX ix_auditoria_eventos_request_id
    ON auditoria_eventos (request_id);
