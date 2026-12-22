# Queries for the contextual personalisation report

Checked on a staging project with a CP scenario (December 2026). Placeholders: `<id>` is the scenario, email campaign or weblayer ID; `<start>`, `<end>` and `<learned>` (the end of the learning period) are ISO datetimes with a `Z`, such as `2026-03-01T00:00:00Z`.

Run one query per message. Most are rated `high`: check the first of each kind with `estimate_eql_cost`, tell the user how many queries the report needs, and ask once before running them. **Never run a `very_high` query:** shorten the dates first.

**Keep every query to one breakdown.** On a project with tens of millions of customers, a query broken down by group and by variant (and then by band or week), or one that counts goals through a `customers matching funnel(...)` filter, can be rated `very_high` at any date range. So the queries below put the group and the variant into the **metrics**, and link the goal to the decision with `first[...]` instead of a funnel. On a staging project (December 2026) they gave exactly the same counts as the older two-breakdown, funnel shapes, at a lower cost.

## The setup

**Scenario:** the CP node has `type` `ab-split-contextual`. Fields seen:

| Field | Meaning |
|---|---|
| `traffic_distribution` | Shares: `contextual_personalization` (CP), `manual_ab_test` (the comparison group, "Comparative A/B test" in the app), `control_group` |
| `variants` | Each with `name`, `percentage` (its share inside the comparison group) and `reward` (its value) |
| `optimization_target` | The goal, for example `{"type": "click"}` |
| `optimization_goals_events` | An extra goal event, if any |
| `periodicity` | `continuous` or one-off |
| `bandit_definition` | `predefined` and `predefined_features` (the category switches), `attributes` (Custom features, each with a `type` such as `segmentation` and an ID) |
| `frozen`, `traffic_distribution_winner` | Whether the test is finished, and what won |

The checked node had `predefined: false` and also listed category switches, so don't rely on `predefined` alone: if the setup is unclear, ask the user what the screen shows. **Not yet checked:** whether email campaigns and weblayers store the same fields.

## The events

- **Scenarios and email campaigns:** each decision is a `campaign` event with `action_type = "split"`, `variant_type` (`contextual personalisation` or `ABtest`) and `variant`, the variant chosen. A control group shows as its own `variant`. The message events (`status` = `delivered`, `opened`, `clicked`) **don't** carry `variant_type`, so goals are linked to the decision with `first[...]` (section 1).
- **Weblayers:** the `banner` event with `action = "show"` carries `variant_type` and `variant`; `action = "click"` is the usual goal. The show event also has device, browser, OS and location.
- `new_choice` on the split event is **not** an exploration flag: it says whether the variant was newly chosen or remembered.
- A customer who entered several times can appear under more than one variant. `count first event` counts each customer once per row, so such a customer counts in each variant they got.

## 1. Customers and goals by group and variant

Two metrics for each group and variant: the customers it decided for, and those who reached the goal inside the attribution window after the decision. `<decided CP A>` stands for:

```
.action_type = "split" and .variant_type = "contextual personalisation" and .variant = "Variant A"
```

**If the scenario has more than one split or CP node**, add `and .action_id = <node id>` to every `<decided ...>`, or their customers are mixed. It goes in the metric: a second condition in the final `where` is a parse error.

and `<goal after>` for the goal coming within the window of the decision (`<window>` in seconds: 86400 for 24 hours, 7200 for 2 hours, 3600 for 1 hour):

```
first[event campaign timestamp where .campaign_id = "<id>" and .status = "clicked"] - timestamp >= 0 and first[event campaign timestamp where .campaign_id = "<id>" and .status = "clicked"] - timestamp < <window>
```

```
select count first event campaign where <decided CP A>,
       count first event campaign where <decided CP A> and <goal after>,
       count first event campaign where <decided CP B>,
       count first event campaign where <decided CP B> and <goal after>,
       count first event campaign where <decided comparison A>,
       count first event campaign where <decided comparison A> and <goal after>,
       count first event campaign where <decided comparison B>,
       count first event campaign where <decided comparison B> and <goal after>
by event campaign.campaign_id grouping top 1
where event campaign.campaign_id = "<id>"
since <learned> until <end>
```

