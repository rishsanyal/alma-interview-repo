# 0006 — Résumés on a local volume, grouped per prospect, behind a `Storage` port

- **Status:** Proposed
- **Date:** 2026-07-23
- **Chunk:** 4
- **Directed by the user** (`reasoning/human.md`): *"Don't implement S3 testing.
  Implement the code surrounding uploading files as an adapter but don't create
  S3 functionality for now."* Also: a size limit, and organisation by prospect.

## Context

Each lead carries one résumé/CV — realistically a 50KB–5MB PDF, DOCX or TXT,
written once and read rarely (only when an attorney opens the lead). The file
must be retrievable from the internal UI and must **never** be publicly
reachable, since it contains a named individual's employment history.

## Options considered

### A. S3-compatible, with MinIO in compose (rejected)
- **Pro:** the production answer. Durable, horizontally scalable, presigned URLs
  offload downloads entirely.
- **Con:** ruled out by direction — and independently, a container, a bucket
  bootstrap and credentials is a lot of machinery for *one small file per lead*.
  The same "infrastructure to solve a local problem" mistake corrected in `0005`.
- **Con:** an `S3Storage` adapter that had only ever met MinIO would be
  speculative code pretending to be tested.

### B. Local volume behind a `Storage` Protocol
- **Pro:** zero infrastructure; a bind-mounted directory.
- **Pro:** the port keeps coupling out of the domain, so S3 later is a new
  adapter plus an env var, touching nothing else.
- **Pro:** downloads flow through an authenticated API endpoint, which is the
  correct default anyway.
- **Con:** **does not scale horizontally.** Two API replicas do not share a
  filesystem. This is the real cost and it is not hypothetical.
- **Con:** files live in a container volume; losing it loses the résumés.

### C. Bytes in Postgres (`bytea` or large objects)
- **Pro:** one fewer subsystem, and transactional with the lead row — no orphaned
  files and no two-phase failure to reason about. Genuinely the strongest
  argument here.
- **Con:** bloats the table and every backup, defeats connection-pool and buffer
  assumptions, makes streaming awkward. An anti-pattern past small volumes.

## Decision

Option **B**, implemented as follows. **The port is built; only the local adapter
is implemented.** No `S3Storage`, per direction — `docs/DESIGN.md` documents the
swap instead of shipping code for it.

### The port is stream-oriented

```python
@dataclass(frozen=True)
class StoredObject:
    key: str
    size_bytes: int
    sha256: str

class Storage(Protocol):
    async def put(self, chunks: AsyncIterator[bytes], *, lead_id: UUID,
                  suffix: str, max_bytes: int) -> StoredObject: ...
    def open(self, key: str) -> AsyncIterator[bytes]: ...
    async def delete_for_lead(self, lead_id: UUID) -> None: ...
```

`put` takes an async iterator rather than `bytes` deliberately. If it took bytes,
the caller would have to buffer the whole upload before we could reject an
oversized one — defeating the very cap it is meant to enforce.

### Key layout — grouped by prospect

```
/var/lib/alma/uploads/a3/f7/a3f7c1e2-…-9b4d/resume.pdf
                      └──┬──┘ └──────┬──────┘
                    fan-out       lead_id
```

Two design goals, both satisfied: **fan-out** by the first four hex characters,
because a single directory with 100k entries degrades on ext4 and is miserable to
inspect; and **one directory per prospect**, so everything belonging to a lead
lives together.

Grouping per prospect earns its place on deletion. `0003` gives admins lead
deletion, which must hard-delete the file while keeping the audit row —
`delete_for_lead` becomes a single `rmtree` of one directory rather than a lookup
of individual keys, and it stays correct if a lead ever carries more than one
document.

**A sequencing note that has to be right:** files are written *before* the DB
commit, so the `lead_id` must exist before the row does. The service generates
the UUID up front rather than relying on a database default. This is a small
constraint with sharp edges — a DB-generated id would make this layout
impossible without a second write.

The prospect's original filename **never touches the path**; it is stored as a
column on the lead for display only. This removes path traversal structurally
rather than by sanitising, which is the fragile way to do it.

### The write is atomic via rename

1. **Sniff first**, then stream — the first 512 bytes are checked and rejected
   immediately, before writing the remaining megabytes.
2. Stream into `resume.pdf.tmp` **inside the lead's own directory**, counting
   bytes and computing SHA-256 in one pass. Same directory guarantees same
   filesystem, which is what makes step 4 atomic.
