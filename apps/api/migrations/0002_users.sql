-- Staff only. Prospects are never users (decision 0012).

CREATE TABLE users (
    id               uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    email            citext      NOT NULL UNIQUE,
    full_name        text        NOT NULL,
    hashed_password  text        NOT NULL,
    role             user_role   NOT NULL,
    is_active        boolean     NOT NULL DEFAULT true,
    last_assigned_at timestamptz,               -- NULL = never assigned; wins the rotation
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now()
);

COMMENT ON COLUMN users.last_assigned_at IS
    'Drives round-robin (decision 0010). NULL sorts first via NULLS FIRST, so '
    'a newly created attorney receives the next lead automatically.';

-- Matches the assignment selector''s WHERE and ORDER BY exactly, so choosing
-- an attorney is an index scan that stops at the first row. NULLS FIRST is
-- explicit: Postgres defaults ascending indexes to NULLS LAST, and a mismatch
-- here would silently drop the index from the query plan.
CREATE INDEX users_rotation_idx
    ON users (last_assigned_at ASC NULLS FIRST, id)
    WHERE role = 'ATTORNEY' AND is_active;

CREATE TRIGGER users_set_updated_at BEFORE UPDATE ON users
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();
