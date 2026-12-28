# Example: a month of orders, six channels

The data is simulated, so the campaign names and numbers are made up.

**Prompt:** "Run multi-touch attribution for 10 November to 10 December. Is last touch being fair to email?"

**Reply:**

---

# Multi-touch attribution, 2026-11-10 to 2026-12-10

(The end date isn't included. Times are UTC.)

**$308,492 of $452,620 revenue (68%) came from orders with a click on at least one channel in the 7 days before.** Of those 4,591 orders, 2,387 (52%) had clicks on two or more channels.

- **Last touch gives too little credit to Email, SMS and Mobile push** compared with every multi-touch model: customers often click there, then on another channel, before they buy.
- **Last touch gives more credit to In-app message and Weblayer** than any multi-touch model does: it's often the final click after other channels.

## Revenue credited to each channel

Each column shares out the same $308,492 in a different way.

| Channel | Last touch | First touch | Linear | Position-based | Multi-touch compared with last touch |
|---|---:|---:|---:|---:|---|
| Email | $68,193 | $184,538 | $118,356 | $121,836 | Higher: +74% to +79% |
| Paid search | $64,916 | $46,948 | $62,644 | $59,684 | Similar: -8% to -4% |
| Weblayer | $108,085 | $16,657 | $55,766 | $58,684 | Lower: -48% to -46% |
| SMS | $23,813 | $25,318 | $31,059 | $28,186 | Higher: +18% to +30% |
| Mobile push | $12,162 | $25,030 | $21,414 | $20,287 | Higher: +67% to +76% |
| In-app message | $31,322 | $10,000 | $19,252 | $19,816 | Lower: -39% to -37% |
| **Total** | **$308,492** | **$308,492** | **$308,492** | **$308,492** | |

- **Last touch:** all to the last channel clicked before the order.
- **First touch:** all to the channel that comes first, going by the latest click on each. It shows where journeys tend to start.
- **Linear:** an equal share to every channel clicked.
- **Position-based:** 40% to the first channel, 40% to the last, and the rest split between those in the middle. With two channels, half each.

The last column compares linear and position-based with last touch.

## How often each channel helps

| Channel | Orders it was clicked before | Revenue from those orders | It was the first click | It was the last click |
|---|---:|---:|---:|---:|
| Email | 2,892 | $192,399 | 96% | 35% |
| Paid search | 1,393 | $94,718 | 50% | 69% |
| Weblayer | 1,606 | $108,085 | 15% | 100% |
| SMS | 882 | $58,380 | 43% | 41% |
| Mobile push | 509 | $33,485 | 75% | 36% |
| In-app message | 468 | $31,322 | 32% | 100% |

An order with several channels is counted once for each, so these rows add up to more than the total. The last two columns are shares of the revenue next to them. An order with one channel counts as both.

## How many channels before an order

| Channels clicked | Orders | Share of these orders | Revenue | Average order |
|---|---:|---:|---:|---:|
| 1 | 2,204 | 48% | $149,439 | $68 |
| 2 | 1,698 | 37% | $113,729 | $67 |
| 3 | 606 | 13% | $39,806 | $66 |
| 4 | 83 | 2% | $5,519 | $66 |

## Which channels work together, and in what order

| Channels clicked before the order | Orders | Revenue | Share of influenced revenue |
|---|---:|---:|---:|
| Email only | 892 | $60,332 | 20% |
| Email, then Weblayer | 605 | $40,467 | 13% |
| Paid search only | 557 | $38,662 | 13% |
| Email, then Paid search | 396 | $26,255 | 9% |
| Weblayer only | 256 | $16,657 | 5% |
| Email + Weblayer + Paid search (usually Email first, Weblayer last) | 233 | $15,968 | 5% |
| Email + SMS + Weblayer (usually Email first, Weblayer last) | 235 | $15,355 | 5% |
| SMS, then Weblayer | 187 | $13,664 | 4% |
| 10 other journeys | 1,230 | $81,131 | 26% |

With three or more channels, only the first and last are known. They're named when they were the same in more than half the orders.

## New and returning buyers

| Channel | Credit from new buyers | Credit from returning buyers | New buyers' share |
|---|---:|---:|---:|
| Email | $116,499 | $1,857 | 98% |
| Paid search | $61,124 | $1,520 | 98% |
| Weblayer | $51,881 | $3,885 | 93% |
| SMS | $30,153 | $906 | 97% |
| Mobile push | $20,896 | $518 | 98% |
| In-app message | $18,460 | $792 | 96% |
| **All orders, with or without a click** | **$432,889** | **$19,731** | **96%** |

Credit here is linear. A higher share than the bottom row means the channel is clicked more before first orders than usual. A new buyer has no earlier order on record, so if old orders have been deleted from the project, some returning buyers will look new.

## How soon after a click customers buy

| If a click counted for | Orders with a click before them | Share of all orders | Revenue |
|---|---:|---:|---:|
| 1 day | 2,083 | 31% | $139,997 |
| 3 days | 3,093 | 46% | $206,820 |
| **7 days (used here)** | 4,591 | 68% | $308,492 |
| 14 days | 5,163 | 76% | $346,513 |
| 30 days | 5,167 | 76% | $346,868 |

This counts from the latest click on any channel. A longer window always catches more orders, so a bigger number doesn't make it the right one. If the number is still climbing quickly after the window used here, customers may take longer to decide than the window allows.

## Campaigns: Email

| Campaign | Last touch | Linear |
|---|---:|---:|
| MTA test - Weekly newsletter | $23,755 | $40,942 |
| MTA test - Welcome email | $23,833 | $40,175 |
| MTA test - Browse reminder | $20,605 | $37,240 |

Each order's credit goes to the campaign behind the customer's most recent click on this channel.

## How to read this

- **These models share out credit. They don't prove a channel caused the sale.** Some of these customers would have bought anyway. To measure that, hold back a random group from the channel and compare.
- **Only clicks count,** and only the most recent click on each channel: three email clicks before one order count as one.
- **Window:** a click counts for 7 days on every channel.
- **Time decay,** which gives more credit to recent clicks, isn't in this report. It can be added, but takes about one more query for each channel.
- **Check:** all four models add up to the same $308,492.

## Next steps

1. **Don't judge email on last touch alone.** Every multi-touch model gives it 74% to 79% more credit, because it often comes before a weblayer or a paid search click.
2. **Read weblayers as closers.** They were the last click on every order they touched, and 85% of that revenue also had a click on another channel.
3. **Before moving budget, run a holdout.** Keep a random group out of one email programme for a few weeks and compare what each group spends.
