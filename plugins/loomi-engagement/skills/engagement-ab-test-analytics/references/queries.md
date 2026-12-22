# Queries for an A/B test report

Every query returns aggregate counts. Run them one at a time, in this order. Costs are from a sandbox with about 78,000 customers and 1.3 million events; bigger projects score higher.

**Keep every query to one breakdown.** Two breakdowns in one query (variant by status), or a `customers matching` filter on an event count, can be rated `very_high` on a project with tens of millions of customers at any date range. The shapes below avoid both, and were confirmed on a large live project by a reviewer and on a staging project (December 2026): one breakdown per scan, one `count customers matching` metric per status, and the variant filter inside `first[...]`. They give the same counts as the two-breakdown shapes they replace.

Queries 1 to 5 ran on an email A/B test with simulated data (December 2026). What was run for other test types is in the last section.

## Filters for each type of test

Replace these placeholders in the queries below.

| | `<event>` | `<test>` | `<exposed>` | `<variant>` |
|---|---|---|---|---|
| **Email campaign** | `campaign` | `.campaign_id = "<campaign id>"` | `.status = "delivered"` | `.variant` |
| **Scenario split** | `campaign` | `.campaign_id = "<scenario id>" and .action_type = "split" and .action_id = <node id>` | leave out | `.variant` |
| **Weblayer** | `banner` | `.banner_id = "<weblayer id>"` | `.action = "show"` | `.variant_name` |
| **Web experiment** | `experiment` | `.experiment_id = "<experiment id>"` | `.action = "show"` | `.variant_name` |
| **In-app message** | `banner` | `.banner_id = "<in-app message id>"` | `.action = "show"` | `.variant_name` |
| **In-app content block** | `banner` | `.banner_id = "<content block id>"` | `.action = "show"` | `.variant_name` |
| **SMS or push** | `campaign` | `.campaign_id = "<campaign id>"` | `.status = "delivered"` or `"sent"`, whichever the scan shows | `.variant` |

