# Alma — System Design

**Status:** design complete, implementation not started · **Last updated:** 2026-07-23

A lead-capture system for an immigration law firm. Prospects submit their details
and a CV through a public form; attorneys work those leads through an
authenticated internal UI.

This document is the *what* and *how*. The *why*, and what each choice cost, is
in [`reasoning/decisions/`](../reasoning/decisions/) — referenced inline as
`0001`…`0011`.

---

## 1. Requirements

**Functional**

- A publicly accessible form capturing first name, last name, email, and a
  résumé/CV file.
- On submission, email both the prospect and an attorney.
- An authenticated internal UI listing leads with everything the prospect
  supplied.
- Leads start `PENDING` and move to `REACHED_OUT` when an attorney marks them
  manually.

**Technical** — FastAPI for the API, Next.js for the web app, Postgres for
persistence, Redis, and an email integration.

**Added during design** — an admin role with full access; round-robin assignment
of leads to attorneys; résumés restricted to PDF/DOCX/TXT with a size cap;
emails written to a folder rather than sent; documented scale and target-user
assumptions.

Requirement-to-test mapping lives in
[`reasoning/traceability.md`](../reasoning/traceability.md).

---

## 2. System context

```mermaid
graph LR
    P["👤 Prospect<br/>(public, unauthenticated)"]
    A["👤 Attorney<br/>(authenticated)"]
    S["👤 Admin<br/>(authenticated)"]
    ALMA["Alma<br/>lead management"]
    M["📁 Mail output<br/>.eml files on disk"]

    P -->|"submits name, email, CV"| ALMA
    A -->|"reviews leads, marks reached out"| ALMA
    S -->|"manages users, reassigns, deletes"| ALMA
    ALMA -->|"confirmation + notification"| M
```

Mail is written to disk rather than sent (`0005`). The `EmailSender` port is the
seam where a real provider would attach.

---

## 3. Containers

```mermaid
graph TB
    subgraph client["Browser"]
        B["Prospect / Attorney / Admin"]
    end

    subgraph compose["docker compose — 5 services"]
        WEB["web<br/>Next.js App Router<br/>:3000"]
        API["api<br/>FastAPI + uvicorn<br/>:8000"]
        WORKER["worker<br/>ARQ"]
        PG[("postgres<br/>:5432")]
        RD[("redis<br/>:6379")]
    end

    VOL["📁 volumes<br/>uploads/ · mail/"]

    B --> WEB
    WEB -->|"REST + multipart"| API
    API --> PG
    API -->|"enqueue"| RD
    API -->|"write résumé"| VOL
    WORKER -->|"dequeue"| RD
    WORKER --> PG
    WORKER -->|"write .eml"| VOL
```

| service | responsibility |
|---|---|
| **web** | Six screens. Server Components fetch; server actions mutate. Middleware guards internal routes and forwards the session cookie. |
| **api** | The system of record for all business rules. Validates, persists, assigns, enqueues. Never sends email itself. |
| **worker** | Consumes email jobs; runs the periodic queue-drain sweep. Shares the domain code with `api`, runs as a separate process. |
| **postgres** | Leads, users, events. The only durable source of truth. |
| **redis** | Job queue, refresh-token revocation list, rate-limit counters, drain lock. |

Every container is something that would exist in production. Earlier drafts
included MinIO and MailHog; both were cut once we recognised they solved
development-only problems with infrastructure (`0005`, `0006`).

Compose is how this runs because the host has Docker but no Node — Next.js can
only be built in a container (`0001`).

---

## 4. Code structure

```mermaid
graph TD
    HTTP["api/v1 — routers, schemas, dependencies"]
    SVC["services — use cases, transaction boundaries"]
    DOM["domain — entities, state machine, permissions"]
    PORT["ports — Protocols"]
    INFRA["infra — asyncpg repos, disk storage, email, redis"]

    HTTP --> SVC
    SVC --> DOM
    SVC --> PORT
    INFRA -.implements.-> PORT
```

