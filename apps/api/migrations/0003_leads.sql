CREATE TABLE leads (
    id                  uuid        PRIMARY KEY,   -- NO default; see comment below
    first_name          text        NOT NULL,
    last_name           text        NOT NULL,
    email               citext      NOT NULL,      -- deliberately NOT unique; see comment below
    state               lead_state  NOT NULL DEFAULT 'PENDING',

    assigned_to_id      uuid        REFERENCES users(id) ON DELETE RESTRICT,
    assigned_at         timestamptz,

    resume_key          text        NOT NULL,
    resume_filename     text        NOT NULL,      -- as supplied; display only, never a path
    resume_content_type text        NOT NULL,      -- sniffed, not trusted from the client
    resume_size_bytes   bigint      NOT NULL,
    resume_sha256       char(64)    NOT NULL,

    reached_out_at      timestamptz,
    reached_out_by_id   uuid        REFERENCES users(id) ON DELETE RESTRICT,

    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    deleted_at          timestamptz,

    CONSTRAINT leads_assignment_consistent
        CHECK ((assigned_to_id IS NULL) = (assigned_at IS NULL)),

    CONSTRAINT leads_state_consistent CHECK (
        (state = 'PENDING'
             AND reached_out_at IS NULL AND reached_out_by_id IS NULL)
     OR (state = 'REACHED_OUT'
             AND reached_out_at IS NOT NULL AND reached_out_by_id IS NOT NULL)
    ),

    CONSTRAINT leads_resume_size_positive CHECK (resume_size_bytes > 0)
);

COMMENT ON COLUMN leads.email IS
    'Deliberately NOT unique. Prospects are anonymous (decision 0012); repeat '
    'submissions from one person are legitimate leads, not duplicates. Do not '
    'add a unique constraint -- it would 409 a prospect resubmitting a better CV.';

COMMENT ON COLUMN leads.id IS
    'No DEFAULT by design (decision 0006). The application generates this uuid '
    'before writing the resume file, because the storage path embeds it. A '
    'database default would let a caller silently omit it and desynchronise the '
    'row from its file.';

-- List view: newest first, cursor paginated, live rows only.
CREATE INDEX leads_list_idx
    ON leads (created_at DESC, id DESC) WHERE deleted_at IS NULL;

-- Queue drain: oldest queued lead first (FIFO -- longest-waiting prospect wins).
CREATE INDEX leads_unassigned_idx
    ON leads (created_at ASC, id ASC)
    WHERE assigned_to_id IS NULL AND deleted_at IS NULL;

-- "Mine" filter, and finding every lead of an attorney being deactivated.
CREATE INDEX leads_assignee_idx
    ON leads (assigned_to_id, created_at DESC) WHERE deleted_at IS NULL;

-- State filter.
CREATE INDEX leads_state_idx
    ON leads (state, created_at DESC) WHERE deleted_at IS NULL;

-- "N other submissions from this email" (decision 0012).
CREATE INDEX leads_email_idx
    ON leads (email) WHERE deleted_at IS NULL;

CREATE TRIGGER leads_set_updated_at BEFORE UPDATE ON leads
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();
