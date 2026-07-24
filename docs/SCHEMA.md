# Database Schema

Hand-written Postgres, no ORM (`reasoning/decisions/0011`). This document is the
reference; `apps/api/migrations/*.sql` is the implementation, and chunk 3 builds
it test-first.

Everything here uses Postgres features directly rather than through a
translation layer — native enums, `citext`, partial indexes, `CHECK` constraints,
and a trigger. That is the point of the decision.

---

## Conventions

| convention | rationale |
|---|---|
| `timestamptz`, never `timestamp` | A naive timestamp is a bug waiting for a deployment in another region. |
| `uuid` primary keys | No enumerable ids in URLs; safe to generate before insert. |
| Soft delete via `deleted_at` on `leads` | Audit survives deletion. Every read path filters it. |
| Users are **never hard-deleted** | Enforced by `ON DELETE RESTRICT` on every FK to `users`. Deactivate instead. |
| Singular enum labels, uppercase | Matches the domain layer's `StrEnum` values exactly, so mapping is identity. |

---

## Extensions and enums

```sql
CREATE EXTENSION IF NOT EXISTS citext;    -- case-insensitive email
CREATE EXTENSION IF NOT EXISTS pgcrypto;  -- gen_random_uuid()

CREATE TYPE user_role       AS ENUM ('ATTORNEY', 'ADMIN');
CREATE TYPE lead_state      AS ENUM ('PENDING', 'REACHED_OUT');
CREATE TYPE lead_event_type AS ENUM ('SUBMITTED', 'ASSIGNED', 'UNASSIGNED', 'STATE_CHANGED');
```

Native enums over a `text` + `CHECK` or a lookup table: the database rejects a
typo at write time, and the type name documents itself in `\d` output. The cost
is that adding a value needs `ALTER TYPE … ADD VALUE` — cheap and non-blocking in
modern Postgres — and removing one needs a full type rewrite. We add far more
often than we remove.

---

## `schema_migrations`

```sql
CREATE TABLE schema_migrations (
    version    text        PRIMARY KEY,   -- '0001_extensions_and_enums'
    checksum   char(64)    NOT NULL,      -- sha256 of the file as applied
    applied_at timestamptz NOT NULL DEFAULT now()
);
```

The `checksum` is what makes a hand-rolled runner safe. If an already-applied
file is edited, the runner refuses to start rather than silently diverging
between machines — the characteristic failure of home-grown migration tooling,
prevented in four lines.

---

## `users` — staff only

```sql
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
```

**Prospects are not users** (`0012`). This table holds attorneys and admins and
nothing else. Every row has a `role` that means something, which is what keeps
the permission model in `0003` coherent.

`last_assigned_at` is denormalised state driving round-robin. `NULL` sorts first,
so a newly created attorney receives the next lead automatically — which is why
"assign as soon as an attorney registers" needed no special case (`0010`).

```sql
CREATE INDEX users_rotation_idx
    ON users (last_assigned_at ASC NULLS FIRST, id)
    WHERE role = 'ATTORNEY' AND is_active;
```

A partial index matching the selector's `WHERE` and `ORDER BY` exactly, so
choosing an attorney is an index scan that stops at the first row. Note
`NULLS FIRST` is explicit: Postgres defaults ascending indexes to `NULLS LAST`,
and a mismatch here would silently drop the index from the plan.

---

## `leads`

```sql
CREATE TABLE leads (
    id                  uuid        PRIMARY KEY,   -- NO default; see note
    first_name          text        NOT NULL,
    last_name           text        NOT NULL,
    email               citext      NOT NULL,      -- deliberately NOT unique; see note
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
    'add a unique constraint — it would 409 a prospect resubmitting a better CV.';

COMMENT ON COLUMN leads.id IS
    'No DEFAULT by design (decision 0006). The application generates this uuid '
    'before writing the resume file, because the storage path embeds it. A '
    'database default would let a caller silently omit it and desynchronise the '
    'row from its file.';
```

### The three notes that matter