Dependencies point one way. `domain/` imports no framework and no driver — no
FastAPI, no asyncpg. That is not aesthetic: it is what allows the entire unit
suite to run in under two seconds with no I/O, which is what makes TDD viable
rather than aspirational (`0002`).

Every port ships three things — the Protocol, a real adapter, and an in-memory
fake — plus **one contract suite executed against both**. That is what stops
fakes drifting into comfortable lies.

| port | real adapter | fake |
|---|---|---|
| `LeadRepository`, `UserRepository` | asyncpg + hand-written SQL (`0011`) | in-memory dict |
| `Storage` | local volume, atomic rename (`0006`) | in-memory dict |
| `EmailSender` | `.eml` files on disk (`0005`) | in-memory list |
| `Clock` | `datetime.now(UTC)` | frozen, advanceable |

---

## 5. Data model

Full DDL is written in chunk 3 as hand-authored Postgres (`0011`). The shape:

```mermaid
erDiagram
    users ||--o{ leads : "assigned_to"
    users ||--o{ lead_events : "actor (nullable)"
    leads ||--o{ lead_events : "timeline"

    users {
        uuid id PK
        citext email UK
        text hashed_password
        user_role role "ATTORNEY or ADMIN"
        boolean is_active
        timestamptz last_assigned_at "drives rotation"
    }
    leads {
        uuid id PK
        text first_name
        text last_name
        citext email
        lead_state state "PENDING or REACHED_OUT"
        uuid assigned_to_id FK "NULL = queued"
        timestamptz assigned_at
        text resume_key
        text resume_filename
        text resume_content_type
        bigint resume_size_bytes
        text resume_sha256
        timestamptz reached_out_at
        uuid reached_out_by_id FK
        timestamptz deleted_at "soft delete"
    }
    lead_events {
        uuid id PK
        uuid lead_id FK
        lead_event_type event_type
        uuid actor_id FK "NULL = system acted"
        lead_state from_state
        lead_state to_state
        uuid from_assignee_id FK
        uuid to_assignee_id FK
        timestamptz created_at
    }
```

Four modelling choices carry weight:

**`users` is staff-only — prospects are never users** (`0012`). The form is
universally accessible: no account, no login, no session. The only `users`
references on a lead are `assigned_to_id` and `reached_out_by_id`, both
attorneys. It follows that **`leads.email` is deliberately NOT unique** — the
same person resubmitting with a better CV, or enquiring about a second matter, is
a legitimate second lead, not a duplicate. The DDL carries a comment saying so,
because a missing unique constraint otherwise reads as an oversight waiting to be
"fixed".

**`assigned_to_id IS NULL` means queued, not broken.** It is a normal, expected
state — a lead waiting for capacity. A partial index on that predicate serves
the drain query.

**`actor_id` is nullable, and null means the system acted.** Auto-assignment has
no human behind it. Modelling that honestly beats inventing a synthetic "system
user" that would need a row, a role, and an explanation (`0010`).

**`assigned_to_id` and `reached_out_by_id` are both kept.** Who owns it, versus
who actually did it. They diverge legitimately under holiday cover, and
collapsing them would lose the distinction permanently.

`lead_events` is one typed timeline (`SUBMITTED` · `ASSIGNED` · `UNASSIGNED` ·
`STATE_CHANGED`) rather than two tables, because the detail page and the audit
view want a single ordered history. The cost is four nullable columns where only
certain combinations are valid — enforced by `CHECK` constraints, since the
column types cannot express it.

---

## 6. Key flows

### 6.1 Lead submission

```mermaid
sequenceDiagram
    autonumber
    actor P as Prospect
    participant W as web
    participant A as api
    participant D as uploads volume
    participant PG as postgres
    participant R as redis
    participant K as worker

    P->>W: submit form + CV
    W->>A: POST /api/v1/leads (multipart)
    A->>A: validate fields; sniff magic bytes
    A->>A: generate lead_id (uuid4, app-side)
    A->>D: stream to {lead_id}/resume.tmp, hash + count
    A->>D: rename → resume.pdf (atomic)

    rect rgb(240, 245, 255)
    A->>PG: BEGIN
    A->>PG: SELECT attorney … FOR UPDATE SKIP LOCKED
    A->>PG: INSERT lead (assigned_to_id)
    A->>PG: INSERT lead_events × 2 (SUBMITTED, ASSIGNED)
    A->>PG: UPDATE users.last_assigned_at
    A->>PG: COMMIT
    end

    A->>R: enqueue 2 email jobs (idempotency keys)
    A-->>W: 201 Created
    W-->>P: success screen
    K->>R: dequeue
    K->>D: write var/mail/*.eml
```

