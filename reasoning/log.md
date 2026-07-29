# Build log

Chronological. What happened, what surprised us, what we would do differently.
Decision records capture *conclusions*; this captures the *path*, including the
turns we did not take. Newest entries at the bottom.

---

## 2026-07-23 — Chunk 0: planning

### Environment probe came first, and changed the plan
Before designing anything we probed the host: **Docker 20.10.17, Compose v2.6.0,
Python 3.10.12 — and no `node`, no `npm`, no `psql`, no `redis-cli`.**

The absent Node is load-bearing. The assignment mandates Next.js, so a JS
toolchain has to come from somewhere, and that single fact settled the packaging
question before any preference could. Worth remembering as a general habit:
measuring the environment took one command and eliminated an entire branch of
the design space.

### Detour: containers → native → containers
Mid-planning the goal shifted to "very simple, ideally avoid Docker", and we
worked through what that costs. The analysis was worth doing even though we
reverted:

- It surfaced that "avoid Docker" does **not** mean "no setup" — it means three
  native installs (Node, Postgres, Redis) instead of zero.
- It surfaced that the decision is a *bootstrap* concern, not an *architecture*
  one: with connection strings in env vars and everything else behind ports, the
  application source is byte-identical either way. That is why reverting cost
  nothing, and it is recorded in `0001` because it is the kind of thing worth
  knowing about your own design.

**What we kept from the detour:** the simplicity pressure was correct even after
Docker returned. It killed two containers (below).

### MinIO and MailHog were cut
Both were in the first draft. Both were **infrastructure solving problems that
only exist in development**, and challenging them produced strictly better
answers:

- **MailHog → `.eml` files on disk**, with the real SMTP adapter proven by an
  **in-process `aiosmtpd`** started inside pytest. We now test the real SMTP code
  path *and* ship one less service. The observation problem belonged in the test
  layer, not in compose.
- **MinIO → a local volume** behind the same `Storage` port. One small file per
  lead never justified an object store, and an `S3Storage` adapter that had only
  ever met MinIO would have been speculative code pretending to be tested.

Five services instead of seven. Every box in the architecture diagram is now
something that would exist in production.

### Splitting `0004`
The first email decision record bundled *"sending must be durable and async"*
with *"here is the SMTP thing we run locally"*. Called out in review as coupling
two concerns, and correctly so — they have different lifetimes and must be able
to change independently. Split into `0004` (dispatch architecture) and `0005`
(transport). The split is what made the MailHog cut visible: once transport was
its own decision, its infrastructure cost had nowhere to hide.

**Lesson worth keeping:** a decision record that needs the word "and" in its
title is usually two records.

### Surprise: `.txt` has no magic bytes
Adding TXT to the allowed résumé types looked like a one-word change to an
allowlist. It is not. PDF and DOCX are content-sniffable (`%PDF-`, and
`PK\x03\x04` *plus* a `word/document.xml` entry); a text file is defined by the
*absence* of structure, so there is nothing to sniff. Its validator can only
check "decodes as UTF-8, no NUL bytes, no stray control characters", which
accepts any shell script or HTML page.

We took it anyway, because the real defence was already in place on the download
path (`Content-Disposition: attachment` + `nosniff`), and content validation was
never the thing standing between us and XSS. But it is recorded plainly in
`0006` rather than glossed — the weakest link in a validation table should be
labelled as such.

Dropping legacy `DOC` in the same change was a small mercy: OLE2 sniffing is the
fiddliest of the set.

### Admin role: permissions, not roles
Adding an admin could have been `if user.role == ADMIN` scattered through
handlers. That pattern's failure mode is well known — you add a third role and
find the checks you missed in production. Went with a `Permission` enum and a
`ROLE_PERMISSIONS` map where `ADMIN` is *defined as* a superset of `ATTORNEY`,
so an admin can never accidentally lack an attorney capability. The map is a pure
dict, so it is exhaustively unit-tested in microseconds.

Mild over-engineering at two roles. Pays for itself at three, and costs one dict.

### Front end: named the real tension
The brief — minimal, demos the backend, friendly to navigate — hides a conflict:
the prospect (anxious, one-shot, probably mobile, quite possibly not a native
English speaker) and the attorney (repeat visits, keyboard, scanning) want
opposite things from a UI. Resolved as **one token set at two densities** rather
than two design languages.

Second realisation worth recording: several backend behaviours are *invisible*
unless the UI surfaces them — the audit trail, field-scoped errors, the
permission split, rate limiting. Framing the UI as the demonstration surface for
those changed what goes on each screen.

### Direction from `reasoning/human.md`
Four instructions arrived mid-planning. Two of them changed decisions already
written, which is exactly what the supersede-don't-rewrite rule is for:

- **"Don't send real emails — output to a folder."** Already the default in
  `0005`, but it also killed the `SmtpEmailSender` + in-process `aiosmtpd` test
  we were rather pleased with. The clever solution to *"the SMTP path is never
  exercised"* stops being clever when there is no SMTP path to exercise. Deleted
  a dependency, a fixture, and an adapter nobody would run.
