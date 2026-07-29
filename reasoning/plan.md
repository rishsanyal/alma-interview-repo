# Master Execution Plan

**Status:** chunks 0–3 ✅ · chunks 4–9 functionally complete 🟡 (integration/e2e tests owed, see log) · chunks 10–11 not started · **Last updated:** 2026-07-23 — working mode from chunk 4 onward: build real code, unit tests only for now (user-directed, see `reasoning/log.md`); integration/e2e deferred to a later pass. **The MVP works end-to-end** — `make up` (now runs migrations and seeds two demo accounts automatically), then submit → assign → email (genuinely async via the ARQ worker) → list → detail → transition → download → admin reassign/deactivate → audit, all verified against the live stack, not just unit tests.

---

## 1. What we are building

A lead-capture system with two faces:

- A **public** form where a prospect submits first name, last name, email and a
  résumé/CV. Submission triggers two emails: a confirmation to the prospect and
  a notification to an attorney.
- Every lead is either **owned by an active attorney or sitting in the unassigned
  queue**, which drains round-robin whenever capacity appears — a lead submitted
  when the firm has no attorneys is placed the moment one is added
  (`decisions/0010`). The notification email goes to the assignee by name.
- An **internal, authenticated** UI where an attorney lists leads and manually
  transitions each from `PENDING` to `REACHED_OUT`. An **admin** has everything
  an attorney has, plus user management, reassignment, lead deletion and the
  audit log.

## 2. Architecture

```
                    ┌─────────────┐
  public prospect ─▶│  Next.js    │──┐
                    │   (web)     │  │   REST/JSON + multipart
  attorney / admin ▶│             │──┤
                    └─────────────┘  │
                                     ▼
                            ┌──────────────┐      ┌────────────┐
                            │   FastAPI    │─────▶│  Postgres  │  leads, users,
                            │    (api)     │      └────────────┘  lead_events
                            └──────┬───────┘
                                   │ enqueue        ┌────────────┐
                                   ├───────────────▶│   Redis    │  job queue,
                                   │                └─────┬──────┘  refresh tokens,
                                   │ write file           │         rate limit
                                   ▼                      ▼
                            ┌──────────────┐      ┌────────────┐    EmailSender port:
                            │ uploads vol. │      │   Worker   │──▶ .eml files in dev,
                            └──────────────┘      └────────────┘    SMTP in production
```

**Five compose services:** `postgres`, `redis`, `api`, `worker`, `web`. Nothing
in that diagram exists purely to be observed — an earlier draft had MinIO and
MailHog and both were cut (`decisions/0005`, `0006`).

The stack runs under one `docker compose up`. Forced, not preferred: the host has
Docker and Python 3.10 but **no Node/npm**, so Next.js can only be built in a
container (`decisions/0001`).

Capacity is written up in `knowledge/scale-envelope.md` — short version:
single-node by construction, over-provisioned for its own domain by orders of
magnitude, and disk fills before anything else breaks. Who the system is for —
four personas and the assumptions resting on them — is in
`knowledge/target-users.md`.

## 3. Repository layout

```
alma/
├── apps/
│   ├── api/
│   │   ├── src/alma_api/
│   │   │   ├── domain/        entities, value objects, state machine — zero I/O imports
│   │   │   ├── services/      use cases; depends on domain + ports only
│   │   │   ├── ports/         Protocols: LeadRepository, Storage, EmailSender, Clock
│   │   │   ├── infra/         adapters: asyncpg repos, local storage, email, Redis
│   │   │   ├── api/v1/        routers, request/response schemas, dependencies
│   │   │   └── workers/       ARQ task definitions
│   │   ├── migrations/       numbered .sql files + a ~60-line runner (0011)
│   │   └── tests/{unit,integration,contract}/
│   ├── web/
│   │   ├── app/(public)/apply/
│   │   ├── app/(internal)/leads/  app/(internal)/admin/
│   │   ├── components/  lib/
│   │   └── tests/{unit,component}/
├── e2e/                       Playwright specs + fixtures, runs against compose
├── infra/                     docker-compose.yml, Dockerfiles, Makefile, .env.example
├── docs/                      DESIGN.md, API.md
├── knowledge/                 durable notes: scale envelope, target users
└── reasoning/                 plan, decision records, build log
```

Dependencies point one way: `api/v1 → services → domain`, with `infra` plugging
into `ports` from outside. Domain code imports neither FastAPI nor asyncpg —
that is what keeps the unit suite fast and the integration boundary obvious.

