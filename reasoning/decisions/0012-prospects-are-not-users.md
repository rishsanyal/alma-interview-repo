# 0012 — Prospects are not users; the form is universally accessible

- **Status:** Proposed
- **Date:** 2026-07-23
- **Chunk:** 3 / 6
- **Directed by the user:** *"Prospects that submit leads don't have to be users
  necessarily. The form is universally accessible."*

## Context

The system has two populations, and conflating them would be a foundational
error:

| | **Prospects** | **Staff** |
|---|---|---|
| Row in `users`? | **No** | Yes |
| Authenticates? | Never | Always |
| Interactions | One submission | Daily |
| Identified by | An email string on a lead | An account |

The design already worked this way — `POST /leads` carries no auth dependency,
`users.role` admits only `ATTORNEY` and `ADMIN`, and prospect details are plain
columns on `leads` with no foreign key. This record exists because that was
**implicit**, surviving only as an assumption row in
`knowledge/target-users.md`.

The specific hazard: `leads.email` deliberately has no unique constraint. To
someone reading the schema cold, that looks like an omission. A well-meaning
contributor "fixes" it, and resubmission breaks — a prospect who sends a better
CV, or enquires about a second matter, gets a 409 they cannot understand and
nobody at the firm ever learns the lead was lost. Writing the constraint's
*absence* down is the cheapest possible insurance against that.

## Options considered

### A. Prospects are anonymous; the form is fully public ← chosen
No account, no login, no identity beyond a self-declared email.

### B. Prospect accounts, so they can track status
- **Pro:** a prospect could see progress, correct a typo, withdraw, or re-upload.
  Genuinely nicer for the anxious applicant (persona Priya).
- **Con:** a fundamentally different product. It means registration, password
  reset, email verification, session management, and a whole authenticated
  prospect-facing surface — for a firm whose actual next step is a phone call.
- **Con:** it puts a signup between a prospect and the firm. On a lead-capture
  form, every field and every step costs conversions.

### C. Magic-link status page — no password, tokenised URL in the confirmation email
The interesting middle ground: status visibility without accounts. Rejected for
now as unrequested scope, but it is the *right* answer if prospect visibility is
ever wanted, and it is worth recording so the option is not rediscovered from
scratch.

## Decision

**Option A.** Prospects are anonymous. The submission endpoint is public and
unauthenticated, and no prospect ever appears in `users`.

Consequences that land directly in the schema (chunk 3):

- **`leads.email` is `citext` and NOT unique**, deliberately. A non-unique index
  supports search and grouping. A comment in the DDL says so, so the absence
  reads as intent rather than oversight.
- **No foreign key from `leads` to `users` for the prospect.** The only `users`
  references on a lead are `assigned_to_id` and `reached_out_by_id` — both staff.
- **Repeat submissions are legitimate**, not duplicates to be collapsed. The same
  email submitting twice creates two leads.

Because repeats are legitimate but *interesting*, the lead detail page shows
**"N other submissions from this email"**, linked. One indexed query, and it stops
an attorney treating a resubmission as a fresh prospect or, worse, calling the
same person twice about the same thing. This directly serves Dana's stated fear
of losing track.

## Consequences

### What this buys us
- Zero friction on the one interaction that matters most. Nothing stands between
  a prospect and the firm.
- No prospect credential is ever stored, so there is no prospect password to
  leak, reset, or get wrong.
- The `users` table stays small and unambiguously staff-only, which keeps the
  permission model in `0003` coherent — every row in `users` has a role that
  means something.

### What this costs us
- **We never verify the email address.** Nobody confirms it is real, or that it
  belongs to the submitter. Two consequences, both real: a typo (`gmial.com`)
  silently strands the confirmation and leaves the attorney with an address that
  will never answer; and anyone can submit a form under someone else's address.
  We accept both — double opt-in would add a confirmation step to a form where
  friction directly costs prospects, and would delay the attorney's notification.
  **The cheap mitigation is client-side typo suggestion** on common domains,
  which is pure front-end and costs nothing at submit time.
- **Abuse control has no identity to attach to.** Rate limiting is per-IP only,
  which is both evadable (rotating addresses) and over-broad (one office NAT).
  It is the only lever we have without accounts.
- **A prospect has no access path to their own data** — cannot view, correct, or
  delete it. Only an admin can delete on their behalf, out of band. For a system
  holding CVs of named individuals this is a genuine data-protection gap, and the
  honest fix is option C, not a policy document.
- **No deduplication means the same person may appear as several leads**, and
  round-robin (`0010`) may assign those to *different* attorneys. The "other
  submissions" panel makes this visible but does not prevent it. Auto-assigning
  repeats to the original attorney would be the better behaviour and is not in
  scope.

### What would make us revisit
Any requirement for a prospect to see, correct, or withdraw their submission.
Option C (magic link) is the answer, and it needs no `users` row — which is why
this decision does not foreclose it.