- **"Adapter for uploads, but no S3 functionality."** `0006` had independently
  arrived at the same place — *don't write an adapter that has only ever met
  MinIO* — but the record now attributes it, because convergent reasoning is not
  the same as authority, and a future reader should know which it was.
- **A size limit:** fixed at 5 MB, enforced mid-stream, surfaced in the UI before
  the file picker opens.
- **"Organisation according to the prospect (maybe)."** Taken, and it improved
  the design. Keys moved from `ab/cd/{uuid}.pdf` to
  `ab/cd/{lead_id}/resume.pdf` — fan-out *and* per-prospect grouping. The payoff
  is deletion: `0003` requires admin delete to destroy the file while keeping the
  audit row, which is now one `rmtree` instead of a key lookup.

  **This one had a hidden constraint.** Files are written *before* the DB commit,
  so `lead_id` must exist before the row does — meaning the service generates the
  UUID rather than letting Postgres default it. A DB-generated id would make this
  layout impossible without a second write. Recorded at the call site as well as
  in `0006`, because it is the kind of thing a future contributor "tidies up"
  without realising.

### Personas, written because the design already depended on them
`human.md` asked for assumptions about scale and target user. Scale existed;
target user did not — yet `0009` had already been designed around "two audiences
with opposite needs" without ever writing down who they were. Reasoning resting
on unstated assumptions is the thing this folder exists to prevent, so
`knowledge/target-users.md` now names four personas and, for each, the concrete
design decision it drives.

Writing them surfaced something the front-end record had missed: **the prospect
with low digital confidence and imperfect English is the strongest argument for
every accessibility assertion in chunk 9.** Before, a11y was justified as good
practice. Now it has a person attached, which is a much harder thing to trade
away under time pressure.

### The assignment question, and a claim I had to withdraw
Asked how a prospect gets assigned to an attorney. The honest answer was that
they did not — and checking rather than answering from memory turned up something
worse than a deferred feature: **the attorney notification email had no defined
recipient at all.** The plan said "notify an attorney" nine times without ever
saying which one. A gap that survives nine repetitions is a gap the writing style
was hiding.

Worse, `0007` claimed `SELECT … FOR UPDATE` settled the case of two attorneys
acting on one lead. **It does not.** The lock serialises the *database write*, but
the real outreach happens out-of-band — phone, personal email — *before* anyone
clicks. Both attorneys can contact the prospect; only afterwards does one win the
mark. The lock protects data integrity; nothing protected the prospect's inbox.

The galling part: `knowledge/target-users.md` already said *"the actual outreach
happens outside this system"*, and Dana's persona already named duplicate contact
as her worst fear. Both facts were written down, and I still credited a lock with
solving a problem no lock can reach. Two different problems that both look like
"two attorneys, one lead" got treated as one.

Correction appended to `0007` rather than edited in, per the supersede rule —
the wrong turn is the useful part.

### Round-robin, chosen — and implemented as *least-recently-assigned*
User directed round-robin assignment. The implementation choice mattered more
than it first appeared:

- A **rotating index** into the attorney list breaks on roster change.
  Deactivate the second of five and every position shifts; the rotation jumps and
  silently skips someone.
- A **Redis counter** is neither durable nor transactional with the insert it
  governs.
- **`ORDER BY last_assigned_at NULLS FIRST … FOR UPDATE SKIP LOCKED`** is
  equivalent in the steady state, self-corrects when the roster changes, gives a
  brand-new attorney the next lead for free, and — via `SKIP LOCKED` — handles
  concurrent submissions without serialising them behind one lock.

Three consequences worth recording:

1. **Assignment must be inside the lead-insert transaction.** Outside it, a crash
   leaves silently unassigned leads — the exact failure the decision exists to
   prevent.
2. **Zero active attorneys must not fail the submission.** `0004`'s principle
   holds: the prospect's data is the asset. The lead is created unassigned, an
   `ERROR` is logged, and a fallback address is notified.
3. **Deactivating an attorney has to reassign their open leads**, or deactivation
   strands work with someone who can no longer log in — a hole that would surface
   only as leads quietly going cold.

The test that matters asserts **distribution** (12 leads across 3 attorneys →
4/4/4), not merely that assignment occurred. `last_assigned_at` is denormalised
state; forget to update it once and the rotation stalls on one person while every
naive test still passes.

Assignment also forced `lead_events` open. Claiming and assigning change no
`state`, so they do not belong in the state machine — and a `CLAIMED` state would
break the two-state lifecycle the brief specifies. The table became a typed event
log with a **nullable `actor_id`**, because auto-assignment genuinely has no human
actor and modelling that beats inventing a synthetic "system user".

### Edge cases turned assignment inside out
Pushing on the edge cases changed the model rather than patching it. My first
draft treated assignment as a **one-shot push** at submission: no attorney
available meant the lead sat unassigned until an admin placed it by hand, and
deactivation touched only *open* leads.

The user's constraints — *leads queue when nobody exists and are placed as soon
as an attorney registers; deactivation returns **all** their leads* — describe
something different and better: **a queue that drains whenever capacity
appears.** Every lead is then either owned or queued, and "unassigned" is never
terminal while any attorney exists. The system converges on its own instead of
waiting for a human to notice.

