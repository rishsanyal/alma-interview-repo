# 0003 — JWT over httpOnly cookies, with a permission-based `ATTORNEY` / `ADMIN` model

- **Status:** Proposed
- **Date:** 2026-07-23
- **Chunk:** 7

## Context

The assignment says the internal UI is "guarded by auth" and nothing more — no
identity provider, no session model, no user-management story. The design goal is
to demonstrate production authentication without building an IdP nobody asked
for.

We additionally want an **admin** with full access across the system: everything
an attorney can do, plus the operator capabilities an attorney should not have.

One constraint shapes everything: auth must be enforced at the **API**, not just
in Next.js. A guard that lives only in the frontend is decoration — anyone can
curl the API directly. Next.js middleware is a UX affordance (redirect to login);
the FastAPI dependency is the actual control.

## Options considered

### A. Static shared API key in env
- **Pro:** ~10 lines.
- **Con:** no identity, so `lead_events.actor_id` is meaningless and the audit
  trail in `0007` collapses. "Which attorney reached out?" is a question this
  product implicitly asks and this option cannot answer.
- **Con:** no revocation, no expiry, no roles — so no admin either.

### B. JWT access + refresh, seeded `users` table, httpOnly cookies
- **Pro:** real identity, so the audit trail works and roles are meaningful.
- **Pro:** httpOnly + `SameSite=Lax` + `Secure` keeps tokens out of reach of XSS,
  unlike the localStorage pattern that dominates tutorials.
- **Pro:** self-contained — no signup, no network, works offline, seeds with
  known credentials so a reviewer logs straight in.
- **Con:** we hand-roll token issuance and rotation, which is exactly the
  category of code one is advised not to hand-roll.
- **Con:** stateless JWTs cannot be revoked before expiry without server state.

### C. NextAuth.js credentials provider, FastAPI trusts a shared secret
- **Pro:** idiomatic Next.js, session plumbing handled.
- **Con:** splits auth across two services and makes API security contingent on a
  secret shared with the web tier — harder to reason about and to test, for a
  system whose API is the primary artifact.

### D. Hosted IdP (Auth0/Clerk/Cognito)
Correct at a real company, wrong here: requires signup and network, and the
interesting parts become configuration rather than engineering.

## Decision

Option **B**. Access token 15 min, refresh token 7 days, both httpOnly cookies.
Passwords hashed with bcrypt via `passlib`.

Refresh tokens are **rotated on use and tracked server-side in Redis**, which
buys back the revocation stateless JWTs give up: logout genuinely invalidates,
and reuse of a rotated token is detectable as theft. This is the one place we
accept statefulness, deliberately.

### Authorization is permission-based, not role-based

The naive version scatters `if user.role == Role.ATTORNEY` through the handlers,
and then adding `ADMIN` means finding every one of those checks and remembering
to include it. That bug is so common it is practically the default outcome.

So roles map to permission sets, and endpoints require *permissions*:

```python
class Permission(StrEnum):
    LEAD_READ, LEAD_TRANSITION, LEAD_DELETE, USER_MANAGE, AUDIT_READ

ROLE_PERMISSIONS = {
    Role.ATTORNEY: frozenset({LEAD_READ, LEAD_TRANSITION}),
    Role.ADMIN:    ROLE_PERMISSIONS[Role.ATTORNEY] | {LEAD_DELETE, USER_MANAGE, AUDIT_READ},
}
```

`ADMIN` is defined as a **superset** of `ATTORNEY` rather than a parallel list,
so an admin can never accidentally lack an attorney capability. Endpoints declare
`Depends(require(Permission.LEAD_TRANSITION))` and never mention roles at all.

| capability | ATTORNEY | ADMIN |
|---|---|---|
| List / view leads, download résumés | ✅ | ✅ |
| Mark a lead `REACHED_OUT` | ✅ | ✅ |
| Create / list / deactivate users | ❌ | ✅ |
| Delete a lead | ❌ | ✅ |
| Read the cross-lead audit log | ❌ | ✅ |

Admin-only endpoints: `POST|GET /api/v1/users`, `PATCH /api/v1/users/{id}`
(deactivate), `DELETE /api/v1/leads/{id}`, `GET /api/v1/audit`.

**Lead deletion is a soft delete of the row and a hard delete of the file.** The
`lead_events` history survives for audit, but the résumé — the actual personal
data — is removed from disk. Keeping an audit trail while genuinely destroying
the sensitive artifact is the behaviour a data-deletion request needs.

The seed script creates one `ADMIN` and one `ATTORNEY`, both documented in the
README.

## Consequences

### What this buys us
- Every transition is attributable to a real user, which is what makes `0007`'s
  audit trail worth having. These two decisions justify each other.
- Adding a role later is one entry in `ROLE_PERMISSIONS` and zero endpoint
  changes — and the permission map is a pure dict, so it is exhaustively unit
  tested in microseconds.
- Zero-setup demo with two accounts showing a real privilege difference.

### What this costs us
- **We are writing our own auth.** Mitigated by leaning on `passlib` and
  `python-jose` over primitives, and by testing the nasty cases explicitly:
  tampered signature, expired token, and a refresh token presented as an access
  token (type confusion — real, and commonly missed).
- Redis is now on the critical path for session refresh. Acceptable; it is
  already a hard dependency for the queue.
- The indirection of permissions-behind-roles is mild over-engineering at two
  roles. It pays for itself at three, and the cost is one dict.
- **Admin is a single point of catastrophe** — one account can delete leads and
  create users, with no second approval and no MFA. Fine for this exercise;
  genuinely dangerous in production.
- No password reset, no MFA, no lockout, no self-registration. Explicit
  non-goals, recorded so it is visible we chose rather than forgot.

### What would make us revisit
Any real user base. The moment humans other than seeded accounts need
credentials, this should become a hosted IdP — `require(Permission.X)` is the
seam where that swap happens without touching a handler.
