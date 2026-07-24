# 0004 — Email dispatch is asynchronous, via a Redis-backed worker

- **Status:** Proposed
- **Date:** 2026-07-23
- **Chunk:** 5

> **Scope note.** This record decides *when and how reliably* an email is
> dispatched. It says nothing about how bytes actually leave the process — that
> is `0005`, deliberately kept separate. An earlier draft merged the two and was
> rightly rejected: the durability architecture and the transport have different
> lifetimes and must be able to change independently.

## Context

On submission the system must email both the prospect and an attorney. The
assignment separately requires Redis without saying what for, and a job queue is
the most defensible answer because it solves a problem the system genuinely has
rather than inventing one.

That problem: sending mail is slow (hundreds of ms to seconds) and fails for
reasons unrelated to the user's request. If we send inline, a transport outage
becomes a failed form submission and a **lost lead** — the worst outcome this
product has. The prospect's data is the asset; the email is a notification about
it. Those two things must not share a failure domain.

## Options considered

### A. Synchronous send inside the request handler
- **Pro:** simplest possible thing, no worker.
- **Con:** couples lead capture to transport availability; retries have nowhere
  to live; leaves Redis's presence in the stack unjustified.

### B. FastAPI `BackgroundTasks`
- **Pro:** async with no new infrastructure, one line of code.
- **Con:** in-process and in-memory. A restart, deploy or crash between response
  and send drops the email silently, with no record it was ever owed. No retry,
  no backoff, no visibility. This is the option that *looks* right and quietly
  isn't.

### C. Redis-backed queue + separate worker (ARQ)
- **Pro:** the enqueue is durable — a crashed worker resumes rather than forgets.
- **Pro:** retry with exponential backoff and a dead-letter queue are
  first-class, so a transient blip self-heals instead of paging someone.
- **Pro:** submission latency stops depending on the transport; p99 drops from
  seconds to milliseconds.
- **Pro:** gives Redis real work, satisfying the tech requirement honestly.
- **Con:** a fifth process to run, supervise and test.
- **Con:** eventual consistency — "submitted" no longer means "sent", and
  failures are invisible unless surfaced.

### D. Celery instead of ARQ
Rejected. The industry default, but sync-first, heavyweight, and awkward beside
an async FastAPI codebase. ARQ is asyncio-native, small, and shares the app's
connection idioms. Celery wins at large scale or with complex routing; neither
applies here.

## Decision

Option **C**. `POST /leads` commits the lead, then enqueues two jobs. A worker
process consumes them and delegates the actual send to whatever `EmailSender`
is configured (`0005`).

**Ordering is part of the decision:** enqueue happens *after* commit, never
inside the transaction. The failure mode is then "lead saved, email delayed" —
recoverable, and the queue retries — rather than "email sent about a lead that
was rolled back", which is unrecoverable and confusing to a prospect.

Jobs carry an **idempotency key** derived from `(lead_id, recipient_kind)`, so a
retry after a partial failure cannot double-send.

## Consequences

### What this buys us
- Lead capture survives total email-transport failure.
- Transient failures never reach a human.
- Fast, predictable submission latency, independent of transport.

### What this costs us
- **A fifth process,** with its own lifecycle, logging and shutdown semantics.
  Graceful drain on SIGTERM becomes our problem (chunk 10).
- **Silent-failure risk.** Once a job exhausts its retries it lands in a
  dead-letter queue nobody is watching. We are not building alerting, so this is
  a real, accepted gap — flagged in `docs/DESIGN.md` as the first thing to add
  before this served real traffic.
- Debugging becomes distributed: one submission spans api → Redis → worker →
  transport. This is why request-id propagation (chunk 10) is scoped in rather
  than optional.
- E2E tests must wait for asynchronous completion. Mitigated with a bounded poll
  against the transport's output, never a fixed sleep.

### What would make us revisit
Volume justifying per-recipient rate limiting, scheduled/digest sends, or
delivery-status webhooks. The queue stays; the job payloads would grow.