The nicest part is that nothing needed special-casing. `ORDER BY
last_assigned_at NULLS FIRST` already puts a brand-new attorney first in line, so
"assign as soon as one registers" is what the existing query does — the drain
just has to be *triggered*. A design that absorbs a new requirement without a
branch is usually a sign the original shape was right.

Three things the revision forced:

1. **A periodic sweep (5 min).** The other three triggers are event-driven, and a
   missed or dead-lettered event would strand leads unassigned *silently and
   forever*. The sweep converts that failure class into a bounded delay. It is
   openly a band-aid — an admission we don't trust our own triggers to be
   exhaustive — but silent permanent stranding is the worst failure mode
   available here, and five minutes of latency is a cheap price.
2. **Unassign synchronously, redistribute asynchronously.** A lead must never
   point at an inactive attorney, even briefly, so unassignment belongs in the
   deactivation transaction. But an admin deactivating someone with 200 leads
   should not wait for 200 assignments, so the redistribution is a job.
3. **FIFO by `lead.created_at` when draining.** Fairness to prospects outranks
   fairness to attorneys — one is waiting on a life decision, the other is
   waiting for work.

Requeuing `REACHED_OUT` leads too was the call I'd have got wrong alone. It
follows once you accept that assignment models **ownership of the relationship**,
not just who performs the next action: a departed attorney's closed leads would
otherwise belong to someone who cannot log in.

### A simplification fell out
Working through the events, `REASSIGNED` turned out to be redundant. A
reassignment is just `ASSIGNED` with `from_assignee_id` set — and *whether a human or
the system did it* is already answered by `actor_id` being set or null. Four
event types instead of five, no information lost. Worth noting that the
simplification only became visible after the nullable-`actor_id` decision; one
good modelling choice made another type unnecessary.

### A cost we surfaced rather than discovered later
Deactivation is now a heavy action — it dumps an entire caseload back into the
queue. That makes it completely wrong as a way to handle "she's on holiday next
week", which is exactly what a busy admin would reach for. Recorded in `0010`
and in `knowledge/target-users.md`: a real fix is an availability flag distinct
from `is_active`. Naming it now beats discovering it when someone's fortnight off
redistributes their entire book of business.

---

## 2026-07-23 — Chunk 1: system design document

Wrote `docs/DESIGN.md`: context/container/code views, ERD, four flow diagrams
(submission, assignment queue, auth, transition), API contract, failure-mode
table, security posture, scale, non-goals, growth path, decision index.

### Writing it found things the records had not
Assembling ten decisions into one narrative is a different exercise from making
them, and it surfaced gaps that per-decision thinking had missed:

- **The failure-mode table is the part that earned its keep.** Forcing every
  dependency into "what happens when this dies" made two gaps undeniable rather
  than merely acknowledged: the **dead-letter queue nobody watches** and the
  **absent orphaned-file reconciliation**. Both were already noted in their own
  records as costs; sitting side by side in one table they read as the two
  things to fix first. Scattered across ten documents, they read as footnotes.
- **Redis being down is survivable and Postgres being down is not** — obvious in
  hindsight, never stated anywhere. The lead is the asset; email and assignment
  both recover on their own.

### The SQL direction fitted better than the default it replaced
Direction: *stay as close to Postgres SQL as possible.* Recorded as `0011`
(asyncpg, hand-written DDL, numbered `.sql` migrations, no ORM).

Every prior record had silently assumed SQLAlchemy + Alembic — the reflexive
Python choice, adopted without ever being argued for. Writing `0011` exposed why
it was the wrong reflex here: **the two highest-risk queries in the system are
already SQL-shaped and awkward in an ORM.** `0010`'s
`ORDER BY … NULLS FIRST … FOR UPDATE SKIP LOCKED` and `0008`'s row-value cursor
comparison would both have been written as `text()` escapes. We would have paid
for an abstraction and then bypassed it exactly where it mattered.

Worth remembering as a pattern: an assumption that appears in ten documents
without ever being the subject of one is not a decision, it is a habit — which is
precisely what `reasoning/README.md` says in its own rules, applied to us.

Two costs taken deliberately: **forward-only migrations** (a bad deploy is fixed
by writing another migration, under pressure) and **no autogeneration**, so
schema/code drift is possible. The second gets a test asserting the live schema
matches expectations. The migration runner also stores a **SHA-256 per applied
file** and refuses to start if one changed — the characteristic failure of
hand-rolled migration tooling, four lines to prevent.

### Making an implicit assumption explicit before it could be "fixed"
Clarification: *prospects that submit leads don't have to be users; the form is
universally accessible.* Checked rather than assumed — the design already held
(`POST /leads` has no auth dependency, `users.role` admits only `ATTORNEY` and
`ADMIN`, prospect details are plain columns with no FK). Nothing to correct.

Recorded anyway as `0012`, for a specific reason. The assumption survived only as
one row in `knowledge/target-users.md`, and it has a schema consequence that
**looks like a bug**: `leads.email` has no unique constraint. Read cold, that is
an omission. Someone "fixes" it, and a prospect resubmitting with a better CV
gets a 409 they cannot interpret — while the firm never learns the lead was lost.

