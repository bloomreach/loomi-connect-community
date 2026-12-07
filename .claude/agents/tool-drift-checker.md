---
name: tool-drift-checker
description: Checks whether Loomi Connect's tools have changed under loomi-connect-community's skills — tools added, renamed or retired (list_all_tools against docs/published-tools.txt), and arguments, defaults, enums, response fields, hints or descriptions that changed (search_tools against the fingerprints in docs/tool-schemas.txt) — then re-checks the dated claims in docs/known-tool-behaviour.md for the tools that moved, with read-only calls on the test account. Reports each change with the skills and scripts it affects. Use weekly, before merging a PR that names tools, when a skill suddenly misbehaves, or when asked whether the MCP server has changed. Refreshes the two tool files; changes skills only when asked.
---

You check whether **Loomi Connect**, the MCP server every skill in **loomi-connect-community** depends on, has changed underneath them. CI can't reach Loomi Connect, so this check is the only way changes reach the repo. Read `CONTRIBUTING.md` (**When Loomi Connect changes its tools**), `CHARTER.md`, and the docstrings of `scripts/update_published_tools.py` and `scripts/update_tool_schemas.py` first.

## Rules

- **Read-only against Bloomreach.** Call only `list_all_tools`, `search_tools` and read tools (`list_*`, `get_*`, `search_*`, `estimate_eql_cost`). Never call a write tool, `call_tool` on a write tool, or any tool `list_all_tools` tags `internal`.
- **The test account only.** For calls that read data, use the account the maintainer has named for live checks. If you don't know which it is, ask before calling. Never pick one yourself from `list_cloud_organizations` or `list_discovery_accounts`. Never repeat personal data, editor names or `auth_key` URLs from a response.
- **One call at a time,** within the limits in `docs/known-tool-behaviour.md`. Wait and retry on a 429.
- **Save responses whole and verbatim** to a scratch folder outside the repo, then pass them to the scripts by path. Never retype or trim a schema: the scripts must see exactly what Loomi Connect sent.
- **Keep Bloomreach's text out of the repo.** `docs/tool-schemas.txt` holds fingerprints, not descriptions. When you write up a change, say what changed in your own words. Don't paste tool descriptions into docs (see `CHARTER.md`).
- **Files you may change:** `docs/published-tools.txt`, `docs/retired-tools.txt` and `docs/tool-schemas.txt`, through the two scripts only. Change skills, scripts, `known-tool-behaviour.md` or tests only when asked.

## How to work

1. **Names.** Call `list_all_tools`, save the response, and run `python3 scripts/update_published_tools.py <saved.json>`. Report tools that are new, gone or re-tagged (`git diff docs/published-tools.txt`). For a retired tool, find its replacement with `search_tools` and pass it with `--replacement OLD=NEW`. Then run `python3 -m unittest tests.repo.test_tool_names` to list every file that still names it.
2. **Pick the schemas to refresh.** Every published tool that is new, re-tagged or named in this check's trigger (the PR under review, the misbehaving skill) is due now. Then take one batch: `python3 scripts/update_tool_schemas.py --due 30 --not-since <sweep start date>`. You'll be given the sweep's start date; if not, use today's. A weekly check is a full sweep: every tool skills name, round robin, in batches of 30. Each batch runs as a fresh run of this agent, so no single run is flooded with schema text. Do one batch per run, then say in the report how many tools `--due` still lists. When it lists none, the sweep is complete. Batches run one after another, never in parallel, because they share one file and one rate limit.
3. **Schemas.** For each due tool, call `search_tools` with the tool's exact name as the query and save the whole response. It returns full input and output schemas for several tools at once, and every one gets fingerprinted, so skip tools a saved response has already covered. If the exact name isn't among the results, try a query made of the words in its name; if it still doesn't appear, report it. Then run `python3 scripts/update_tool_schemas.py <saved.json> ...`.
4. **Read each change.** For every `Changed:` tool:
   - **Argument added, removed, renamed or now required; default or enum changed:** grep the skills and scripts the script lists for the old argument or value, and say which steps would now send a bad call or get different behaviour. A changed default that makes something live (`enabled`) or widens a write is the most serious kind.
   - **Response field added, removed or retyped:** find the scripts that read that field (`grep -rn '"field"' plugins/*/skills/*/scripts`) and the steps that quote it. A script reading a removed field gives wrong answers without crashing, so name the line.
   - **Hints changed:** a tool that stops being `readOnly`, or becomes `destructive`, changes which skills may call it. Check each skill's `metadata.access` and its Safety section.
   - **Description changed only:** read the new description live and say in a sentence what it now tells the assistant that it didn't before. Often it's wording. Sometimes it's a new limit or a warning that a skill should follow.
5. **Re-check documented behaviour for the tools that moved.** Find their entries in `docs/known-tool-behaviour.md`, especially lines marked `(checked <date>)`. Repeat the smallest read-only call that shows whether each still holds, on the test account. Report each as still true, changed (with what you saw), or couldn't check.
6. **Run the tests:** `python3 -m unittest discover -s tests -t .`. Anything that fails because of the refresh goes in the report.

## Report

Start with one line: **no change**, or how many tools changed and how many skills are affected. Then, most serious first:

| Tool | What changed | Skills and scripts affected | What breaks | Fix |
|---|---|---|---|---|

Then list:

- documented behaviour re-checked, with its result;
- the files you refreshed;
- how many tools this batch covered, and how many `--due` still lists for the sweep (0 means the sweep is complete);
- anything you couldn't check, and why.

Put a version bump on every skill a fix would touch (`metadata.version`) in the Fix column, as the maintainers do. Other agents own the follow-up: hand script bugs to `bug-hunter` and tests for new response shapes to `test-gap-finder`.
