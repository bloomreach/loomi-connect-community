# Playbook: customer complaint

Takes one complaint, "this customer didn't get the message", from a single profile to an answer for the support team and a fix for everyone else it affected, by running existing skills in order: check the customer's own profile for unsubscribes, bounces and consent, trace them through the scenario to where and why they stopped, count how many other customers stopped at the same step, look for the same failure in other live flows, and once the fix is made, QA the flow and trace a customer who entered after it. A hand-off file in your working folder carries the findings and the dates between stages, so you can pick up in a later session.

| | |
|---|---|
| **Products** | Engagement |
| **Access** | Read-only. Repairs are made by [playbook-flow-repair](../playbook-flow-repair/), with its own yes for every write, or by you in the Engagement UI |
| **Loomi Connect tools** | Those of its stage skills (all read-only) |
| **Other requirements** | The `loomi-engagement` plugin. Python 3 for `scripts/handoff.py` (standard library only); the hand-off file can also be kept by hand |
| **Tested with** | Claude Code: definitions and script tests. Not yet run end to end |
| **Maintainer** | @bloomreach |

## Example prompts

- "A customer says they never got the day-2 reminder from our browse abandonment flow. Here's their profile link. Is it just them?"
- "Support has a complaint about a missing order follow-up email. Find out why, and whether anyone else missed it."
- "Carry on with the customer-complaint run." (with its hand-off file)

## How it works

| Stage | Skill | When |
|---|---|---|
| profile | `customer-360-lookup` | now |
| trace | `engagement-scenario-journey-debugger` | now (skipped when the profile explains it) |
| scope | `engagement-scenario-performance` | now |
| sweep | `engagement-journey-health` | now (skipped when only this customer was affected) |
| confirm | `scenario-qa` | when the fix is made |
| retrace | `engagement-scenario-journey-debugger` | `retrace_after_days` after the fix |

`scripts/handoff.py` keeps the hand-off file (the format is in [docs/hand-off-format.md](../../../../docs/hand-off-format.md)): it checks the findings from the scope and sweep stages (each one a flow to repair), records the day the fix went live, and prints what's next and when. See [examples/missing-reminder.md](examples/missing-reminder.md).

## Privacy

- Customers are named only by a profile link or internal customer ID, never an email address, phone number or name.
- Nothing about the customer (ID, properties, events, values) goes into the hand-off file, findings or file names. The run's subject is the scenario, and findings hold counts only.
- A later session asks for the profile link again if it needs it.

## How it differs from nearby skills and playbooks

- `engagement-scenario-journey-debugger` traces one customer through one scenario. This playbook adds the customer's own state first, then asks whether the cause reaches other customers and other flows, and checks the fix with a new customer later.
- [playbook-flow-repair](../playbook-flow-repair/) repairs a broken flow. This playbook finds the flows to repair from one complaint and hands each one over.

## Notes and limitations

- Three answers end the run early: the customer caused it (unsubscribed, bounced, complained, withdrew consent), the flow worked as designed, or only this customer was affected.
- The trace can't see inbound API trigger calls, customer limit counters or past property values; it says "likely" or "can't tell" where those matter.
- The scope stage compares one step's counts with its entries and the period before; it doesn't prove the same cause for every customer, only the same outcome.