So the test asserts the constraint's **absence** (`test_leads_email_has_no_unique_constraint`),
and the DDL carries a comment. An intentional gap that is indistinguishable from
an oversight needs to be defended by something executable, not by a sentence in a
document nobody greps.

General lesson worth keeping: *the assumptions most worth writing down are the
ones whose consequences look like defects.*

### Two costs this surfaced
- **We never verify the prospect's email.** A typo silently strands the
  confirmation and hands the attorney an address that will never answer; and
  anyone can submit under someone else's address. Double opt-in is the textbook
  fix and the wrong one here — it adds a step to a form where friction directly
  costs prospects, and delays the attorney notification. Client-side typo
  suggestion (`gmial.com` → `gmail.com`) is the cheap 80%, and it is pure
  front-end.
- **No prospect can see, correct, or delete their own data.** For a system
  holding named individuals' CVs that is a real data-protection gap, and the
  honest fix is a tokenised magic-link status page (option C in `0012`), not a
  policy document. Left out of scope, but recorded as an option so it is not
  rediscovered from first principles later.

One small feature fell out of the model rather than being invented: since repeat
submissions are legitimate, the lead detail page shows **"N other submissions
from this email"**. One indexed query, and it stops an attorney treating a
resubmission as a fresh prospect — or phoning the same person twice about the
same thing.

### Open at end of chunk 1
- `0001`–`0012` written; none yet exercised by code.
- **Chunk 2 next:** skeleton, compose, and the three test commands.

---

## 2026-07-23 — Chunk 2: skeleton, compose, test harness

First code. Five services boot, and all three test levels run green:
**5 pytest + 3 vitest unit (0.45s) · 8 integration (1.46s) · 8 e2e (17.2s)**,
plus ruff, mypy and tsc clean.

### Building it corrected two decisions that reading could not

- **testcontainers → a throwaway database on the compose Postgres.** `0002` had
  specified testcontainers. Actually wiring the harness exposed why that cannot
  work here: tests must run *inside* the api container to get the same Python
  and dependencies as production code, and testcontainers there needs the Docker
  socket mounted in — docker-in-docker, to start a database beside the one
  compose is already running. `CREATE DATABASE alma_test_<random>` gives the same
  isolation with none of that. Cost: `make test-integration` now needs the stack
  up, where testcontainers was self-contained.

- **ARQ refuses to boot with zero registered tasks.** Discovered by reading the
  worker's crash loop, not by planning. The fix could have been a no-op stub;
  instead it became a **heartbeat cron writing a TTL'd key**, because the crash
  pointed at a real gap: `docs/DESIGN.md` called a dead worker "survivable —
  jobs queue and drain on restart", and that is true, but **nothing in the
  system could detect one**. Survivable is not the same as noticed. The TTL is
  the whole mechanism — a key that never expired would keep saying "alive" after
  the process died, which is worse than no signal.

### Things worth having written down
- **Liveness and readiness are different questions,** and the unit test asserts
  liveness works with *no* database and *no* Redis. That is the guard against
  someone "improving" the liveness probe into a dependency check, which turns a
  brief Postgres hiccup into an API crash loop.
- **The integration suite probes `FOR UPDATE SKIP LOCKED` directly.** The entire
  assignment queue (`0010`) rests on it. Better to assert the server supports it
  in chunk 2 than to discover otherwise while debugging chunk 3.
- **`apiBaseUrl()` has a unit test for both sides**, because Server Components
  reach `api:8000` over the compose network while the browser cannot resolve
  that hostname at all. Getting it backwards produces the classic "works
  server-rendered, breaks on the client" bug.
- The e2e suite asserts the **skip link takes first focus** from chunk 2 onward.
  Accessibility is functional here, not polish (persona Miguel), and asserting
  it now stops it becoming a chunk 9 retrofit.

### Two small self-inflicted failures, both instructive
The first integration run failed on `await redis.connection_pool.connection_kwargs`
— a plain dict, not awaitable. The second failed importing `TEST_REDIS_DB` from
a conftest, because `tests/` is not a package. Both were mine, both were caught
in seconds by the harness this chunk exists to build, and the second was fixed
the pytest-idiomatic way (expose it as a fixture) rather than by making tests
importable.

`make lint` also found four real mypy errors on first run — `Any` leaking out of
asyncpg and redis, which ship no type information. Fixed by annotating at the
boundary rather than suppressing, so the untyped-ness stops at `infra/` and never
reaches `domain/` or `services/`.

### Naming: `from_user_id` → `from_assignee_id`
A reader asked what `from_user_id`/`to_user_id` meant in `lead_events`. They sat
directly beside `actor_id` — also a user — with nothing in the name to tell them
apart. Renamed to `from_assignee_id`/`to_assignee_id`, and `docs/SCHEMA.md` now
carries a worked table of all seven real event shapes.

**Someone having to ask what a column means is the only evidence of a bad name
anyone should need.** No further justification required, and the fix was cheap
precisely because nothing had been built on it yet.

### Open at end of chunk 2
- **Chunk 3 next:** the data model — hand-written migrations, the state machine,
  repositories. `docs/SCHEMA.md` is the reference it implements.
- The `web` service is a placeholder page proving container networking. Real
  screens are chunk 9.