## 4. Data model

| table | columns of note |
|---|---|
| `leads` | `id` uuid pk · `first_name` · `last_name` · `email` citext · `state` enum(`PENDING`,`REACHED_OUT`) · **`assigned_to_id`** · **`assigned_at`** · `resume_key` · `resume_filename` · `resume_content_type` · `resume_size_bytes` · `resume_sha256` · `created_at` · `updated_at` · `reached_out_at` · `reached_out_by_id` · `deleted_at` |
| `users` | `id` · `email` unique · `hashed_password` bcrypt · `role` enum(`ATTORNEY`,`ADMIN`) · `is_active` · **`last_assigned_at`** (drives the rotation) |
| `lead_events` | `id` · `lead_id` fk · `event_type` enum(`SUBMITTED`,`ASSIGNED`,`UNASSIGNED`,`STATE_CHANGED`) · `actor_id` **nullable** · `from_state`/`to_state` nullable · `from_assignee_id`/`to_assignee_id` nullable · `created_at` — one ordered timeline per lead |

`assigned_to_id` (who owns it) and `reached_out_by_id` (who actually acted) are
both kept: they answer different questions and diverge legitimately under holiday
cover. `actor_id` is nullable because **auto-assignment has no human actor** —
modelling that honestly beats inventing a synthetic "system user".

**`users` is staff-only. Prospects never appear in it** (`decisions/0012`). The
only `users` references on a lead are `assigned_to_id` and `reached_out_by_id`,
both attorneys. Consequently **`leads.email` is `citext` and deliberately NOT
unique** — repeat submissions from one person are legitimate, not duplicates —
with a non-unique index for search and grouping, and a DDL comment saying so, so
the absence reads as intent rather than oversight.

Transitions run through an explicit state machine (`PENDING → REACHED_OUT` only)
enforced in the domain layer, with `SELECT … FOR UPDATE` so two attorneys
clicking at once produce one transition and one audit row (`decisions/0007`).
That lock is a *data-integrity* guarantee only — **duplicate outreach is
prevented by assignment, not by locking**, since the real contact happens
out-of-band before anyone clicks. See the correction in `0007`.

Assignment picks the attorney with the oldest `last_assigned_at` (`NULLS FIRST`,
`FOR UPDATE SKIP LOCKED`) — round-robin that self-corrects when the roster
changes. Four triggers drain the queue (`decisions/0010`):

| trigger | behaviour |
|---|---|
| lead submitted | assign inside the insert transaction; queue it if nobody is available |
| attorney created or reactivated | drain — `NULLS FIRST` puts them first in line anyway |
| attorney deactivated | return **all** their leads to the queue (including `REACHED_OUT`), then drain |
| periodic sweep, every 5 min | drain anything still queued |

The sweep exists because the other three are event-driven, and a missed or
dead-lettered event would strand leads unassigned *silently and forever*. It
turns that failure class into a bounded five-minute delay. Drains are FIFO by
`lead.created_at` — the prospect who has waited longest is placed first.

## 5. Authorization model

Endpoints require **permissions**, never roles — so adding a role is a dict entry
rather than a hunt through handlers (`decisions/0003`).

| capability | ATTORNEY | ADMIN |
|---|---|---|
| List / view leads, download résumés | ✅ | ✅ |
| Mark a lead `REACHED_OUT` | ✅ | ✅ |
| Reassign a lead to another attorney | ❌ | ✅ |
| Create / list / deactivate users | ❌ | ✅ |
| Delete a lead (soft-delete row, **hard-delete file**) | ❌ | ✅ |
| Read the cross-lead audit log | ❌ | ✅ |

`ADMIN` is defined as a superset of `ATTORNEY`, so an admin can never
accidentally lack an attorney capability.

## 6. API surface (`/api/v1`)

| method | path | requires | notes |
|---|---|---|---|
| `POST` | `/leads` | **public** | multipart; rate-limited; 201 + public reference |
| `POST` | `/auth/login` | public | sets httpOnly access + refresh cookies |
| `POST` | `/auth/refresh` · `/auth/logout` · `GET /auth/me` | mixed | refresh rotates, old token revoked in Redis |
| `GET` | `/leads` | `LEAD_READ` | cursor pagination, `?state=`, `?q=`, `?assigned_to=me|<id>|unassigned` |
| `GET` | `/leads/{id}` | `LEAD_READ` | includes event history |
| `PATCH` | `/leads/{id}/state` | `LEAD_TRANSITION` | `{"state":"REACHED_OUT"}`, idempotent; any attorney, not only the assignee |
| `PATCH` | `/leads/{id}/assignee` | `LEAD_ASSIGN` | admin only; reassignment |
| `GET` | `/leads/{id}/resume` | `LEAD_READ` | authenticated stream, `Content-Disposition: attachment` |
| `DELETE` | `/leads/{id}` | `LEAD_DELETE` | admin only |
| `POST`·`GET` | `/users` · `PATCH /users/{id}` | `USER_MANAGE` | admin only |
| `GET` | `/audit` | `AUDIT_READ` | admin only |
| `GET` | `/health` · `/health/ready` | public | liveness vs. dependency readiness |

