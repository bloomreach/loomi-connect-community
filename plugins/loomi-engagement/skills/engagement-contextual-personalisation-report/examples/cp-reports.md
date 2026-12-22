# Example contextual personalisation reports

The numbers below come from simulated CP tests with known answers (see the method), so they show what the report finds when the truth is known. IDs are placeholders.

## A CP test that is working

**Prompt:** "How is the contextual personalisation in our browse abandonment scenario doing? Is it worth keeping?"

The assistant reads the CP node in scenario `<scenario_id>` (Variant A is 10% off, Variant B free shipping; 80% CP and 20% comparison group, goal: click, "Optimized by Loomi" with all six categories ticked), agrees 12 queries with the user, leaves out the first two of eight weeks as the learning period, and runs the script.

## Contextual personalisation report: Browse abandonment: free shipping vs 10% off

**Keep contextual personalisation.** It does 12% better than sending everyone the best single variant (Variant A), and the difference is **statistically significant** (p = 0.01). Customers who got the AI's pick: 5.9% clicked. Customers who got Variant A, the best single variant: 5.3% clicked. We can be 95% confident the true gain is between 3% better and 21% better.

### Results

80% of customers got the AI's pick; the other 20% (the comparison group) got a variant at random. The comparison group shows how each variant does on its own, so it is the fair benchmark.

How to read the last four columns:
- **AI's pick against this:** how much better or worse the AI's customers did than this row's, in the data so far.
- **95% confidence range:** where the true difference almost certainly lies. It narrows as more data comes in. While it runs from worse to better, we can't yet say which is better.
- **Statistically significant?** Yes when the whole range is on one side (p below 0.05): the difference is very unlikely to be chance.
- **Chance the AI is better:** how likely the AI's pick is to truly beat this row. 50% is a coin toss; about 97.5% or more goes with significance.

| Customers who got | Customers | Clicked | AI's pick against this | 95% confidence range | Statistically significant? | Chance the AI is better |
|---|---|---|---|---|---|---|
| **The AI's pick** | 72,037 | 5.9% | - | - | - | - |
| Variant A (best single variant) | 8,960 | 5.3% | 12% better | 3% better to 21% better | Yes (p = 0.01) | over 99% |
| Variant B | 8,967 | 4.7% | 26% better | 16% better to 35% better | Yes (p < 0.001) | over 99% |
| A random variant (whole comparison group) | 17,927 | 5.0% | 18% better | 11% better to 26% better | Yes (p < 0.001) | over 99% |

Bloomreach's own advice is to judge the AI against the best single variant, not the average.

### Is the AI tailoring the variant to each customer?

**Yes, it is personalising.** The AI sends different variants to different customers: Variant A 66%, Variant B 34% overall. The mix has held steady over the last four weeks, so the AI has settled.

Share of the AI's picks that were Variant A, week by week: 57%, 64%, 65%, 64%, 66%, 67%, 68%, 69% (the first 2 weeks were the AI's learning period, left out of the results).

### What the AI's picks follow

The AI picks a variant from several kinds of customer data. For each kind we split customers into groups using matching data from the project (for example, number of past orders for purchase history) and checked whether the AI sends each group a different mix of variants. A big difference means the AI's picks follow that kind of data.

| Kind of data | How much the AI's picks differ by it | Clearest example | Does the comparison group agree? |
|---|---|---|---|
| Purchase history | A lot | Orders: 2-4 got Variant B 93% of the time (everyone: 34%) | Yes |
| Session activity | A little | Device: Mobile got Variant A 70% of the time (everyone: 66%) | - |
| Campaign response | No difference | - | - |
| Customer profile | No difference | - | - |
| Browsing behaviour | No difference | - | - |
| Time and preferences | No difference | - | - |

**A lot** means groups get very different mixes; **No difference** means every group gets about the same mix as everyone else.

**Purchase history**, group by group:
- Orders: 2-4 got Variant B 93% of the time (everyone: 34%)
- Orders: 0 got Variant A 91% of the time (everyone: 66%)
- Orders: 1 got Variant A 89% of the time (everyone: 66%)

**Combined (Orders and Device):** 0, Mobile got Variant A 94% of the time; 2-4, Mobile got Variant B 90% of the time; 2-4, Desktop got Variant B 96% of the time.

### Is the AI sending each group the right variant?

In the comparison group, customers in each group got a variant at random, so it shows which variant really works best for that group.

| Group | The AI mostly sends | What worked best in the comparison group | Statistically significant? | Is the AI right? |
|---|---|---|---|---|
| Orders: 0 | Variant A (91% of the time) | Variant A did 53% better than Variant B (could be 18% better to 88% better) | Yes | ✓ agrees |
| Orders: 1 | Variant A (89% of the time) | Variant A did 64% better than Variant B (could be 21% better to 106% better) | Yes | ✓ agrees |
| Orders: 2-4 | Variant B (93% of the time) | Variant B did 43% better than Variant A (could be 4% better to 82% better) | Yes | ✓ agrees |
| Orders: 5+ | Variant B (87% of the time) | Variant B did 63% better than Variant A (could be 7% better to 118% better) | Yes | ✓ agrees |

