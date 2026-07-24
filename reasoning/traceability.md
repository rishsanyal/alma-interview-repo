# Requirement traceability

Every line of the assignment, plus every requirement added in conversation,
mapped to the chunk that delivers it and the **executable check** that proves it.

The purpose is to make "did we actually do what was asked?" a question with a
mechanical answer rather than a judgement call. A requirement whose *Proven by*
column says anything other than a test name is a requirement we are only
claiming to have met.

## Functional requirements (from `assignment.md`)

| id | requirement | chunk | proven by |
|---|---|---|---|
| **FR‑1** | The lead form is **publicly** available — no auth | 6 | `integration/test_leads_public.py::test_submit_requires_no_auth` · e2e `apply.spec.ts` runs with no session |
| **FR‑2** | Required fields: first name, last name, email, résumé/CV | 6 | `unit/test_submit_lead.py::test_rejects_missing_*` (4 cases) · `integration::test_missing_field_returns_422_with_field_scope` |
| **FR‑2a** | Résumé restricted to PDF, DOCX, TXT | 4, 6 | `unit/test_content_validation.py` (accept/reject matrix, incl. zip‑without‑`word/document.xml`, NUL‑byte text, script‑as‑PDF) · `integration::test_disallowed_type_returns_415` |
| **FR‑3** | On submission, an email is sent to the **prospect** | 5, 6 | `unit/test_templates.py::test_prospect_email_greets_by_first_name` · **e2e `apply.spec.ts` asserts the prospect `.eml` exists with the right recipient** |
| **FR‑4** | On submission, an email is sent to an **attorney** | 5, 6 | `unit/test_templates.py::test_attorney_email_contains_lead_link` · `integration::test_notification_addressed_to_assignee` (and falls back to `LEAD_FALLBACK_EMAIL` when nobody could be assigned) · **e2e `apply.spec.ts` asserts the attorney `.eml` exists and carries the lead id** |
| **FR‑5** | Internal UI is **guarded by auth** | 7 | `integration/test_authz.py::test_leads_unauthenticated_401` · e2e `auth.spec.ts::redirects_to_login` |
| **FR‑6** | Internal UI lists leads with **all** prospect-supplied information | 8, 9 | `integration/test_leads_list.py::test_returns_all_submitted_fields` · e2e `attorney.spec.ts` asserts each field renders, and the résumé downloads |
| **FR‑7** | A lead **starts** in `PENDING` | 3, 6 | `unit/test_lead.py::test_new_lead_is_pending` · `integration::test_submitted_lead_persists_as_pending` |
| **FR‑8** | Transitions to `REACHED_OUT` when **manually marked by an attorney** | 3, 8, 9 | `unit/test_state_machine.py` (full transition matrix) · `integration::test_patch_state_writes_audit_row` · e2e `attorney.spec.ts::mark_reached_out_persists_across_reload` |
| **FR‑9** | Support **creating, getting and updating** leads | 6, 8 | `POST` → chunk 6 suite · `GET` list/detail → `integration/test_leads_list.py`, `test_leads_detail.py` · update → `integration/test_transition.py` |

## Technical requirements (from `assignment.md`)

| id | requirement | chunk | proven by |
|---|---|---|---|
| **TR‑1** | A system design fulfilling the requirements | 1 ✅ | `docs/DESIGN.md` — written. A reviewed artifact, not a test; the only row here without an executable check, and honestly so. |
| **TR‑2** | APIs implemented with **FastAPI** | 2–8 | entire `apps/api` integration suite exercises the real ASGI app |
| **TR‑3** | Web app implemented with **NextJS** | 9 | `apps/web` component suite + all Playwright specs drive the real Next server |
| **TR‑4** | Storage persisting data — **Postgres** | 3 | `integration/test_repository.py` against a real Postgres via testcontainers; `test_migrations.py` applies every `.sql` file from empty, guards checksums, and asserts no schema drift |
| **TR‑5** | **Redis** | 5, 7, 10 | `integration/test_worker.py` (queue, retry, dead-letter) · `test_refresh_rotation.py` (token revocation) · `test_rate_limit.py` |
| **TR‑6** | Integrate with an **email service** | 5 | `EmailSender` contract suite over `FilesystemEmailSender` + `InMemoryEmailSender`; `.eml` output re-parses as valid MIME with text and HTML parts. **Real delivery is out of scope by direction** — see the gaps table. |
| **TR‑7** | Production-level code structure | all | Enforced mechanically: mypy strict on `domain/`+`services/`, an import-linter rule failing the build if `domain` imports FastAPI or asyncpg, and coverage gates (≥90% domain/services). Structure claims that CI cannot check are not claims. |

## Requirements added in conversation

