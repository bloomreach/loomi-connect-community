# Playbook: flow repair

Takes one Bloomreach Engagement project from "this live flow is broken" to "it's repaired, switched back on, and here is what it sent since", by running existing skills in order: find the live flows that are broken, silent or mostly suppressed, explain what the chosen flow is meant to do and check its structure, trace one customer who should have gone through when the cause still isn't clear, repair it, QA it, and once you have switched it back on, recheck its health and measure it step by step. A hand-off file in your working folder carries the findings, the changes and the dates between stages, so you can pick up in a later session.

| | |
|---|---|
| **Products** | Engagement |
| **Access** | **Writes**, through its stage skills only: `engagement-scenario-builder` changes a draft or stopped flow, or makes a new draft copy of a running one, each write only after its own explicit "yes". The playbook never switches a flow on or off, edits message content, or changes consent, frequency policies, senders or catalogs: you do those in the Engagement UI, and the run records them |
| **Loomi Connect tools** | Those of its stage skills. Writes: `create_scenario`, `update_scenario`, `update_scenario_node` |
| **Other requirements** | The `loomi-engagement` plugin. Python 3 for `scripts/handoff.py` (standard library only); the hand-off file can also be kept by hand |
| **Tested with** | Claude Code: definitions and script tests. Not yet run end to end |
| **Maintainer** | @bloomreach |

## Example prompts

- "Our browse abandonment flow has gone quiet. Find out why and fix it."
- "Which of our live journeys are broken? Repair the worst one."
- "Carry on with the flow-repair run." (with its hand-off file)

## How it works

| Stage | Skill | When |
|---|---|---|
| find | `engagement-journey-health` | now |
| explain | `engagement-scenario-explainer` | now |
| trace | `engagement-scenario-journey-debugger` | now (skipped when the flow's definition shows the cause) |
| fix | `engagement-scenario-builder` | now, after confirmations (or your change in the Engagement UI) |
| qa | `scenario-qa` | now; done when you switch the flow on |
| recheck | `engagement-journey-health` | `recheck_after_days` after the switch-on |
| performance | `engagement-scenario-performance` | `measure_after_days` after the switch-on |

`scripts/handoff.py` keeps the hand-off file (the format is in [docs/hand-off-format.md](../../../../docs/hand-off-format.md)): it checks the findings written from the find stage, records the builder's writes and the changes you made in the Engagement UI, records the day you switched the flow back on (and stopped the original, for a copy), and prints what's next and when. See [examples/silent-browse-flow.md](examples/silent-browse-flow.md).

## How it differs from nearby playbooks

- [playbook-lifecycle-gap](../playbook-lifecycle-gap/) builds a lifecycle flow that's **missing** or weak by design, from a proven one.
- [playbook-message-fatigue](../playbook-message-fatigue/) thins flows that send **too much**.
- [playbook-customer-complaint](../playbook-customer-complaint/) starts from **one customer** who didn't get a message, and hands a cause that affects many customers to this playbook.

## Notes and limitations

- The trace stage reads one customer's data, named by a profile link or internal ID (never an email address). It's skipped when the flow's definition already shows the cause, and nothing about the customer is written to the hand-off file.
- `engagement-scenario-builder` doesn't write message content, consent categories, frequency policies or senders. Those repairs are yours in the Engagement UI; for failing Jinja, `engagement-jinja-writer` writes the fix to paste into the Visual Builder design.
- A running flow can't be edited: the builder makes a new draft copy, and you switch the copy on and stop the original in the Engagement UI. A copy's frequency policy is set to `Default`, not the project's own default, and its email steps' identity transfer is off: compare both with the original before switching it on.
- There's no A/B stage: a repair restores what the flow was meant to do. The recheck and performance stages are before and after.