Conventions (path versioning, transitions as sub-resources, cursor pagination,
one error envelope, 404-over-403) are fixed in `decisions/0008`.

## 7. Front end

Six screens, Tailwind with hand-rolled primitives, Radix only where accessibility
is genuinely hard. Full rationale in `decisions/0009`; the parts that drive the
build:

```
/apply            public form                    ← the prospect's entire experience
/apply/success    confirmation
/login            credentials
/leads            list + filter + search         ← the attorney's workspace
/leads/[id]       detail, résumé, history, action
/admin/users      user management                ← ADMIN only
```

Two audiences with opposing needs — an anxious, one-time, probably-mobile
prospect versus a repeat-visit attorney who wants density — are served by **one
token set at two densities**, not two design languages. The four personas driving
this are in `knowledge/target-users.md`.

The UI is also the demonstration surface for backend behaviour that is otherwise
invisible: the audit timeline shows `lead_events`; server errors attach to
individual inputs, proving the error envelope; admin-only nav proves the
permission model; the success screen names the two emails in flight.

Every screen designs four states (loading, empty, error, populated). The empty
state is load-bearing — a reviewer's first sight of `/leads` is an empty one.

## 8. How we work: double-loop TDD

Every chunk runs the same cycle. No production code is written before a failing
test demands it.

```
  ┌────────────────── OUTER LOOP (acceptance) ──────────────────┐
  │  1. Write the failing E2E / API-contract test for the        │
  │     user-visible behaviour this chunk delivers.       (RED)  │
  │                                                              │
  │   ┌──────────── INNER LOOP (unit, seconds) ────────────┐     │
  │   │  2. Failing unit test on domain/service.    (RED)  │     │
  │   │  3. Minimum code to pass.                 (GREEN)  │     │
  │   │  4. Refactor under green.              (REFACTOR)  │     │
  │   └──────── repeat until the outer test can pass ──────┘     │
  │                                                              │
  │  5. Integration test proves the real adapter (Postgres /     │
  │     Redis / disk / SMTP) honours the port contract.          │
  │  6. Outer test goes green. Chunk is done.                    │
  └──────────────────────────────────────────────────────────────┘
```

| level | scope | dependencies | speed | what it protects |
|---|---|---|---|---|
| **Unit** | one class/function; domain rules, state machine, permissions, validators | none — in-memory fakes via ports | whole suite **< 2s** | Business rules. Run on every keystroke. |
| **Integration** | one adapter or one route, against **real** infrastructure | Postgres + Redis (testcontainers), a real tmpdir | < 90s | The seams. Does the SQL work? Does the download stream? Does the worker retry? |
| **E2E** | the full stack through a real browser | entire compose stack | < 3min | The user's journey, start to finish. |

Two rules that keep this honest:

- **Fakes, not mocks, at the port boundary.** Every port ships a Protocol, a real
  adapter, and a fake — plus one **contract suite run against both**. That is
  what stops the fake drifting into a lie, the classic failure of mock-heavy
  suites.
- **Every bug fix opens with a failing test that reproduces it.** No exceptions.

---

## 9. Execution chunks

Each chunk states its test contract up front. Tests are written first, in the
order shown; the chunk is not done until every row is green.

### Chunk 0 — Decisions & sign-off
`reasoning/plan.md`, `reasoning/traceability.md`, decision records `0001`–`0009`,
`knowledge/scale-envelope.md`.
**Exit:** decisions in §10 confirmed or overridden.

### Chunk 1 — System design document ✅
`docs/DESIGN.md` — context/container/code diagrams, ERD, four sequence and flow
diagrams (submission, assignment queue, auth, transition), API contract, failure
mode table, security posture, scale, non-goals, growth path, decision index.
**Exit met:** a reviewer can understand the system without reading code.