Three orderings here are deliberate, and each has a failure mode attached:

- **File before database.** A crash between them orphans a file — harmless and
  invisible. The reverse would leave a lead pointing at nothing, which is
  user-visible breakage (`0006`).
- **`lead_id` generated in the application, not by Postgres.** The storage path
  is `…/{lead_id}/resume.pdf`, so the id must exist before the row does. A
  DB-generated default would force a second write.
- **Enqueue after commit, never inside the transaction.** The failure mode is
  "lead saved, email delayed" — recoverable, and the queue retries — rather than
  "email sent about a lead that rolled back", which is unrecoverable and
  confusing to a prospect (`0004`).

### 6.2 Assignment queue

Every lead is either owned by an active attorney or sitting in the queue.
Four triggers drain it (`0010`):

```mermaid
flowchart TD
    T1["lead submitted"] --> Q
    T2["attorney created<br/>or reactivated"] --> Q
    T3["attorney deactivated"] --> U["unassign all their leads<br/>synchronously, in-transaction"] --> Q
    T4["periodic sweep<br/>every 5 min"] --> Q

    Q{"queue non-empty<br/>AND an active<br/>attorney exists?"}
    Q -->|no| IDLE["leads stay queued<br/>— a valid state"]
    Q -->|yes| SEL["pick least-recently-assigned<br/>ORDER BY last_assigned_at NULLS FIRST<br/>FOR UPDATE SKIP LOCKED"]
    SEL --> ASSIGN["assign, stamp last_assigned_at,<br/>write ASSIGNED event"]
    ASSIGN --> Q
```

Round-robin is implemented as **least-recently-assigned**, not a rotating index.
An index breaks the moment the roster changes — deactivate the second of five and
every later position shifts, so the rotation jumps and silently skips someone.
Ordering by timestamp self-corrects, and `NULLS FIRST` gives a brand-new attorney
the next lead for free. That is why "assign as soon as an attorney registers"
needed no special case: it is what the existing query already does.

The **5-minute sweep** is a deliberate band-aid. The other three triggers are
event-driven, and a missed or dead-lettered event would strand leads unassigned
*silently and forever*. The sweep converts that into a bounded delay. Drains run
FIFO by `lead.created_at` — fairness to prospects outranks fairness to
attorneys.

### 6.3 Authentication

```mermaid
sequenceDiagram
    autonumber
    actor U as Attorney
    participant W as web
    participant A as api
    participant R as redis

    U->>W: credentials
    W->>A: POST /auth/login
    A->>A: bcrypt verify
    A->>R: store refresh jti
    A-->>W: Set-Cookie access (15m) + refresh (7d)<br/>httpOnly, SameSite=Lax, Secure

    Note over W,A: … access token expires …
    W->>A: POST /auth/refresh
    A->>R: check jti valid
    A->>R: revoke old jti, store new (rotation)
    A-->>W: new cookie pair
```

Tokens are httpOnly cookies, never localStorage — that is the difference between
an XSS being a bug and an XSS being a session compromise. Refresh tokens are
rotated on use and tracked in Redis, which buys back the revocation that
stateless JWTs give up: logout genuinely invalidates, and reuse of a rotated
token is detectable as theft (`0003`).

Authorization is by **permission, not role**. Endpoints declare
`require(Permission.LEAD_TRANSITION)`; roles map to permission sets, with `ADMIN`
defined as a *superset* of `ATTORNEY` so an admin can never accidentally lack an
attorney capability. Adding a role is a dict entry, not a hunt through handlers.