- The comparison group's decisions have `variant_type = "ABtest"`. A control group is its own `variant`: add a pair of metrics for it.
- Every metric counts **split events**, so a breakdown by time (hour, week) is by the time of the decision.
- `first[...]` is the customer's first goal on this campaign. A customer who entered several times is counted as reaching the goal only if their first goal came within the window of a decision; that matches the funnel it replaces for customers who entered once.
- **If the scenario sends more than the CP message** (a reminder, say), `.status = "clicked"` counts clicks on any of them. Add the message step to both brackets of `<goal after>`: `and .action_id = <step id>`, using the step that variant's branch sends. If the variants share one step, use it for all.
- Change `.status = "clicked"` to the goal, such as `"opened"`. **A purchase or other event customers did before the test can't use `first[...]`** (it would find their first purchase ever): for those, count goals with the older form, one goal metric per query, and expect a higher cost:

  ```
  select count first event campaign where <decided CP A>
  by event campaign.campaign_id grouping top 1
  where event campaign.campaign_id = "<id>"
  customers matching funnel(campaign where .campaign_id = "<id>" and <decided CP A> followed by purchase since <learned> until <end> within 1 days)
  since <learned> until <end>
  ```

  Keep the dates inside the funnel too, after the last step and before `within`: without them it looks at the customer's whole history. On staging this shape matched `first[...]` exactly, with clicks as the goal.
- Put the pairs under `groups.cp` and `groups.comparison`.

**Weblayers:** the same with `event banner`, `.banner_id = "<id>"`, `.action = "show"` with `variant_type` and `variant` for the decision, and `.action = "click"` inside `first[...]` for the goal, window 3600.

## 2. Weekly mix

One metric per CP variant, broken down by week only:

```
select count first event campaign where <decided CP A>,
       count first event campaign where <decided CP B>
by event campaign timestamp grouping top 60 format week
where event campaign.campaign_id = "<id>"
since <start> until <end>
```

Rows are week numbers (`#14`, `#15`). Put them into `weekly`, oldest first, learning period included, and set `learning_weeks_left_out`. The last week with any decisions also tells you whether it is still sending (see below).

## 3. Per stand-in

**A band defined by a filter** (order count, campaign response, product views): the query from section 1 with the band as a report-level filter, once per band.

```
... by event campaign.campaign_id grouping top 1
where event campaign.campaign_id = "<id>"
customers matching count[event purchase until <start>] >= 2
since <learned> until <end>
```

Count history **up to the test's start** (`until <start>` inside the brackets) so the band describes customers as they were when the AI chose. Band filters for each category are in [categories.md](categories.md). These keep one `customers matching` filter, so they cost a little more than section 1: if one is rated `very_high`, shorten `<learned>` to `<end>` or drop that stand-in and say so.

**A breakdown** (country, hour of the decision): the query from section 1 with the breakdown in place of `campaign_id`, one query for all bands.

```
... by customer.country grouping top 5 with null
where event campaign.campaign_id = "<id>"
since <learned> until <end>
```

For time of day use `by event campaign timestamp grouping top 24 format hour` and add the hours into bands (night 00-05, morning 06-11, afternoon 12-17, evening 18-23). Check the project's time zone before naming the bands.

Each band becomes `{"band": ..., "cp": {...}, "comparison": {...}}` under its stand-in.

**Not measurable for scenarios and email campaigns:** the split event carries no device, browser or platform, and device from opens covers only customers who opened, so session activity stays unmeasured. For weblayers, break the show event down by device instead.

## 4. Optional: weekly per band

For the stand-in with the strongest link, the weekly query from section 2 with the band filter. These become each band's `weekly` list and show exploration settling.

## Still sending?

From section 2, take the date of the last decision. Put the whole days since then in `days_since_last_decision`. After more than 7 days the script judges the test as stopped, says so, and won't say "keep it running". If it's 7 days or less, check the scenario's or campaign's status, and set `still_sending` to false if it is stopped or finished. For a test that sends less often than weekly and is still live, leave `days_since_last_decision` out.

## Putting it together

```json
{"name": "...", "channel": "scenario email", "mode": "optimized", "goal_label": "Clicked",
 "planned": {"cp": 80, "comparison": 20}, "weeks_run": 8, "learning_weeks_left_out": 2, "still_sending": true, "days_since_last_decision": 0,
 "variants": ["Variant A", "Variant B"], "values": {"Variant A": 1, "Variant B": 1},
 "checks": {"variant_type_tracked": true, "timing_between": false, "changed_mid_test": false,
            "finished": false, "one_off": false, "distribute_hours": null},
 "groups": {"cp": {"Variant A": {"customers": 0, "goals": 0}}, "comparison": {}},
 "weekly": [{"Variant A": 0, "Variant B": 0}],
 "categories": [{"category": "Purchase history", "ticked": true,
                 "stand_ins": [{"name": "Orders", "bands": [{"band": "2+", "cp": {}, "comparison": {}}]}]}],
 "combined": []}
```

`cp_report.py --example` prints a full example. Set `variant_type_tracked` to false if the events have no `variant_type` (custom-built weblayers may not). Add `comparison_split` with each variant's `percentage` if the comparison group isn't split evenly.
