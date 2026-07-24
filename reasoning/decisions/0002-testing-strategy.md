# 0002 — Double-loop TDD with port fakes and shared contract suites

- **Status:** Proposed
- **Date:** 2026-07-23
- **Chunk:** 0 (governs every chunk)

## Context

TDD is a stated requirement, and every chunk must carry unit, integration and
E2E coverage. The design question is not *whether* to test but **what each level
is allowed to touch** — get that wrong and you end up with either a suite too
slow to drive development, or a suite so mock-heavy it passes while production
is broken.

Two specific hazards to design against:

1. **The slow inner loop.** If the fastest test needs Postgres, TDD dies quietly.
   Nobody announces they stopped; they just start writing code first.
2. **Fake drift.** In-memory doubles start faithful and slowly diverge from the
   real adapter. The suite stays green; the system rots. This is the standard
   failure of mock-based testing and it is worth engineering against explicitly.

## Options considered

### A. Classic pyramid with mocking libraries (`unittest.mock`) at every seam
- **Pro:** fastest to write, zero infrastructure.
- **Con:** tests assert *how* code is called, not what it achieves, so they break
  on every refactor and pass through real integration bugs. Hazard 2 in full.

### B. Integration-heavy — hit a real database in nearly every test
- **Pro:** high confidence, tests describe real behaviour.
- **Con:** minutes-long suite. Hazard 1 in full. Also makes it painful to test
  error paths (how do you make S3 fail on demand?).

### C. Hexagonal ports, hand-written fakes, plus a **contract suite executed
against both the fake and the real adapter**
- **Pro:** unit tests use fakes and stay sub-second — the inner loop survives.
- **Pro:** the contract suite is the antidote to fake drift. If `InMemoryStorage`
  and `S3Storage` must both pass the same file, the fake cannot quietly lie.
- **Pro:** error injection is trivial — the fake gets a `fail_next()` switch, so
  rollback and retry paths are cheap to test properly rather than skipped.
- **Con:** we write and maintain the fakes ourselves.
- **Con:** requires the layering discipline of `0001` to hold. If domain code
  ever imports the database driver, the whole scheme collapses. (`0011` later
  settled that driver as asyncpg with hand-written SQL, which does not change
  this argument — only the name of the import that must never appear.)

## Decision

Option **C**, run as double-loop TDD: a failing acceptance test (E2E or
API-contract) opens each chunk, unit tests drive the implementation inward, and
an integration test proves the real adapter before the chunk closes.

Concretely:

| level | touches | budget | runner |
|---|---|---|---|
| unit | pure Python / pure TS, fakes only | **< 2s** whole suite | `pytest -m unit`, `vitest` |
| integration | real Postgres, Redis, MinIO, MailHog via **testcontainers** | < 90s | `pytest -m integration` |
| e2e | full compose stack through a real browser | < 3min | Playwright |

Supporting rules:

- **Every port ships three things:** the Protocol, a real adapter, a fake — and
  one contract suite parametrised over the latter two.
- **A freshly created database per test run, on the compose Postgres.**
  *(Revised in chunk 2 — see note below.)*

> **Chunk 2 revision: compose services, not testcontainers.**
> The original plan was testcontainers. Building the harness exposed the problem:
> tests must run *inside* the api container to get the same Python version and
> dependencies as production code, and testcontainers there would need the Docker
> socket mounted into the container — docker-in-docker, to start a database next
> to the one compose already runs.
>
> Instead, integration tests connect to the compose Postgres and `CREATE DATABASE
> alma_test_<random>`, run migrations into it, and drop it afterwards. Same
> isolation and parallel-safety, no socket mounting, no second daemon, and no
> image pull on cold cache. Redis is isolated by using a dedicated database index
> that is flushed per run.
>
> **What it costs:** `make test-integration` now requires `make up` first, where
> testcontainers was self-contained. That is a real ergonomic regression, made
> tolerable by the Makefile bringing dependencies up automatically. CI supplies
> the same two services through GitHub Actions `services:`.
- **Every bug fix opens with a failing reproduction test.** No exceptions.
- **Coverage gates are enforced in CI:** ≥90% on `domain/` and `services/`,
  ≥80% overall. Deliberately asymmetric — the business rules are where coverage
  actually correlates with correctness. We are not chasing 100%; the last 10% of
  adapter/glue coverage costs more than it returns.

## Consequences

### What this buys us
- A test loop fast enough that writing the test first is genuinely the path of
  least resistance. That is the only thing that makes TDD stick.
- Tests that survive refactoring, because they assert behaviour through ports
  rather than call patterns.
- Cheap failure-path testing, which is where most production incidents live.

### What this costs us
- **The fakes are real code with real bugs.** The contract suite bounds this
  problem but does not eliminate it: any behaviour the contract suite forgets to
  specify can still drift.
- Writing the acceptance test first, before any scaffolding exists, feels
  wasteful early in a chunk and takes discipline to sustain.
- Testcontainers adds a Docker dependency to the "unit" developer experience and
  a slow first run while images pull.
- Playwright's browser image is large (~1.5GB) and materially lengthens cold CI.
  We accept it because the assignment's core requirement — *submit a form, two
  emails go out, an attorney flips the state* — is only truly verified end to end.

### What would make us revisit
If the integration suite passes ~3 minutes it stops being part of the loop and
becomes a pre-push ritual; at that point we would split it into a fast smoke set
and a nightly full set.
