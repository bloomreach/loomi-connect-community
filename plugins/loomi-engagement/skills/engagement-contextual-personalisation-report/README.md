# Engagement contextual personalisation report

Reports on contextual personalisation (CP) in Bloomreach Engagement, where AI picks a variant for each customer. It answers what the app doesn't show: is CP worth it against the best single variant, is it really personalising, which kinds of customers get which variant, does the random comparison group back the AI's choices, which groups it is missing, and roughly how much is random exploration.

| | |
|---|---|
| **Products** | Engagement |
| **Access** | Read-only |
| **Loomi Connect tools** | `list_cloud_organizations`, `list_projects`, `search_scenarios`, `search_scenario_nodes`*, `search_email_campaigns`, `search_banners`, `get_event_schema`, `estimate_eql_cost`, `execute_analytics_eql` (* found with `search_tools` and run with `call_tool` when not listed) |
| **Other requirements** | Python 3 for `scripts/cp_report.py` (standard library only); the steps also work by hand |
| **Tested with** | Claude Code. **Live:** on one CP scenario (email) on a staging project with simulated data: the setup fields, and every query shape in the references (customers and goals by group and variant, weekly mix, band filters counted up to the start, country and hour breakdowns). That scenario has under 200 decisions, so no full report was run on it. **End to end:** about 40,000 simulated customers with a planted answer, imported into the same staging project, then queried and reported as a user would; the report found the planted preferences, including one the simulated model couldn't see. **Query shapes:** the one-breakdown shapes with goals linked by `first[...]` gave exactly the same counts as the earlier two-breakdown, funnel shapes for every group and variant, the weekly mix, a band filter and a country breakdown, at a lower cost; their behaviour on a very large project follows a review of engagement-ab-test-analytics and wasn't re-run here. **Also run on staging:** the dated funnel for goals such as a purchase (with clicks as the goal) and a goal tied to one message step (by step name); both matched known counts. Filtering by node ID on a scenario with two CP nodes wasn't run. **Simulated:** the report script on simulated CP tests with planted answers (real preferences, one better variant, no preferences, a preference the model can't see, no comparison group); it found what was planted in each. **Not run:** a real CP test with enough traffic, a weblayer or email campaign CP, a Custom setup, goals other than clicks, routing in a fresh session, an OpenAI client |
| **Maintainer** | @jeffbird13-bloomreach |

## Example prompts

- "Is the contextual personalisation in our browse abandonment flow worth keeping?"
- "Who is the AI sending each variant to, and why?"
- "Should we switch our welcome weblayer from contextual personalisation to the best variant?"
- "Why isn't our AI-optimised split doing better than a plain A/B test?"

See [examples/cp-reports.md](examples/cp-reports.md).

## How it works

1. Reads the CP setup: variants and values, traffic shares, goal, data categories, and anything that breaks attribution.
2. Runs 10 to 15 aggregate queries ([references/queries.md](references/queries.md)): customers and goals by group and variant, the weekly mix, and the same counts for bands of a few stand-in measures per data category ([references/categories.md](references/categories.md)).
3. `scripts/cp_report.py` compares CP with the best single variant, measures how strongly each category lines up with the AI's choices, checks those choices against the comparison group, finds missed groups and estimates exploration ([references/method.md](references/method.md)). Thresholds are in [references/rules.json](references/rules.json).

## How it differs from engagement-ab-test-analytics

`engagement-ab-test-analytics` reports on ordinary A/B tests, where traffic is split by fixed or automatic rules, and stops when it finds contextual personalisation. This skill takes over there: CP has no single winner, so the question becomes whether CP beats the best variant and whether its choices make sense.

## Notes and limitations

- **It works from counts, not the model.** The report says what the AI's picks **follow**, checks them against the comparison group, and estimates exploration as an upper bound.
- **The category mapping is our reading.** The six categories on screen and the setup's switches are matched by name; Bloomreach hasn't documented it.
- **Session activity can't be measured for messages**: split events carry no device, and device from opens is biased. Weblayers record it on the show event.
- **The method was built on simulation.** A simple learning model (Thompson sampling with 5% exploration) stands in for Loomi's; it showed that a link can appear by chance, which is why links are checked against the comparison group. The simulator is in the repository's tests.
- **The comparison group is small** (usually 20%), so results within bands are a guide, not proof.
- Bloomreach's documentation was checked on 2026-12-18.