- `<start>` and `<end>` are UTC dates ending in `Z`, such as `2026-03-02T00:00:00Z`. `<end>` includes the attribution window after the last exposure.
- Always filter by ID, never by name. Names can be shared and can change.
- If traffic moved to one variant part-way (query 5), end `<exposed>`'s date range before the move.
- Email uses `delivered`. **SMS and push vary, so use what the status scan shows:** an SMS sent from a scenario had `delivered` and no `sent` (reviewer's project, December 2026). A standalone SMS or push campaign hasn't been checked. If both are there, use `delivered`.
- The queries below are written for email. For another type, swap the event, the ID property (`campaign_id`, `banner_id`, `experiment_id`), the variant property and the status for the action (`action`, with `show`, `click`, `close`, and a form's own action such as `subscribe`).
- **Web experiments:** the control group is `Control group` and records only `show`. It sees no change, so it has no clicks: compare purchases or revenue. Customers see it on every visit, so the attribution window is 24 hours from the first view.
- In-app messages and content blocks are `banner` events with `type` set to `in-app message` or `in-app content block`. Their `banner_id` is the ID from `search_in_app_messages`.
- **Always give a date range,** also on queries with `customers matching`: without one they can be rated `very_high`.

## 1. Scan (high, two queries)

What was tracked, for everyone. First the variants:

```
select count first event <event>, count event <event> by row event <event>.variant grouping top 10 with null where event <event>.campaign_id = "<campaign id>" since <start> until <end>
```

Then the statuses, in a separate query:

```
select count first event <event>, count event <event> by row event <event>.status grouping top 20 with null where event <event>.campaign_id = "<campaign id>" since <start> until <end>
```

`count first event` counts each customer once per row. Use `variant_name` and `action` for weblayers and experiments. Look for:

- variants that aren't in the definition, or are missing;
- statuses spelt differently (`unsubscribed` or `unsubscribe`, `hard_bounced` or `hard_bounce`);
- a variant with far fewer customers than its share.

**Then check who chose the variants**, whatever the definition says:

```
select count first event <event>, count event <event> by row event <event>.variant_type grouping top 10 with null where event <event>.campaign_id = "<campaign id>" since <start> until <end>
```

- `contextual personalisation` means AI chose: **stop**, set `distribution` to `ai-chosen` and run no more queries. `ABtest` marks the random comparison group.
- `test` and `winner` mark a scenario's automatic winner split: `test` during the evaluation period, `winner` once it has picked one. **Count only the `test` exposures**: add `and .variant_type = "test"` to `<test>` in every query from 2 on.
- Only `null` means an ordinary A/B test. On a weblayer built from scratch it can also mean that its code doesn't record the type, so ask the user.
- In a scenario, `variant_type` is on the `split` events. The scans filter on the scenario ID only, so **a scenario with two splits mixes them**: put the node in both metrics, `count first event campaign where .action_type = "split" and .action_id = <node id>` and the same for `count event`. A second condition in the final `where` is a parse error. The messages have no `variant`: run the status scan once more with `by row event campaign.action_id` (or `action_name`) in place of the status, to see which message step each branch sends.
- A range of more than a year can be refused as `very_high`. Start with the 90 days after the test began. If the last days still have traffic, the test ran on: find its real dates with a monthly breakdown (`format year month`) and use them.

If you don't know when the test ran, swap the status breakdown for `by row event <event> timestamp grouping top 60 format year month day`.

## 2. Audience (medium)

One query covers every variant. The first figure is `total_reached`; the rest are each variant's `reached`, counting only customers who were never in another variant:

```
select count customers matching exists[event <event> where <test> and <exposed> since <start> until <end>],
count customers matching exists[event <event> where <test> and <exposed> and <variant> = "A" since <start> until <end>] and not exists[event <event> where <test> and <variant> != "A"],
count customers matching exists[event <event> where <test> and <exposed> and <variant> = "B" since <start> until <end>] and not exists[event <event> where <test> and <variant> != "B"]
by customer.country grouping top 1 with null
```

- A customer count needs a `by`. Any customer property works: **add up every row**, including `null` and `other`.
- `total_reached` minus the variants is the number of customers in more than one variant. They come from merged profiles, or from a campaign that assigns a variant again on each send.
- The `not exists` has no dates or `<exposed>` on purpose, so a customer who was in another variant at any time is left out.

## 3. Engagement (medium, one per variant)

Delivered, opened, clicked, unsubscribed, complained and bounced for the same customers as query 2: one `count customers matching` metric per status, in one query per variant. `<only A>` stands for `exists[event <event> where <test> and <variant> = "A" since <start> until <end>] and not exists[event <event> where <test> and <variant> != "A"]`:

```
select count customers matching <only A> and exists[event campaign where <test> and .status = "delivered" since <start> until <end>],
count customers matching <only A> and exists[event campaign where <test> and .status = "opened" since <start> until <end>],
count customers matching <only A> and exists[event campaign where <test> and .status = "clicked" since <start> until <end>],
count customers matching <only A> and exists[event campaign where <test> and .status = "unsubscribed" since <start> until <end>],
count customers matching <only A> and exists[event campaign where <test> and .status = "complained" since <start> until <end>],
count customers matching <only A> and exists[event campaign where <test> and .status = "hard_bounced" since <start> until <end>]
by customer.country grouping top 1 with null
```

- Add up every row for each metric, as in query 2. Use the status names the scan found.
- **Check (email, SMS, push):** `delivered` (or `sent`) here must equal each variant's count in query 2. Scenarios work differently: see below.
- `hard_bounced` gives `bounced`, `unsubscribed` gives `unsubscribed` and `complained` gives `complained`.
- Opened and clicked can include customers with no delivery event. If a count is above `delivered`, the script stops: say so, and leave that metric out.
- **Weblayers:** the same, with `variant_name` and `action`. Use `click` for `clicked`. A control group may have clicks if it's a custom control.
- **Scenario splits:** the split event has no opens or clicks. They're on each branch's message step, so `<only A>` uses the split events (`.action_type = "split"`) and each status bracket names that branch's step: `exists[event campaign where .campaign_id = "<scenario id>" and .action_id = <step id> and .status = "clicked" since <start> until <end>]`. Match step to branch from the scenario's map, or from the scan by `action_id`. **`delivered` can be lower than `reached` here,** so don't expect them to match: a customer can be assigned to a branch and then leave the scenario, or fail a condition, before the message is sent. Keep `reached` as the customers assigned (query 2), so every rate is per customer in the branch, and say how many were assigned but never sent anything.

## 4. Purchases (high, one per variant)

Purchases inside the attribution window, counted from each customer's **first** exposure to that variant. The variant filter goes **inside** `first[...]`, so the query needs no `customers matching`: customers who never saw the variant have no first exposure and drop out. `<window>` is in seconds: 604800 for 7 days, 86400 for 24 hours. `<in window A>` stands for:

```
timestamp - first[event <event> timestamp where <test> and <exposed> and <variant> = "A"] >= 0 and timestamp - first[event <event> timestamp where <test> and <exposed> and <variant> = "A"] < <window>
```

```
select count first event purchase where <in window A>,
count event purchase where <in window A>,
sum(event purchase .total_price where <in window A>),
sum(event purchase .total_price * .total_price where <in window A>)
by event purchase type grouping top 3
since <start> until <end>
```

The four figures are `buyers`, `orders`, `revenue` and `revenue_sq`. The last one measures how much order values vary, so revenue significance doesn't rest on a guess.

**If the project writes a purchase event at each order status change** (step 3 of SKILL.md), add the status to all four metrics, such as `where <in window A> and .status = "confirmed"`, and to the funnel's purchase step. Choose the status every real order reaches exactly once, not a draft: a draft status counts people who never confirmed as buyers. Orders cancelled later are still counted, so say so.

**Customers in more than one variant** are counted in each here, unlike queries 2 and 3. That is fine while they are few: the script reports their share from `total_reached`, and warns from 5%. Above that, add `customers matching exists[event <event> where <test> and <exposed> and <variant> = "A"] and not exists[event <event> where <test> and <variant> != "A"]` after the `by`, if its cost allows, and otherwise say that buyers include customers who were in more than one variant.

**Write `timestamp` with no dot.** `.timestamp` looks for a property with that name: the query runs without an error and returns **0 for everything**. If buyers come back as 0, check this first.

**`first[...]` and `last[...]` look at the customer's whole history**, not only what came before the purchase. `last` would drop purchases made before a later exposure, so use `first`.

**Give everyone the full window.** If the test is still sending, end `<exposed>`'s dates one attribution window ago and keep `<end>` at today. Use the same dates in queries 2 and 3.

**Cross-check one variant** (medium) with a funnel:

```
select count customers by customer.country grouping top 1 with null customers matching funnel(<event> where <test> and <exposed> and <variant> = "A" followed by purchase since <start> until <end> within 7 days) and not exists[event <event> where <test> and <variant> != "A"]
```

The dates go after the last step and before `within`. A reviewer ran it on a large project and it matched `buyers` exactly; it ran on a staging project too (December 2026).

It should match `buyers`, or be a little higher when customers were exposed more than once: the funnel allows a new window after each exposure. It was 4% higher on an email test. On a web experiment, weblayer or in-app message, customers see it on every visit, so it can be far higher: 30% on a web experiment shown for 10 months. Then run it for every variant: the gap should be about the same in each. If it's lower than `buyers`, or the gaps differ, something is wrong.

## 5. Traffic over time (high)

Deliveries (or shows) per variant per day, one metric per variant and one breakdown:

```
select count event <event> where <exposed> and <variant> = "A", count event <event> where <exposed> and <variant> = "B" by event <event> timestamp grouping top 100 format year month day where event <event>.campaign_id = "<campaign id>" since <start> until <end>
```

- **Scenario split:** `<exposed>` is left out, so drop its `and` too: `count event campaign where .action_type = "split" and .action_id = <node id> and .variant = "A"`. Keep the split node in each metric, or a scenario with two splits mixes them. The final `where` keeps only the scenario ID.
- **Automatic winner:** add `and .variant_type = "test"` to each metric, so only the evaluation period counts, and set `test_phase_only` to true.
- Put the status and variant filters in each metric, as above. A second `event <event>.status = ...` after `and` in the final `where` is a parse error.
- Buckets are Unix timestamps at midnight in the project's time zone.
- Add the days up into a first and a last period for `traffic`. Steady shares mean that traffic never moved, whatever the campaign's settings say.

## Optional: lift over time (medium, one per period)

For an ongoing test that a variant is winning, check the lift isn't fading. Run the audience counts and the funnel for the first and last full weeks in one query each, by changing the dates inside the brackets. Put the results in `periods` as `[customers, converted]` per variant.

## What was tested

| Type | Run live | Not run |
|---|---|---|
| Email campaign | All five queries and the cross-check, three variants; content comparison | An automatic winner test where traffic really moved |
| Scenario split | Scan, audience, funnel, clicks by branch and content comparison | Purchases, traffic over time |
| Contextual personalisation | The scan and `variant_type` check, on one scenario | The same check on a weblayer or an email campaign |
| Weblayer | Scan, audience, engagement with sign-ups, and the cross-check; purchases for one variant | Traffic over time |
| In-app message | Scan, audience, clicks, content comparison and the report, on two messages with a control group (both ended in "Fix before deciding") | Purchases, traffic over time |
| In-app content block, SMS, push | Nothing yet: filters follow the same events | Everything |
| Web experiment | Every query and the cross-check, on one experiment with a control group (December 2026) | Automatic traffic distribution |