| capability | ATTORNEY | ADMIN |
|---|---|---|
| List/view leads, download résumés | ✅ | ✅ |
| Mark `REACHED_OUT` (any lead, not just their own) | ✅ | ✅ |
| Reassign a lead | ❌ | ✅ |
| Create/deactivate users | ❌ | ✅ |
| Delete a lead | ❌ | ✅ |
| Cross-lead audit log | ❌ | ✅ |

### 6.4 State transition

`PENDING → REACHED_OUT` is the only legal transition, enforced by a state machine
in `domain/` with a `SELECT … FOR UPDATE` on the lead row.

Re-marking an already-reached-out lead returns **200, not 409**. The user's
intent — "this lead should be marked" — is already satisfied; an error would be a
lie about the world. 409 is for *conflicting* intent, which this is not.

**What that lock does and does not do:** it guarantees exactly one transition and
one audit row. It does **not** prevent two attorneys contacting the same
prospect, because the real outreach happens out-of-band, by phone or personal
email, *before* anyone clicks. That is a workflow problem, and assignment solves
it — not locking. An earlier version of this design conflated the two; the
correction is recorded in `0007`.

---

## 7. API

Base path `/api/v1` (`0008`).

| method | path | requires | notes |
|---|---|---|---|
| `POST` | `/leads` | public | multipart, rate-limited |
| `POST` | `/auth/login` | public | sets cookie pair |
| `POST` | `/auth/refresh` · `/auth/logout` · `GET /auth/me` | mixed | rotation, revocation |
| `GET` | `/leads` | `LEAD_READ` | cursor paging, `?state=`, `?q=`, `?assigned_to=me\|<id>\|unassigned` |
| `GET` | `/leads/{id}` | `LEAD_READ` | includes event timeline |
| `PATCH` | `/leads/{id}/state` | `LEAD_TRANSITION` | idempotent |
| `PATCH` | `/leads/{id}/assignee` | `LEAD_ASSIGN` | admin |
| `GET` | `/leads/{id}/resume` | `LEAD_READ` | authenticated stream |
| `DELETE` | `/leads/{id}` | `LEAD_DELETE` | soft-delete row, **hard-delete file** |
| `POST`·`GET`·`PATCH` | `/users`, `/users/{id}` | `USER_MANAGE` | admin |
| `GET` | `/audit` | `AUDIT_READ` | admin |
| `GET` | `/health` · `/health/ready` | public | liveness vs. dependencies |

**Transitions are sub-resources, not a generic `PATCH /leads/{id}`.** A generic
patch implies every field is editable and invites the question of whether an
attorney can rewrite a prospect's email. They cannot, and the URL should say so
rather than a validator quietly refusing.

**Cursor pagination, not offset.** Leads arrive continuously and the list is
newest-first, so a submission between page 1 and page 2 shifts every row down and
the user sees a duplicate. An opaque cursor over `(created_at, id)` is stable
under concurrent inserts. The cost is real: no "jump to page 7", ever, so the UI
uses next/prev only.

**One error envelope**, everywhere:

```json
{ "error": { "code": "VALIDATION_ERROR",
             "message": "Résumé must be a PDF, DOCX or TXT file.",
             "details": [{ "field": "resume", "issue": "unsupported_media_type" }],
             "request_id": "01J..." } }
```

`message` is safe to show a prospect; `details` is field-scoped so the form can
attach errors to inputs; `request_id` correlates api and worker logs.

**404, not 403,** for a lead the caller may not see — 403 confirms existence to
someone unauthorised. The real reason is logged server-side against the request
id.

---

## 8. Front end

Six screens (`0009`): `/apply`, `/apply/success`, `/login`, `/leads`,
`/leads/[id]`, `/admin/users`.

The design problem is that there are **two audiences with opposite needs**: an
anxious, one-time, probably-mobile prospect who wants space and plain language,
and a repeat-visit attorney who wants density and keyboard speed. Resolved as one
token set at two densities, not two design languages. Personas in
[`knowledge/target-users.md`](../knowledge/target-users.md).

