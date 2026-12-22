# Method

What `scripts/cp_report.py` does, so the report can be checked or done by hand. Thresholds are in [rules.json](rules.json).

## The outcome

Per customer: reached the goal (1) or not (0). When variants have different values, a customer's outcome is the value of the variant they got if they reached the goal, so the outcome is value per customer. Only the ratio of values matters. For a group of cells, the mean is `sum(goals × value) / customers` and the variance `sum(goals × value²) / customers - mean²`.

## The verdict

In this order, the first that applies:

1. **Can't evaluate:** no comparison group, no `variant_type` on the events, or an optimal send time or dynamic wait between the CP node and the message.
2. **Fix before deciding:** the CP and comparison group sizes, or the variants inside the comparison group, are off the setup (chi-square, p below `split_alpha`); or the setup changed part-way.
3. **Too early:** fewer than `min_selections` (10,000) customers in the evaluated period, both groups together. That's Bloomreach's guidance.
4. **Too few goals to judge:** the best single variant has no goals, or fewer than `min_events` (10) goals, or customers without one, would be expected in the smaller side if both did equally well. The z-test isn't reliable there: one purchase against none can look like a big win. The same rule applies to every comparison in the report.
5. **Keep contextual personalisation:** CP beats the **best single variant** in the comparison group (two-sided z-test on the mean per customer, unpooled, at `alpha`). A gain below `min_worthwhile_lift` is called small.
6. **Switch to that variant:** the best single variant beats CP.
7. **No clear gain yet:** neither. If the likely range's top is below `meaningful_gain`, CP is unlikely to add much; otherwise there isn't enough data yet.

**Stopped or still sending?** A test entered as still sending is judged as stopped when it was finished in Bloomreach, or when `days_since_last_decision` is above `stopped_after_days` (7). The report then never advises waiting.

**Very high click rates.** When the goal is a click and more than `high_click_share` (30%) of a variant's customers clicked, the report warns that link previews or security scanners may be clicking. Weblayers are left out: nothing scans them.

**Why the best single variant, not the average?** Bloomreach recommends it: CP only earns its keep if it beats what the user would get by simply picking the winner. The best variant is chosen from the same data, so it is slightly flattered (the winner's curse); with two or three variants and a few thousand customers each, the effect is small.

The report also shows CP against **picking at random** (the whole comparison group), for context.

Each comparison shows: the lift; the 95% confidence range of the lift; **statistically significant** (Yes when p is below `alpha`, which is the same as the range sitting wholly on one side of zero); and the **chance the AI is better**, the normal-approximation probability that the true difference is above zero (Phi of z, as with a flat prior). It reaches 97.5% at the same point as two-sided significance at 0.05, so the two never disagree in direction. Within groups, significance uses the Bonferroni-adjusted cut-off, so the table says Yes or No without a p-value, which would mislead next to the stricter cut-off.

## Is it personalising?

Share of CP decisions per variant after the learning period:

- **Converged:** one variant at `converged_share` (90%) or more. A plain winner would do the same more simply.
- **Mostly one variant:** at `mostly_share` (75%) or more.
- **Personalising:** otherwise.

**Still shifting:** a variant's share moved more than `settled_shift` (5 points) between the two weeks before the last two and the last two.

## Who got what

For each stand-in, a table of bands by chosen variant within CP, and its **Cramer's V** (0 no link, 1 complete). A category's score is its strongest stand-in. Labels: strong from `strong_v` (0.4), moderate from `moderate_v` (0.2), slight from `slight_v` (0.1), otherwise none.

The clearest sign is the band whose mix differs most from the overall mix, weighted by its size: "Orders: 2+ got Variant B 93% (34% overall)".

**A link isn't proof.** A learning model can lock in on a variant for a group early by chance. In simulation with no real preferences, V reached about 0.3, which is why strong starts at 0.4 and each link is checked against the comparison group.

## Is the AI right?

For the bands of the `max_checked` (2) categories with a strong or moderate link: the variant the AI favours there (at least `favoured_share`, 60%, of the band), against the best other variant **in the comparison group within that band**. Customers landed in the comparison group at random, so within a band it is fair evidence of what those customers prefer.

Many bands are checked at once, so each uses `alpha / number of bands` (Bonferroni): ranges widen and one lucky band doesn't read as a pattern.

- **✓ agrees:** the favoured variant does clearly better.
- **~ leans the same way:** better, but not clearly.
- **? leans the other way:** worse, but not clearly.
- **✗ another variant does better:** clearly worse. Flagged under "Watch".
- **Mixed:** the AI doesn't favour one variant there; not tested.
- **Not enough data:** fewer than `min_band_customers` per variant in the band's comparison group, or too few goals to test.

A category is **backed** when at least one of its bands agrees and none disagrees.

**Missed:** across every band of every stand-in (Bonferroni over all of them), groups where the comparison group clearly prefers a variant that the AI sends them less than `missed_share` (75%) of the time. The cut-off sits above `favoured_share` because an AI that favours a variant for everyone can pass a group at 65% without treating it any differently. That points at data the AI doesn't have, a category that is unticked, or a preference it hasn't learned yet.

## Where the gain comes from

Per checked band: CP against the whole comparison group within that band, with the same Bonferroni widening. It shows where CP helps most and any band where it does worse.

## Exploration

Random picks aren't recorded separately, so the report estimates them. In **decisive** bands, where the AI sends one variant to at least `decisive_share` (90%) of the band, the rest of its decisions are exploration plus remaining uncertainty. The report pools the decisive bands over the last `exploration_weeks` (2) weeks and keeps the stand-in that gives the lowest share (the purest groups).

A random pick lands on the usual variant one time in k (k variants), so the exploration rate is about `minority share × k / (k - 1)`. It is an **upper bound**. In simulation with a true rate of 5%, it gave about 8%, falling week by week as the model settled.

Exploration doesn't change the verdict: CP's results already include its cost.

## Limits

- Customers who entered several times can appear under more than one variant; each is counted in each variant they got.
- Bands use history up to the test's start, but customer properties (country) are today's values.
- Everything within bands rests on the comparison group, usually 20% of traffic. Treat it as a guide.
- The method was tested on simulated CP tests with known answers (`tests/engagement/cp_simulation.py` in the repository), not on Loomi's own model.