**`id` has no `DEFAULT`.** The résumé is written to
`…/{lead_id}/resume.pdf` *before* the row is inserted, so the id must exist
first. Omitting the default makes forgetting to supply it fail loudly at insert
rather than quietly producing a row whose id does not match its file.

**`email` is not unique, and the `COMMENT` says why.** This is the one place the
schema looks wrong to a careful reader. The comment lives in the database itself,
so it shows up in `\d+ leads` — a defence that travels with the schema rather
than sitting in a document nobody greps. A test also asserts the constraint's
*absence*.

**`ON DELETE RESTRICT`, not `SET NULL`, on both user references.** `SET NULL`
would be actively harmful: in `lead_events`, `actor_id IS NULL` already means
*the system acted*, so nulling a departed user's actions would rewrite history to
claim nobody did them. Users are deactivated, never deleted, and the FK enforces
it.

### Indexes

```sql
-- List view: newest first, cursor paginated, live rows only.
CREATE INDEX leads_list_idx
    ON leads (created_at DESC, id DESC) WHERE deleted_at IS NULL;

-- Queue drain: oldest queued lead first (FIFO — longest-waiting prospect wins).
CREATE INDEX leads_unassigned_idx
    ON leads (created_at ASC, id ASC)
    WHERE assigned_to_id IS NULL AND deleted_at IS NULL;

-- "Mine" filter, and finding every lead of an attorney being deactivated.
CREATE INDEX leads_assignee_idx
    ON leads (assigned_to_id, created_at DESC) WHERE deleted_at IS NULL;

-- State filter.
CREATE INDEX leads_state_idx
    ON leads (state, created_at DESC) WHERE deleted_at IS NULL;

-- "N other submissions from this email" (0012).
CREATE INDEX leads_email_idx
    ON leads (email) WHERE deleted_at IS NULL;
```

Every index is partial on `deleted_at IS NULL`, because every read path filters
it. Deleted rows never enter an index, which keeps them small and makes the
predicate free.

`leads_unassigned_idx` is the one to watch: it indexes only queued leads, so it
is empty in the steady state and the drain query costs nothing when there is
nothing to drain — which matters because the sweep runs every five minutes
forever.

---

## `lead_events` — one typed timeline

```sql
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
    'NULL means the system acted — auto-assignment has no human behind it. '
    'This is why every FK to users() is RESTRICT: SET NULL would rewrite a '
    'departed user''s actions into system actions.';

CREATE INDEX lead_events_timeline_idx ON lead_events (lead_id, created_at, id);
```

### Three user columns, three different questions

This is the part of the schema that most needs explaining, so here it is
explicitly:

| column | question it answers | `NULL` means |
|---|---|---|
| `actor_id` | **Who performed this?** | the *system* did it — auto-assignment has no human behind it |
| `from_assignee_id` | **Who owned it before?** | nobody — it was sitting in the queue |
| `to_assignee_id` | **Who owns it now?** | nobody — it has gone back to the queue |

The columns were originally `from_user_id`/`to_user_id`, which sat next to
`actor_id` — also a user — with nothing in the name to distinguish them. Renamed
after a reader asked what they meant, which is the only evidence of a bad name
anyone should need.

Worked through the real sequences:

| what happened | `event_type` | `actor_id` | `from_assignee_id` | `to_assignee_id` |
|---|---|---|---|---|
| Submitted, auto-assigned to Dana | `ASSIGNED` | NULL *(system)* | NULL *(was queued)* | Dana |
| Submitted with no attorneys in the firm | *no assignment event at all* | — | — | — |
| …an attorney is hired; the drain places it | `ASSIGNED` | NULL *(system)* | NULL | Raj |
| Admin Sam reassigns Dana → Raj by hand | `ASSIGNED` | **Sam** | Dana | Raj |
| Dana is deactivated; lead returns to queue | `UNASSIGNED` | Sam | Dana | NULL |
| …the drain then places it with Raj | `ASSIGNED` | NULL *(system)* | NULL | Raj |
| Raj marks it reached out | `STATE_CHANGED` | Raj | NULL | NULL |

Two things fall out of that table:

- **Deactivation produces two events, not one.** Unassignment is synchronous
  inside the deactivation transaction; redistribution is an asynchronous job.
  They genuinely happen at different moments, and the timeline should say so.
