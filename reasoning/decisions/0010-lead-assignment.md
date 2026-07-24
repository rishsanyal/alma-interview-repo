# 0010 — Assignment is a queue that drains: round-robin whenever capacity appears

- **Status:** Proposed
- **Date:** 2026-07-23
- **Chunk:** 3 / 6 / 8
- **Amends:** `0007` (concurrency claim, `lead_events` shape)
- **Directed by the user:** *"Leads are assigned to attorneys on a round-robin
  basis."* Then, on edge cases: *"If there are no attorneys we'll still put all
  leads in a queue and a lead is assigned as soon as an attorney registers.
  Deactivating an attorney puts ALL of their leads back into a queue. Any
  attorney can reach out to any lead."*

> **Revised before implementation.** The first draft treated assignment as a
> one-shot push at submission, with an unassigned lead requiring an admin to
> place it by hand, and deactivation touching only *open* leads. The revision
> below replaces both: assignment is a **queue that drains**, and deactivation
> returns **all** of an attorney's leads. Recorded rather than quietly edited,
> because the shift from "push once" to "drain continuously" is the substance of
> the decision.

## Context

The design originally had **no assignment**. Leads sat in a shared pool, everyone
saw everything, and ownership was recorded retroactively via `reached_out_by_id`.
Two holes followed:

1. **Duplicate outreach.** `0007` claimed `SELECT … FOR UPDATE` settled two
   attorneys acting on one lead. It does not — the lock serialises the *database
   write*, but real outreach happens out-of-band, by phone or personal email,
   *before* anyone clicks. Both can contact the prospect; one then wins the mark.
2. **No accountability.** A lead nobody owns is a lead nobody is responsible for.

Plus a plain gap: the attorney notification email had **no defined recipient**.

## Options considered

### A. Shared queue, no ownership (status quo) — rejected
Both holes stay open, recipient stays undefined.

### B. Manual claim-before-contact — rejected
Cheap, and closes duplicate outreach. But distribution depends on who is
watching, so leads still go stale, and notifications still have no personal
recipient.

### C. Round-robin auto-assignment ← chosen
Every lead has an owner from the moment it exists; notification goes to that
person by name.

### D. Least-loaded assignment (by open lead count) — deferred
Fairer in reality: it accounts for attorneys who are behind. Needs a definition
of "load" we have no requirements for. The natural upgrade.

### E. Routing by specialisation — not possible
We collect four fields, none routable. Adding a visa-type field would degrade the
prospect's experience for the firm's internal convenience.

## Decision

**Every lead is either owned by an active attorney or sitting in the unassigned
queue.** The queue drains round-robin whenever capacity appears.

### Selection: round-robin as *least-recently-assigned*

```sql
SELECT id FROM users
 WHERE role = 'ATTORNEY' AND is_active
 ORDER BY last_assigned_at NULLS FIRST, id
 LIMIT 1
   FOR UPDATE SKIP LOCKED;
```

Why not the obvious alternatives:

- **A rotating index breaks on roster change.** Deactivate the second of five and
  every subsequent position shifts — the rotation jumps and silently skips
  someone. A timestamp is self-correcting.
- **`NULLS FIRST` gives a newly-created attorney the very next lead**, which is
  the fair and intuitive behaviour, for free. It is also what makes the
  "assign as soon as an attorney registers" requirement fall out naturally rather
  than needing special-casing.
- **`FOR UPDATE SKIP LOCKED` gives correct concurrency without serialising.** Two
  simultaneous submissions do not collide on one attorney; the second skips the
  locked row. A plain `FOR UPDATE` would queue every submission behind one lock.
- **It lives in Postgres, transactional with the write it governs.** A Redis
  counter is neither durable nor transactional; losing it silently resets
  fairness.

**Only `role = ATTORNEY` is in the rotation.** `ADMIN` is an operations role
(persona Sam) — holding attorney *permissions* per `0003` is not the same as
carrying a caseload. The seed creates **two** attorneys plus one admin, so the
rotation is visible in the demo rather than theoretical.

### Four things trigger placement

| trigger | behaviour |
|---|---|
| **Lead submitted** | assign inside the insert transaction; if no attorney is available, the lead enters the queue |
| **Attorney created or reactivated** | drain the queue — `NULLS FIRST` means a new attorney is first in line anyway |
| **Attorney deactivated** | return **all** their leads to the queue, then drain |
| **Periodic sweep (every 5 min)** | drain anything still queued |

The sweep exists because the other three are *event-driven*, and a missed or
dead-lettered event would otherwise strand leads unassigned **silently and
forever**. The sweep converts that class of failure into a bounded five-minute
delay. It is cheap — a no-op query when the queue is empty — and it is what makes
the whole scheme genuinely self-healing rather than merely well-intentioned.

> There is no self-registration in this system (`0003`): admins create users. So
> "as soon as an attorney registers" is implemented as *created or reactivated*.

### Queue drain semantics

- **FIFO by `lead.created_at`.** The prospect who has waited longest is placed
  first. Fairness to prospects outranks fairness to attorneys — one is waiting on
  a life decision, the other is waiting for work.
