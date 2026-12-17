# Discovery change scorecard

Which of our recent merchandising changes helped, and which hurt? Scores every Bloomreach Discovery ranking rule, synonym and redirect changed in the last 45 days against the site-wide trend over the same days, and gives each a verdict with a next step.

| | |
|---|---|
| **Products** | Discovery |
| **Access** | Read-only |
| **Loomi Connect tools** | `list_discovery_accounts`, `list_discovery_sites`, `list_discovery_rule_impact`, `get_discovery_rule_impact`, `get_discovery_performance` |
| **Other requirements** | Python 3 (optional), standard library only, for `scripts/change_scorecard.py` |
| **Tested with** | Claude Code |
| **Maintainer** | @paulBloomreach |

## Example prompts

- "Which of the rules we changed last month actually helped?"
- "Give me a scorecard of our recent synonym and redirect changes."
- "Is anything we changed in November hurting search? What should we roll back?"

## Example output

See [examples/example-apparel.md](examples/example-apparel.md). All rules and figures in it are made up.

## How it works

`list_discovery_rule_impact` measures each rule around its own change date. The skill fetches the site-wide search or category cards (`get_discovery_performance`) for the same windows. `scripts/change_scorecard.py` then divides each rule's change by the site's change: conversion, revenue per visit and visits. It puts a 95% range on the conversion effect and applies the floors in `references/rules.json` (30 orders, 300 visits and 7 days, the same as `change-impact-tracker`).

## Notes and limitations

- It's a before-and-after estimate against the site trend, not an A/B test.
- The dashboard only tracks changes from the last 45 days. For older changes, use `change-impact-tracker`.
- A redirected search shows no search-page traffic: every visit bounces and nothing is viewed. The skill marks such rules "looks redirected" and points to the landing page instead.
- Two changes on the same query in overlapping windows can't be separated. The skill flags them.
- Revenue per 30 days is shown only for a clear verdict.
