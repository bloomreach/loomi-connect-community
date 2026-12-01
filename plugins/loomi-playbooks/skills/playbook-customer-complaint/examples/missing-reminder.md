# Example: "they never got the day-2 reminder"

Illustrative only: the project, scenario IDs and all numbers are made up. The customer is never named.

**Session 1 (12 November).** "A customer says they never got the day-2 reminder from our browse abandonment flow. Here's their profile link. Is it just them?"

The profile stage finds the customer subscribed to newsletters, with no bounces or complaints: `needs_trace`. The trace stage confirms they entered on 8 November and got the day-1 email (anchor, `delivered`), then the day-2 email recorded `enqueue_failed` with "Suppressed by frequency policy": `flow_cause`, **confirmed**.

The scope stage reads the flow's statuses per step since 27 October and for the same number of days before: the day-2 email recorded 2,880 `enqueue_failed` and 540 `delivered` since, against 12 `enqueue_failed` and 3,310 `delivered` before: `systemic`. The sweep stage finds the same policy suppressing the second step of two more live flows.

```
- F1 (open, high): scenario 6a3c00000000000000000031 day-2 email suppressed by frequency policy; 2,880 enqueue_failed vs 540 delivered since 27 Oct. Next: playbook-flow-repair
- F2 (open, medium): scenario 6a3c00000000000000000033 step 6 suppressed 58%. Next: playbook-flow-repair
- F3 (open, medium): scenario 6a3c00000000000000000034 step 4 suppressed 47%. Next: playbook-flow-repair
```

For the support team: "The reminder was held back by a sending limit changed on 27 October. It affected most customers in this flow and two others; it's being fixed."

**Session 2 (14 November).** The user says a `playbook-flow-repair` run set this flow's day-2 email back to the marketing policy, live on 13 November: confirm stage `fixed_by_flow_repair`. F2 and F3 each get their own flow-repair run.

```
**Next:** retrace with engagement-scenario-journey-debugger, not before 2026-11-20.
```

**Session 3 (21 November).** The user gives the profile link of a customer who entered on 18 November. Their route passes the day-2 email with `delivered`: **now works**. F1 is done; F2 and F3 stay open for their own flow-repair runs.
