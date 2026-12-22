# How the result is worked out

`scripts/ab_report.py` does all of this. Read it when you can't run the script, or when the user asks how a figure was reached. Thresholds are in [rules.json](rules.json), with a note on each.

## The order of decisions

The primary metric is one of `conversion` (bought), `click`, `revenue` (per customer) or `goal`, a form's action such as signing up, labelled by `goal_label`.

The first one that applies wins. Before any of them: if AI chose the variants (`ai-chosen`), it's **Not an A/B test** and nothing is compared.

1. **Fix before deciding:** two variants have identical content; a variant has no customers or no primary figure; the tracked variants don't match the definition; the split is off plan (chi-square p below `split_alpha`); a variant's share of traffic moved by more than `shift_share` between the first and last period, beyond chance; an automatic winner test's traffic wasn't checked; or more than `mixed_block_share` of customers were in several variants.
2. **Not finished:**
   - *Ongoing test* under `min_days` or before its planned end: **Keep running**. If every variant is already worse than the control at `harm_alpha` after `min_days_harm`: **Stop early: likely harm**.
   - *One-off send* with the attribution window still open: **Wait**. The 14-day rule doesn't apply to a single send.
3. **Keep the control:** it's significantly better than every variant.
4. A variant is significantly better than the control (or, with no control, than the lowest variant):
   - its lift more than halved between the first and last period: **Keep running**;
   - it's significantly worse on revenue per customer, conversion, unsubscribes or complaints: **Don't roll out yet**;
   - another leading variant can't be separated from it: **No single winner**;
   - otherwise: **Call the winner**.
5. **Nothing significant:** **Inconclusive**, unless an ongoing test can reach its sample within `max_wait_days`: **Keep running**.

## How big, and how sure

A significant result can still mislead in three ways. The report says so without changing the decision:

