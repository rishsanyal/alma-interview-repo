# 0005 — Emails are written to a folder as `.eml` files; no real sending

- **Status:** Proposed
- **Date:** 2026-07-23
- **Chunk:** 5
- **Directed by the user** (`reasoning/human.md`): *"Don't send real emails.
  Output emails to a folder for now."*

> Pairs with `0004`, which decides that dispatch is asynchronous and durable.
> This record decides only how a message physically leaves the worker, and how a
> human or a test observes that it did.

## Context

Three audiences need to see an email, and they want different things:

| audience | needs |
|---|---|
| a reviewer demoing the app | to *see* the two emails, with no signup and no API key |
| the E2E suite | a deterministic, assertable artifact |
| production | real delivery — **explicitly out of scope for now** |

The trap is letting the first two dictate infrastructure. Our first draft added a
**MailHog** container to satisfy them, which is solving a *testing* problem with
*infrastructure* — and it quietly coupled transport to the durability
architecture, which is why `0004` and this record were split apart.

## Options considered

### A. MailHog container (rejected)
- **Pro:** real SMTP conversation, browser UI at `:8025`, HTTP API for assertions.
- **Con:** a whole container and compose service whose only purpose is
  observation. It would appear in every developer's stack, every CI run, and the
  architecture diagram, forever — to solve a problem that exists only in dev.
- **Con:** couples the E2E suite to a third-party service's API shape.

### B. Console / log-only sender
- **Pro:** zero infrastructure, zero code.
- **Con:** awful for multipart HTML, and asserting on log scrapes is fragile.
  Nothing durable to point a reviewer at.

### C. `FilesystemEmailSender` — write each message as `.eml` to a mounted folder
- **Pro:** zero infrastructure. No container, no port, no service.
- **Pro:** `.eml` is a real, standard format — it opens in any mail client, and
  it is plain text, so it can simply be read.
- **Pro:** E2E assertion is a directory read: deterministic, no network, no
  third-party API.
- **Pro:** artifacts persist after the run, so a failed test leaves the actual
  message behind for inspection.
- **Con:** not a real SMTP conversation.

### D. Real provider (Mailtrap / Resend / SendGrid)
Ruled out by direction, and independently by the "clone and run" bar: needs an
account, an API key, and network.

## Decision

Option **C**, and *only* C. `EmailSender` is a Protocol with two implementations:

| impl | role |
|---|---|
| `FilesystemEmailSender` | the real adapter. Writes `var/mail/<ts>-<recipient>-<kind>.eml` |
| `InMemoryEmailSender` | unit tests, and the fake half of the `0002` contract suite |

Messages are built with Python's `email.message.EmailMessage`, so what lands on
disk is a properly-formed MIME document with both `text/plain` and `text/html`
parts — not a formatted log line. That is what keeps this a real transport rather
than a stub, and it is what makes swapping in a provider later a small change.

**No `SmtpEmailSender` is written.** An earlier draft included one, tested
against an in-process `aiosmtpd` server. That was a decent answer to *"then the
SMTP path is never exercised"* — but the honest response to the user's direction
is that there is no SMTP path to exercise, and an adapter nobody runs is
speculative code pretending to be tested. Removing it also deletes a dependency
and a test fixture.

This is the same principle applied to storage in `0006`: **build the port, build
the one adapter we actually use, and leave the seam visible.**

## Consequences

### What this buys us
- **Compose drops from six services to five.** Every box in the architecture
  diagram is now something that would exist in production.
- Demoing needs no signup, no key, no network — `ls var/mail/` and open a file.
- E2E assertions are file reads: fast, deterministic, and they leave the actual
  message on disk when they fail, which beats a web UI for debugging.
- No untested adapter shipped.

### What this costs us
- **Nothing verifies we can talk to a real mail server**, because nothing tries.
  Whenever a provider is wired up, that adapter arrives with zero prior
  integration confidence, and the first real send is the first real test.
  Accepted deliberately and by direction, but it is a genuine deferred risk, not
  a solved problem.
- `.eml` files accumulate on a mounted volume; needs gitignoring and a
  `make clean`. Small, but it is untidiness we are choosing.
- A reviewer expecting a mail UI opens a file instead — slightly less impressive
  in a demo. We trade a moment of polish for an honest architecture diagram.

### What would make us revisit
Sending to a real human. At that point a provider adapter behind the same port is
the whole change — which is the point of putting the seam here. The
`FilesystemEmailSender` stays as the dev/test default regardless.
