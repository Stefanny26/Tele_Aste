-- Match the live Asterisk PJSIP schema to realtime.sql and allow resident names.
BEGIN;

ALTER TABLE ps_endpoints
    ALTER COLUMN callerid TYPE VARCHAR(255);

COMMIT;
