# Method and limits

## The models

For each order, take the customer's most recent click on each channel, if it came inside that channel's window.

- **Last touch:** all the revenue to the channel clicked last.
- **First touch:** all the revenue to the channel whose latest click is oldest. It is a single-touch model like last touch, so the "gains" and "loses" verdicts leave it out.
- **Linear:** the revenue divided equally.
- **Time decay** (on request)**:** each channel is weighted by 0.5 to the power of (time from click to order / half-life), and the weights are scaled to add up to one. The default half-life is half the window. Google's old 7-day half-life came with a 30-day window; with a 7-day window it would hardly differ from linear.
- **Position-based:** 40% first, 40% last, 20% shared by the middle. With two channels, half each. With one, all of it.

When two clicks have the same second, the channel listed first in the setup counts as the later one.

Every model shares out the same total: the revenue of orders with at least one click. The script checks that they agree.

Time decay is off by default because it is the most expensive: each channel's credit needs a long query of its own. It leans towards recent clicks, so it usually falls between linear and last touch. In a test with six channels it did for every one, and leaving it out changed no verdict.

## When a channel "gains" or "loses"

Only when linear, position-based and, if it is on, time decay **all** move it at least 10% the same way from last touch, and it touched at least 30 orders. Anything else is "similar" or "too few". The numbers are in `rules.json`. These are rules of thumb for reading the table, not significance tests.

## New and returning buyers

A returning buyer has an earlier order that passes the same order filters. The rest are new, so "new" really means "no earlier order on record". It is overstated if the project deletes old events, started tracking recently, or has customers who ordered before they were identified. A filter on currency or status also hides earlier orders that don't match it. The credit in this table is linear.

## Time to order

Whole days from the latest click on any channel, up to 30 or the window if that is longer. It is there to judge the window, not to choose the one with the most revenue: over a longer time, more orders follow a click by chance.

## The order of clicks

With two channels the order is known exactly. With three or more, the queries give only the first and the last, so the report names them when one channel held that place in more than half the orders. Every full order would need far more rows.

## What it can't tell you

- **Cause.** Attribution shares out sales that happened. People who click are often about to buy anyway. Only a random holdout shows what a channel adds.
- **Repeat clicks on one channel.** The queries see the latest click on each channel, so three email clicks count as one, and "first" is the channel whose latest click is oldest. A channel clicked early and again just before the order looks late.
- **Two campaigns in one channel.** For the same reason, a channel's credit goes to the campaign clicked most recently.
- **Touches that weren't tracked:** opens and views (left out on purpose), untagged visits, other devices before the customer was identified, ads seen but not clicked, and events deleted by the project's retention rules.
- **Bot clicks.** Some mail security tools click every link. If email's click rate looks too high, say so.

Crediting every single click would need the raw events, for example from Loomi BigQuery, which is outside this skill.

Data-driven models (Markov chains, Shapley values from conversion rates) also need the paths of customers who **didn't** buy, and many more orders. They aren't included.

## Why it may not match the performance dashboards

- **What counts as a touch.** The dashboards can count deliveries, opens and views as well as clicks.
- **Windows.** Each touchpoint there can have its own. In Bloomreach's example, an order is "non-influenced" when the last touchpoint is outside its window. Here an earlier channel that is still inside its own window gets the credit. With one window for every channel this makes no difference.
- **Filters.** The dashboards can leave out campaigns, bot clicks and Apple Mail opens.
- **Paid and UTM traffic**, which this report adds.
- **Time zone.** This report's days are in UTC.

For a like-for-like check, set the channels, windows and filters the same, use clicks only on both sides, and compare the last touch column.
