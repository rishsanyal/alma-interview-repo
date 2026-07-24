# Alma — Lead Management

A lead-capture system for an immigration law firm. Prospects submit their details
and a CV through a public form; attorneys work those leads through an
authenticated internal UI.

**Status:** chunks 0–2 complete. Foundations, docs, and a working three-level
test harness. Feature work begins at chunk 3 (`reasoning/plan.md`).

---

## Run it

Docker is the only prerequisite — there is no Node or Postgres to install.

```bash
make up          # builds and starts all five services
```

| | |
|---|---|
| Web | <http://localhost:3000> |
| API docs | <http://localhost:8000/docs> |
| Mail | `./var/mail/*.eml` — emails are **written to disk, never sent** |
| Uploads | `./var/uploads/{lead_id}/` — one directory per prospect |

```bash
make help        # every available target
make down        # stop, keep data
make clean       # stop, delete volumes and runtime artifacts
```

## Test it

Three levels, three commands (`reasoning/decisions/0002`).

```bash
make test-unit         # ~0.5s   pure logic, no I/O, in-memory fakes
make test-integration  # ~1.5s   real Postgres + Redis, throwaway database per run
make test-e2e          # ~17s    the full stack through a real browser
make lint              #         ruff, mypy, tsc
```

Unit tests must stay under ~2 seconds. That budget is not vanity: it is what
makes writing the test first the path of least resistance, which is the only
thing that makes TDD stick.

## How it fits together

```
browser ─▶ web (Next.js) ─▶ api (FastAPI) ─┬─▶ postgres
                                            ├─▶ redis ─▶ worker ─▶ .eml files
                                            └─▶ uploads volume
```

Five services, and every one of them would exist in production. Earlier drafts
included MinIO and MailHog; both were cut once we noticed they solved
development-only problems with infrastructure.

## Where to read next

| document | what it is |
|---|---|
| [`docs/DESIGN.md`](docs/DESIGN.md) | The system design. Start here. |
| [`docs/SCHEMA.md`](docs/SCHEMA.md) | Hand-written Postgres DDL and the queries that shaped it. |
| [`reasoning/plan.md`](reasoning/plan.md) | The 12-chunk execution plan, each with a three-level test contract. |
| [`reasoning/decisions/`](reasoning/decisions/) | Twelve decision records. Each names a rejected alternative and what the choice **cost**. |
| [`reasoning/log.md`](reasoning/log.md) | The build log, including the turns we did not take. |
| [`knowledge/`](knowledge/) | Assumptions about scale and target users, labelled as assumptions. |

If you read one thing beyond the design doc, make it
[`reasoning/decisions/0010`](reasoning/decisions/0010-lead-assignment.md) — lead
assignment is where most of the interesting behaviour lives.

## Layout

```
apps/api/    FastAPI + ARQ worker. domain → services → ports, with infra outside.
apps/web/    Next.js App Router.
e2e/         Playwright specs, run against the compose stack.
infra/       compose file and Dockerfiles.
docs/        design and schema.
reasoning/   plan, decision records, build log.
knowledge/   durable assumptions.
```

`apps/api/src/alma_api/domain/` imports no framework and no driver. CI enforces
it, because that constraint is what keeps the unit suite fast enough to matter.