The UI is also the **demonstration surface for backend behaviour that is
otherwise invisible**: the audit timeline shows `lead_events`; server errors
attach to individual inputs, proving the error envelope; admin-only nav proves
the permission model; the *Unassigned* filter makes the queue visible.

Every screen designs four states — loading, empty, error, populated. The empty
state is load-bearing: a reviewer's first sight of `/leads` is an empty one.

Accessibility is functional, not decorative, given persona Miguel: real labels,
`aria-describedby` error association, keyboard operability, AA contrast, plain
language — *"Upload your CV (PDF, DOCX or TXT, up to 5MB)"*, never *"Invalid MIME
type"*.

---

## 9. Failure modes

| failure | behaviour | why it is acceptable |
|---|---|---|
| Postgres down | `POST /leads` → 503; `/health/ready` fails | Nothing to do but refuse honestly. Prospect sees a real error, not a false success. |
| Redis down | Lead **still saved**; enqueue fails and is logged | The lead is the asset. Emails are recoverable; the sweep re-places assignments. |
| Worker down | Leads accumulate in Redis, sent on restart | Queue is durable — the point of choosing it over `BackgroundTasks` (`0004`). |
| Disk full | Upload → 507, transaction never opens | Fails before any partial state exists. |
| Crash mid-upload | `.tmp` file left; never visible at the real key | Atomic rename means readers see the whole object or nothing. |
| Crash between file write and commit | Orphaned directory | The good direction. No reconciliation sweep exists — a known gap. |
| No active attorneys | Lead queued; fallback address notified; `ERROR` logged | Never reject a submission over internal staffing (`0010`). |
| Email job exhausts retries | Dead-letter queue | **Nobody is watching it.** The most honest gap in the system. |
| Two attorneys mark simultaneously | One transition, one audit row, both get 200 | Idempotent by design (`0007`). |
| Drain event missed | 5-minute sweep places the lead | Bounded delay instead of silent permanent stranding. |

Two of these are genuinely unresolved and named as such: the **unwatched
dead-letter queue** and the **absent orphaned-file reconciliation**. Both are
first-week work before this served real traffic.

---

## 10. Security posture

- **Résumés are never publicly reachable.** Download requires a session, streams
  through the API, and sets `Content-Disposition: attachment` plus
  `X-Content-Type-Options: nosniff`.
- **Storage keys are server-generated**, never derived from the uploaded
  filename. Path traversal is removed structurally rather than by sanitising.
- **File type comes from content**, not the `Content-Type` header or extension.
  PDF and DOCX are magic-byte checked (DOCX additionally requires a
  `word/document.xml` entry, or any zip would pass). **`.txt` is the weak link
  and we say so**: a text file has no magic bytes, so anything valid UTF-8 passes,
  including a script. The defence is the download path, not the sniffer.
- **DOCX validation reads the zip central directory only** — never extracts — so
  it cannot be zip-bombed.
- **All SQL is parameterised** (`$1` placeholders); no interpolation, no dynamic
  identifiers (`0011`).
- **Tokens in httpOnly cookies**; refresh rotated and revocable via Redis.
- **Rate limiting** on the public endpoint via a Redis token bucket.
- **Lead deletion is asymmetric**: soft-delete the row, hard-delete the file.
  Accountability survives; the personal data genuinely goes.

- **The prospect's email is never verified.** Nobody confirms it is real or that
  it belongs to the submitter, so a typo silently strands the confirmation, and
  anyone can submit under someone else's address. Accepted: double opt-in adds a
  step to a form where friction directly costs prospects, and delays the
  attorney's notification. The cheap mitigation is client-side typo suggestion
  on common domains (`0012`).
- **Abuse control is per-IP only.** With no accounts there is no identity to
  attach a limit to, which makes it both evadable by rotating addresses and
  over-broad behind an office NAT.

Not addressed: MFA, password reset, account lockout, admin four-eyes approval,
encryption at rest beyond the host disk, per-record access control between
attorneys, and any prospect-facing path to view, correct or delete their own
data — a genuine data-protection gap for a system holding named individuals'
CVs, whose honest fix is a tokenised magic-link status page rather than a policy
document.

