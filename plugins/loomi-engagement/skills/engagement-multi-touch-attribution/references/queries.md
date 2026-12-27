# Queries and setup

Run one query per message, with dates as `since <start>T00:00:00Z until <end>T00:00:00Z`. The end date isn't included.

## Checks before the main queries

**Orders by status** (step 2). Repeat with `currency` or `local_currency` in place of `purchase_status` if the project tracks it:

```
select count event purchase, sum event purchase.total_price
by event purchase.purchase_status grouping top 10 with null
since <start>T00:00:00Z until <end>T00:00:00Z
```

**Clicks by message channel** (step 3):

```
select count event campaign
by event campaign.action_type grouping top 20
where event campaign.status = "clicked"
since <start>T00:00:00Z until <end>T00:00:00Z
```

**Clicks on weblayers and in-app messages.** In-app messages and in-app content blocks have a `type`; weblayers have none, so they are the empty row:

```
select count event banner
by event banner.type grouping top 10 with null
where event banner.action = "click"
since <start>T00:00:00Z until <end>T00:00:00Z
```

If weblayers show a `type` of their own, define the channel with it: `{"key": "weblayer", "filters": [["type", "=", "<value>"], ["action", "=", "click"]]}`. Some custom weblayers track another event or action (`subscribe`, for example): ask.

**Tagged visits**, once by `utm_medium` and once by `utm_source`:

```
select count event session_start
by event session_start.utm_medium grouping top 20
since <start>T00:00:00Z until <end>T00:00:00Z
```

- Leave out Bloomreach's own (`utm_source` "bloomreach", and mediums for its message channels).
- Google Ads visits can carry a `gclid` and no UTM tags. If there are many, ask whether to add them as a channel with the filter `["gclid", "has value"]`, in place of the UTM one so that no visit counts twice.
- A visit in an app may be tracked by another event. Only events in the project can be counted.

## The setup file

`mta_attribution.py --example` prints a full one.

| Field | Meaning |
|---|---|
| `start`, `end` | Dates of the **orders**. Clicks before `start` still count, if they are inside the window |
| `currency` | The symbol for the report, such as `$` |
| `order_event`, `revenue_property` | Leave out for `purchase` and `total_price` |
| `order_filters` | Which orders count, such as `[["purchase_status", "=", "success"]]` |
| `window_days` | Leave out for 7. Can be part of a day: 0.125 is 3 hours |
| `time_decay` | `true` adds the time decay model. Leave out for `false` |
| `half_life_days` | Time decay: how long before the order a click is worth half. Leave out for half the longest window. Setting it turns time decay on |
| `channels` | Built-in names, or objects (below), in any order, up to 7 |
| `campaigns_for` | Channels to split by campaign |

A channel object: `key` (lower case), `name`, `event`, `filters`, `campaign_property`, and optionally `window_days` for that channel only. With a built-in `key`, give only what differs.

- **Filters** are `[property, operator, value]`, all of which must be true. Operators: `=`, `!=`, `in`, `not in`, `contains`, `does not contain`, `starts with`, `ends with`, and `has value` or `has no value` with no third part.
- **Transactional messages:** if they share a channel with marketing ones and their names have a common prefix, leave them out with `"extra_filters": [["campaign_name", "does not contain", "<prefix>"]]`.
- **Unsubscribe clicks** count as email clicks. Leave them out with `{"key": "email", "extra_filters": [["url", "does not contain", "unsubscribe"]]}`, but **only if the clicks have a `url`**: "does not contain" also drops every event where the property is empty. Check first:

```
select count event campaign where .action_type = "email" and .status = "clicked",
       count event campaign where .action_type = "email" and .status = "clicked" and .url has value
by event campaign.action_type grouping top 5
since <start>T00:00:00Z until <end>T00:00:00Z
```

## How the main queries work

`running last[event campaign timestamp where ...]` in a query on orders is the customer's latest matching click **before that order**. `timestamp - running last[...]` is the seconds between them.

- **Never drop `running`.** Without it the query still runs, but it finds the customer's latest click overall, even one made after the order. On a staging project that gave 14,136 orders instead of 987.
- **Never write `in last 7 days` inside the brackets.** It means the 7 days before today, not before the order, and quietly returns almost nothing.

The `paths` queries give each order a code. With channels A, B and C, `A-C3` in `paths_first` means A and C were clicked and the first click was on channel 3 (C). In `paths_last` the number is the channel clicked last, and the code starts with `N` (no earlier order) or `R` (an earlier one), such as `NA-C3`. `---0` means no click in the window.

Two queries are enough for position-based credit, because it only needs how often each channel came last and how often it came first within each combination.

If long filters would make `paths_last` too long, the script leaves out the `N` or `R` and writes a separate `buyers` query for it, with codes such as `NA-C`. `running first[event purchase timestamp ...]` finds the customer's first order: if it is before this one, the buyer is returning.

`timing` gives whole days since the latest click on any channel. The highest number means longer ago than the query looks, or no click at all.

**If a query fails with "Expecting value: line 1 column 1"**, it is probably too long: about 3,500 characters ran and about 4,200 failed. The script splits its queries to stay under the limit and says so if it can't. Use fewer channels or shorter filters.

## Funnel check

A second way to count, for one channel. Compare it with "Orders it was clicked before" in the report:

```
funnel campaign where .action_type = "email" and .status = "clicked"
followed by purchase where .purchase_status = "success"
since <start>T00:00:00Z until <end>T00:00:00Z within 7 days end
```

Use the same click and order filters as the setup, and that channel's window. **Expect the funnel to be lower**, for two reasons:

- it counts **customers**, and the report counts **orders**, so a customer with two orders counts once;
- it leaves out clicks before the start date, so it misses orders early in the period that followed an earlier click.

The second reason matters most when the period is short compared with the window. In a test with a 30-day period and a 7-day window, the funnel gave 2,431 and the report 2,892 (16% lower), and both were right.

To see whether a gap is only the dates, run the funnel again with `since` moved back by the window. In that test it rose to 2,851, and the 41 left were second orders. It also counts orders placed in those extra days, so on real data it can come out higher than the report. Look into the result before using it if the first funnel is **higher** than the report, or if it is far lower and moving the date back doesn't close most of the gap.

## Short version, by hand

For two or three channels with no script. Run it once for each combination you need, for example email and SMS both clicked:

```
select count event purchase
         where timestamp - running last[event campaign timestamp where .action_type = "email" and .status = "clicked"] < 604800
         and timestamp - running last[event campaign timestamp where .action_type = "sms" and .status = "clicked"] < 604800,
       sum event purchase.total_price
         where timestamp - running last[event campaign timestamp where .action_type = "email" and .status = "clicked"] < 604800
         and timestamp - running last[event campaign timestamp where .action_type = "sms" and .status = "clicked"] < 604800
by event purchase.purchase_status grouping top 5
since <start>T00:00:00Z until <end>T00:00:00Z
```

- **Linear:** split each combination's revenue equally between its channels. For the orders with only email, take both away from all orders with email.
- **Last touch:** add `and running last[event campaign timestamp where <SMS click>] > running last[event campaign timestamp where <email click>]` for the orders where SMS came last.

Say that time decay and position-based weren't worked out.