- **Real but small:** a winner's lift is under `min_worthwhile_lift`. Big sends make tiny lifts significant, so ask whether it's worth the change.
- **Only just passed:** the p-value is above `alpha` times `fragile_p_ratio`. A winner picked because it passed the bar is, on average, luckier than its true effect, so it usually does worse after rollout (the winner's curse). Plan on the cautious end of the range.
- **Safe to switch:** when nothing wins, a variant whose likely range never drops below `-not_worse_margin` is at most that much worse. That answers "can I switch to the cheaper or simpler one?". With too little data, the range is too wide to say.

**Bounces** are compared too. A variant that bounces significantly more points to deliverability (sender, links, spam triggers), not content, and gets a warning.

**Other steps that moved.** When nothing wins on the agreed metric but another step (clicks, a goal, average order; not opens) differs significantly, the headline says so in one sentence, and that it doesn't make a winner. Picking whichever metric came out best after the fact turns chance into a win.

**Figures that may not be what they seem.** The report warns when:

- a variant has fewer than `min_buyers_money` buyers: average order and revenue per customer are shown, with a note not to quote the difference, and average order isn't tested;
- more than `high_click_share` of a variant's customers clicked: link previews and security scanners can register clicks, which happened on an SMS test;
- buyers average more than `orders_per_buyer_warn` orders in the window: one order may write a purchase event at each status change;
- a test entered as `ongoing` comes with `days_since_last_send`. Above `stopped_after_days`, and with the attribution window passed, it is judged as a finished send; this one does change the decision. Below that it stays ongoing, with a note to check whether it has stopped.

After rolling out a winner, keep a 5 to 10% holdout on the old version for a few weeks to confirm the gain lasts.

## Significance

- **Rates** (conversion, click): two-proportion z-test with the pooled rate, two-sided. The range uses the unpooled standard error.
- **Several variants:** the 5% level is divided by the number of comparisons. That's each variant against the control, or every pair when there's no control.
- **Checked repeatedly with no planned end:** the level drops to 1%.
- **Too few conversions** (under `min_events` expected in a variant): not tested.

**Only the p-value decides.** The chance a variant is better is there to explain the result. A 95% chance is an easier bar than 95% significance, so never use it to call a winner.

## Which test for what

| Question | Test | Shown |
|---|---|---|
| Is the conversion or click rate really different? | Two-proportion z-test | "Statistically significant: yes or no" |
| Is revenue per customer really different? | z-test on the mean | Same |
| Was traffic split as planned, and did it stay that way? | Chi-square | Only when it fails, or with `--details` |

For two variants, a chi-square test on the conversion counts gives exactly the same p-value as the two-proportion z-test. The z-test also gives a range for the lift, which is what people act on.

The default report leaves out p-values. It shows the lift, its likely range, the chance it's better and a yes or no on significance.

## Why a variant won

The report compares the leader with the control (or the runner-up) at each step: opens, clicks among those who opened, purchases, and average order value. The 5% level is divided by the number of steps. The first step that moved points to the cause:

| First step that moved | Points to |
|---|---|
| Opens | Subject line, sender, preheader or send time |
| Clicks | Offer, wording, images, layout or button |
| Purchases, with opens and clicks level | The offer, or what happens after the click |
| Average order value | Discount size, minimum spend, products shown |

**Average order** is tested with the number of **buyers** as the sample size, not orders: its variance is `revenue_sq` / orders - (revenue / orders)², divided by buyers. One order can write several purchase events, and counting each as separate evidence called a false difference about 26% of the time at three events per order, against 5% when divided by buyers (simulated, 200 buyers per variant). It makes the test slightly cautious when customers really do order twice. If the number of events varies a lot between orders, false differences can still run a little above 5%, so filter on one status first.

This is evidence, not proof. Opens are inflated by mail privacy features, customers can buy without clicking, and if several things changed the test can't separate them.

## Expected gain and loss

With difference d, standard error s and z = d / s:

- chance it's better = Φ(z)
- expected lift if it's better = d + s × φ(z) / Φ(z)
- expected loss if it's worse = d - s × φ(z) / (1 - Φ(z))

Both are divided by the baseline to give a percentage. Bloomreach's A/B testing guide recommends deciding on these three numbers. They're close to its Bayesian calculator for samples of this size, not identical.

## Revenue

Revenue per customer is revenue divided by customers reached, so people who didn't buy count as 0.

- Order variance = `revenue_sq` / orders - (revenue / orders)². Without `revenue_sq`, the standard deviation is assumed equal to the mean (`default_order_cv`).
- With k orders per buyer, average order m and order variance v, the average squared spend per buyer is k × v + m² × (k² + k - 1).
- Variance per customer = (buyers / customers) × that - (revenue per customer)².

**Limit:** this assumes repeat orders are spread evenly between buyers. When a few customers place many orders, it understates the spread and makes revenue look more certain than it is: by about a third of the variance in a simulation where 10% of buyers placed six orders. Treat a narrow revenue win with caution when orders per buyer is well above 1.

**Revenue impact** = (variant's revenue per customer - baseline's) × customers reached by the variant, as in Bloomreach's evaluation guide. The range comes from the same test.

Conversion and revenue can disagree. Bloomreach's guide prefers revenue per customer for business impact, but it needs many more customers to reach significance. So conversion stays the default primary metric, and a significant drop in revenue blocks a winner.

## Sample size

Customers per variant to find a relative lift L on a baseline rate p, with q = p × (1 + L):

n = (z for significance + z for power)² × (p(1 - p) + q(1 - q)) / (q - p)²

At 3%, finding a 10% lift takes about 53,000 customers per variant. The lift sized for is `min_lift`, never the lift observed: sizing for the observed lift makes every lucky start look nearly proven.

## Sources

How other tools present results, read on 2026-12-17: Klaviyo leads with the winner, win probability and lift; Optimizely shows visitors, metric value, improvement, confidence interval and significance per variation; VWO (now Wingify) shows improvement, probability to beat the baseline and potential loss; Braze uses chi-square tests to pick a winner and a z-test for its confidence figure. The default report uses what they have in common.

Bloomreach Engagement documentation, "A/B test basic evaluation" and "A/B testing", read on 2026-12-17: the metrics, the 95% level, excluding customers in several variants, the revenue formula, random choice on a tie, comparing winning variants with each other, and not changing shares mid-test. The thresholds marked "our choice" in rules.json are not from Bloomreach.
