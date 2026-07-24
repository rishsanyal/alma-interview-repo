-- One typed timeline per lead, covering submission, assignment and state
-- transitions (decision 0010, amending 0007). Four nullable columns where only
-- certain combinations are valid is the price of one ordered history instead
-- of two tables that the detail page and the audit view would have to merge.

CREATE TABLE lead_events (
    id               uuid            PRIMARY KEY DEFAULT gen_random_uuid(),
    lead_id          uuid            NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    event_type       lead_event_type NOT NULL,

    -- Who performed this. NULL = the system did (auto-assignment).
    actor_id         uuid            REFERENCES users(id) ON DELETE RESTRICT,

    -- Set only by STATE_CHANGED.
    from_state       lead_state,
    to_state         lead_state,

    -- Set only by ASSIGNED / UNASSIGNED. NULL on either side means "the queue".
    from_assignee_id uuid            REFERENCES users(id) ON DELETE RESTRICT,
    to_assignee_id   uuid            REFERENCES users(id) ON DELETE RESTRICT,

    created_at       timestamptz     NOT NULL DEFAULT now(),

    CONSTRAINT lead_events_shape CHECK (
        CASE event_type
            WHEN 'SUBMITTED' THEN
                from_state IS NULL AND to_state IS NULL
                AND from_assignee_id IS NULL AND to_assignee_id IS NULL
            WHEN 'ASSIGNED' THEN
                to_assignee_id IS NOT NULL
                AND from_state IS NULL AND to_state IS NULL
            WHEN 'UNASSIGNED' THEN
                from_assignee_id IS NOT NULL AND to_assignee_id IS NULL
                AND from_state IS NULL AND to_state IS NULL
            WHEN 'STATE_CHANGED' THEN
                from_state IS NOT NULL AND to_state IS NOT NULL
                AND from_assignee_id IS NULL AND to_assignee_id IS NULL
        END
    )
);

COMMENT ON COLUMN lead_events.actor_id IS
    'NULL means the system acted -- auto-assignment has no human behind it. '
    'This is why every FK to users() is RESTRICT: SET NULL would rewrite a '
    'departed user''s actions into system actions.';

CREATE INDEX lead_events_timeline_idx ON lead_events (lead_id, created_at, id);