| id | requirement | chunk | proven by |
|---|---|---|---|
| **UR‑1** | An **admin** user with full access across the system | 7, 8, 9 | `unit/test_permissions.py::test_admin_is_superset_of_attorney` · `integration/test_authz.py` parametrised over every admin-only endpoint × both roles · e2e `admin.spec.ts` (create user, delete lead) |
| **UR‑2** | A note on the scale the system can handle | 0 | `knowledge/scale-envelope.md` — a document, explicitly *not* load-tested, and it says so |
| **UR‑3** | Résumé types limited to PDF, TXT, DOCX | 4, 6, 9 | see **FR‑2a**, plus `web` component test asserting client-side `accept` matches the server allowlist |
| **UR‑4** | Minimal front end that demos the backend and is friendly to navigate | 9 | four-state rendering tests per screen · axe assertions on every screen · keyboard-only submission path · mobile viewport pass · `decisions/0009` |
| **UR‑5** | Tradeoffs logged in `reasoning/` | 0, ongoing | `reasoning/decisions/0001`–`0009`, each carrying a mandatory *What this costs us* section; `reasoning/log.md` |
| **UR‑6** | TDD, with unit + integration + e2e per chunk | all | every chunk in `plan.md` §9 carries a three-level test contract; CI runs all three |
| **UR‑7** | Emails written to a folder, not sent | 5 | `decisions/0005` · `integration/test_filesystem_email.py` · e2e asserts both `.eml` files land in `var/mail/` |
| **UR‑8** | File upload as an adapter, **no S3 implementation** | 4 | `decisions/0006` · `Storage` Protocol with `LocalDiskStorage` only; no `S3Storage` module exists |
| **UR‑9** | Size limit on the résumé | 4, 6, 9 | `unit/test_storage_keys.py::test_cap_trips_mid_stream` · `integration::test_oversized_returns_413` · component test asserts the 5MB limit is shown before the picker opens |
| **UR‑10** | Files organised per prospect | 4, 8 | `unit/test_storage_keys.py::test_key_is_grouped_under_lead_id` · `integration::test_delete_for_lead_removes_directory` |
| **UR‑11** | Documented assumptions: scale, target user | 0 | `knowledge/scale-envelope.md` · `knowledge/target-users.md` — both label themselves as assumptions rather than findings |
| **UR‑12** | Leads assigned to attorneys **round-robin** | 3, 6, 8 | `decisions/0010` · `integration/test_assignment.py::test_twelve_leads_across_three_attorneys_distribute_evenly` (asserts *distribution*, since a stalled rotation otherwise looks like success) · `::test_new_attorney_gets_next_lead` · `::test_deactivated_attorney_skipped` · `::test_concurrent_submissions_never_double_assign` |
| **UR‑13** | With no attorneys, leads **queue** and are placed as soon as one exists | 3, 6, 8 | `::test_submission_with_no_attorneys_is_queued_not_rejected` · `::test_creating_attorney_drains_queue` · `::test_reactivating_attorney_drains_queue` · `::test_drain_is_fifo_by_created_at` · `::test_drain_with_no_attorneys_is_noop` · `::test_periodic_sweep_places_stranded_leads` · e2e admin spec walks the whole empty-firm → hire → deactivate cycle |
| **UR‑14** | Deactivating an attorney requeues **all** their leads | 8 | `::test_deactivation_requeues_all_leads_including_reached_out` · `::test_no_lead_ever_points_at_inactive_attorney` (unassignment is synchronous) · `::test_deactivating_last_attorney_leaves_all_queued` |
| **UR‑15** | Any attorney may reach out to any lead | 8 | `::test_non_assignee_may_mark_reached_out` · `::test_reached_out_by_records_actual_actor_not_assignee` |
| **UR‑16** | Prospects are **not users**; the form is universally accessible | 3, 6 | `decisions/0012` · `integration/test_leads_public.py::test_submit_requires_no_auth_session_or_csrf` · `::test_same_email_twice_creates_two_leads` · `test_schema.py::test_leads_email_has_no_unique_constraint` (asserts the *absence* deliberately, so a future "fix" migration fails loudly) · `::test_no_fk_from_leads_to_users_for_prospect` |

## Gaps we are declaring, not hiding

| requirement | status | why |
|---|---|---|
| TR‑1 (system design) | Not machine-checkable | It is a document. We can check it exists and is current; we cannot assert it is *good*. |
| Chunks 3, 4, 5, 8 | No E2E of their own | They have no independent user-visible surface. Their behaviour is covered end-to-end by chunks 6 and 9. Listing an E2E per chunk for symmetry would be theatre. |
| `knowledge/scale-envelope.md` numbers | Estimates, unmeasured | No load testing is in scope. The document states this in its own words rather than implying measurement. |
| Real email delivery (part of TR‑6) | Deferred by direction | Emails are written to a folder, not sent. Nothing verifies we can talk to a real mail server, because nothing tries. The `EmailSender` port is the seam; the first real send will be the first real test. |
| S3 / durable object storage | Deferred by direction | Port built, local adapter only. No `S3Storage` code exists to be tested. |
| `knowledge/target-users.md` personas | Assumed, not researched | No user interviews. Each persona names the design choice it drives, so a wrong assumption points at what to change. |
