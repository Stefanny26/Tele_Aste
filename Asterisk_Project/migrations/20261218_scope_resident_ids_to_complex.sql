-- Allow the same resident ID to be used in different complexes.
BEGIN;

ALTER TABLE residentes
    DROP CONSTRAINT IF EXISTS residentes_id_residente_key;

COMMIT;
