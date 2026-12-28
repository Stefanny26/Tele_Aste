-- ============================================================
-- ESQUEMA REALTIME
-- ASTERISK + POSTGRESQL
-- ============================================================
--
-- Ejecutar:
--
-- psql -h localhost -U asterisk -d asterisk -f realtime.sql
--
-- ============================================================


-- ============================================================
-- 2. ENTIDADES ADMINISTRATIVAS
-- ============================================================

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


-- ============================================================
-- 5. PJSIP ENDPOINTS
-- ============================================================

CREATE TABLE IF NOT EXISTS ps_endpoints (

    -- Mismo ID que endpoint_info.id_cliente
    --
    -- Ejemplo:
    -- 0001K1001
    --
    id                            VARCHAR(100) PRIMARY KEY,

    transport                     VARCHAR(40),

    aors                          VARCHAR(100),

    auth                          VARCHAR(100),

    outbound_auth                 VARCHAR(100),

    mailboxes                     VARCHAR(200),

    context                       VARCHAR(40),

    callerid                      VARCHAR(255),

    disallow                      VARCHAR(200)
                                  DEFAULT 'all',

    allow                         VARCHAR(200)
                                  DEFAULT 'ulaw,alaw,g722',

    direct_media                  VARCHAR(3)
                                  DEFAULT 'yes',

    from_user                     VARCHAR(40),

    from_domain                   VARCHAR(40),

    dtmf_mode                     VARCHAR(20)
                                  DEFAULT 'rfc4733',

    rtp_symmetric                 VARCHAR(3)
                                  DEFAULT 'no',

    force_rport                   VARCHAR(3)
                                  DEFAULT 'yes',

    rewrite_contact               VARCHAR(3)
                                  DEFAULT 'no',

    ice_support                   VARCHAR(3)
                                  DEFAULT 'no',

    identify_by                   VARCHAR(40)
                                  DEFAULT 'username',

    send_rpid                     VARCHAR(3)
                                  DEFAULT 'yes',

    send_pai                      VARCHAR(3)
                                  DEFAULT 'yes',

    trust_id_outbound             VARCHAR(3)
                                  DEFAULT 'no',

    webrtc                        VARCHAR(3)
                                  DEFAULT 'no',

    use_avpf                      VARCHAR(3)
                                  DEFAULT 'no',

    dtls_auto_generate_cert       VARCHAR(3)
                                  DEFAULT 'no',

    media_use_received_transport  VARCHAR(3)
                                  DEFAULT 'no',

    rtcp_mux                      VARCHAR(3)
                                  DEFAULT 'no',

    media_encryption              VARCHAR(10)
                                  DEFAULT 'dtls',

    dtls_verify                   VARCHAR(20)
                                  DEFAULT 'fingerprint',

    dtls_setup                    VARCHAR(20)
                                  DEFAULT 'actpass'

);


-- ============================================================
-- 6. PJSIP AUTHS
-- ============================================================

CREATE TABLE IF NOT EXISTS ps_auths (

    -- Credenciales referenciadas desde ps_endpoints.auth.
    id          VARCHAR(100) PRIMARY KEY,

    auth_type   VARCHAR(40)
                DEFAULT 'userpass',

    username    VARCHAR(40) UNIQUE,

    password    VARCHAR(80),

    realm       VARCHAR(40)
);


-- ============================================================
-- 7. PJSIP AORS
-- ============================================================

CREATE TABLE IF NOT EXISTS ps_aors (

    -- AOR referenciada desde ps_endpoints.aors.
    id                  VARCHAR(100) PRIMARY KEY,

    contact             VARCHAR(255),

    max_contacts        INTEGER DEFAULT 1,

    qualify_frequency   INTEGER DEFAULT 0,

    remove_existing     VARCHAR(3)
                        DEFAULT 'yes'

);


-- ============================================================
-- 8. PJSIP CONTACTS
-- ============================================================

CREATE TABLE IF NOT EXISTS ps_contacts (

    id                          VARCHAR(255) PRIMARY KEY,

    uri                         VARCHAR(511),

    expiration_time             BIGINT,

    qualify_frequency           INTEGER,

    qualify_timeout             DOUBLE PRECISION,

    qualify_2xx_time            DOUBLE PRECISION,

    authenticate_qualify        VARCHAR(3),

    outbound_proxy              VARCHAR(255),

    path                        TEXT,

    user_agent                  VARCHAR(255),

    endpoint                    VARCHAR(255),

    reg_server                  VARCHAR(255),

    via_addr                    VARCHAR(40),

    via_port                    INTEGER,

    call_id                     VARCHAR(255),

    prune_on_boot               VARCHAR(3),

    qualify_2xx_only            VARCHAR(5)
);


-- ============================================================
-- 9. RELACIÓN ADMINISTRATIVA DE EXTENSIONES
-- ============================================================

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


-- ============================================================
-- 10. EXTENSIONES DEL DIALPLAN
-- ============================================================

CREATE TABLE IF NOT EXISTS extensions (

    id          BIGSERIAL PRIMARY KEY,

    context     VARCHAR(40) NOT NULL,

    exten       VARCHAR(40) NOT NULL,

    priority    INTEGER NOT NULL DEFAULT 1,

    app         VARCHAR(40) NOT NULL,

    appdata     VARCHAR(256)
);

CREATE TABLE IF NOT EXISTS call_history (
    linkedid          TEXT PRIMARY KEY,
    caller            TEXT,
    destination       TEXT,
    started_at        TIMESTAMPTZ NOT NULL,
    duration          VARCHAR(20) NOT NULL,
    duration_seconds  NUMERIC(12, 2) NOT NULL
                      CHECK (duration_seconds >= 0)
);

CREATE INDEX IF NOT EXISTS idx_call_history_started_at
    ON call_history (started_at DESC, linkedid DESC);

-- ID generation is handled by the FastAPI backend.
DROP TRIGGER IF EXISTS trg_generar_id_hex
ON conjuntos;

DROP TRIGGER IF EXISTS trg_generar_id_cliente
ON endpoint_info;
DROP FUNCTION IF EXISTS trigger_generar_id_hex();
DROP FUNCTION IF EXISTS generar_id_hex();
DROP FUNCTION IF EXISTS generar_id_cliente();


DROP TRIGGER IF EXISTS trg_actualizar_fecha_estado
ON endpoint_status;
DROP FUNCTION IF EXISTS actualizar_fecha_estado();


-- ============================================================
-- 15. PRIVILEGIOS
-- ============================================================

GRANT ALL PRIVILEGES
ON ALL TABLES
IN SCHEMA public
TO asterisk;


GRANT ALL PRIVILEGES
ON ALL SEQUENCES
IN SCHEMA public
TO asterisk;


GRANT EXECUTE
ON ALL FUNCTIONS
IN SCHEMA public
TO asterisk;


-- ============================================================
-- 16. PRIVILEGIOS PARA TABLAS FUTURAS
-- ============================================================

ALTER DEFAULT PRIVILEGES
IN SCHEMA public
GRANT ALL PRIVILEGES
ON TABLES
TO asterisk;


ALTER DEFAULT PRIVILEGES
IN SCHEMA public
GRANT ALL PRIVILEGES
ON SEQUENCES
TO asterisk;


ALTER DEFAULT PRIVILEGES
IN SCHEMA public
GRANT EXECUTE
ON FUNCTIONS
TO asterisk;