### Chunk 2 — Skeleton, compose, and the test harness ✅
The harness comes before features — TDD without a working test command is theatre.

| level | tests | result |
|---|---|---|
| unit | config defaults; production refuses the dev signing key; liveness responds with no database and no Redis; readiness degrades and names each dependency; `apiBaseUrl` picks server vs. browser host | **5 pytest + 3 vitest, 0.45s** |
| integration | Postgres reachable; each run gets its own database; `citext`/`pgcrypto` installable; **`FOR UPDATE SKIP LOCKED` supported** (the mechanism `0010` rests on); Redis reachable and isolated to db 15; worker heartbeat writes, expires, and outlives its cron interval | **8 tests, 1.46s** |
| e2e | api liveness; readiness reports postgres+redis healthy; web renders and reaches the api *server-side* (proves container networking); keyboard focus lands on the skip link first | **8 tests (chromium + mobile), 17.2s** |

**Exit met.** `make test-unit`, `make test-integration`, `make test-e2e`, and
`make lint` (ruff + mypy + tsc) all pass. CI runs unit/integration on push, e2e
on PRs.

Two things this chunk changed in earlier decisions, both found by building
rather than by thinking:
- **testcontainers → a throwaway database on the compose Postgres** (`0002`
  revision): tests run inside the api container, where testcontainers would need
  the Docker socket mounted in.
- **A worker heartbeat exists** because ARQ refuses to boot with zero registered
  tasks — and because nothing in the system could otherwise detect a dead
  worker, which `docs/DESIGN.md` had called survivable without making it
  *noticeable*. Chunk 10 surfaces it on `/health/ready`.

### Chunk 3 — Domain, persistence, migrations ✅
| level | tests |
|---|---|
| unit | `LeadStateMachine`: `PENDING→REACHED_OUT` allowed; `REACHED_OUT→REACHED_OUT` rejected as `InvalidTransition`; unknown target rejected. Email/name value-object validation. `Lead.mark_reached_out()` emits exactly one event, stamping actor and time. |
| integration | migrations apply from an empty database in order, each in its own transaction; re-running is a no-op; **editing an already-applied file fails the checksum guard**; a deliberately broken migration rolls back completely, leaving no partial schema; the live schema matches expectations (drift guard, since there is no autogenerate). `PgLeadRepository` passes the shared `LeadRepository` contract suite; citext/unique/`CHECK` constraints enforced at the DB level; concurrent `FOR UPDATE` transition yields one winner and exactly one audit row. **Assignment selector:** 12 leads across 3 attorneys distribute 4/4/4 (asserting *distribution*, not merely that assignment happened — a stalled rotation looks like success otherwise); a newly-created attorney with `NULL last_assigned_at` receives the next lead; a deactivated attorney is skipped; concurrent submissions never pick the same attorney twice (`SKIP LOCKED`). **Queue drain:** drains FIFO by `created_at` (longest-waiting prospect first); a drain of 12 queued leads across 3 attorneys distributes 4/4/4; two concurrent drains do not double-assign a lead; a drain with zero active attorneys is a no-op that leaves the queue intact. The `lead_events` check constraint rejects invalid `event_type`/column combinations. |
| e2e | *(none — no user-visible surface yet)* |

### Chunk 4 — Résumé storage port
| level | tests |
|---|---|
| unit | generated keys are uuid-derived and never contain caller input (path-traversal guard). Type validation per `decisions/0006`: `%PDF-` accepted; a zip **without** `word/document.xml` rejected as DOCX; UTF-8 text accepted as TXT; text containing NUL bytes rejected; a `.pdf` that is really a shell script rejected. Size cap trips mid-stream. |
| integration | contract suite against **both** `InMemoryStorage` and `LocalDiskStorage`: bytes round-trip exactly; oversized input raises `FileTooLarge` **and leaves no `.tmp` behind**; unknown key raises `ObjectNotFound`; `delete_for_lead` removes the entire prospect directory and is idempotent; concurrent puts do not collide; an interrupted write never appears at the final key (atomic rename). |
| e2e | *(deferred to chunk 6)* |

### Chunk 5 — Email dispatch and transport
| level | tests |
|---|---|
| unit | templates: prospect mail greets by first name; attorney mail carries lead id and a working deep link; both render valid text *and* HTML parts; user input escaped in the HTML body (injection guard). |
| integration | contract suite over `InMemoryEmailSender` and `FilesystemEmailSender`; the written `.eml` parses back as a valid MIME message carrying both text and HTML parts. Worker: a throwing job retries with backoff and dead-letters after N attempts; a succeeded job is never re-run (idempotency key); the **periodic queue-drain cron** is registered and fires; its Redis single-flight lock means a second concurrent drain exits rather than duplicating work, and the lock's TTL releases it if the holder dies. |
| e2e | *(covered in chunk 6)* |