3. Exceeding `max_bytes` aborts, unlinks the temp file, and raises `FileTooLarge`
   → HTTP 413.
4. `os.rename(tmp, final)` — atomic, so a crash mid-write can never leave a
   partially-written file at a live key. A reader sees the complete object or no
   object.
5. **Then** the DB row commits.

### Size limit

**5 MB**, enforced mid-stream (never after buffering), configurable via
`MAX_UPLOAD_BYTES`. Generous for a résumé — typical ones are under 2 MB — while
small enough that an abusive upload cannot fill the volume. The same number is
surfaced in the UI *before* the file picker opens (`0009`), and the client-side
check mirrors it as a courtesy, with the server remaining authoritative.

### Validation — allowlist: PDF, DOCX, TXT

Type is determined from **content**, never from the multipart `Content-Type`
header or the file extension, both of which are attacker-controlled.

| type | check | strength |
|---|---|---|
| **PDF** | `%PDF-` magic bytes | strong |
| **DOCX** | `PK\x03\x04` zip magic **plus** a `word/document.xml` entry in the central directory | strong — the second half matters, or any zip passes as a document |
| **TXT** | decodes as UTF-8, no NUL bytes, no control characters outside `\t\r\n` | **weak, unavoidably** |

The `.txt` case deserves stating plainly rather than glossing: **a text file has
no magic bytes.** It is defined by the *absence* of structure, so there is nothing
to sniff. Anything that is valid UTF-8 text passes — including a shell script, an
HTML page, or JavaScript.

We accept that, because the defence belongs on the *download* path and already
exists: résumés are streamed with `Content-Disposition: attachment` and
`X-Content-Type-Options: nosniff`, so a `.txt` full of HTML is never rendered or
executed by anything. Content validation stops honest mistakes; the download
headers stop attacks. Relying on the sniffer for the latter would be the mistake.

For DOCX we read the zip **central directory only** — entry names, never
extracted content — so validation cannot trigger a zip bomb.

`DOC` (legacy OLE2) is deliberately excluded: the fiddliest format to detect
reliably, and its absence costs little.

### Download

`GET /api/v1/leads/{id}/resume` behind the `LEAD_READ` permission, returning a
`StreamingResponse` over `storage.open()` with `Content-Disposition: attachment`
(RFC 5987 encoding for non-ASCII names, CR/LF stripped to prevent header
injection) and `X-Content-Type-Options: nosniff`. No presigned URLs — there is no
third party to offload to. There is no path by which a résumé is reachable
without a valid session.

### Testing

`InMemoryStorage` is a `dict` keyed the same way, with a `fail_next()` switch for
error-path tests. Both implementations run the same parametrised contract suite
per `0002`: bytes round-trip exactly; oversized input raises **and leaves no temp
file behind**; unknown key raises `ObjectNotFound`; `delete_for_lead` is
idempotent and removes the whole directory; concurrent puts do not collide; the
generated key never contains caller input.

## Consequences

### What this buys us
- No new service, no credentials, no bucket bootstrap.
- Consistent with `0005`: build the port, build the adapter we use, ship no
  speculative code.
- Per-prospect grouping makes deletion a one-liner and the volume human-navigable
  — `ls` on a lead's directory shows exactly what we hold on that person, which
  is a useful property when someone asks.
- Atomic rename makes partial files structurally impossible, not merely unlikely.

### What this costs us
- **Single-node only.** More than one API replica requires shared storage first.
  We are knowingly shipping something that cannot scale out, and it is the first
  thing that would have to change under real load
  (`knowledge/scale-envelope.md`).
- **Downloads consume API capacity** instead of being offloaded — fine at this
  volume, wrong at scale.
- **Orphaned directories accumulate.** File-then-commit means a crash between the
  two leaves an unreferenced directory. That is the *good* failure direction — the
  alternative is a lead pointing at nothing — but we are not building the
  reconciliation sweep that would clean them up, and that is a real gap.
- Generating the UUID in the service rather than the database is a constraint
  future contributors could break without noticing; it needs a comment at the
  call site, not just this record.
- No versioning, no lifecycle/expiry, no encryption at rest beyond the host disk.

### What would make us revisit
A second API replica, a durability requirement, or files large enough that
streaming through the API hurts latency. Any of those makes an S3 adapter the
next thing to write — and only then is it worth writing.
