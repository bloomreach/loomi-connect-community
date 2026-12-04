# Example: a browse abandonment flow that went quiet

Illustrative only: the project, scenario and node IDs and all numbers are made up.

**Session 1 (10 November).** "Our browse abandonment flow has gone quiet. Find out why and fix it."

The find stage flags the flow: its day-1 email delivered 2,140 messages in the previous 14 days and 0 in the last 14, while the trigger still fires. The explain stage walks the flow (On event `view_item`, wait 1 hour, condition "has newsletter consent", email) and its structural checks find nothing broken: every reference resolves.

```
- F1 (chosen, high): scenario 6a3c00000000000000000031 silent step; step 4 delivered 2,140 → 0. Next: engagement-scenario-explainer
- F2 (open, medium): scenario 6a3c00000000000000000032 mostly suppressed step; step 6 suppressed 61%. Next: engagement-scenario-explainer
```

The cause isn't clear, so the user gives the profile link of a test customer who browsed on 8 November. The trace confirms the customer entered and passed the condition, and the email step recorded `enqueue_failed` with "Suppressed by frequency policy": the flow's policy was switched to one with a limit of 0 for its segment on 27 October. Nothing about the customer is saved.

The fix is a frequency policy, which the builder doesn't write: the user sets the step back to the project's marketing policy in the Engagement UI (C1, update `scenario 6a3c00000000000000000031`, live on 2026-11-10; fix stage `fixed_in_app`). `scenario-qa`: GO. The flow was running throughout, so the qa stage is done the same day.

```
**Next:** recheck with engagement-journey-health, not before 2026-11-25.
```

**Session 2 (26 November).** The flow is no longer flagged; the day-1 email delivered 1,980 in the last 14 days: **fixed**.

**Session 3 (11 December).** Over the 30 days since the repair, the day-1 email delivered 4,310, opened 41%, clicked 6.2%, and 3.1% bought within 3 days: **measured**. F1 is done; F2 is still open, for a new run.
