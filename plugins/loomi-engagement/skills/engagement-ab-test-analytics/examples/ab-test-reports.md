# Examples: a clear winner, and a test that can't be trusted

Illustrative only: the names and numbers are made up. The reports come from running `scripts/ab_report.py` on invented counts. The assistant added the "Most likely reason", "Next step" and closing lines.

## 1. A clear winner

**Prompt:** "Which button won in our sign-up reminder test, and why? We send it to about 60,000 people a month."

```
## A/B test results: Sign-up reminder: button wording

**Winner: Claim your 10% off.** 3.4% bought, against 2.8% for Join now, a 21% improvement. The difference is statistically significant.

| | Join now | Claim your 10% off (winner) |
|---|---|---|
| Customers | 30,410 | 30,295 |
| Opened | 39.0% | 38.9% |
| Clicked | 4.9% | 6.5% |
| **Bought** | **2.8%** | **3.4%** |
| Average order | $75.00 | $74.00 |
| Revenue per customer | $2.23 | $2.67 |
| Total revenue | $67,725 | $80,956 |
| Unsubscribed | 0.27% | 0.26% |
| Spam complaints | 0.05% | 0.04% |

### Is the difference real?

| Bought | Lift | Likely range | Chance it's better | Statistically significant? |
|---|---|---|---|---|
| Claim your 10% off vs Join now | +21% | +12% to +31% | over 99% | Yes |

### Why did it win?

- **Better than Join now on:** clicked, of those who opened (16.6% against 12.6%) and bought (3.4% against 2.8%).
- **No clear difference on:** opened and average order.
- **What that points to:** the content itself: offer, wording, images, layout or button.
- **What was different:** button text: "Join now" became "Claim your 10% off".
- **Most likely reason:** the new button names the reward. It's the only thing that changed, and the gain starts exactly where the button is: at the click.

### What is it worth?

- **Claim your 10% off:** +$26,712 (likely +$10,478 to +$42,945) revenue for every 60,000 customers, compared with Join now.

### Can you trust this test?

**Yes.** Customers were split as planned and only 0.9% were in more than one variant (left out).

**Next step:** roll out "Claim your 10% off", and keep 5% on "Join now" for three weeks to confirm the gain lasts.

*Purchases within 7 days of delivery. Sent 4 March.*
```

## 2. Figures that can't be trusted

**Prompt:** "Who won the spring newsletter subject line test?"

```
## A/B test results: Spring newsletter: subject line

**Fix before deciding.** No variant has won: these figures can't be compared fairly.

| | Question | Offer | Short subject |
|---|---|---|---|
| Customers | 8,400 | 8,150 | 2,900 |
| Opened | 37.0% | 37.5% | 36.2% |
| Clicked | 2.6% | 2.9% | 2.4% |
| **Bought** | **1.1%** | **1.3%** | **1.0%** |

### Can you trust this test?

**No.** Fix these first:

1. **Unexpected version.** Short subject was sent but isn't in the test's current setup.
2. **Mixed customers.** 38% were in more than one variant. They're left out, so the rest may not represent the audience.

**Next step:** check whether "Short subject" was removed after the first send, and whether the campaign went out more than once. Then rerun it as a single send with two versions.

*Purchases within 7 days of first delivery. Sent 2 to 9 March.*
```
