# Playbook: recommendations tune-up

Takes one Bloomreach Engagement project from "our recommendations look wrong, or aren't there" to "the engines and catalog are fixed, one important placement shows recommendations, and here is what it earned", by running existing skills in order: audit every recommendation engine and placement, compare the catalog the engines recommend from with the Discovery catalog, correct the wrong items in the Engagement catalog, write the recommendations block for one flow email or weblayer, QA it, and once it's live, audit again and measure the placement. A hand-off file in your working folder carries the findings, the changes and the dates between stages, so you can pick up in a later session.

| | |
|---|---|
| **Products** | Engagement; Discovery for the catalog comparison |
| **Access** | **Writes**, through its stage skills only: `engagement-catalog-fixer` corrects Engagement catalog items batch by batch, each batch only after its own explicit "yes", with a full-item undo. It never deletes items. Engine settings, pasting the recommendations block and switching a flow or weblayer on are yours in the Engagement UI, and the run records them |
| **Loomi Connect tools** | Those of its stage skills. Writes: `upsert_catalog_item`, and `import_catalog_items` for a v2 catalog when the fixer's option is on |
| **Other requirements** | The `loomi-engagement` and `loomi-platform` plugins. Python 3 for `scripts/handoff.py` (standard library only); the hand-off file can also be kept by hand |
| **Tested with** | Claude Code: definitions and script tests. Not yet run end to end |
| **Maintainer** | @bloomreach |

## Example prompts

- "Our recommendations keep showing sold-out products and some flows don't have any. Sort it out."
- "Tune up our recommendation engines and add recommendations to the abandoned cart email."
- "Carry on with the recommendations tune-up run." (with its hand-off file)

## How it works

| Stage | Skill | When |
|---|---|---|
| audit | `recommendation-model-audit` | now |
| parity | `catalog-parity-check` | now (skipped without Discovery) |
| fix-catalog | `engagement-catalog-fixer` | now, after confirmations (skipped when the catalogs agree) |
| placement | `engagement-jinja-writer` | now; you paste the block in the Engagement UI |
| qa-flow | `scenario-qa` | when the block is in a flow email |
| qa-weblayer | `engagement-weblayer-qa` | when the block is in a weblayer |
| recheck | `recommendation-model-audit` | `recheck_after_days` after the last change |
| impact | `change-impact-tracker` | `measure_after_days` after a flow email's block went live (skipped for a weblayer) |

`scripts/handoff.py` keeps the hand-off file (the format is in [docs/hand-off-format.md](../../../../docs/hand-off-format.md)): it checks the findings from the audit and parity stages, reads the catalog fixer's plan and verify files into the change log, records the engine and placement changes you made in the Engagement UI, and prints what's next and when. See [examples/stale-cart-recommendations.md](examples/stale-cart-recommendations.md).

## How it differs from nearby playbooks

- [playbook-catalog-truth](../playbook-catalog-truth/) makes search, recommendations and email agree on product data across the whole catalog. This playbook starts from the **recommendation engines** and their placements, fixes only the catalog checks that affect them, and adds recommendations where they're missing.
- [playbook-onsite-test](../playbook-onsite-test/) A/B tests a weblayer. Use it to test a recommendations block on a page rather than measure it before and after.

## Notes and limitations

- No skill writes recommendation engines, emails or weblayers: engine settings and the block are yours to change in the Engagement UI.
- Catalog fixes are overwritten by the next import unless the feed changes too; the feed team gets the list at the fix stage, and the recheck shows whether the fixes held.
- One placement per run, so the impact stage can say which change it measured. It measures a flow email's delivered and clicked against the project's other emails, before and after, not a test. `change-impact-tracker` has no weblayer change type: test a weblayer block with [playbook-onsite-test](../playbook-onsite-test/).
- The audit can't see engines called from the website through the API: an engine found in no active placement is "not found in active placements", not unused.
