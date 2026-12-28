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
