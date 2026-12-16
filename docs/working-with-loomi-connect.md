# Working with Loomi Connect

Notes for people, not for skills. These habits cut the rework that comes from
questions asked too late, and from numbers nobody can trace.

## Start a task with a brief

Paste this as your first message. Fill in what you know, and write "unknown"
for the rest.

```
Goal:
Scope: project / scenario / campaign / any older scenario to stop
Business rules I know:
Offers and their status (sendable? signed off?):
Channels and consents:
Data lags I know about:
Cost window allowed:
I will edit the draft in the Bloomreach UI: yes / no
Done means: (what you want read back and reported)
Stop and ask me if: (an unknown blocks the design)
```

Writes are always confirmed before they happen, so you don't need to ask for
that. The last line is for anything else you want raised rather than assumed.

## Settle these before a build or analysis

Most repeated questions come from items on this list that were raised late.
Ask them in one go. Mark each answer as given, assumed or unknown, and don't
design over an unknown.

**Objective and measurement**

- What is the outcome, and what counts as success?
- Which control group applies, where does the split happen, and what is the
  event called?
- Which window counts as an outcome? State the attribution window up front.
- One change or a test? If a test, what sample size and minimum detectable
  effect?

**Scope and IDs**

- Which project, and which campaign or scenario IDs, live and draft? Is there
  an older scenario that must be stopped?
- Which property scopes the events: campaign ID, campaign name, or a custom
  one? Confirm it is populated across the whole period you will report on.
- Which segments, aggregates and expressions does the flow read?

**Business rules, before designing**

- What can a customer still do at this point in the journey?
- Which offers exist, and which can actually be sent? Check whether any were
  rejected before, and why.
- Which eligibility rules apply, and who is excluded?
- What happens to a customer who completes the goal mid-flow, or leaves?

**Channels and consent**

- Which channels are allowed, and which consent gates each?
- What is the fallback when a channel is unavailable, and who exits when none
  is left?
- Any frequency rule, quiet hours, or overlap with other campaigns?

**Data**

- How fresh is each field used in a time-based decision? Note any known lag.
- Which fields are reliable enough to decide on, and which need a wait first?
- Any known gaps, such as a field captured for only some customers?

**Cost and ownership**

- Which time window is acceptable, given EQL cost limits? Is there a saved
  report, so an ad hoc query isn't needed?
- Will anyone edit the draft in the Bloomreach UI?
- Who signs off the copy, the offer and the launch?
- What must be deleted or stopped at go-live?

**Definition of done**

- What will be read back and reported as verified?
- What stays open, and who owns it?

## Ask for these explicitly

- "Read back every node you change, and list them."
- "Fetch the current version before any write."
- "If a write times out, check whether it was saved before retrying."
- "Mark each number as measured, derived or assumed."
- "Tell me what you could not verify."

## Split large work

Do one stage at a time: analysis, then design, then copy, then build. A build
that follows a design nobody has approved is the most expensive kind of
rework. Playbooks pass context between stages in a hand-off file
([hand-off-format.md](hand-off-format.md)); for your own work, a short state
note does the same job.

## Keep a state note

After each stage, ask for one: IDs, decisions and their reasons, open items,
and what was verified. Keep it with the campaign's notes. When a thread gets
long, start the next one from that note rather than from a summary.

## When you edit in the UI

Say what you changed and name the node. Otherwise you may be offered a fix you
have already made, or a write built from a copy that is now stale.

## When a claim has no source

If you get a percentage or a share with no query behind it, ask which query
produces it. Don't put an unsourced figure in a document, a post or a
decision.

## Before you call a result conclusive

Holdout groups are small by design, so a per-channel or per-segment comparison
can swing on a handful of conversions. Before reporting a difference as real,
work out the sample each arm would need to detect the effect you care about,
and compare it with what you have. In one campaign the Target-versus-Control
gap would have needed a holdout several times larger than the one that had
accumulated, and well over a year more at the rate it was filling.

Say so when the test could not have found the effect. "No difference found"
and "the test was too small to find one" are different findings, and only one
of them is a reason to stop doing something.

## Handing over

When a session ends mid-build, ask for: the scenario ID, the last successful
write, anything that may be half-saved, the open items, and any test objects
to delete.
