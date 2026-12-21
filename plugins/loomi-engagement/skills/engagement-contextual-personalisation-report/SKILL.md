---
name: engagement-contextual-personalisation-report
description: Reports on contextual personalisation (CP) in Bloomreach Engagement using Loomi Connect, where AI picks a variant for each customer in a scenario, email campaign or weblayer. It says whether CP beats sending everyone the best single variant, whether it is really personalising or has settled on one variant, which kinds of customers get which variant and which data categories that lines up with, whether the AI's choices are backed by the random comparison group, where the gain comes from, groups it is missing, and roughly how much is random exploration. Use when the user asks how contextual personalisation or an AI-optimised split is performing, whether it is worth it, who gets which variant and why, or whether to keep CP or switch to one variant. For an ordinary A/B test, use engagement-ab-test-analytics.
license: Apache-2.0
compatibility: Requires the Loomi Connect MCP server (Bloomreach Engagement). Python 3 is optional, for the bundled report script.
metadata:
  author: jeffbird13-bloomreach
  version: "0.1.0"
  products: engagement
  access: read-only
---

# Engagement contextual personalisation report

## What this does

Contextual personalisation (CP) lets Loomi pick a variant for each customer instead of one winner for everyone. Bloomreach shows how CP performs overall; this skill adds who gets which variant and whether that is right. This skill turns one CP test into a report the user can act on:

1. **Is it worth it?** CP against sending everyone the **best single variant**, the benchmark Bloomreach recommends.
2. **Is it personalising?** Or has it settled on one variant for nearly everyone?
3. **What do the AI's picks follow?** Which kinds of customers get each variant, and which of the AI's data categories that follows.
4. **Is the AI sending each group the right variant?** Whether the random comparison group backs the AI's picks, and **missed opportunities**.
5. **Where does the AI help most, and how often does it explore?**

It works for CP in **scenarios** (any channel after the node), **email campaigns** and **weblayers**. The numbers come from aggregate EQL counts. `scripts/cp_report.py` does the statistics and writes the report. This skill never reads individual customers and never changes anything.

**The report works from counts, not from the model itself.** So it says what the AI's picks **follow**, never what the model "uses", and it estimates exploration. Describe this neutrally to the user: say what the report measures, not what the product doesn't expose.

Use a different skill for:

- an ordinary A/B test, with fixed or automatic winner splits: `engagement-ab-test-analytics`;
- setting up a test: `engagement-ab-test-setup`;
- a whole scenario's step-by-step performance: `engagement-scenario-performance`.

## Before you start

| Purpose | Loomi Connect tools |
|---|---|
| Project | `list_cloud_organizations`, `list_projects` |
| The CP setup | `search_scenarios`, `search_scenario_nodes`, `search_email_campaigns`, `search_banners` |
| Event names for the stand-ins | `get_event_schema` |
| Counts | `estimate_eql_cost`, `execute_analytics_eql` |

If a tool isn't listed, find it with `search_tools` and run it with `call_tool`. `search_tools` also returns write and internal tools: never call them.

You need the project and the CP test (a scenario, email campaign or weblayer: a name, an ID or a link). If the user names neither, ask.

### Rules for calling the tools

- **One EQL query per message.** Engagement allows about 3 requests a second per user, and calls sent together run at the same time, so all but one fail. On HTTP 429 wait 5 seconds and retry, then 20.
- **Agree the cost once.** A full report takes 10 to 15 queries, most rated `high`. Check the first of each kind with `estimate_eql_cost`, tell the user the total, and ask once before running them. Never run a `very_high` query: shorten the dates first. Keep to the shapes in `references/queries.md`: one breakdown per query, the group and variant in the metrics, and the goal linked with `first[...]` rather than a funnel. Two breakdowns or a funnel filter can be priced out on a very large project at any date range.
- **Always give dates.** Every query takes `since ... until ...` with a `Z` suffix. Without dates EQL scans a year and old tests return nothing.
- **Aggregate only.** Never call `list_customers`, `list_customers_in_segment`, `get_customer_properties` or `list_customer_events`.
- **Never repeat personal data.** Campaign details include editors' names and sender addresses. Describe variants by name and by what differs.

### Running the scripts