- **Manual reassignment is a single `ASSIGNED` event** with both assignee columns
  populated. There is no `REASSIGNED` type, because *human versus system* is
  already answered by whether `actor_id` is set (`0010`).

Four nullable columns where only certain combinations are valid is the price of
one timeline instead of two tables — and the detail page and audit view both want
one ordered history, so the price is worth paying. The `CASE`-based `CHECK` is
what stops that price becoming a bug: an invalid combination is rejected by the
database, not merely discouraged by the domain layer.

`ON DELETE CASCADE` on `lead_id` is deliberate and, in practice, never fires:
leads are soft-deleted. It exists so that a genuine hard delete — an erasure
request honoured at the database level — removes the history too, which is what
erasure means.

---

## `updated_at`, maintained by the database

```sql
CREATE FUNCTION set_updated_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$;

CREATE TRIGGER users_set_updated_at BEFORE UPDATE ON users
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER leads_set_updated_at BEFORE UPDATE ON leads
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();
```

Application code cannot forget this, and it stays correct for writes that bypass
the repository — a migration, a manual fix at 2am. This is exactly the kind of
invariant a database should own rather than a service layer.

---

## The queries that shaped the schema

### Assignment selector (`0010`)

```sql
SELECT id FROM users
 WHERE role = 'ATTORNEY' AND is_active
 ORDER BY last_assigned_at ASC NULLS FIRST, id
 LIMIT 1
   FOR UPDATE SKIP LOCKED;
```

`SKIP LOCKED` is the whole trick: two concurrent submissions do not contend for
one attorney — the second skips the locked row and takes the next in line. A
plain `FOR UPDATE` would serialise every submission behind a single lock.

### Queue drain, FIFO (`0010`)

```sql
SELECT id FROM leads
 WHERE assigned_to_id IS NULL AND deleted_at IS NULL
 ORDER BY created_at, id
 LIMIT $1
   FOR UPDATE SKIP LOCKED;
```

Longest-waiting prospect first. `SKIP LOCKED` again, so two concurrent drains
cannot hand the same lead to two attorneys.

### Cursor pagination (`0008`)

```sql
SELECT * FROM leads
 WHERE deleted_at IS NULL
   AND (created_at, id) < ($1, $2)     -- row-value comparison
 ORDER BY created_at DESC, id DESC
 LIMIT $3;
```

A row-value comparison, not `created_at < $1 OR (created_at = $1 AND id < $2)`.
It reads better and, more importantly, Postgres can drive `leads_list_idx`
directly from it. This is the query that would have been a `text()` escape hatch
in an ORM.

### Transition under lock (`0007`)

```sql
SELECT state FROM leads WHERE id = $1 AND deleted_at IS NULL FOR UPDATE;
```

Guarantees exactly one transition and one audit row. It does **not** prevent two
attorneys phoning the same prospect — that is a workflow problem solved by
assignment, not by locking. See the correction in `0007`.

### Repeat submissions (`0012`)

```sql
SELECT count(*) FROM leads
 WHERE email = $1 AND id <> $2 AND deleted_at IS NULL;
```

`citext` makes this case-insensitive without `lower()` on either side, so
`leads_email_idx` is usable as-is.

---

## Deliberately absent

| absent | why |
|---|---|
| `UNIQUE` on `leads.email` | Repeat submissions are legitimate (`0012`). Guarded by a `COMMENT` and a test asserting its absence. |
| `DEFAULT` on `leads.id` | The app generates it before writing the file (`0006`). |
| Any FK from `leads` to `users` for the prospect | Prospects are not users (`0012`). |
| A `CLAIMED`/`ASSIGNED` lead state | Assignment is not a lifecycle stage; it would break the two-state model the brief specifies (`0010`). |
| `updated_at` on `lead_events` | Append-only. An audit row that can be updated is not an audit row. |
| Full-text search infrastructure | `?q=` is `ILIKE` for now; `pg_trgm` is the documented upgrade (`knowledge/scale-envelope.md`). |
| Table partitioning | Irrelevant below millions of rows. |
