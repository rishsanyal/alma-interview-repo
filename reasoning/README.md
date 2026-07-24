# reasoning/

The engineering diary for this project. Every non-obvious decision, every tradeoff,
and every thing we deliberately chose *not* to do gets written down here.

The code says *what* we built. This folder says *why*, and *what it cost*.

## Layout

| path | purpose |
|---|---|
| `plan.md` | The master execution plan: chunks, test contracts, exit criteria. Living document. |
| `traceability.md` | Requirement → test mapping. Proves every line of the assignment is covered by an executable check. |
| `decisions/` | Numbered decision records (ADRs). One file per decision. Immutable once accepted — superseded, never edited away. |
| `decisions/TEMPLATE.md` | Copy this to start a new record. |
| `log.md` | Chronological build log: what happened in each chunk, what surprised us, what we'd redo. Appended as we go. |

## Rules we hold ourselves to

1. **A decision with no recorded alternative is not a decision, it's a habit.**
   Every record names at least one option we rejected and says why.
2. **Record the cost, not just the benefit.** The `Consequences` section must
   contain something we actively dislike about the choice. If it doesn't, we
   haven't thought hard enough.
3. **Write it when we decide it, not when we ship it.** Retrospective rationale
   is reconstructed rationale.
4. **Supersede, don't rewrite.** If we change our minds, add a new record and
   mark the old one `Superseded by NNNN`. The wrong turns are the valuable part.

## Status vocabulary

- `Proposed` — written up, not yet agreed.
- `Accepted` — we are building this.
- `Superseded by NNNN` — we changed our minds; the new record explains why.
- `Deferred` — consciously out of scope; the record exists so we don't
  re-litigate it, and so a reviewer can see we considered it.
