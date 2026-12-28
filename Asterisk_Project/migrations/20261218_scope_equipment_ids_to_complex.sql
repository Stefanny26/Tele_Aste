-- Allow equipment IDs to repeat across complexes while keeping each equipment
-- assignable to only one extension within its own complex.
BEGIN;

ALTER TABLE equipos
    DROP CONSTRAINT IF EXISTS equipos_id_equipo_key;

ALTER TABLE endpoint_info
    DROP CONSTRAINT IF EXISTS endpoint_info_id_equipo_key;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'public.endpoint_info'::regclass
          AND conname = 'uq_endpoint_info_equipo_conjunto'
    ) THEN
        ALTER TABLE endpoint_info
            ADD CONSTRAINT uq_endpoint_info_equipo_conjunto
            UNIQUE (id_equipo, id_conjunto);
    END IF;
END
$$;

COMMIT;
