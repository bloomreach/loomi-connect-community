# Loomi Connect feedback

Turns a Loomi Connect tool problem into a clear, privacy-safe report and sends it to the Loomi Connect team with `submit_llm_feedback`, after you confirm. The problem can be one you just hit (a tool that errored, returned wrong or missing data, disagreed with its description, or a capability that doesn't exist), or one of the items marked **(bug?)** in [docs/known-tool-behaviour.md](../../../../docs/known-tool-behaviour.md), which the skill lists for you to pick from.

This is the [charter](../../../../CHARTER.md)'s route for missing capabilities: when a skill needs data or an action Loomi Connect doesn't offer, the answer is to ask the Loomi Connect team to add it, not to reach Bloomreach another way.

| | |
|---|---|
| **Products** | Discovery, Engagement |
| **Access** | **Writes**: sends one feedback report to the Loomi Connect team (`submit_llm_feedback`) per confirmation. Nothing in Bloomreach changes. Never sends the (bug?) list in one go, never resends without a new yes, and never calls any other write tool or internal tools such as `get_llm_feedback_report` |
| **Loomi Connect tools** | `submit_llm_feedback` (write); `search_tools` only to check a tool's name or description |
| **Other requirements** | Python 3 for `scripts/tool_feedback_report.py` (standard library only). The (bug?) list needs this repository's `docs/known-tool-behaviour.md` (a local copy works) |
| **Tested with** | Claude Code: the payload follows `submit_llm_feedback`'s schema and description (fields, `gap_type` values, length limits, rate limit). The script was tested on synthetic data and on the repository's known-behaviour file. **No report was sent while building the skill.** Not yet tested in an OpenAI client |
| **Maintainer** | @bloomreach |

## Example prompts

- "`get_discovery_performance_table(entity="category")` just returned 0 rows with the lowest_converting preset. Report it to the Loomi Connect team."
- "Which of the known (bug?) items haven't we reported yet? Let me pick one to send."
- "There's no tool to read frequency caps per campaign. Ask Loomi Connect to add one."

See [examples/zero-rows-preset.md](examples/zero-rows-preset.md) for illustrative output.

## How it works

1. **Pick one problem:** from this session, or from `tool_feedback_report.py list-known`, which lists the (bug?) items with their section, the tools they name and a link to the line.
2. **Write the report file:** tool, one-line summary, gap type, completion estimate, expected versus actual, the arguments as sent, and optionally a short response excerpt and a suggestion ([references/feedback-fields.md](references/feedback-fields.md)).
3. **Build and lint:** `tool_feedback_report.py build` normalises every string (NFKC, invisible characters removed), keeps only allow-listed argument values (numbers, dates and enum-like settings) and replaces the rest with placeholders such as `<accountid>`, redacts the free text and the quoted known-behaviour line, and writes the feedback text (with the environment and the known-behaviour link; `client` and `model` are never sent, the tool detects them). It then lints the final strings exactly as they'll be sent. **Hard leaks block** the report: emails, URLs and hosts, secrets, tokens and cookies, IDs, IP addresses, card numbers, IBANs, phone numbers and the session's private names (organisation, project, account, catalog and site names, and any you flag). So does a field over the tool's length limit, an unpublished tool name, or a report already sent. **Soft ones warn**: possible names (capitalised word pairs anywhere, capitalised words in quotes), tokens with several `_` or `-` parts that may be a domain key, unusual enum values in the arguments, money amounts and business figures, shown masked in the confirmation.
4. **Confirm and send:** shows you every field exactly as it will be sent (`payload_preview`: gap type, completion estimate, the whole feedback and the whole "what I tried"), with every warning, and waits for a yes, then sends it once. Redaction is best effort; your read is the real check.
5. **Read the response:** `tool_feedback_report.py verify` reports `accepted` (with an ID if one comes back), `rejected` (nothing recorded) or `unknown` (may have been recorded; not resent). Loomi Connect has no tool to read a sent report back, so this is the tool's response only.

## Notes and limitations

- **No read-back.** `submit_llm_feedback` is the only feedback tool skills may use. Reading past reports (`get_llm_feedback_report`) is internal, so a duplicate can't be found once sent. The skill keeps a local sent log (`--sent-log`) so it won't send the same report twice.
- **Rate limit.** `min_seconds_between_reports` and `max_reports_per_hour` in [references/rules.json](references/rules.json), from the tool's description.
- **Privacy is best effort.** The script can't recognise every name, ID or business figure. A customer, brand or site name is caught for certain only if it's in the private terms file, which always lists the session's organisation, project, account, catalog and site names (or says none were used). Capitalised word pairs, money and business figures only warn. Read every field before you say yes.
- **Keep the repo doc in step.** When you add a new quirk, or the Loomi Connect team confirms a fix, update [docs/known-tool-behaviour.md](../../../../docs/known-tool-behaviour.md) by pull request: add the quirk, or remove the **(bug?)** mark or the item once it's fixed.
- **Plan file.** The plan uses the shared plan-file shape (docs/skill-authoring.md) with `environment` and no account or project, because a report isn't tied to one. Its `undo` is empty: a sent report can't be withdrawn.
