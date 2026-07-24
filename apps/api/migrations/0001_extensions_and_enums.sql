-- Extensions and enums (docs/SCHEMA.md).
-- Native Postgres types over text+CHECK or a lookup table: the database
-- rejects a typo at write time, and the type name documents itself in \d.

CREATE EXTENSION IF NOT EXISTS citext;    -- case-insensitive email
CREATE EXTENSION IF NOT EXISTS pgcrypto;  -- gen_random_uuid()

CREATE TYPE user_role       AS ENUM ('ATTORNEY', 'ADMIN');
CREATE TYPE lead_state      AS ENUM ('PENDING', 'REACHED_OUT');
CREATE TYPE lead_event_type AS ENUM ('SUBMITTED', 'ASSIGNED', 'UNASSIGNED', 'STATE_CHANGED');

-- updated_at is maintained by the database, not by application code, so it
-- stays correct even for writes that bypass the repository layer.
CREATE FUNCTION set_updated_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$;
