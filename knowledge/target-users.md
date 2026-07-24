# Target users — who this is for, and how they use it

**These are assumptions, not research.** No user interviews were conducted. They
are reasoned from the domain (an immigration law firm's inbound lead capture) and
recorded so that the design choices resting on them are inspectable — and so that
anyone who *does* have real user data can see exactly which assumption to
overturn.

Each persona ends with the design consequence it drives, because a persona that
changes nothing about the product is decoration.

---

## The two sides of the system

The product has an unusual shape: **the person who supplies all the value never
sees the system again.** A prospect fills the form once and leaves; an attorney
lives in the internal UI daily. Almost every design tension in `0009` traces back
to this asymmetry.

---

## Persona 1 — Priya, the high-skilled applicant

**Who:** 31, senior software engineer, currently on an H-1B, exploring an O-1A or
EB-1A petition. Considering three firms and comparing them.

**Context of use:** 9pm on a phone, after work. Has a PDF résumé already on hand.
Digitally fluent and impatient — she will abandon a form that feels long or asks
for anything she considers unnecessary.

**What she needs:** speed, and a signal that the firm is competent. To her, the
form *is* the firm's first impression. A clunky or untrustworthy-feeling
submission page is evidence about the lawyers.

**How she fails:** the upload silently does nothing on mobile; the form loses her
input on a validation error; she cannot tell whether it submitted.

**Drives:** four required fields and nothing more. Mobile-first layout on
`/apply`. Upload progress, because silence on a phone reads as breakage. An
unambiguous success screen. Inputs never cleared on error.

---

## Persona 2 — Miguel, the family-based applicant

**Who:** 47, applying for a relative's visa. English is his third language. Less
digitally confident; may be on an older Android device or a shared computer.

**Context of use:** possibly with a family member helping. His "résumé" may be a
`.txt` or `.docx` he typed himself rather than a designed PDF — which is
precisely why `.txt` is on the allowlist (`0006`).

**What he needs:** plain words, no jargon, no ambiguity about what is wanted or
what happened.

**How he fails:** an error saying *"Invalid MIME type"* tells him nothing. He does
not know what a MIME type is, and neither should he. He tries again, fails
again, and leaves — and the firm never learns it lost him.

**Drives:** plain-language copy throughout — *"Upload your CV (PDF, DOCX or TXT,
up to 5MB)"*, never a status code or a content-type string. Errors that say what
to do next, not what went wrong internally. Accepted formats and size stated
**before** the picker opens. Full keyboard and screen-reader support, and AA
contrast — accessibility here is a functional requirement, not a compliance
checkbox. He is the single strongest argument for every a11y assertion in the
chunk 9 test contract.

---

## Persona 3 — Dana, the attorney

**Who:** the assignment's named actor. Reviews inbound leads, decides who is
worth contacting, marks them once she has reached out.

**Context of use:** desk, keyboard, a browser tab open alongside five others.
Checks leads a few times a day; sees tens per day at most
(`knowledge/scale-envelope.md`).

**What she needs:** to triage quickly and, above all, **not lose track**. Her
real fear is not slowness — it is a prospect falling through the cracks, because
that is a person whose case went unanswered.

**How she fails:** she cannot tell which leads are hers; she marks one
reached-out and is not sure it saved; **two attorneys both contact the same
person** — the outcome she finds most embarrassing, because the prospect sees it.

**Drives:** round-robin assignment at submission (`0010`), so every lead has an
owner before anyone touches it, and a *Mine* filter that is her default view.
That last failure is worth being precise about: it is **not** solved by the
transaction lock in `0007`, because her outreach happens by phone or personal
email *before* she clicks anything. Only giving the lead an owner up front
prevents it. `PENDING` leads visually distinct and sorted first. State conveyed
by text as well as colour. Optimistic transition so marking feels instant, with
rollback if it fails. A résumé downloadable in one click. She can still mark a
colleague's lead during holiday cover — the audit records who truly acted.

---

## Persona 4 — Sam, firm operations / admin

**Who:** office manager or senior partner. Not a daily user of the leads list.

**Context of use:** episodic — onboarding a new attorney, removing a departed
one, handling a deletion request, answering *"who contacted this person, and
when?"*

**What they need:** control and accountability. When something goes wrong, Sam
needs to reconstruct what happened.

**How they fail:** a departed employee retains access; a deletion request is
honoured in the UI but the résumé file is still on disk.

**Drives:** the `ADMIN` role (`0003`) — user creation and deactivation, the
cross-lead audit log, and lead deletion that **soft-deletes the row but
hard-deletes the file**. Sam is the reason deletion has that asymmetry:
accountability is preserved, personal data is genuinely destroyed.

---

## Journeys

**Prospect (once, ~2 minutes)**
`/apply` → four fields + file → submit → success screen naming what happens next
→ confirmation email arrives. Never returns.

**Attorney (several times daily, ~30 seconds each)**
Notification email arrives naming her as the assignee → `/login` → `/leads` under
*Mine*, filtered to `PENDING` → open a lead → download the résumé → contact the
prospect out-of-band → *Mark reached out* → back to the list.

The out-of-band step is worth noticing: **the actual outreach happens in email or
on the phone, outside this system.** `REACHED_OUT` records a claim about the real
world, which is exactly why it is manual, and why the audit trail records who
made the claim.

**Admin (occasionally, minutes)**
`/admin/users` → add or deactivate an attorney. Or: a deletion request arrives →
find the lead → delete → confirm the file is gone while the history remains.

---

## Assumptions we are making — and what breaks if they are wrong

| assumption | if wrong |
|---|---|
| Prospects submit once and never return | We would need lead status visible to the prospect, and therefore prospect authentication — a substantially different product |
| Leads arrive at human scale (tens–hundreds/day) | See `knowledge/scale-envelope.md`; local disk storage is the first thing to break |
| Attorneys are interchangeable, so round-robin is fair enough (`0010`) | If practice areas or seniority matter, assignment needs routing rules — and we currently collect nothing to route on |
| Every attorney has similar capacity | Round-robin is fair *by count, not by burden*; uneven backlogs would push toward least-loaded assignment |
| Attorneys are available unless deactivated | Out-of-office is unmodelled. Someone on leave keeps receiving leads until an admin deactivates them — and deactivation now returns their *entire* caseload to the queue (`0010`), which is far too heavy for "away this week". A holiday would need an availability flag distinct from `is_active`. |
| English-only is acceptable for now | i18n is a named non-goal; Miguel is the persona who pays for that decision |
| Attorneys are trusted insiders | Attorneys can read every lead and every résumé, with no per-record access control. Fine in one small firm; wrong across offices or with contractors |
| The firm is one tenant | Multi-tenancy is a named non-goal and would touch every query |
