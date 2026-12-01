# Example: sold-out products in recommendations, and none in the cart email

Illustrative only: the project, engine, scenario IDs and all numbers are made up.

**Session 1 (3 November).** "Our recommendations keep showing sold-out products and the abandoned cart email doesn't have any. Sort it out."

The audit stage finds four engines. Two are near-duplicates ("Bestsellers" and "Bestsellers copy"), one has no catalog filter, so it recommends out-of-stock items, and the abandoned cart flow's email has no recommendations (an Opportunity).

```
- F1 (open, high): recommendation engine 6a3c00000000000000000041 no filter or fallback; used in 3 active placements. Next: none (engine settings)
- F2 (open, medium): recommendation engine 6a3c00000000000000000043 near-duplicate of 6a3c00000000000000000042. Next: none (engine settings)
- F3 (chosen, high): scenario 6a3c00000000000000000051 abandoned cart email with no recommendations. Next: engagement-jinja-writer
```

The user adds an in-stock filter to F1 and archives F2 in the Engagement UI (C1, update `recommendation engine 6a3c00000000000000000041`; C2, archive `recommendation engine 6a3c00000000000000000043`). The parity stage compares 400 sampled products: 6.5% are in stock in Engagement but out of stock on the site, with 3,900.00 USD of revenue at stake. `engagement-catalog-fixer` corrects 26 items in two batches after two yeses; `verify` shows all 26 in place (C3 to C28). The feed team gets the list.

`engagement-jinja-writer` writes a four-product block on engine `6a3c00000000000000000042` with a bestsellers fallback, and the user pastes it into the email's Visual Builder design. `scenario-qa`: GO. It's live on 4 November (C29).

```
**Next:** recheck with recommendation-model-audit, not before 2026-11-18.
```

**Session 2 (19 November).** F1 and F2 are gone; the catalog fixes held through two imports: **resolved**.

**Session 3 (3 December).** `change-impact-tracker`, as a change to an existing campaign: the cart email's click rate rose from 4.1% to 5.6% in the 28 days after, against the project's other emails, whose click rate held at 3.0% (estimated effect +1.3 points, range +0.6 to +2.0): **worked**.
