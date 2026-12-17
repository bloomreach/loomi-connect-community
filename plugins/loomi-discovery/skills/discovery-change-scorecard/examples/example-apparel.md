# Example: November changes on an apparel site

Illustrative only. The account, rules and numbers are made up (the test fixture in `tests/fixtures/discovery/change-scorecard/`).

**Prompt:** "Which of the merchandising changes we made at the end of October worked?"

The assistant listed 11 changes with `list_discovery_rule_impact`, ran `--controls-needed`, fetched the search control for 1–30 Oct against 1–30 Nov (the category control wasn't available yet), and scored them:

## Rule changes scored: 10 of 11

Effects are divided by the site-wide change over the same windows. Conversion range is 95%. Revenue per 30 days is shown only for a clear verdict: on its own it is too noisy to read.

| # | Verdict | Rule | Targets | Changed | Days after | Conversion vs site | Range | RPV vs site | Visits vs site | Orders before → after | Revenue / 30 days |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | hurt | ranking 9001: boots boost | boots | 2026-10-31 | 30 | -50% | -63% to -32% | -50% | +0% | 120 → 60 | -$6,000 |
| 2 | helped | synonym 9002: trainers -> sneakers | trainers | 2026-10-31 | 30 | +75% | +34% to +129% | +75% | +0% | 80 → 140 | +$6,000 |
| 3 | too little data (leaning worse) | ranking 9003: jacket | jacket | 2026-10-31 | 30 | -48% | -75% to +9% | -55% | -5% | 20 → 10 | - |
| 4 | no clear effect | ranking 9004: scarf | scarf | 2026-10-31 | 30 | -3% | -32% to +37% | -3% | +0% | 62 → 60 | - |
| 5 | looks redirected | synonym 9005: tiara -> headbands | tiara | 2026-10-31 | 30 | n/a | n/a | n/a | n/a | 0 → 0 | - |
| 6 | needs control | ranking 9008: kids tops | 30100, 30110, 30120 +1 more | 2026-10-31 | 30 | n/a | n/a | n/a | n/a | 40 → 40 | - |
| 7 | can't measure | ranking 9007: blue sneakers size 10 | blue sneakers size 10 | 2026-10-31 | 30 | n/a | n/a | n/a | n/a | 0 → 0 | - |
| 8 | can't measure | ranking 9009: new rule | hats | 2026-10-31 | 30 | n/a | n/a | n/a | n/a | 0 → 0 | - |
| 9 | can't measure | ranking 9010: late rule | gloves | 2026-10-31 | 4 | n/a | n/a | n/a | n/a | 40 → 40 | - |
| 10 | can't measure | redirect 9005: tiara | tiara | 2026-10-31 | 30 | n/a | n/a | n/a | n/a | 0 → 0 | - |

### Notes
- #3 (ranking 9003): 20 orders before and 10 after (floor 30), 220 and 210 visits (floor 300)
- #5 (synonym 9005): shares a target with redirect 9005 changed in the same windows: their effects can't be separated; every visit bounced and no product was viewed: the search redirects, so measure the redirect's landing page instead
- #7 (ranking 9007): no traffic in one of the windows
- #8 (ranking 9009): the dashboard marks this rule not measurable
- #9 (ranking 9010): only 4 day(s) after the change (under 7)
- #10 (redirect 9005): shares a target with synonym 9005 changed in the same windows: their effects can't be separated; a redirected search never shows a results page, so it has no search traffic to measure; check the landing page with change-impact-tracker instead

Dashboard warnings: NEXT_WINDOW_PARTIAL on 10 rule(s). A _PARTIAL window was cut to the data available; 'Days after' shows the length used.

1 rule(s) need a control file: run with --controls-needed.

**Summary:** 10 of 11 changes scored. One hurt, one helped, one is too early to call, and the rest can't be measured on search traffic.

**Next steps**
- **#1 boots boost (hurt):** conversion halved against the site, with a 95% range of −63% to −32%. Check it with `change-impact-tracker` and roll it back with `discovery-rule-cleanup`, or test it first with `discovery-experiment-setup`.
- **#2 trainers → sneakers (helped):** keep it.
- **#3 jacket (too little data, leaning worse):** 20 orders before and 10 after. Wait another month, or A/B test it.
- **#5 and #10 tiara:** the synonym and the redirect changed in the same weeks and can't be separated. Measure the redirect's landing page instead.
- **#6 kids tops:** fetch the category control and run the score again.
- **#7 blue sneakers size 10:** nobody searches it, so the rule does nothing. List it for `discovery-rule-audit`.

**Caveat:** this compares before with after against the site trend. It isn't an A/B test.
