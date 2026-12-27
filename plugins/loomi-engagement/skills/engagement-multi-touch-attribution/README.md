# Engagement multi-touch attribution

Shares each order's revenue between every channel the customer clicked before buying, and compares models side by side: last touch, first touch, linear, position-based and, on request, time decay. It also shows the order of the clicks, new against returning buyers, and how soon after a click customers buy. It covers email, SMS, push, in-app messages, weblayers, and paid or other traffic from UTM tags.

| | |
|---|---|
| **Products** | Engagement |
| **Access** | Read-only |
| **Loomi Connect tools** | `list_cloud_organizations`, `list_projects`, `get_event_schema`, `estimate_eql_cost`, `execute_analytics_eql` |
| **Other requirements** | Python 3 for `scripts/mta_attribution.py` (standard library only), which writes the queries and the report. Without it, a short version by hand covers last touch and linear for two or three channels |
| **Tested with** | Claude Code. **Live, on a staging project:** 9,000 simulated customers with 6,757 orders and clicks on six channels (email, SMS, mobile push, in-app messages, weblayers, paid search), with planted traps: clicks after the order, clicks too long before, opens without clicks, unsubscribe clicks, refunds, and Bloomreach's own tagged visits. All five models, the email campaign split, the order of clicks, new and returning buyers, and time to order matched a separate order-by-order calculation, to the cent. On the project's other orders, an email count agreed with a day-by-day count and a funnel. **Not run:** a project with real multi-channel traffic, a very large project, browser push, in-app content blocks, a different window for each channel, more than one currency, routing in a fresh session, an OpenAI client |
| **Maintainer** | @jeffbird13-bloomreach |

## Example prompts

- "Run multi-touch attribution for last month"
- "Is last touch being fair to email?"
- "Which channels work together before someone buys?"
- "How much revenue does SMS assist, with a 14-day window?"

See [examples/attribution-report.md](examples/attribution-report.md).

## How it works

1. Checks which orders count, and which channels have clicks. The user confirms the channels.
2. `scripts/mta_attribution.py queries` writes the EQL. For each order, `running last[...]` finds the latest click on each channel before it, so Engagement does the sums and returns totals only ([references/queries.md](references/queries.md)).
3. `scripts/mta_attribution.py report` works out the models, checks that each shares out exactly the same revenue, and writes the report ([references/method.md](references/method.md)). Defaults and thresholds are in [references/rules.json](references/rules.json).

## Notes and limitations

- **It shares out credit; it doesn't prove cause.** Use a holdout to measure what a channel adds.
- **One click per channel per order:** the most recent. Crediting every click needs the raw events.
- **Bloomreach's own tagged visits must be left out** of the UTM channels, or an email click counts twice. The steps cover this.
- **Queries:** usually 3 main ones, however many channels there are, plus 1 or 2 for each channel split by campaign. **Time decay** is off by default because it adds about one for each channel (6 more for six channels). Engagement refuses queries of about 4,200 characters, so the script splits them.
- **New buyers can be overstated:** they are customers with no earlier order on record, so deleted or untracked orders make returning buyers look new.
- **Ad spend and return on it** aren't included: the project doesn't hold the costs.
- **WhatsApp, RCS and app inbox** aren't built in: their `action_type` is read from the project.
- Bloomreach's documentation was checked on 2026-12-23.