The comparison group is small, so these ranges are wide. Because 4 groups are checked at once, each one needs stronger evidence to count as significant (a stricter cut-off than p below 0.05), so one lucky group doesn't look like a pattern.

### Where the AI helps most

For each group: customers who got the AI's pick, compared with customers in the same group who got a random variant.

| Group | Customers who got the AI's pick | Against a random variant | Confidence range | Statistically significant? |
|---|---|---|---|---|
| Orders: 0 | 32,473 | 24% better | 9% better to 40% better | Yes |
| Orders: 1 | 18,196 | 2% worse | 20% worse to 16% better | No |
| Orders: 2-4 | 14,265 | 28% better | 10% better to 47% better | Yes |
| Orders: 5+ | 7,103 | 24% better | 1% worse to 48% better | No |

### How often the AI tries something new

To keep learning, the AI sometimes picks a variant at random (exploration). Those picks aren't marked separately, so this is an estimate from the groups where the AI is surest.

**Up to about 8% of decisions look like random exploration.** In the 6 groups where the AI is surest (by Orders and Device), 4.0% of its picks in the last two weeks went against its usual choice. A random pick sometimes lands on the usual choice too, so the true rate is a little higher than that share. It is an upper bound: some of those picks may be the AI still unsure. The share fell from 38% in the first week to 4% in the last.

This doesn't change the verdict: the results above already include the cost of exploring.

### Checks before deciding

- ✓ The AI's group and the comparison group are the sizes set up (80% / 20%)
- ✓ 89,964 customers in the period checked (Bloomreach suggests at least 10,000)
- ✓ The AI's learning period is left out (the first 2 weeks)

**Next step:** keep CP running. Repeat buyers really do respond better to free shipping, and the AI has learned that. There's no need to press Finish A/B test, which can't be undone.

## A CP test that is missing something

**Prompt:** "Our welcome series uses contextual personalisation. Why isn't it doing better than a plain split?"

Variant A is product picks, Variant B bestsellers.

## Contextual personalisation report: Welcome series: product picks vs bestsellers

**No clear winner yet.** Customers who got the AI's pick: 5.0% clicked. Customers who got Variant A, the best single variant: 5.3% clicked. So the AI's pick does 4% worse, but that is **not statistically significant** (p = 0.38): we can be 95% confident the true difference is somewhere between 13% worse and 5% better, so it could go either way. The chance the AI's pick is really better is 19%. There isn't enough data yet to tell, so keep it running.

### Results

80% of customers got the AI's pick; the other 20% (the comparison group) got a variant at random. The comparison group shows how each variant does on its own, so it is the fair benchmark.

How to read the last four columns:
- **AI's pick against this:** how much better or worse the AI's customers did than this row's, in the data so far.
- **95% confidence range:** where the true difference almost certainly lies. It narrows as more data comes in. While it runs from worse to better, we can't yet say which is better.
- **Statistically significant?** Yes when the whole range is on one side (p below 0.05): the difference is very unlikely to be chance.
- **Chance the AI is better:** how likely the AI's pick is to truly beat this row. 50% is a coin toss; about 97.5% or more goes with significance.

| Customers who got | Customers | Clicked | AI's pick against this | 95% confidence range | Statistically significant? | Chance the AI is better |
|---|---|---|---|---|---|---|
| **The AI's pick** | 72,037 | 5.0% | - | - | - | - |
| Variant A (best single variant) | 8,960 | 5.3% | 4% worse | 13% worse to 5% better | No (p = 0.38) | 19% |
| Variant B | 8,967 | 4.8% | 5% better | 5% worse to 15% better | No (p = 0.29) | 85% |
| A random variant (whole comparison group) | 17,927 | 5.0% | no different | 7% worse to 7% better | No (p = 0.92) | 54% |

Bloomreach's own advice is to judge the AI against the best single variant, not the average.

### Is the AI sending each group the right variant?

No kind of data shapes the AI's picks strongly enough to check group by group.

**Missed opportunity:** in the comparison group these customers do better with one variant, by a statistically significant margin, but the AI often sends them another:
- Country: DE. Variant A does 2.8 times as well as Variant B (likely 1.8 to 3.7 times), but the AI sends them Variant A only 57% of the time.

The AI may not use this data, or may not have learned it yet. If it matters, consider a Custom setup that includes it, or a separate rule for these customers.

**Next step:** German customers clearly prefer product picks, but the AI isn't picking up on it. Country falls under Customer profile: check that it's ticked. If it is, a Custom setup with country as a feature, or a separate branch for German customers, would reach them. Until then CP adds nothing over sending everyone product picks.
