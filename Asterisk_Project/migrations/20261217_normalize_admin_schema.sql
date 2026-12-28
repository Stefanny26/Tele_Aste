-- Starts the administrative tables empty.
-- Keeps existing PJSIP configuration, contacts, and dialplan rows.
-- Back up the database before applying this migration.

BEGIN;

LOCK TABLE
    ps_endpoints,
    ps_auths,
    ps_aors,
    ps_contacts,
    endpoint_info,
    endpoint_status,
    id_conjuntos
IN ACCESS EXCLUSIVE MODE;

DROP TABLE IF EXISTS endpoint_status;

DO $$
DECLARE
    foreign_key RECORD;
BEGIN
    FOR foreign_key IN
        SELECT
            constraint_table.conrelid::regclass AS table_name,
            constraint_table.conname
        FROM pg_constraint AS constraint_table
        WHERE constraint_table.contype = 'f'
          AND constraint_table.confrelid = 'endpoint_info'::regclass
    LOOP
        EXECUTE format(
            'ALTER TABLE %s DROP CONSTRAINT %I',
            foreign_key.table_name,
            foreign_key.conname
        );
    END LOOP;
END
$$;

DROP TABLE endpoint_info;
DROP TABLE id_conjuntos;

CREATE TABLE conjuntos (
    id              BIGSERIAL PRIMARY KEY,
    id_conjunto     VARCHAR(40) NOT NULL UNIQUE,
    nombre          VARCHAR(100) NOT NULL,
    id_hex          VARCHAR(40) NOT NULL UNIQUE
);

CREATE TABLE residentes (
    id                      BIGSERIAL PRIMARY KEY,
    id_residente            VARCHAR(40) NOT NULL UNIQUE,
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

CREATE TABLE equipos (
    id              BIGSERIAL PRIMARY KEY,
    id_equipo       VARCHAR(100) NOT NULL UNIQUE,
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

CREATE TABLE endpoint_info (
    id              BIGSERIAL PRIMARY KEY,
    id_cliente      VARCHAR(100) NOT NULL UNIQUE,
    id_equipo       VARCHAR(100) NOT NULL UNIQUE,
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
    CONSTRAINT fk_endpoint_info_conjunto
        FOREIGN KEY (id_conjunto)
        REFERENCES conjuntos(id_conjunto)
        ON DELETE RESTRICT,
    CONSTRAINT uq_endpoint_conjunto_extension
        UNIQUE (id_conjunto, extension)
);

CREATE INDEX idx_endpoint_info_extension
    ON endpoint_info(extension);

CREATE TABLE endpoint_status (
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

GRANT ALL PRIVILEGES
ON ALL TABLES IN SCHEMA public
TO asterisk;

GRANT ALL PRIVILEGES
ON ALL SEQUENCES IN SCHEMA public
TO asterisk;

COMMIT;
