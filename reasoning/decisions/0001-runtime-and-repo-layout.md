# 0001 — Docker-compose monorepo as the unit of delivery

- **Status:** Accepted
- **Date:** 2026-07-23
- **Chunk:** 0

## Context

The assignment requires FastAPI + Next.js + Postgres + Redis + an email service:
five processes minimum, six with a background worker.

A probe of the host found Docker 20.10.17, Compose v2.6.0, Python 3.10.12, and
**no `node`, no `npm`, no `psql`, no `redis-cli`**. Node is the load-bearing
absence — the assignment mandates Next.js, so a JS toolchain must come from
somewhere no matter which way this decision goes.

Two questions to settle: containers or native, and one repo or several.

## Options considered

### A. Docker-compose monorepo — `apps/api`, `apps/web`, shared `e2e/`
- **Pro:** one clone, one `make up`. For work that will be read and run by
  someone else on unknown hardware, "it starts" beats architectural purity.
- **Pro:** cross-cutting changes (new lead field → migration, API schema, TS
  type, form input, test) land in one atomic commit. The biggest day-to-day win.
- **Pro:** the E2E suite gets a home belonging to neither app.
- **Pro:** `testcontainers` becomes available, which `0002` leans on for
  integration isolation.
- **Con:** container start (~30–45s cold) is too slow for a TDD inner loop.
- **Con:** Dockerfiles and compose are real code we maintain and nobody grades.
- **Con:** a monorepo makes it easy to accidentally couple api and web.

### B. Fully native — `apt install postgresql redis-server`, nvm for Node
Seriously considered mid-planning when simplicity was prioritised, then rejected.
- **Pro:** no container tax in the dev loop; `uvicorn --reload` and `next dev`
  restart in milliseconds. Real `psql`/`redis-cli`, ordinary logs, easy debugger
  attach. Fewer ungraded files.
- **Con:** three host installs instead of zero, requiring sudo, plus a README
  that forks per platform (apt vs brew).
- **Con:** costs us `testcontainers`; integration tests would need a hand-rolled
  create-and-drop-database harness plus `fakeredis`.
- **Con:** system-wide mutable state; version drift between machines; messy
  teardown.

### C. Managed free tiers (Neon + Upstash)
Rejected. Requires accounts and network, cannot run offline, puts live
credentials in `.env`, and nobody can evaluate the project without provisioning
their own backing services.

### D. Separate repos per app
Rejected for a single-author exercise: triples setup friction and leaves the E2E
tests homeless. The boundary discipline it would buy is available for free from
the layering rule inside `apps/api`.

## Decision

Option **A**. Single repository, `apps/api` + `apps/web` + `e2e`, orchestrated by
docker-compose, with a Makefile as the only interface a newcomer must learn.

Worth recording plainly: **this is a bootstrap decision, not an architecture
decision.** Postgres and Redis are reached through env-var connection strings and
everything else sits behind ports, so the application source is byte-identical
under option B. That is precisely why it was safe to change our minds mid-plan,
and why it stays cheap to change again.

## Consequences

### What this buys us
- `make up` boots the entire system. No local toolchain beyond Docker.
- Hot reload via bind mounts, so the container path *is* the development path —
  we are not maintaining two ways to run things.
- E2E runs against the same topology as the demo, so a green E2E run is a real
  statement about the shipped artifact.

### What this costs us
- **Cold start is genuinely annoying in the inner loop.** Mitigation: unit tests
  run *outside* Docker against pure-Python domain code with zero I/O. This is a
  large part of why the layering in `plan.md` §3 is strict — if the fast loop
  ever needs a container, we have made a layering mistake and should treat it as
  a defect, not an inconvenience.
- Container/volume indirection makes debugging worse than native, permanently.
  We are trading daily developer ergonomics for reviewer setup ergonomics, and
  that is the right trade only because this project is read more than it is
  developed.
- We rely on review discipline, not tooling, to keep api and web decoupled.

### What would make us revisit
Two teams or divergent deploy cadence (→ split repos). Or this becoming a
long-lived codebase developed daily rather than an artifact to be evaluated, at
which point the inner-loop tax starts to dominate and option B wins.
