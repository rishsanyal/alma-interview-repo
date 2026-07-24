# 0009 — Minimal front end: two audiences, one visual language, backend made visible

- **Status:** Proposed
- **Date:** 2026-07-23
- **Chunk:** 9

## Context

The brief for the UI is "minimal, demonstrates the backend's capabilities, and is
friendly enough to navigate". Those three pull in different directions, and the
tension is worth naming before choosing a stack.

### Two audiences with opposite needs

| | **Prospect** — `/apply` | **Attorney / Admin** — `/leads` |
|---|---|---|
| Frequency | once, ever | many times a day |
| Device | likely phone | desk, keyboard |
| Emotional state | anxious; this is their immigration case | routine work |
| Language | plausibly not a native English speaker | fluent, domain-expert |
| Wants | space, plain words, reassurance, no surprises | density, scanning, speed |

Optimising one degrades the other. A form styled for density feels cold and
bureaucratic to someone submitting their CV to a lawyer; a table styled for
generosity wastes a screen and slows the person who lives in it.

### "Demos the backend" means making invisible things visible

Several backend behaviours simply do not exist to a reviewer unless the UI shows
them. Treating this as a UI requirement is what makes the front end a
demonstration rather than decoration:

| backend capability | how the UI reveals it |
|---|---|
| `lead_events` audit trail (`0007`) | a history timeline on the lead detail page |
| Field-scoped error envelope (`0008`) | server errors attach to the specific input, not a banner |
| Permission model (`0003`) | admin-only nav appears for `ADMIN`, absent for `ATTORNEY` |
| Async email dispatch (`0004`) | success screen states both emails are on their way |
| Rate limiting (chunk 10) | a human-readable 429 with a retry hint, not a crash |
| Content validation (`0006`) | accepted types and size limit stated *before* the user picks a file |
| Idempotent transitions (`0007`) | re-marking is a no-op, not an error |

## Options considered

### A. A component library — MUI / Chakra / Ant
- **Pro:** fastest to something that looks finished; accessibility largely handled.
- **Con:** ships a large dependency and a strong pre-existing visual identity that
  is recognisably Not Ours. For six screens, we would be importing a design
  system to use ~8 components of it.

### B. Tailwind + hand-rolled primitives, Radix only where a11y is genuinely hard
- **Pro:** minimal surface area; the CSS we ship is the CSS we use.
- **Pro:** no visual identity to fight; the two audiences can be tuned
  independently with the same tokens.
- **Con:** we own accessibility for anything we hand-roll, which is exactly where
  hand-rolled components usually fail.
- **Mitigation:** hand-roll only the *simple* things (button, input, badge, table,
  card, alert). Anything with focus-trapping or complex ARIA — dialog, dropdown
  menu — comes from Radix primitives, unstyled, which is a small dependency doing
  the one job that is genuinely hard to get right.

### C. shadcn/ui
- **Pro:** effectively option B with the components pre-written, copied into the
  repo rather than installed.
- **Con:** generates far more than six screens need, and the generated code
  becomes ours to maintain and review. Pulls in a CLI and its conventions for
  what is, here, a small amount of markup.

## Decision

Option **B**. Tailwind, ~8 hand-rolled primitives, Radix for `Dialog` and
`DropdownMenu` only. React Hook Form + Zod for the one complex form.

### No client state library

Server Components fetch and render; mutations go through server actions. The
only client-side state in the app is form state and one optimistic update. Adding
Redux/Zustand/React Query to six screens would be architecture cosplay.

### Screen inventory — six, deliberately

```
/apply            public form                    ← prospect's entire experience
/apply/success    confirmation                   ← reassurance + what happens next
/login            credentials
/leads            list + filter + search         ← the attorney's workspace
/leads/[id]       detail, résumé, history, action
/admin/users      user management                ← ADMIN only
```

Navigation is a single role-aware top bar. At this depth breadcrumbs would be
noise.

### Resolving the two-audience tension

One token set, two densities. Shared type scale, spacing scale, and a single
neutral palette; the public route uses the generous end of the spacing scale and
larger type, the internal routes use the compact end. This keeps them recognisably
the same product without pretending they are the same job.

**Colour carries meaning in exactly one place** — the `StateBadge`
(`PENDING` amber / `REACHED_OUT` green). Everywhere else is neutral. A badge that
competes with five other colours stops communicating. State is also conveyed by
*text*, never colour alone, for colour-blind users.

### Every screen designs four states

Loading, empty, error, populated — all four, explicitly. The **empty state
matters most**: a reviewer's first sight of `/leads` is a system with no leads in
it, so "No leads yet — submissions from the public form will appear here" with a
link to `/apply` is the difference between looking broken and looking finished.

### The file input is the riskiest control

It is the one place a prospect can fail confusingly, so it gets the most care:
accepted types and size limit stated **before** the picker opens; the chosen
filename and size echoed back; client-side pre-validation mirroring `0006`'s
rules for instant feedback — with the server remaining authoritative, since
client validation is a courtesy, never a control; and a progress indicator,
because a 5MB upload on a phone is not instant and silence reads as breakage.

### Accessibility is a requirement, not a polish item

Given the audience, this is a functional concern rather than a checkbox: every
input has a real `<label>`; errors are associated via `aria-describedby` and
announced in a live region; full keyboard operability with visible focus rings;
AA contrast; a landmark structure and a skip link. Plain language throughout —
"Upload your CV (PDF, DOCX or TXT, up to 5MB)", never "Invalid MIME type".

### Optimistic transition with rollback

*Mark reached out* flips the badge immediately and reconciles with the server
response, rolling back with a toast on failure. It is the only optimistic
interaction in the app; everywhere else waits, because everywhere else is either
rare or destructive.

## Consequences

### What this buys us
- A small, readable front end where every dependency is justifiable.
- Both audiences served without two design languages.
- The backend's more interesting behaviour is visible rather than buried in tests.
- Accessibility is designed in, not retrofitted — which is the only way it works.

### What this costs us
- **We own the accessibility of everything we hand-roll**, and hand-rolled
  components are precisely where a11y regressions hide. Mitigated by keeping
  hard components in Radix and by the axe assertions in the chunk 9 E2E specs,
  but the risk is real and permanent.
- Slower to build than importing MUI, and it will look plainer. We are trading
  visual polish for a small dependency tree — worth it here, wrong for a
  consumer product where polish *is* the product.
- Server-action-only mutations mean no client-side cache, so some interactions
  cost a round trip that React Query would have avoided. At six screens, invisible.
- Two densities from one token set is a discipline, not a mechanism. Nothing
  enforces it; it can drift.

### What would make us revisit
More than a dozen screens, or a second team touching the UI — at which point
shadcn/ui's pre-written, consistent components start to beat hand-rolled ones,
and the maintenance argument flips.
