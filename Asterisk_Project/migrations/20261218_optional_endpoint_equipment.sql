-- Extensions may exist without an associated physical device.
BEGIN;

ALTER TABLE endpoint_info
    ALTER COLUMN id_equipo DROP NOT NULL;

COMMIT;
