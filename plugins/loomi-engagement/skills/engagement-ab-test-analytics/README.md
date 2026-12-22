# Engagement A/B test analytics

Builds the full results report for one A/B test in Bloomreach Engagement: an email campaign, a scenario split or a weblayer. It fits on one screen: the variants side by side, the winner, whether the difference is real, why it probably won, what it's worth and whether the test can be trusted.

| | |
|---|---|
| **Products** | Engagement |
| **Access** | Read-only |
| **Loomi Connect tools** | `list_cloud_organizations`, `list_projects`, `search_email_campaigns`, `search_scenarios`, `search_scenario_nodes`*, `search_banners`, `search_experiments`, `get_event_schema`, `estimate_eql_cost`, `execute_analytics_eql` (* found with `search_tools` and run with `call_tool` when not listed) |
| **Other requirements** | Python 3 for `scripts/ab_report.py` and `scripts/variant_diff.py` (standard library only); the steps also work by hand |
| **Tested with** | Claude Code, on a sandbox project with simulated data. **Email:** all queries, the content comparison and the report, on one three-variant campaign (it ended in "Fix before deciding", so a real winner hasn't been reported live). **Scenario split:** variant scan, audience, buyers, clicks by branch and content comparison; not purchases per variant. **Contextual personalisation:** recognised on one scenario on a staging project; not checked on a weblayer or an email. **Weblayer:** a full report on sign-ups (it ended in "Fix before deciding"), and purchases for one variant on another weblayer. **Web experiment:** a full report with purchases and the cross-check, on one experiment with a control group (it ended in "Inconclusive"). **In-app messages:** the full report on clicks, on two messages (both ended in "Fix before deciding"); no purchases. **In-app content blocks, SMS and push:** not run. **Routing:** two fresh agents given only the repo's skill descriptions picked this skill for 11 of 11 full-result requests (which variant won, by how much, why, what it's worth) and `engagement-experiment-readout` for quick "can I call it yet?" and significance-only questions. **Review (December 2026):** a reviewer ran it with Codex on a made-up project with four planted tests (4 of 4 right), and with Claude Code and Codex on three scenario tests on a large live project, read-only; every script figure matched a hand recalculation. Their findings led to the one-breakdown query shapes and the one-off rule for finished scenarios. **Query shapes:** the cheaper engagement, purchases and traffic queries were checked on a staging project against the old shapes (same counts, lower cost); on very large projects the reviewer reran them on the same live project: scan, engagement, purchases and traffic all rated `high`, with the same counts. The funnel cross-check with dates, and a scan with the split filter in its metrics, ran on staging and matched earlier counts (clicks as the goal, not purchases). The reviewer also ran the automatic winner handling (`test` exposures only), the split node in each metric and the scenario traffic query on a live SMS test in a scenario; those, and the purchase-status filter, weren't re-run here. **Made-up project:** the updated version was rerun (4 of 4 decisions match its answer key), by a fresh agent of the reviewer's and, for the queries' replies and the scripts, here. Not tested in a real fresh session |
| **Maintainer** | @jeffbird13-bloomreach |

## Example prompts

- "Analyse the A/B test in last week's newsletter. Which version won?"
- "Give me a full report on the cart reminder test, including what the winner is worth."
- "Why did version B win?"
- "Compare the three variants of our sign-up pop-up on conversion and revenue."

See [examples/ab-test-reports.md](examples/ab-test-reports.md).

## How it differs from engagement-experiment-readout

| | This skill | `engagement-experiment-readout` |
|---|---|---|
| **Question** | "What happened, who won and what is it worth?" | "Can we call it yet, or keep running?" |
| **Scope** | One test in depth | One or several tests, quickly |
| **Metrics** | Every metric, with guardrails | The primary metric |
| **Several variants** | Also compares the winners with each other | Each against the control |
| **Order value spread** | Measured from the orders | Assumed |
| **Why it won** | Compares the content and each step of the journey | Not covered |

## How it works

1. Reads the test's definition, and compares the variants' content with `scripts/variant_diff.py`.
2. Runs about four aggregate queries plus one per variant ([references/queries.md](references/queries.md)), counting only customers who were in one variant.
3. `scripts/ab_report.py` checks the data, compares the variants and applies a fixed order of decisions ([references/method.md](references/method.md)). Thresholds are in [references/rules.json](references/rules.json).
4. Adds the most likely reason and one next step. `--details` adds p-values and the rest of the statistics.

## Notes and limitations

- **"Why" is an interpretation.** The test proves that a variant did better, not why. If several things changed, the report says it can't separate them.
- **It refuses to name a winner** when two variants are identical, traffic moved part-way, the split is off plan, the tracked variants don't match the definition, or more than 20% of customers were in several variants. The 20% limit, and the 99% level for stopping a harmful test early, are our choices rather than Bloomreach guidance.
- **Most queries are rated `high`.** The skill asks once before running them. Very large projects may need a shorter date range.
- **Revenue significance is optimistic when a few customers place many orders**, because EQL can't return spend per customer. See the method.
- **Revenue impact is an estimate** and leaves out the cost of the offer.
- Bloomreach's documentation was checked on 2026-12-17.
