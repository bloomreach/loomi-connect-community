# Data categories and their stand-ins

With "Optimized by Loomi", the AI draws on six data categories, each of which can be unticked. The report works from counts rather than the model, so it measures each ticked category with **stand-ins**: simple measures from the project that cover the same ground. A stand-in that lines up with the AI's choices suggests the category matters; it doesn't prove the model uses that exact measure.

| Category on screen | Setup switch (our reading) | Stand-ins and bands |
|---|---|---|
| Browsing behaviour | `browsing_history` | Product views in the last 30 days: none, 1-5, 6+ |
| Campaign response | `campaign_history` | Campaign response in the last 90 days: never opened, opened, clicked |
| Purchase history | `purchase_history` | Orders: 0, 1, 2+ (or 2-4 and 5+ on bigger tests); days since last purchase: never, under 90, 90+ |
| Time and preferences | `browsing_timing_preferences`, `campaign_timing_preferences` | Hour of the decision: night, morning, afternoon, evening |
| Session activity | `last_session_behavior` | Weblayers: device from the show event. Messages: not measurable (see below) |
| Customer profile | `other` | Country, or another stable customer property such as a customer type |

**The switch-to-category mapping is our reading** of the setup fields and the app; Bloomreach hasn't documented it. If the setup's switches and the screen disagree, go by the screen.

## Band filters

Put each inside `customers matching`, with history counted up to the test's start:

| Band | Filter |
|---|---|
| Orders 0 | `not exists[event purchase until <start>]` |
| Orders 1 | `count[event purchase until <start>] = 1` |
| Orders 2+ | `count[event purchase until <start>] >= 2` |
| Bought in the 90 days before the start | `exists[event purchase since <start minus 90 days> until <start>]` |
| Clicked a campaign in the 90 days before | `exists[event campaign where .status = "clicked" since <start minus 90 days> until <start>]` |
| Opened but didn't click | the opened filter `and not` the clicked filter |
| Product views 6+ in the 30 days before | `count[event view_item since <start minus 30 days> until <start>] >= 6` |

Event names differ between projects (`view_item`, `view_product`): check with `get_event_schema` first. Country and hour are breakdowns, not filters (see [queries.md](queries.md)).

## Caveats

- **Customer properties are today's values.** Prefer event history counted up to the start, event-time values (the hour of the decision, the weblayer show event) and properties that rarely change, such as country.
- **Device from email opens is biased**: it covers only customers who opened. Don't use it.
- **Related stand-ins back each other up.** Order count and days since last purchase both measure purchase history, which is why the report ranks categories by their strongest stand-in, not single measures.
- **A strong link can be chance.** In simulation, a model with no real preferences to find still locked in on one variant for some groups early, giving a Cramer's V up to about 0.3. That's why the report checks each link against the comparison group before calling it backed.

## Custom setups

With Custom features (named segmentations, properties, aggregates, predictions), use those features as the stand-ins: they are the model's own inputs. For a segmentation, one band per segment; for a property or prediction, a few bands of similar size.
