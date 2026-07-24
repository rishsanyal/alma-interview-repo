# Scale envelope — what this system can actually handle

A short, honest note on capacity. Written during planning (2026-07-23) so that
nobody later assumes this design was sized for more than it was.

## The headline

The architecture is **single-node by construction**. Résumés live on a local
volume (`reasoning/decisions/0006`), which pins the API to one replica: two API
containers would not share a filesystem. Everything else in the stack — the
worker, Postgres, Redis — could scale before that constraint does.

That is a deliberate trade, and it is the first thing to change under real load.

## Load this system will actually see

Worth stating plainly, because it reframes everything below. The domain is an
immigration law firm receiving human-submitted enquiries. A very busy firm might
take **100–1,000 leads per day** — roughly *0.01 requests per second on average*,
with campaign-driven peaks perhaps in the single digits per second.

The system is over-provisioned for its own domain by two to three orders of
magnitude. The interesting limits here are **operational, not throughput**.

## Where the ceilings actually are

| Dimension | Comfortable | Starts to degrade | First fix |
|---|---|---|---|
| Form submissions | ≤ 10/s sustained | ~50/s — disk write contention on the upload path, worker queue depth grows | Move storage to S3, then scale API replicas |
| Résumé disk | — | **~730 GB/year at 1k leads/day × 2 MB** | The first ceiling that bites in practice. Monitor volume free space; S3 removes it entirely |
| `leads` table | ~10M rows on the `(created_at, id)` cursor index | The `?q=` search — `ILIKE` goes sequential around ~1M rows | Trigram (`pg_trgm`) index, or Postgres full-text search |
| Email throughput | 5–20/s against real SMTP (single ARQ worker) | Provider rate limits before we do | Add worker replicas — they are stateless and safe to scale horizontally |
| Concurrent attorneys | Dozens | Hundreds | JWT verification is CPU-cheap and Redis refresh lookups are trivial; this is not the bottleneck |
| Availability | — | Any single container failure | **No HA at all.** Single node, single Postgres, no replica, no failover |

## The three things that would break first, in order

1. **Disk fills.** At meaningful lead volume, résumé storage grows faster than
   anything else in the system and has no expiry policy. This is unglamorous and
   it is genuinely the most likely first incident.
2. **Availability, not capacity.** One Postgres, one API, one worker, no
   failover. A container restart is user-visible downtime. Throughput is nowhere
   near the problem — uptime is.
3. **Search.** `?q=` is an `ILIKE` scan. Fine at thousands of leads, visibly slow
   at a million, and it is the kind of thing that degrades quietly rather than
   failing loudly.

## What we are *not* claiming

No load testing has been done. Every number above is a reasoned estimate from
the architecture, not a measurement — treat them as order-of-magnitude
signposts, and measure before relying on any of them.

## The path out, if load ever justified it

Roughly in the order you would do it, each step unblocking the next:

1. `S3Storage` adapter → API becomes stateless → horizontal replicas.
2. Postgres read replica → list/detail queries move off the primary.
3. More ARQ worker replicas → email throughput scales independently.
4. `pg_trgm` or full-text search → the `?q=` filter stops scanning.
5. CDN or presigned URLs → résumé downloads stop consuming API capacity.

Every one of those is an adapter swap or a deployment change. None requires
touching `domain/` or `services/` — which is the entire point of the port
boundaries in `reasoning/decisions/0002`.