- `functions: []` on the worker stays empty until chunk 5 adds email dispatch.

---

## 2026-07-23 — Chunk 3 (in progress): migrations and domain layer

Two pieces done so far, both verified green before moving on rather than
batched. Repositories (the Postgres/in-memory pair, the contract suite, and the
assignment-selector integration tests) are the remaining piece.

### Migrations
The four `.sql` files from `docs/SCHEMA.md`, applied through the runner built in
chunk 2. **31 integration tests** now cover the mechanism (apply-from-empty,
re-run is a no-op, checksum guard fires on an edited file, a broken migration
rolls back completely and leaves no partial schema) and the live schema against
the doc — including the two deliberate absences (`leads.email` uniqueness,
`leads.id` default) asserted directly, so a "helpful fix" fails loudly instead
of shipping quietly.

Two small self-inflicted bugs, both real: a module-name collision between
`tests/unit/test_migrations.py` and `tests/integration/test_migrations.py`
(fixed by giving each directory an `__init__.py`, the standard pytest fix, not
by renaming either file), and `confdeltype` coming back from asyncpg as raw
bytes rather than str (Postgres's internal `"char"` type) — decoded once in the
helper rather than at every call site.

### Domain layer
`Lead`, `User`, `LeadEvent`, `LeadStateMachine`, `Permission`/`ROLE_PERMISSIONS`,
and `EmailAddress`/`PersonName` value objects. Pure Python, zero I/O — **43 unit
tests, 0.71s**.

One real design tension, resolved by splitting responsibility rather than
picking a side. The chunk 3 test contract says the state machine should reject
`REACHED_OUT → REACHED_OUT`; decision `0007` says re-marking an already-reached
lead should be idempotent (200, no error). Both are true at different layers:
`LeadStateMachine.validate()` stays strict — any pair outside the one legal
transition raises, full stop, no exceptions baked into the table. Idempotency is
`Lead.mark_reached_out()`'s job: it checks state *before* ever calling the
machine, short-circuiting to `None` (no event, nothing to audit) rather than
catching and swallowing an exception. The machine stays honest; the entity owns
the UX guarantee.

**The layering rule got teeth.** `docs/DESIGN.md` has claimed since chunk 1 that
`domain/`/`services/`/`ports/` import no framework and no driver. Nothing
checked that until now — a claim nobody verifies decays the first time someone
reaches for a quick fix under deadline pressure. `test_architecture.py` walks
the AST of every file in those three packages and fails if `fastapi`, `asyncpg`,
`redis`, `arq`, `sqlalchemy`, or `starlette` appears anywhere. No new
dependency — pure `ast.parse`, and it stays fast enough to run every keystroke.
Tested against itself first (a scanner nobody has verified can flag anything is
not a guardrail) before trusting it against the real tree.

### Open mid-chunk-3
- **Next:** `LeadRepository`/`UserRepository` ports, `PgLeadRepository` (hand
  SQL) + `InMemoryLeadRepository`, the shared contract suite, and the
  assignment-selector integration tests (12 leads / 3 attorneys → 4/4/4,
  `SKIP LOCKED` under concurrency, queue drain FIFO) that chunk 3's plan
  entry still owes.
- 43 unit + 31 integration, all green, fully linted, before starting on
  repositories.

### Chunk 3 — repositories, done
`PgLeadRepository`/`InMemoryLeadRepository` now have a contract suite
(`test_lead_repository_contract.py`, 6 tests × 2 backends), plus behavioural
tests that leads' CHECK constraints and `lead_events_shape` actually reject bad
rows, not just that they exist in `pg_catalog`. New total: **70 integration
tests**, all green.

**Real bug caught by the contract suite, not by inspection:** `PgLeadRepository.add()`
omitted `created_at`/`updated_at`/`deleted_at` from the INSERT, relying on the
column DEFAULT. `InMemoryLeadRepository.add()` just stores whatever the caller
passed. Those are two different contracts wearing one Protocol — a
`list_queued` FIFO test against Postgres would have silently ignored any
`created_at` the test set, while the in-memory backend honoured it. Fixed by
having `add()` persist `lead.created_at`/`updated_at`/`deleted_at` from the
domain object, matching the fake and matching decision `0007`'s stance that
time is always injected (`Clock` port), never read from the DB clock.

**`services/assignment.py`** now holds `assign_or_queue`/`drain_queue` — pure
orchestration over the two repository ports, no framework imports, chunk 5's
ARQ job and chunk 6's `SubmitLeadService` will call into it rather than
duplicating the selector logic. Tested directly in `test_assignment.py`
(Postgres-only — the mechanism under test is real row-locking, which the
in-memory fake cannot imitate).

**Second self-inflicted bug, caught by the test before it shipped:** the first
draft of `drain_queue` reused a single `now` for every lead in the batch. Since
`claim_next_attorney`'s tie-break after the first full rotation falls to
`ORDER BY … id`, a fixed timestamp collapses round-robin onto whichever
attorney has the smallest id after the first pass — a 12-leads/3-attorneys
drain came back `[1, 1, 10]` instead of `[4, 4, 4]`. Fixed by stamping each
claim within a drain a microsecond apart, which is what a real `Clock` would
produce naturally between two calls.

**Concurrency is asserted for real**, not simulated: `test_assignment.py`'s
last two tests use separate pooled connections and real commits (not the
rolled-back-transaction fixture the rest of the suite uses, since two
transactions sharing one connection cannot contend for locks). One drives four
concurrent lead submissions against four attorneys and checks all four get a
distinct attorney; the other drives two concurrent full-queue drains and checks
no lead picks up two `ASSIGNED` events.

**Exit met.** `make test-integration` — 70 passed. `make lint` — ruff, mypy
strict, tsc all clean. Chunk 3 is done.

### Open at end of chunk 3
- **Chunk 4 next:** the résumé storage port (`decisions/0006`) — `Storage`
  Protocol, `LocalDiskStorage`, `InMemoryStorage`, atomic rename, content
  sniffing, path-traversal guard.
- **Working-mode change, effective chunk 4 (user-directed):** unit tests only
  for now; integration and e2e tests for chunks 4+ are deferred to a later
  pass rather than written alongside each chunk. This is a deliberate,
  temporary narrowing of the double-loop TDD process in §8 to move through the
  remaining chunks faster — not a reversal of the standing agreement, and the
  deferred integration/e2e coverage is still owed before those chunks can be
  called done.

## 2026-07-23 — Chunk 4: résumé storage port (unit only)

`ports/storage.py` (`Storage` Protocol, `StoredObject`, `FileTooLargeError`,
`ObjectNotFoundError`, `InvalidFileTypeError`), plus three pure/in-memory
pieces under `infra/storage/`: `content_sniff.detect_suffix` (magic-byte
sniffing via the already-vendored `filetype` package, which reads a zip's
central directory for `word/document.xml` itself — no hand-rolled zip
parsing needed), `keys.generate_key`/`lead_directory_prefix` (fan-out by
lead id, decision 0006), and `InMemoryStorage`. **20 unit tests.**

`filetype` needed adding to `mypy`'s `ignore_missing_imports` override
alongside `asyncpg`/`arq` (ships no type stubs) — same reasoning as those two,
confined to `infra/`.

**`LocalDiskStorage` is not built yet.** Per the chunk-4 working-mode change
above, only what unit tests exercise gets written this pass; the real adapter
(atomic rename, tmp-file cleanup on `FileTooLargeError`, concurrent-put
safety) is disk-I/O behaviour that only an integration test can actually
prove, so it is deferred with that suite rather than shipped untested. `docs/DESIGN.md`
and decision `0006` already specify its shape; nothing here contradicts it.

**Exit (partial, unit-only):** unit tests for content sniffing, key
generation, and the in-memory adapter all green. Contract-suite parity against
`LocalDiskStorage`, and the streaming/atomic-rename tests from the chunk 4
integration row, are owed when integration tests resume.

## 2026-07-23 — Chunk 5: email templates (unit only)

`infra/email/templates.py`: `prospect_confirmation_email` and
`attorney_notification_email`, each a real `EmailMessage` with a
`text/plain` and a `text/html` alternative (decision 0005), built with two
Jinja environments — `autoescape=True` for the HTML side, `False` for text —
so the injection guard is structural rather than a per-field escape call
someone could forget. **5 unit tests**, including one that asserts a hostile
first name (`<script>...`) is escaped in the HTML part and left verbatim in
the text part.

**Deferred with integration tests, not built this pass:** the `EmailSender`
port and its two adapters (`InMemoryEmailSender`, `FilesystemEmailSender`),
the ARQ worker jobs, retry/backoff, the idempotency key, and the periodic
queue-drain cron. The chunk-5 unit row was templates only; everything else in
`docs/plan.md`'s chunk 5 is integration-level and owed later, same as chunk
4's `LocalDiskStorage`.

## 2026-07-23 — Chunks 5–9: MVP sprint, in parallel

**Working-mode change (user-directed):** "unit tests only" was clarified to
mean testing effort only — production code keeps getting built out fully, the
goal is a working `make up` demo as fast as possible. From here, chunks were
built by parallel background agents, each scoped to a non-overlapping file
list to avoid collisions in this non-git working directory (no worktree
isolation available). `ports/email.py` and `ports/storage.py` were created
first, by the coordinating session, specifically so concurrent agents had a
stable contract to build against without racing to create the same file.

**Landed, each with its own unit suite (97 unit tests total across
chunks 5–8's services/api layers, plus 30 in the web app):**
- **Chunk 5 (email):** `infra/email/senders.py` (`InMemoryEmailSender`,
  `FilesystemEmailSender`) and `workers/email_jobs.py` (two ARQ job
  functions). `FilesystemEmailSender` writes real `.eml` files with an
  idempotency-key dedup set, same pattern as `LocalDiskStorage`.
- **Chunk 6 (public submission):** `services/submit_lead.py`
  (`SubmitLeadService`) and `POST /api/v1/leads`. Storage write happens
  before any DB transaction opens; the DB write + `assign_or_queue` share one
  transaction (0010); emails are sent after commit, with a fallback address
  when nobody could be assigned.
  **Known gap, accepted for now:** `SubmitLeadService` calls
  `EmailSender.send()` directly rather than enqueuing the chunk-5 ARQ jobs —
  decision 0004's "async via worker" isn't actually wired end-to-end yet, so
  a slow/failing transport currently *would* block the request. The worker
  jobs exist and are unit-tested but nothing calls them. Flagged rather than
  fixed, to keep the MVP push moving; revisit before this is called done.
- **Chunk 7 (auth):** `services/auth.py` (bcrypt + JWT, access/refresh with a
  `type` claim guarding against token type confusion), `ports/refresh_store.py`
  + `InMemoryRefreshTokenStore`/`RedisRefreshTokenStore`, `api/dependencies.py`
  (`get_current_user`, `require_permission`), `api/v1/auth.py` (login sets
  httpOnly `access_token`/`refresh_token` cookies; refresh rotates and stores
  the *hash* of the refresh token, never the token itself, in the store).
- **Chunk 9 (frontend):** all six screens from decision 0009 — `/apply`,
  `/apply/success`, `/login`, `/leads`, `/leads/[id]`, `/admin/users` — built
  against the documented API contract with a shared `lib/api-client.ts`,
  `StateBadge`, role-aware `NavBar`, and hand-rolled Tailwind primitives (no
  Radix/RHF/Zod this pass, per the speed directive — a simplification from
  0009's original plan, not a rejection of it). 30 vitest tests, clean
  typecheck.

**Wiring** (coordinating session, after all three chunk 5/6/7 agents
landed): `main.py`'s lifespan now builds `app.state.storage`
(`LocalDiskStorage`) and `app.state.email_sender` (`Filesystem`/`InMemory`
per `Settings.email_transport`) alongside the existing DB/Redis connections;
`api/v1/__init__.py` aggregates `auth` + `leads` under `/api/v1`;
`workers/main.py` registers the two email jobs and builds `ctx["email_sender"]`
in an `on_startup` hook. Added `Settings.web_base_url` (deep links in the
attorney notification email) — the one `config.py` change this pass.

**Full stack smoke-tested for real**, not just unit tests: `make up` brings
up all five services healthy. A gap surfaced immediately — **nothing applied
migrations to the dev database**; `make up` never had a migration step, only
the test fixtures did. Fixed with a new `infra/migrate_cli.py` +
`make migrate`, now called automatically from `make up`. After that: a real
multipart `POST /api/v1/leads` returned 201, wrote both `.eml` files to
`var/mail/`, and — since no attorney existed yet — correctly left the lead
`PENDING`/unassigned and addressed the attorney email to the fallback
address (0010's "no attorneys" path, exercised for real, not just in a
test). A real attorney row + bcrypt hash inserted directly, then
`POST /auth/login` → `GET /auth/me` round-tripped real cookies successfully.

**Exit:** unit suite 97 (api) + 30 (web), all green, ruff/mypy/tsc clean.
Chunks 5, 6, 7, 9 functionally complete for the MVP; chunk 8 (internal lead
+ user endpoints — list/detail/transition/assign/resume-download/delete,
user management, audit) in progress next. Integration/e2e tests for
everything built this sprint remain owed, per the working-mode change above.

## 2026-07-23 — Chunk 8: internal lead + user endpoints, and a full live smoke test

Built by one agent (the parallel batch was done; no collision risk left, so
it registered its own router in `api/v1/__init__.py` directly rather than
routing through the coordinating session). New: `ports/pagination.py`
(opaque base64url cursor over `(created_at, id)`, `InvalidCursorError` → 400),
`services/lead_admin.py`, `services/user_admin.py`, and three new routers
(`leads_admin`, `users`, `audit`) — 12 new endpoints. `LeadRepository` and
`UserRepository` both grew new methods (`list_leads`, `soft_delete`,
`unassign_all_for_attorney`, `list_all_events`, `list_all`, `update`), added
to the Protocol and **both** implementations together, keeping the fake
honest per decision 0002.

**One real bug, self-caught:** the agent's first draft named the paginated
list method `list`, which shadows the builtin `list` type for every
`list[...]` annotation declared later in the same class body — mypy failed
with "Function ... is not valid as a type" across three files. Renamed to
`list_leads()`. A useful reminder that Python method names share a namespace
with builtins inside their own class scope.

**Reassignment doesn't get its own repository method** — it reuses
`LeadRepository.assign`, since decision 0010 has no separate `REASSIGNED`
event type; reassignment is just another `ASSIGNED` event with
`from_assignee_id` populated.

**Known pre-existing flakiness, not fixed:** `test_tampered_signature_is_rejected`
(chunk 7) fails intermittently (~1-in-6) — flipping the JWT's last base64url
character sometimes only touches padding/don't-care bits, so the signature
occasionally still validates by chance. Left alone since chunk 7's files were
out of scope for this agent; worth a proper fix (flip a byte earlier in the
signature, not the last character) before this is called done.

### Full live smoke test, after wiring chunk 8 in

Rebuilt `api`+`worker`, then drove the real running stack end to end with
curl and direct `psql` checks — not just unit tests against fakes:
- `GET /api/v1/leads` (attorney session) → the lead from the earlier chunk
  6 smoke test, unassigned, as expected (no attorney existed at submission
  time).
- `GET /api/v1/leads/{id}` → full detail incl. the `SUBMITTED` event.
- `PATCH /api/v1/leads/{id}/state` → `REACHED_OUT`, confirmed via a repeat
  `GET`.
- `GET /api/v1/leads/{id}/resume` → streamed back real PDF bytes
  (`file` confirmed `PDF document, version 1.4`).
- Inserted a real admin user (bcrypt hash generated via `services/auth.hash_password`
  in the api container, inserted with raw SQL — there's no seed script yet,
  a real gap for chunk 11's "clone and run in 5 minutes" bar).
- `GET /api/v1/users`, `GET /api/v1/audit` as admin → both correct.
- **Permission enforcement verified, not just asserted in a test:** the
  attorney session hit `GET /api/v1/users` → real 403.
- **Round-robin assignment verified live:** submitted a second lead after
  the attorney existed → auto-assigned to them immediately (`assigned_to_id`
  set in the DB), unlike the first lead.
- **Deactivation queue-drain verified live:** `PATCH /api/v1/users/{id}`
  `{"is_active": false}` on the attorney holding the second lead → the lead's
  `assigned_to_id` went back to `NULL` in the same request (no other active
  attorney existed to redistribute to, so it correctly stayed queued rather
  than erroring — decision 0010's "zero active attorneys" case, hit for
  real).
- One real friction point: the access-token cookie expired mid-session
  (15-minute TTL, real wall-clock time passed during the multi-minute agent
  runs) and a stale-cookie request correctly came back 401 rather than
  silently succeeding — re-login fixed it. Not a bug, just a note that manual
  smoke-testing across a long session needs re-auth.

**Exit:** 150 unit tests (up from 97), ruff/mypy strict clean, all 12 new
routes present in the OpenAPI schema, and the golden path — submit → assign
→ email → list → detail → transition → download → admin reassign/deactivate
→ audit — verified against the real running stack end to end. The MVP is
functionally complete for chunks 0–9. Chunks 10 (hardening: rate limiting,
structured logging, graceful shutdown) and 11 (CI, coverage gates, seed
script, README bootstrap) are not started.

## 2026-07-23 — Closing the three known gaps

### Email dispatch is now actually asynchronous (decision 0004, for real)

`SubmitLeadService` called `EmailSender.send()` directly — functionally
correct but not what `0004` decided, and it meant a slow/failing transport
would have blocked the request despite the whole point of the worker
process. Fixed by inserting a `JobQueue` port (`ports/job_queue.py`,
`enqueue(job_name, /, **kwargs)`) between the service and the transport:
`services/submit_lead.py` now enqueues `"send_prospect_confirmation"` /
`"send_attorney_notification"` by name instead of importing `infra.email`
directly — `services/` still imports no framework, `arq` stays confined to
the new `infra/queue/arq_job_queue.py` adapter (`InMemoryJobQueue` is the
fake half). `main.py`'s lifespan now opens a producer-side ARQ pool
(`app.state.job_queue`, best-effort like the DB/Redis connections — a job
queue that can't be reached degrades `POST /leads` to 503 rather than
silently sending nothing) instead of building an `EmailSender` for the API
process; the worker process was already building its own `EmailSender` in
`_on_startup`, unchanged.

Verified live, not just re-passing the updated unit tests: rebuilt
`api`+`worker`, submitted a lead, and watched the worker's own log line
consume both jobs off Redis (`→ send_prospect_confirmation(...)` /
`→ send_attorney_notification(...)`) a few hundred ms after the API had
already returned 201 — the request no longer waits on mail delivery.

### The flaky JWT tampered-signature test

`token[:-1] + "a"` flipped only the final base64url character of the
signature. A 256-bit HMAC signature encodes to 43 base64url characters
(258 bits), so the last character carries 2 unused padding bits — flipping
only that character can, by chance, decode back to byte-identical signature
bytes, making the "tampered" token accidentally still valid. Fixed by
flipping a character in the *middle* of the signature instead, which is
always a fully-meaningful 6-bit position. Reran the single test 20 times in
a loop after the fix — 20/20 green (spot-check, not a proof, but the actual
bug — an edge character, not a middle one — is gone by construction).

### No seed script

`infra/seed_cli.py` (`python -m alma_api.infra.seed_cli`, wired into a new
`make seed`, itself called from `make up` after `make migrate`) creates two
demo accounts — `admin@alma.example` / `attorney@alma.example`, both password
`<role>-password` — idempotently (skips any email that already exists,
verified by running it twice in a row). Replaces the by-hand `psql INSERT`
used during the chunk 8 smoke test. `make up`'s output now prints both
logins directly, which is most of chunk 11's "one-command bootstrap, both
seeded accounts" bar met early.

**Exit:** 150 unit tests still green, ruff/mypy strict clean, `make up` →
`make migrate` → `make seed` → real login with a seeded account, all
verified against the live stack. All three known gaps from the chunk-8
status update are closed. Remaining, not started: chunk 10 (rate limiting,
structured logging, graceful shutdown), chunk 11's CI workflow and coverage
gates, and every integration/e2e test since chunk 4.
