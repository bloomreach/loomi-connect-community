# Loomi Connect — tools used by this skill (verified Oct 2026)

Loomi Connect only shows part of its ~190 tools directly. If a tool below isn't in your tool list, find it with
`search_tools("<name or task>")` and run it with `call_tool(name, arguments)`.

## Rate limits (per user)

| Bucket | Limit | Applies to |
|---|---|---|
| Bootstrap | **1 / sec** | `list_cloud_organizations`, `list_projects`, `list_workspaces` |
| Engagement | 3 / sec, 60 / min | everything project-scoped |
| Feedback | 1 / 10 sec | `submit_llm_feedback` |
| Writes | about **1 every 5 sec** per tool | `import_media_file`, `create_scenario`, `update_scenario_node` |

A 429 says how long to wait: wait that long and retry the call once. Serialize calls rather than firing them in parallel.

## Renamed tools (older skills use the left column — those calls fail)

| Old | Current |
|---|---|
| `list_aggregates` | `search_aggregates` (+ `search_running_aggregates`, `search_expressions`) |
| `list_recommendations` / `get_recommendation` | `search_recommendations` (pass `recommendation_id` for detail) |
| `list_voucher_pools` / `get_voucher_pool` | `search_voucher_pools` (pass `pool_id` for detail + `used_by`) |
| `list_catalogs` / `get_catalog` | `search_catalogs` (pass `catalog_id` for fields); v2 catalogs also `get_catalog_configuration` |
| `list_catalog_items` | `search_catalog_items` / `get_catalog_item` |

## Audit (read-only)

| Tool | Use |
|---|---|
| `list_cloud_organizations` → `list_projects(cloud_organization_id, url_slug)` | resolve project (1/sec). If more than one org or project matches, ask the user which to use; never guess |
| `get_mapping` | real names for first_name/email/…, main catalog id + column map, standard events, consent ids |
| `get_customer_property_schema` | all properties; prefer `used: true` |
| `get_event_schema` | events + properties (large — parse the saved file with Python) |
| `get_consent_settings` | `enabled`, categories (pick the email/newsletter one), `general_consent.email` |
| `list_project_variables` | `{{ project_variables.<reference> }}` candidates (company name, address, URLs) |
| `search_catalogs`, `search_catalog_items(query=<id>)` | confirm event product IDs match catalog `_id` |
| `list_customers`, `list_customer_events(event_types=[...])`, `get_customer_properties` | real data for render-check. Use the user's test profile, or `list_customers` with a query and `count` ≤ 5; never without a query |
| `search_voucher_pools` | pools with `available > 0` |
| `search_custom_rows`, `search_email_blocks`, `search_snippets` | client's existing headers/footers/blocks (optional reuse) |
| `search_scenarios` → `search_scenario_nodes(…, node_id, include_design=true)` | copy sender + `provider` from an existing email |
| `search_segmentations` | the audience for a campaign draft: segmentation ID and segment names |
| `search_integrations` | lists integrations, but the IDs are **not** accepted as email `provider.integration_id` (see below) |

## Write

| Tool | Notes |
|---|---|
| `import_media_file(project_id, source_url, name)` | public URL only; 2MB images; returns `data.variants.original.url` (brxcdn.com) and `.dimensions` (`"228x66"`) |
| `create_scenario(project_id, payload)` | always draft; `send-email-action` with `design.type: "beefree"` keeps the Visual Builder design |
| `update_scenario_node(project_id, scenario_id, node_id, patch)` | fix one node in place (shallow merge — send the whole `design` object) |
| `create_email_campaign` | `design.type: "raw"` only (no Visual Builder). Not used by this skill unless the user asks; add it to the step 6 write plan first |

This skill never calls `delete_*` tools. If a draft it created is wrong, fix it with `update_scenario_node` or tell the user.

## Verified gotchas

- **Provider:** `{"type": "global"}` (copied from existing nodes) means "project default email integration".
  The explicit form is `{"type": "integration", "integration_id": "<id>"}`, but `search_integrations` IDs are
  rejected ("Integration not found"). Copy the provider from an existing email in the project.
- **Preview:** `generate_email_campaign_preview_link(project_id, campaign_id, customer_id)` works on email
  campaigns only, and fails with "Email integration is not set" when the project has no default email
  integration. `event.*` data never renders in a preview.
- **Payload size:** `create_scenario` takes the payload inline, in one tool call. Payloads of 12KB and 28-30KB saved
  intact (2026-11 and 2026-12-03). Above the limit in `scripts/bee_emit.py` (`PUSH_LIMIT`) the plan blocks the push.
  `jinja_html` is required: an email node without it was rejected ("jinja_html: This field is required", 2026-12-03).
- **Visual Builder round-trip (verified):** a pushed email opened, saved and previewed in the Visual Builder with
  custom-HTML (Jinja loop), heading, text-with-token, button, image, social and spacer modules. Saving regenerates
  `jinja_html` from the BEE template.
- **What survives that save (sandbox, 2026-12-07):** template tags in text, in image links and alt text, and in button
  links written as plain strings (`descriptor.href` and `descriptor.button.href`) were all in the regenerated HTML. A
  button whose link was the `{name, target, type}` object lost its link, and an image module's source is a fixed URL,
  so a personalised image is emitted as a custom-HTML module. A later draft kept its row names (`metadata.name`),
  row order and every template tag through a save.
- **Consent:** when `general_consent.email` is false, a `consent_category` is required.
- **Silent settings:** settings left out of the email node are saved as Bloomreach's defaults, not the project's
  own: frequency policy `Default`, `transfer_user_identity: "disabled"`, click and open tracking-consent fallbacks off
  (read back 2026-12-03). The payload sets identity transfer to `first_click` and leaves the rest out; `verify`
  checks the identity transfer and reports the frequency policy.
- **A `now` trigger streams every customer** once the scenario starts. The payload puts a condition node on the
  chosen segmentation between the trigger and the email.
- **Finding a draft by name:** `search_scenarios` has no name search; list the scenarios and match the name.
- **Read-back for verify:** `search_scenarios(project_id, scenario_id, include_node_designs=true)`; without
  `include_node_designs` the email node has no `design` key.
- **Scenario connections:** trigger source `connector_index: 0`, destination 0; `last_node_id` = highest node id.