- Each lead in the drain picks its own attorney via the query above, so a drain
  of 12 leads across 3 attorneys distributes 4/4/4.
- **Single-flight via a Redis lock with TTL.** Two deactivations in quick
  succession would otherwise run two concurrent drains. `SKIP LOCKED` on the lead
  rows is the correctness backstop; the lock is there so we do not do the work
  three times.
- The drain runs **as an ARQ job**, not inline, so an admin deactivating an
  attorney with 200 leads is not made to wait for 200 assignments.

### Deactivation: unassign synchronously, redistribute asynchronously

Unassignment happens **in the deactivation transaction** — we must never leave a
lead pointing at an inactive attorney, even briefly. Redistribution is enqueued
and runs in the worker. Between the two, the leads are queued, which is a valid
and visible state rather than a broken one.

**All** of the attorney's non-deleted leads return to the queue, including
`REACHED_OUT` ones. Assignment models **ownership of the relationship**, not just
who performs the next action — and a departed attorney's closed leads would
otherwise be owned by someone who cannot log in, with nobody to answer a
follow-up.

### When the queue cannot drain

If there are no active attorneys, leads simply stay queued. **A submission is
never rejected because of an internal staffing problem** — `0004` establishes
that the prospect's data is the asset and a lost lead is the worst outcome this
product has. We log at `ERROR`, notify `LEAD_FALLBACK_EMAIL`, and surface the
queue in an *Unassigned* filter. This also closes the previously undefined
notification-recipient gap: **the notification goes to the assignee's own
address**, with the fallback used only when the lead is queued.

### Ownership vs. action

**Any attorney may mark any lead reached-out**, not only the assignee —
restricting it would break holiday cover. `assigned_to_id` (who owns it) and
`reached_out_by_id` (who acted) are both kept: they answer different questions
and diverge legitimately. Admins can reassign directly via `LEAD_ASSIGN`;
attorneys cannot hand leads to each other, which is one line in
`ROLE_PERMISSIONS` if that turns out to be needed daily.

### `lead_events` becomes a typed event log (amends `0007`)

Assignment changes no `state`, so it does not belong in the `PENDING →
REACHED_OUT` machine — and a `CLAIMED`/`ASSIGNED` state would break the two-state
lifecycle the brief specifies. But `0007`'s `(from_state, to_state, actor_id)`
shape only models transitions.

| column | note |
|---|---|
| `event_type` | `SUBMITTED` · `ASSIGNED` · `UNASSIGNED` · `STATE_CHANGED` |
| `actor_id` | **nullable — null means the system acted** |
| `from_state`, `to_state` | nullable; set only for `STATE_CHANGED` |
| `from_assignee_id`, `to_assignee_id` | nullable; set only for assignment events |

An earlier draft had a separate `REASSIGNED` type. Dropped: a reassignment is
just `ASSIGNED` with `from_assignee_id` populated, and *whether a human or the system
did it* is already answered by `actor_id` being set or null. One less type, no
information lost.

The nullable `actor_id` is the interesting part — the system is a legitimate
actor here, and modelling that honestly beats inventing a synthetic "system
user" that would then need a row, a role, and an explanation.

One table, one ordered timeline, which is what the detail page and Sam's audit
view need. Two tables would force the UI to merge streams to render one history.

## Consequences

### What this buys us
- Every lead has an accountable owner, or is visibly queued waiting for one.
- "Unassigned" is never terminal while any attorney exists — the system converges
  on its own.
- The notification email finally has a defined, personal recipient.
- Duplicate outreach becomes unlikely by construction rather than by etiquette.
- A firm can start with zero attorneys, collect leads, and have them distributed
  the moment someone is added. That is a real bootstrap story, not a degraded one.

### What this costs us
- **Round-robin is fair by count, not by burden.** An attorney with thirty open
  leads receives the same share as one with two. A real limitation, and the queue
  drain makes it sharper: deactivating someone with 200 leads dumps all of them
  evenly onto colleagues who may already be behind. Least-loaded (D) is the fix.
- **Reassigning `REACHED_OUT` leads hands people relationships they know nothing
  about.** A new owner inherits a closed lead with no context beyond the audit
  trail. Accepted — ghost ownership is worse — but it is a genuine cost, and it
  churns the event log on every departure.
- **The 5-minute sweep is a band-aid over event-driven placement.** It is the
  honest admission that we do not trust our own triggers to be exhaustive. Cheap
  insurance, but insurance is what it is.
- `last_assigned_at` is denormalised state on `users` maintained in the same
  transaction. Forget it once and the rotation stalls silently on one person for
  days — which is why the test asserts *distribution*, not merely that assignment
  occurred.
- Four nullable columns on `lead_events` where only some combinations are valid.
  Enforced by a check constraint and by construction in the domain, not by types.
- Out-of-office is unmodelled: an attorney on leave keeps receiving leads until
  an admin deactivates them — which now also dumps their entire history back into
  the queue, making deactivation a heavier action than "they're away this week"
  deserves.

### What would make us revisit
Uneven backlogs (→ least-loaded), real practice areas (→ routing, which first
needs something to route on), or holidays being common enough that deactivation
is the wrong tool (→ an availability flag distinct from `is_active`).
