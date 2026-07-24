# 0011 — Raw Postgres SQL: asyncpg, hand-written DDL, no ORM

- **Status:** Proposed
- **Date:** 2026-07-23
- **Chunk:** 3
- **Directed by the user:** *"create the data model and stay as close to postgres
  sql as possible"*

## Context

Every earlier record assumed SQLAlchemy ORM + Alembic — the reflexive Python
choice. The direction is to stay close to Postgres SQL instead.

This turns out to fit the design better than the default did, for a reason worth
stating: **the two most important queries in this system are already SQL-shaped
and awkward in an ORM.** `0010`'s assignment selector is
`ORDER BY last_assigned_at NULLS FIRST … FOR UPDATE SKIP LOCKED`, and `0008`'s
cursor pagination is a row-value comparison `(created_at, id) < ($1, $2)`. Both
are expressed in an ORM by escaping to `text()` anyway. We would have paid for an
abstraction and then bypassed it exactly where it mattered.

The `0002` layering also means this decision is contained: SQL lives only in
`infra/`, behind the repository ports. `domain/` and `services/` never see a
query either way.

## Options considered

### A. SQLAlchemy ORM + Alembic
- **Pro:** the ecosystem default; migration autogeneration; identi6fty map and unit
  of work; relationship loading.
- **Con:** we escape to raw SQL for the two queries that carry the most risk.
- **Con:** lazy loading invites N+1 problems that are invisible until they are
  slow, and the ORM makes it *harder* to know what SQL actually ran.
- **Con:** native Postgres types (`citext`, `CREATE TYPE … AS ENUM`, partial
  indexes, check constraints spanning nullable columns) are all expressible but
  each through a layer of translation.

### B. SQLAlchemy Core (expression language)
- **Pro:** SQL-shaped, composable, still parameterised safely.
- **Con:** it is a Python DSL that *resembles* SQL. You must know both the SQL and
  the DSL's rendering of it, which is more to hold in your head, not less.

### C. asyncpg + hand-written SQL, `.sql` migration files ← chosen
- **Pro:** the SQL in the repository is the SQL that runs. What you read is what
  Postgres receives.
- **Pro:** Postgres features are used directly and idiomatically rather than
  through a translation layer.
- **Pro:** asyncpg is fast, async-native, and has no ORM baggage.
- **Con:** we hand-write row→domain mapping, and we hand-roll a migration runner.
- **Con:** no autogeneration, so schema and code can drift silently.

### D. An ORM plus raw SQL where needed
The pragmatic hybrid, and honestly defensible. Rejected because it means
maintaining two mental models of persistence in a codebase this small, for
benefit we would use in perhaps three queries.

## Decision

**asyncpg, hand-written SQL, hand-written DDL.**

### Migrations are numbered `.sql` files, forward-only

```
apps/api/migrations/
  0001_extensions_and_enums.sql
  0002_users.sql
  0003_leads.sql
  0004_lead_events.sql
```

A ~60-line runner applies unapplied files in order, **each inside its own
transaction** (Postgres has transactional DDL — a failed migration rolls back
completely, which is a genuine advantage over MySQL-shaped tooling), and records
them in a `schema_migrations` table.

The runner stores a **SHA-256 of each applied file** and refuses to start if an
already-applied migration's content has changed. That is the characteristic
failure of hand-rolled migration tooling — someone edits an applied file, it
works on their machine and silently diverges everywhere else — and it costs four
lines to prevent.

**Forward-only, no downgrades.** Most teams never run a downgrade in production;
they roll forward. Writing and testing reverse migrations we will never execute
is ceremony. The cost is real, though: a bad migration on a live database is
fixed by writing another migration, under pressure.

### Schema uses Postgres directly

Native `CREATE TYPE … AS ENUM` for `lead_state`, `user_role`, `lead_event_type`.
`citext` for case-insensitive email. `gen_random_uuid()` from `pgcrypto`.
`CHECK` constraints to enforce the `lead_events` shape that four nullable columns
cannot express by type alone. Partial indexes where the queries are selective —
notably `WHERE assigned_to_id IS NULL` for the unassigned queue, and
`WHERE deleted_at IS NULL` on the list path.

### Access is through repositories, as before

`LeadRepository` and `UserRepository` remain Protocols in `ports/`. The SQL lives
in their `infra/` implementations. `domain/` and `services/` are untouched by
this decision — which is the test of whether the layering was real.

asyncpg uses positional `$1` placeholders; **every value is parameterised, with
no string interpolation into SQL anywhere.** Identifiers are never dynamic.

## Consequences

### What this buys us
- The queries that matter — `SKIP LOCKED` assignment, cursor pagination,
  `FOR UPDATE` transitions — are written directly, not fought for.
- No hidden queries. No lazy loading. No N+1 that appears under load and nowhere
  else.
- Migrations are readable by anyone who knows Postgres, including a reviewer who
  has never seen Alembic.
- Transactional DDL means a failed migration leaves no partial schema.

### What this costs us
- **Hand-written row→domain mapping in every repository method.** Tedious, and a
  place typos live. Mitigated by the repository contract suite from `0002`, which
  exercises every mapping through real round-trips.
- **We own migration tooling.** It is small, but it is infrastructure we wrote and
  must trust. The checksum guard covers the worst failure; others remain.
- **No autogenerate means drift is possible** — a column added in SQL but not in
  the mapping code fails only when a test touches it. Partly mitigated by a test
  asserting the live schema matches expectations, but this is a real regression
  versus Alembic autogeneration.
- **Forward-only migrations** make a bad deploy harder to undo.
- Losing SQLAlchemy's unit of work means transaction boundaries are explicit and
  manual. That is clearer to read and easier to get wrong — every service method
  that writes must own its transaction deliberately.

### What would make us revisit
A schema large enough that hand-mapping dominates the work, or a team unfamiliar
with SQL. Neither applies: four tables, and the SQL *is* the interesting part.
