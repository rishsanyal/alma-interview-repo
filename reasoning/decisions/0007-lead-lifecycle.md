# 0007 — Explicit state machine in the domain, plus an append-only event log

- **Status:** Proposed
- **Date:** 2026-07-23
- **Chunk:** 3
- **Amended by `0010`:** `lead_events` is generalised to a typed event log, and
  the concurrency claim below is corrected — see *Correction* at the end.

## Context

A lead starts `PENDING` and moves to `REACHED_OUT` when an attorney manually
marks it. That is the entire specified lifecycle: two states, one transition.

It is tempting to treat this as a column update and move on. The reason not to is
that this is the one piece of genuine *business logic* in the assignment — and
its behaviour under concurrency and its auditability are exactly what
distinguishes a production implementation from a demo.

## Options considered

### A. A `status` column, updated directly by the endpoint
- **Pro:** minimal. One line in the handler.
- **Con:** the rule "you cannot un-reach-out" lives nowhere, or lives in the HTTP
  layer where it cannot be unit-tested without a request.
- **Con:** no answer to "who marked this, and when" — and since the whole feature
  is *an attorney reached out to a person*, that is the first question anyone
  will ask of the data.
- **Con:** last-write-wins under concurrency, silently.

### B. Explicit state machine in the domain + append-only `lead_events`
- **Pro:** the transition rule is a pure function, unit-testable in microseconds
  with no database — which is what makes the fast TDD loop in `0002` possible for
  the one part of the system where it matters most.
- **Pro:** `lead_events` answers who/when/from→to permanently, and gives the
  detail view a real history rather than a single timestamp.
- **Pro:** adding states later (`CONTACTED`, `CONVERTED`, `REJECTED`) is a change
  to a transition table, not a hunt through handlers.
- **Con:** two writes per transition and a table the assignment never asked for.

### C. Full event sourcing — events are the source of truth, state is a projection
- **Pro:** perfect auditability; state is derivable at any point in time.
- **Con:** wildly disproportionate for two states. Adds projection rebuilds,
  eventual consistency and versioning concerns to a feature with one transition.
  This is the option that looks sophisticated and is actually a failure of
  judgement.

## Decision

Option **B**. `LeadState` is an enum; `LeadStateMachine` holds a transition table
and raises `InvalidTransition` for anything not in it. `Lead.mark_reached_out(actor, at)`
validates through the machine, mutates state, and appends exactly one
`LeadEvent`. The service layer wraps both writes in one transaction, taking a
`SELECT … FOR UPDATE` on the lead row first.

Concurrency is settled deliberately: two attorneys clicking simultaneously
produce **one** transition, **one** audit row, and one loser. The loser gets
`200`, not `409` — re-marking an already-reached-out lead is treated as
**idempotent success**, because the user's intent ("this lead should be marked")
is already satisfied and an error would be a lie about the world. A `409` is
correct for a *conflicting* intent, which this is not.

## Consequences

### What this buys us
- The core rule is testable without any I/O, so it gets tested thoroughly and
  cheaply — including the concurrency case, which is usually skipped because it
  is awkward.
- A real audit trail, which is what makes `0003`'s user identity worth having.
  These two decisions justify each other; either alone is weaker.
- Adding lifecycle states later is a small, safe, local change.

### What this costs us
- A table and a domain class for what is currently a two-value enum. If the
  lifecycle never grows, this is over-engineering and we should own that word.
  The justification is auditability, which stands on its own — but if the audit
  requirement vanished, so would the case for this design.
- `SELECT … FOR UPDATE` serialises transitions per lead. Irrelevant at this
  scale; worth remembering it exists.
- Idempotent re-marking means the UI cannot distinguish "you marked it" from
  "someone else already had". Accepted: the detail view shows the event log,
  which answers it precisely.

### What would make us revisit
A lifecycle with branching or reversible transitions, or a compliance
requirement for tamper-evident history, would push toward C.

---

## Correction (added with `0010`)

**The concurrency argument above overstated what it solves.** It claimed that
`SELECT … FOR UPDATE` settles the case of two attorneys acting on the same lead.
It does not.

The lock serialises the **database write**. But the actual outreach — the phone
call, the personal email — happens *out-of-band and earlier*. Two attorneys can
both open a `PENDING` lead and both contact the prospect; only afterwards does
one of them win the mark. The prospect receives two approaches from the same
firm, and the loser's work leaves no trace.

What the lock genuinely guarantees is narrower and still worth having: **exactly
one transition and exactly one audit row**, never a double-write or a lost
update. That is a data-integrity property. Protecting the prospect's inbox is a
*workflow* property, and it is `0010`'s job — every lead now has an assigned
owner from the moment it is created.

The mistake is worth leaving on the record: two problems that both look like
"two attorneys, one lead" were treated as one, and a lock was credited with
solving something no lock can reach.

**Also amended:** `lead_events` as specified above — `(from_state, to_state,
actor_id)` — only models state transitions. `0010` adds assignment events, which
change no state, so the table becomes a typed event log with an `event_type`
discriminator and a **nullable `actor_id`** (auto-assignment has no human actor).
The state machine itself is unchanged.
