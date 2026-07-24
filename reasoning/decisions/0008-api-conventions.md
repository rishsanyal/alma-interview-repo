# 0008 — API conventions: versioning, transitions as sub-resources, cursor pagination, one error shape

- **Status:** Proposed
- **Date:** 2026-07-23
- **Chunk:** 6 / 8

## Context

Four small conventions, decided once and applied everywhere. Individually minor;
collectively they are most of what makes an API feel designed rather than
accumulated — which is the "production level repo" bar the assignment sets.

## Decisions

### 1. Version in the path: `/api/v1/...`

Considered header-based versioning (cleaner in theory, and the purist's choice)
and no versioning at all (defensible for an internal API). Chose the path because
it is greppable, cacheable, trivially routable, and visible in every log line and
curl command. Header versioning is invisible exactly when you are debugging.
**Cost:** the version leaks into client URLs, so v2 means touching every caller.

### 2. Transitions are sub-resources: `PATCH /leads/{id}/state`

Rejected `PATCH /leads/{id}` with `{"state": "..."}` in the body. A generic PATCH
implies every field is patchable, which invites the question of whether an
attorney can edit a prospect's name or email — they cannot, and the URL should
say so rather than a validator quietly rejecting it. A named endpoint makes the
one legal mutation explicit, keeps authorization scoped to the action rather than
the resource, and gives the audit log a natural hook.
**Cost:** less RESTful-orthodox, and it does not generalise if leads later become
broadly editable.

### 3. Cursor pagination, not offset

Offset pagination is easier and every reviewer recognises it. It is also wrong
here: leads arrive continuously and the list is sorted newest-first, so a new
submission between page 1 and page 2 shifts every row down and the user sees a
duplicate — the classic bug. An opaque cursor over `(created_at, id)` is stable
under concurrent inserts and stays O(log n) rather than degrading as the table
grows.
**Cost:** no random page access ("jump to page 7"), which the UI must respect —
infinite scroll or next/prev only, never numbered pages. Slightly more code, and
an opaque cursor is harder to hand-craft when debugging.

### 4. One error envelope, everywhere

```json
{ "error": { "code": "VALIDATION_ERROR",
             "message": "Résumé must be a PDF, DOC or DOCX.",
             "details": [{ "field": "resume", "issue": "unsupported_media_type" }],
             "request_id": "01J..." } }
```

`code` is a stable machine-readable string; `message` is human-facing and safe to
show a prospect; `details` is field-scoped so the web form can attach errors to
inputs; `request_id` correlates to logs across api → worker.

FastAPI's default `{"detail": ...}` is inconsistent — a string sometimes, a list
of validation objects other times — so the frontend would need to branch on
shape. We install exception handlers that normalise everything, including
`RequestValidationError` and unhandled 500s.
**Cost:** we fight the framework's defaults, and every new exception type needs a
mapping or it falls through to a generic 500.

### Cross-cutting: 404 over 403 for unauthorised access to a specific lead

Returning 403 confirms a resource exists to someone not allowed to see it. We
return 404 and leak nothing. **Cost:** genuinely confusing to debug when it is
actually a permissions bug — mitigated by logging the real reason server-side
with the request id.

## Consequences

### What this buys us
- A frontend that handles errors in one place instead of per-endpoint.
- A leads list that behaves correctly while submissions are arriving.
- URLs that document what is and is not mutable.

### What this costs us
- Cursor pagination forecloses numbered pages, permanently, in the UI.
- The normalised error layer is code we own and must keep exhaustive.
- Path versioning makes a future v2 a client-visible migration.

### What would make us revisit
Public/third-party consumers would raise the bar toward a documented deprecation
policy and probably content negotiation. Internal-only, none of this needs to
change.