### Chunk 6 — Public lead submission
| level | tests |
|---|---|
| unit | `SubmitLeadService` on all-fake ports: persists as `PENDING`, stores the résumé once, **assigns an attorney and emits `SUBMITTED` + `ASSIGNED` events**, enqueues exactly two jobs; invalid email rejected before storage is touched; a storage failure rolls back and enqueues nothing; **with no active attorneys the lead is still created and queued** — never rejected. |
| integration | `POST /api/v1/leads` multipart → 201; missing field → 422 with field-scoped error; oversized → 413; disallowed type → 415; enqueue happens after commit, never inside the transaction; **assignment is inside it** (a forced post-assignment failure leaves no half-assigned lead); the attorney notification is addressed to the **assignee**, and falls back to `LEAD_FALLBACK_EMAIL` with an `ERROR` log when nobody could be assigned; **the same email submitting twice creates two leads, not a 409** (repeat submissions are legitimate — `0012`); the endpoint works with no cookie, no session and no CSRF token; rate limit trips on the Nth request in a window. |
| **e2e** | Prospect opens `/apply`, fills the form, attaches a real PDF fixture, submits, sees confirmation. **Both `.eml` files are then asserted present in the shared `var/mail/` volume**, with correct recipients and the lead id in the attorney's copy. The most important test in the suite: it proves the assignment's core requirement end to end. |

### Chunk 7 — Authentication & authorization
| level | tests |
|---|---|
| unit | password hash verifies and rejects; JWT encodes claims, rejects tampered signature, rejects expired, and rejects a **refresh token presented as an access token** (type confusion). `ROLE_PERMISSIONS` exhaustively asserted, including `ADMIN ⊇ ATTORNEY`. |
| integration | login sets httpOnly+SameSite cookies; `/leads` unauthenticated → 401; expired cookie → 401; refresh rotates and reuse of the old token is rejected; logout invalidates; **attorney hitting every admin-only endpoint → 403**; admin hitting attorney endpoints → 200. |
| e2e | unauthenticated `/leads` redirects to `/login`; bad credentials show an error; attorney login shows no admin nav; admin login does; logout returns to `/login` and the back button leaks nothing. |

### Chunk 8 — Internal lead endpoints
| level | tests |
|---|---|
| unit | cursor encode/decode round-trips and rejects tampering; transition service authorizes the actor then delegates to the state machine; the "other submissions from this email" lookup is case-insensitive and excludes the lead itself and soft-deleted rows. |
| integration | pagination stays stable across concurrent inserts (the bug offset pagination has); `?state=`, `?q=` and `?assigned_to=me|<id>|unassigned` filter correctly; `PATCH /state` transitions, writes the audit row, and returns 200 on repeat (idempotent); **a non-assignee attorney may still mark reached-out** (holiday cover), and `reached_out_by_id` records who truly acted rather than the assignee; `PATCH /assignee` reassigns, writes a `REASSIGNED` event, and is refused to attorneys with 403; **deactivating an attorney returns *all* their non-deleted leads to the queue — `REACHED_OUT` ones included — synchronously, then redistributes asynchronously**, and no lead is ever left pointing at an inactive attorney even momentarily; **creating or reactivating an attorney drains the queue to them**; deactivating the last remaining attorney leaves every lead queued rather than erroring; résumé endpoint streams exact bytes with attachment headers; unknown id → 404, not 403 (no existence leak); `DELETE` soft-deletes the row, **removes the file from disk**, preserves `lead_events`, and drops the lead from subsequent list results. |
| e2e | *(covered in chunk 9)* |

### Chunk 9 — Next.js web app
Built to `decisions/0009`: six screens, two densities from one token set, four
states per screen.