---

## 11. Scale

Full analysis in [`knowledge/scale-envelope.md`](../knowledge/scale-envelope.md).
The short version:

The system is **single-node by construction** — résumés on a local volume pin the
API to one replica. For its actual domain (a busy firm takes 100–1,000 leads/day,
roughly 0.01 req/s average) it is over-provisioned by two to three orders of
magnitude. **The interesting limits are operational, not throughput.**

What breaks first, in order:

1. **Disk fills** — ~730 GB/year at 1k leads/day × 2 MB, with no expiry policy.
   Unglamorous, and the most likely first incident.
2. **Availability** — one Postgres, one API, one worker, no failover. A restart
   is user-visible downtime. Uptime is the problem; capacity is not.
3. **Search** — `?q=` is an `ILIKE` scan, fine at thousands of rows, visibly slow
   at a million. Degrades quietly rather than failing loudly.

Every number there is a reasoned estimate from the architecture. **No load
testing has been done**, and none is claimed.

---

## 12. Non-goals

Considered and consciously excluded: multi-tenancy · résumé parsing/OCR ·
full-text search infrastructure · i18n · SSO/SAML · password reset, MFA,
self-registration · GDPR erasure beyond admin delete · real-time push to the
attorney UI · dead-letter alerting · orphaned-file reconciliation · dark mode ·
horizontal scaling config · **load-aware assignment, specialisation routing, and
out-of-office modelling**.

The last group is worth a sentence, because round-robin ignores all three.
Assignment is fair **by count, not by burden** — an attorney with thirty open
leads gets the same share as one with two — and the queue drain sharpens it:
deactivating someone with 200 leads spreads all of them evenly onto colleagues
who may already be behind. Least-loaded assignment is the fix, and it needs a
definition of "load" we have no requirements for.

Relatedly, deactivation is now a **heavy** action — it returns an attorney's
entire caseload to the queue. That makes it the wrong tool for "she's on holiday
next week", which is exactly what a busy admin would reach for. A real fix is an
availability flag distinct from `is_active`.

## 13. Growth path

Each step unblocks the next, and none requires touching `domain/` or `services/`
— which is the whole point of the port boundaries:

1. `S3Storage` adapter → API becomes stateless → horizontal replicas.
2. Postgres read replica → list and detail queries move off the primary.
3. More worker replicas → email throughput scales independently.
4. `pg_trgm` or full-text search → `?q=` stops scanning.
5. A real email provider behind `EmailSender` → delivery webhooks, bounce
   handling.
6. Least-loaded assignment → replaces one `ORDER BY` clause.

---

## Decision index

| # | subject |
|---|---|
| [0001](../reasoning/decisions/0001-runtime-and-repo-layout.md) | Docker-compose monorepo |
| [0002](../reasoning/decisions/0002-testing-strategy.md) | Double-loop TDD, port fakes, contract suites |
| [0003](../reasoning/decisions/0003-authentication.md) | JWT cookies, permission-based authz |
| [0004](../reasoning/decisions/0004-async-email-dispatch.md) | Async email via Redis worker |
| [0005](../reasoning/decisions/0005-email-transport.md) | `.eml` to a folder, no real sending |
| [0006](../reasoning/decisions/0006-resume-storage.md) | Local volume, per-prospect, atomic rename |
| [0007](../reasoning/decisions/0007-lead-lifecycle.md) | State machine + event log *(amended)* |
| [0008](../reasoning/decisions/0008-api-conventions.md) | Versioning, cursors, error envelope |
| [0009](../reasoning/decisions/0009-frontend-design.md) | Minimal front end, two audiences |
| [0010](../reasoning/decisions/0010-lead-assignment.md) | Assignment queue, round-robin drain |
| [0011](../reasoning/decisions/0011-raw-sql-persistence.md) | asyncpg, hand-written SQL |
| [0012](../reasoning/decisions/0012-prospects-are-not-users.md) | Prospects are anonymous; the form is universally accessible |