Run each script as one plain command from your own working folder, giving the script's full path: `python3 <this skill's folder>/scripts/cp_report.py` and its arguments. Pass saved tool results, and any files a script writes (`--out`, `--jsonl`, `--out-dir`), by paths in your working folder, never inside the skill's folder; a bare file name lands in the folder you run from. Don't `cd` into the skill's folder, and don't add `-I`, shell variables, `;`, redirects (`>`), `$(...)` or line breaks: some apps only allow plain commands, refuse the rest and keep skill folders read-only, and then the sums have to be done by hand. Piping the output to `jq` or `head` is fine. Some apps run no scripts at all, so the steps still work by hand.

## Steps

### 1. Resolve the project

If the user named a project, use it. Otherwise call `list_cloud_organizations`, then `list_projects`. If there's more than one, list them by name and ask. Never guess.

### 2. Read the CP setup

Fetch the test by ID. If you don't know its type, try scenario, email campaign and weblayer in turn: a wrong type returns "not found". In a scenario, the CP node has the type `ab-split-contextual`; for a large scenario, `search_scenario_nodes` finds it without loading every node.

Note, from the node or campaign (field names are in [references/queries.md](references/queries.md)):

Each item fills a field of the JSON that `cp_report.py --example` prints:

| Note | JSON field |
|---|---|
| **Variants** and their **values** (`reward`). Values only matter as a ratio; leave them out when they're all equal. **Leave out a variant with a 0% share and no decisions:** listing it makes the comparison group look wrongly split | `variants`, `values` |
| **Traffic shares:** CP, the comparison group (`manual_ab_test`, "Comparative A/B test" in the app) and any control group. **No comparison group means no fair benchmark**: the report says "Can't evaluate" and only describes who got what | `planned`, and `comparison_split` if the comparison group isn't split evenly |
| **Goal:** the optimisation target (for example a click) and any extra goal event. For a click in a scenario, note which message step each variant sends (step 5) | `goal_label` |
| **One-off or continuous**, and for a one-off send its "Distribute within" window in hours | `checks.one_off`, `checks.distribute_hours` |
| **Data categories:** "Optimized by Loomi" with its six categories, each ticked or not, or Custom with named segmentations, properties and other features. If the setup doesn't show which categories are ticked, ask the user to read them off the screen | `mode`, and each category's `ticked` |
| **Finished:** whether a winner has been chosen (`frozen`, `traffic_distribution_winner`). Report on the period before that | `checks.finished` |
| **What sits between the CP node and the message.** An optimal send time or dynamic wait there breaks attribution | `checks.timing_between` |
| **Still sending:** decided in step 5 from the last decision, not from the setup | `still_sending`, `days_since_last_decision` |

Ask the user whether the setup changed part-way (variants added, values or categories changed). If it did, report on the period after the change, and set `checks.changed_mid_test` if you can't.

### 3. Choose the dates

- **Start:** the first CP decision. **End:** today, or when the test finished.
- **Learning period:** leave out the first quarter of the run (Bloomreach's example leaves out the first of four weeks), unless the user says otherwise. Outcomes count only after it; the weekly mix covers the whole run.
- **Attribution window:** 24 hours for automatic (scenario and trigger) sends, 2 hours for one-off campaigns, 1 hour for weblayers.

### 4. Pick the stand-ins

For "Optimized by Loomi", measure each **ticked** category with the stand-ins in [references/categories.md](references/categories.md): for example order count bands for purchase history. For Custom, use the setup's own features as the bands. Keep it to about five stand-ins, favouring the ones the project's data supports. Count bands **up to the test's start** (`until <start>` inside the filter), so they describe customers as they were when the AI chose.

### 5. Run the queries

Follow [references/queries.md](references/queries.md), one query per message:

1. **Customers and goals by group and variant:** two metrics per group and variant, customers decided for and customers who reached the goal inside the attribution window, in one query with no breakdown of its own.
2. **Weekly mix:** CP decisions by variant and week, over the whole run. Its last week with decisions says whether it is **still sending**. Give `days_since_last_decision`: after 7 days the script judges the test as stopped, whatever `still_sending` says. If it's less, check the status, and set `still_sending` to false if the test is stopped or finished, so the report doesn't advise waiting for customers who aren't coming.
3. **Per stand-in:** the same two counts, by group and variant, for each band. A band defined by a filter (2+ orders) is one query; a property or time breakdown (country, hour) is one query for all its bands.
4. **Optional:** weekly CP decisions per band for the most telling stand-in, to show exploration settling.

Put the results into one JSON file in the shape `cp_report.py --example` prints.

### 6. Write the report

Run `python3 <this skill's folder>/scripts/cp_report.py <counts.json>`. Add `--details` for p-values and every stand-in, or `--json` for the raw result. Without Python, follow [references/method.md](references/method.md) by hand.

Then add, in a line or two each:

- the bottom line in your own words, and one next step (keep CP, switch to a variant with Finish A/B test, keep running, or fix the setup);
- for a "Missed" group: whether that data category is ticked, and whether a Custom setup or a simple rule would reach those customers;
- what couldn't be measured, such as last-session behaviour for messages.

**Finish A/B test can't be undone.** Before suggesting it, make sure the verdict is clear.

## Output

Follow the script's report, in this order:

- `## Contextual personalisation report: <name>`, then **one verdict**: Keep contextual personalisation / Switch to `<variant>` / No clear winner yet / Too early / Too few goals to judge / Can't evaluate / Fix before deciding, with both rates, whether the difference is **statistically significant** (with its p-value), the 95% confidence range in words ("between 12% worse and 18% better") and the chance the AI's pick is really better.
- **Results:** a short key to the columns, then a table of the AI's pick, each variant in the comparison group and a random variant: how the AI's pick compares with each row, the 95% confidence range, statistically significant (Yes or No, with p) and the chance the AI is better.
- **Is the AI tailoring the variant to each customer?** Yes, mostly one variant, or one winner for everyone, and whether the mix is still shifting.
- **What the AI's picks follow:** for each kind of data, how much the picks differ by it (a lot, somewhat, a little, no difference), the clearest example, and whether the comparison group agrees.
- **Is the AI sending each group the right variant?** Per group: what the AI mostly sends, what worked best in the comparison group, and ✓ agrees / ~ probably / ? possibly not / ✗ another variant does better. Each group also says whether it is statistically significant, at the stricter cut-off for checking several groups at once. Then any **Missed opportunity**.
- **Where the AI helps most**, **How often the AI tries something new**, and **Checks before deciding**.

Use plain words: say "better" and "worse", not plus and minus signs, and explain each table in one line. Show p-values where the script does (the verdict and the Results table) and nowhere else; keep the key to the columns. Say "follows", never "uses", for Optimized by Loomi. Mark everything from the comparison group within bands as a guide, not proof: that group is small.

## Safety

- Read-only. This skill never changes a scenario, campaign or weblayer, and never finishes a test. If the user wants to act on the result, tell them where to do it in Bloomreach.
- Aggregate counts only; no customer-level tools.
- Never invent counts. If a query fails or returns nothing, say which and stop or skip that section.