| level | tests |
|---|---|
| unit / component | zod validation messages; client-side rejection of types outside PDF/DOCX/TXT; leads table renders **all four states** — loading, empty, error, populated; `StateBadge` conveys state by text as well as colour; the assignee is shown on every row and an unassigned lead is visually distinct; Mine / Unassigned / All tabs drive the right query; the detail page shows *"N other submissions from this email"* when repeats exist and hides the panel when they do not; the apply form suggests a correction for common domain typos (`gmial.com` → `gmail.com`) without blocking submission; date formatting is locale-stable; admin-only nav and the reassign control are hidden for attorneys. |
| integration | route handlers and middleware against a mocked API (MSW): auth redirects, cookie forwarding, field-scoped server errors landing on the right inputs, optimistic transition **rolling back** on a failed response. |
| **e2e** | the whole assignment narrative in one spec — prospect applies → **the assigned attorney** logs in → finds the lead under *Mine* as `PENDING` → opens detail → downloads the résumé → sees the audit timeline showing `SUBMITTED` then `ASSIGNED` → clicks *Mark reached out* → badge flips to `REACHED_OUT` and survives a reload. A second spec covers admin and the queue: submit a lead with **no attorneys in the firm** → it appears under *Unassigned* → create an attorney → the lead is placed with them automatically → deactivate that attorney → the lead returns to the queue and is redistributed. Then reassign a lead by hand, and delete one. Plus **axe accessibility assertions on every screen**, a keyboard-only submission path, and a mobile viewport pass on `/apply`. |

### Chunk 10 — Hardening
Redis token-bucket rate limiting, structured JSON logs with request-id
propagation across api→worker, uniform error envelope, CORS, graceful shutdown.
| level | tests |
|---|---|
| unit | token bucket refills against a fake clock; error envelope shape is stable |
| integration | N+1th request → 429 with `Retry-After`; the request id from the edge appears in the worker's log line for the same submission; SIGTERM drains in-flight jobs rather than dropping them |
| e2e | a burst is throttled and the UI shows a human-readable retry message, not a crash |

### Chunk 11 — CI, coverage gates, developer experience
GitHub Actions: ruff + eslint, mypy strict on `domain/` and `services/`, tsc,
unit + integration on push, E2E on PR. Coverage gate **≥90% on `domain/` and
`services/`, ≥80% overall** — enforced, not aspirational. Root README with
one-command bootstrap, both seeded accounts, and a guided demo walkthrough.
**Exit:** a reviewer clones, runs `make up`, and reproduces the demo in under
five minutes.

---

## 10. Decisions

| # | decision | outcome |
|---|---|---|
| `0001` | Runtime & repo shape | Docker-compose monorepo; forced by no Node on host |
| `0002` | Testing strategy | Double-loop TDD, port fakes + contract suites, testcontainers |
| `0003` | Auth & authz | JWT over httpOnly cookies; refresh rotation in Redis; permission-based `ATTORNEY`/`ADMIN` with `ADMIN ⊇ ATTORNEY` |
| `0004` | Email dispatch | Async via Redis + ARQ worker; enqueue after commit; idempotency keys |
| `0005` | Email transport | `.eml` files written to a folder; **no real sending, no SMTP adapter** (user-directed) |
| `0006` | Résumé storage | Local volume behind a `Storage` port, grouped per prospect; atomic rename; 5MB cap; PDF/DOCX/TXT content validation; **no S3** (user-directed) |
| `0007` | Lead lifecycle | Explicit state machine + append-only `lead_events` |
| `0008` | API conventions | Path versioning, transition sub-resource, cursor pagination, one error envelope |
| `0009` | Front-end design | Tailwind + hand-rolled primitives; two audiences, one token set; UI surfaces backend behaviour |
| `0010` | Lead assignment | A queue that drains round-robin whenever capacity appears; least-recently-assigned (`NULLS FIRST`, `SKIP LOCKED`); deactivation requeues **all** an attorney's leads; 5-min sweep as the self-healing backstop; amends `0007` |
| `0011` | Persistence | asyncpg + hand-written SQL; numbered `.sql` migrations, forward-only, checksum-guarded; no ORM |
| `0012` | Prospects are not users | Public unauthenticated form; `users` is staff-only; `leads.email` deliberately non-unique; no email verification |

## 11. Explicit non-goals

Named so a reviewer sees they were considered, not missed: multi-tenancy, résumé
parsing/OCR, full-text search infrastructure, i18n, SSO/SAML, password
reset/MFA/registration, admin MFA or four-eyes approval, GDPR erasure workflows
beyond admin delete, real-time push to the attorney UI, dead-letter alerting,
orphaned-file reconciliation, dark mode, horizontal scaling config, and — new
with `0010` — **load-aware assignment, specialisation routing, and
out-of-office/availability modelling**, all of which round-robin deliberately
ignores. Each gets
a sentence in `docs/DESIGN.md` describing how the current design leaves room for
it.
