-- Administrative tables for an existing PJSIP realtime schema.
-- Create conjuntos, residentes, and equipos before assigning extensions.

CREATE TABLE IF NOT EXISTS conjuntos (
    id              BIGSERIAL PRIMARY KEY,
    id_conjunto     VARCHAR(40) NOT NULL UNIQUE,
    nombre          VARCHAR(100) NOT NULL,
    id_hex          VARCHAR(40) NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS panel_users (
    id              BIGSERIAL PRIMARY KEY,
    username        VARCHAR(64) NOT NULL,
    password_hash   TEXT NOT NULL,
    role            VARCHAR(20) NOT NULL,
    id_conjunto     VARCHAR(40),
    active          BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_panel_users_complex
        FOREIGN KEY (id_conjunto)
        REFERENCES conjuntos(id_conjunto)
        ON DELETE RESTRICT,
    CONSTRAINT chk_panel_users_role
        CHECK (role IN ('admin', 'equipos')),
    CONSTRAINT chk_panel_users_complex_scope
        CHECK (
            (role = 'admin' AND id_conjunto IS NULL)
            OR (role = 'equipos' AND id_conjunto IS NOT NULL)
        )
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_panel_users_username
    ON panel_users (LOWER(username));

CREATE TABLE IF NOT EXISTS residentes (
    id                      BIGSERIAL PRIMARY KEY,
    id_residente            VARCHAR(40) NOT NULL,
    nombres                 VARCHAR(100) NOT NULL,
    apellidos               VARCHAR(100) NOT NULL,
    id_conjunto             VARCHAR(40) NOT NULL,
    id_unidad_habitacional  VARCHAR(40),
    CONSTRAINT fk_residentes_conjunto
        FOREIGN KEY (id_conjunto)
        REFERENCES conjuntos(id_conjunto)
        ON DELETE RESTRICT,
    CONSTRAINT uq_residentes_id_conjunto
        UNIQUE (id_residente, id_conjunto)
);

CREATE TABLE IF NOT EXISTS equipos (
    id              BIGSERIAL PRIMARY KEY,
    id_equipo       VARCHAR(100),
    nombre          VARCHAR(100) NOT NULL,
    detalle         TEXT,
    id_conjunto     VARCHAR(40) NOT NULL,
    CONSTRAINT fk_equipos_conjunto
        FOREIGN KEY (id_conjunto)
        REFERENCES conjuntos(id_conjunto)
        ON DELETE RESTRICT,
    CONSTRAINT uq_equipos_id_conjunto
        UNIQUE (id_equipo, id_conjunto)
);

CREATE TABLE IF NOT EXISTS endpoint_info (
    id              BIGSERIAL PRIMARY KEY,
    id_cliente      VARCHAR(100) NOT NULL UNIQUE,
    id_equipo       VARCHAR(100) NOT NULL,
    id_residente    VARCHAR(40),
    id_conjunto     VARCHAR(40) NOT NULL,
    extension       VARCHAR(40) NOT NULL,
    CONSTRAINT fk_endpoint_info_pjsip
        FOREIGN KEY (id_cliente)
        REFERENCES ps_endpoints(id)
        ON DELETE CASCADE,
    CONSTRAINT fk_endpoint_info_equipo_conjunto
        FOREIGN KEY (id_equipo, id_conjunto)
        REFERENCES equipos(id_equipo, id_conjunto)
        ON DELETE RESTRICT,
    CONSTRAINT fk_endpoint_info_residente_conjunto
        FOREIGN KEY (id_residente, id_conjunto)
        REFERENCES residentes(id_residente, id_conjunto)
        ON DELETE RESTRICT,
    CONSTRAINT uq_endpoint_info_equipo_conjunto
        UNIQUE (id_equipo, id_conjunto),
    CONSTRAINT fk_endpoint_info_conjunto
        FOREIGN KEY (id_conjunto)
        REFERENCES conjuntos(id_conjunto)
        ON DELETE RESTRICT,
    CONSTRAINT uq_endpoint_conjunto_extension
        UNIQUE (id_conjunto, extension)
);

CREATE INDEX IF NOT EXISTS idx_endpoint_info_extension
    ON endpoint_info(extension);

CREATE TABLE IF NOT EXISTS endpoint_status (
    id                  BIGINT PRIMARY KEY,
    tipo                VARCHAR(20) NOT NULL,
    estado              BOOLEAN NOT NULL DEFAULT TRUE,
    fecha_actualizacion TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_endpoint_status_endpoint
        FOREIGN KEY (id)
        REFERENCES endpoint_info(id)
        ON DELETE CASCADE,
    CONSTRAINT chk_endpoint_status_tipo
        CHECK (tipo IN ('client', 'internal'))
);
