#!/usr/bin/env python3
"""Score every recent Bloomreach Discovery rule change (ranking rules, synonyms, redirects) against the site-wide
trend, from saved Loomi Connect responses.

Inputs (saved tool results, by path):
  --rules FILE      a list_discovery_rule_impact response (repeat for each page)
  --control FILE    a get_discovery_performance response (tab "search" or "category") whose windows match a rule's
                    windows: start_date..end_date = the rule's next window, compare_start_date..compare_end_date =
                    its previous window (repeat for each one; --controls-needed lists them)

For each rule it reports the change in conversion, revenue per visit and visits, each divided by the same change
site-wide over the same windows (a difference-in-differences ratio), a 95% range on the conversion effect, and the
revenue difference per 30 days. Then a verdict:
  hurt / helped                      the conversion effect's 95% range is all below / above zero
  no clear effect                    enough data, range spans zero
  too little data (leaning ...)      under the order or visit floor in either window
  looks redirected                   visits but every one bounced and nothing was viewed: the query redirects,
                                     so search metrics can't show the rule's effect
  can't measure                      no traffic, too few days after the change, or the dashboard says not measurable
  needs control                      no matching --control file
Rules that share a query or category with another rule changed in the same windows are flagged: their effects
can't be separated.

Usage:
  python3 change_scorecard.py --rules impact.json --controls-needed
  python3 change_scorecard.py --rules impact.json --control search_w1.json --control search_w2.json [--json] [--out FILE]

Thresholds come from ../references/rules.json. Standard library only; no network access.
"""
import argparse
import json
import math
import re
import sys
from pathlib import Path

RULES_PATH = Path(__file__).resolve().parent.parent / "references" / "rules.json"
ORDER = ["hurt", "helped", "too little data", "no clear effect", "looks redirected", "needs control", "can't measure"]


def fail(msg):
    print(f"change_scorecard: {msg}", file=sys.stderr)
    sys.exit(1)


def load_rules():
    try:
        return json.loads(RULES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        fail(f"can't read {RULES_PATH.name}: {e}")


def read(path):
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        fail(f"can't read {path}: {e}")
    try:
        data = json.loads(raw)
    except ValueError as e:
        fail(f"{path} is not JSON: {e}")
    if isinstance(data, dict) and "result" in data and isinstance(data["result"], dict):
        data = data["result"]
    if isinstance(data, dict) and data.get("success") is False:
        err = re.sub(r"https?://\S+", "<url>", str(data.get("error") or "unknown error"))[:200]
        fail(f"Loomi Connect returned an error in {path}: {err}")
    return data.get("data") if isinstance(data, dict) and isinstance(data.get("data"), dict) else data


def num(v):
    """A number from 12, 12.5, "$1,234.50" or "34.57%"; None when missing or not a number."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r"[$,%\s]", "", str(v))
    try:
        return float(s)
    except ValueError:
        return None


def day(s):
    return str(s or "").replace("-", "")[:8]


def windows(row):
    return day(row.get("previous_start_date")), day(row.get("previous_end_date")), \
        day(row.get("next_start_date")), day(row.get("next_end_date"))


def tab_for(row):
    return "category" if str(row.get("applies_to") or "").lower() == "category" else "search"


def load_controls(paths):
    out = {}
    for p in paths:
        d = read(p)
        w = d.get("window") or {}
        key = (str(d.get("tab") or "").lower(), day(w.get("compare_start_date")), day(w.get("compare_end_date")),
               day(w.get("start_date")), day(w.get("end_date")))
        if not all(key) or not isinstance(d.get("current"), dict) or not isinstance(d.get("previous"), dict):
            fail(f"{p} isn't a get_discovery_performance response with a tab and both windows")
        out[key] = {"before": d["previous"], "after": d["current"]}
    return out


def counts(m, prefix):
    g = lambda k: num(m.get(prefix + k))
    return {"visits": g("visits"), "orders": g("conversions"), "revenue": g("revenue"),
            "views": g("product_page_views"), "bounce_rate": g("bounce_rate")}


def ratio(a, b):
    return a / b if a is not None and b not in (None, 0) else None


def did(t_b, t_a, c_b, c_a):
    """(treated after / before) / (control after / before) - 1, or None."""
    t, c = ratio(t_a, t_b), ratio(c_a, c_b)
    return t / c - 1 if t is not None and c not in (None, 0) else None


def conv_range(tb, ta, cb, ca, z):
    """95% range of the conversion DiD effect, from binomial variances on the log scale."""
    terms = []
    for o, v in ((tb["orders"], tb["visits"]), (ta["orders"], ta["visits"]),
                 (cb["orders"], cb["visits"]), (ca["orders"], ca["visits"])):
        if not o or not v or o >= v:
            return None
        p = o / v
        terms.append((1 - p) / (v * p))
    point = math.log((ta["orders"] / ta["visits"]) / (tb["orders"] / tb["visits"])) - \
        math.log((ca["orders"] / ca["visits"]) / (cb["orders"] / cb["visits"]))
    se = math.sqrt(sum(terms))
    return math.exp(point - z * se) - 1, math.exp(point + z * se) - 1


def score(row, controls, shared, R):
    m = row.get("metrics") or {}
    tb, ta = counts(m, "prev_"), counts(m, "")
    days = int(num(row.get("effective_days")) or 0)
    res = {"rule_id": str(row.get("rule_id")), "rule_type": row.get("rule_type"),
           "name": row.get("display_name") or row.get("rule_name") or "",
           "applies_to": row.get("applies_to"), "targets": list(row.get("values") or [])[:R["max_targets_shown"]],
           "target_count": int(num(row.get("value_count")) or len(row.get("values") or [])),
           "changed": str(row.get("anchor_date") or ""), "change_kind": row.get("change_kind"),
           "effective_days": days, "before": tb, "after": ta, "warnings": list(row.get("warnings") or []),
           "notes": []}
    if row.get("rule_target"):
        res["redirect_to"] = re.sub(r"[?#].*$", "", str(row["rule_target"]))
    if shared:
        res["notes"].append("shares a target with " + ", ".join(sorted(shared))
                            + " changed in the same windows: their effects can't be separated")
    if str(row.get("status") or "").lower() != "ok" or not tb["visits"] or not ta["visits"]:
        res["verdict"] = "can't measure"
        if str(row.get("status") or "").lower() != "ok":
            res["notes"].append("the dashboard marks this rule not measurable")
        elif row.get("rule_type") == "redirect":
            res["notes"].append("a redirected search never shows a results page, so it has no search traffic to "
                                "measure; check the landing page with change-impact-tracker instead")
        else:
            res["notes"].append("no traffic in one of the windows")
        return res
    if days < R["min_days"]:
        res["verdict"] = "can't measure"
        res["notes"].append(f"only {days} day(s) after the change (under {R['min_days']})")
        return res
    if ta["views"] == 0 and (ta["bounce_rate"] or 0) >= 99.99:
        res["verdict"] = "looks redirected"
        res["notes"].append("every visit bounced and no product was viewed: the search redirects, so measure the "
                            "redirect's landing page instead")
        return res
    ctl = controls.get((tab_for(row),) + windows(row))
    if ctl is None:
        res["verdict"] = "needs control"
        return res
    cb, ca = counts(ctl["before"], ""), counts(ctl["after"], "")
    conv = lambda c: ratio(c["orders"], c["visits"])
    res["site_change"] = {"conversion": did(conv(cb), conv(ca), 1, 1), "visits": did(cb["visits"], ca["visits"], 1, 1)}
    res["effect"] = {
        "conversion": did(conv(tb), conv(ta), conv(cb), conv(ca)),
        "rpv": did(ratio(tb["revenue"], tb["visits"]), ratio(ta["revenue"], ta["visits"]),
                   ratio(cb["revenue"], cb["visits"]), ratio(ca["revenue"], ca["visits"])),
        "visits": did(tb["visits"], ta["visits"], cb["visits"], ca["visits"]),
    }
    rng = conv_range(tb, ta, cb, ca, R["z"])
    res["conversion_range"] = rng
    expected = (tb["revenue"] or 0) * (ratio(ca["revenue"], cb["revenue"]) or 1)
    res["revenue_per_30_days"] = ((ta["revenue"] or 0) - expected) * 30 / days
    eff = res["effect"]["conversion"]
    small = min(tb["orders"] or 0, ta["orders"] or 0) < R["min_orders"] or \
        min(tb["visits"], ta["visits"]) < R["min_visits"]
    if small:
        res["verdict"] = "too little data"
        if eff is not None and abs(eff) >= R["leaning_min_effect"]:
            res["leaning"] = "worse" if eff < 0 else "better"
        res["notes"].append(f"{int(tb['orders'] or 0)} orders before and {int(ta['orders'] or 0)} after "
                            f"(floor {R['min_orders']}), {int(tb['visits'])} and {int(ta['visits'])} visits "
                            f"(floor {R['min_visits']})")
    elif rng and rng[1] < 0:
        res["verdict"] = "hurt"
    elif rng and rng[0] > 0:
        res["verdict"] = "helped"
    else:
        res["verdict"] = "no clear effect"
    return res


def shared_targets(rows):
    """For each rule, the other rules on the same query or category whose windows overlap its own."""
    out = {}
    for r in rows:
        mine = {(str(r.get("applies_to")), str(v).lower()) for v in r.get("values") or []}
        p0, _, _, n1 = windows(r)
        for o in rows:
            if o is r:
                continue
            theirs = {(str(o.get("applies_to")), str(v).lower()) for v in o.get("values") or []}
            q0, _, _, m1 = windows(o)
            if mine & theirs and p0 <= m1 and q0 <= n1:
                out.setdefault(f"{r.get('rule_type')} {r.get('rule_id')}", set()).add(f"{o.get('rule_type')} {o.get('rule_id')}")
    return out


def pct(x):
    return "n/a" if x is None else f"{x * 100:+.0f}%"


def money(x):
    return "n/a" if x is None else ("-" if x < 0 else "+") + f"${abs(x):,.0f}"


def cell(s):
    return str(s).replace("|", "/").replace("\n", " ")


def render(results, rows_seen, total):
    lines = [f"## Rule changes scored: {len(results)}" + (f" of {total}" if total and total != rows_seen else ""),
             "", "Effects are divided by the site-wide change over the same windows. Conversion range is 95%. "
             "Revenue per 30 days is shown only for a clear verdict: on its own it is too noisy to read.", "",
             "| # | Verdict | Rule | Targets | Changed | Days after | Conversion vs site | Range | RPV vs site | Visits vs site "
             "| Orders before → after | Revenue / 30 days |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(results, 1):
        v = r["verdict"] + (f" (leaning {r['leaning']})" if r.get("leaning") else "")
        e, rng = r.get("effect") or {}, r.get("conversion_range")
        tgt = ", ".join(cell(t) for t in r["targets"]) + (f" +{r['target_count'] - len(r['targets'])} more"
                                                          if r["target_count"] > len(r["targets"]) else "")
        lines.append(f"| {i} | {v} | {r['rule_type']} {r['rule_id']}: {cell(r['name'])} | {tgt} | {r['changed']} | {r['effective_days']} | "
                     f"{pct(e.get('conversion'))} | " + (f"{pct(rng[0])} to {pct(rng[1])}" if rng else "n/a") +
                     f" | {pct(e.get('rpv'))} | {pct(e.get('visits'))} | "
                     f"{int(r['before']['orders'] or 0)} → {int(r['after']['orders'] or 0)} | "
                     f"{money(r.get('revenue_per_30_days')) if r['verdict'] in ('hurt', 'helped') else '-'} |")
    notes = [(i, r) for i, r in enumerate(results, 1) if r["notes"]]
    if notes:
        lines += ["", "### Notes"]
        for i, r in notes:
            lines.append(f"- #{i} ({r['rule_type']} {r['rule_id']}): " + "; ".join(r["notes"]))
    warned = {}
    for r in results:
        for w in r["warnings"]:
            warned[str(w)] = warned.get(str(w), 0) + 1
    if warned:
        lines += ["", "Dashboard warnings: " + ", ".join(f"{w} on {n} rule(s)" for w, n in sorted(warned.items()))
                  + ". A _PARTIAL window was cut to the data available; 'Days after' shows the length used."]
    need = [r for r in results if r["verdict"] == "needs control"]
    if need:
        lines += ["", f"{len(need)} rule(s) need a control file: run with --controls-needed."]
    return "\n".join(lines) + "\n"


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    R = load_rules()
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--rules", action="append", required=True, help="saved list_discovery_rule_impact response")
    ap.add_argument("--control", action="append", default=[], help="saved get_discovery_performance response")
    ap.add_argument("--controls-needed", action="store_true", help="list the control calls to make, as JSON")
    ap.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
    ap.add_argument("--out", help="also write the output to this file")
    a = ap.parse_args()
    rows, total = [], 0
    for p in a.rules:
        d = read(p)
        if not isinstance(d, dict) or not isinstance(d.get("rows"), list):
            fail(f"{p} isn't a list_discovery_rule_impact response (no rows)")
        rows += [r for r in d["rows"] if isinstance(r, dict)]
        total = max(total, int(num(d.get("total")) or 0))
    seen, unique = set(), []
    for r in rows:
        k = (str(r.get("rule_type")), str(r.get("rule_id")))
        if k not in seen:
            seen.add(k)
            unique.append(r)
    rows = unique
    if a.controls_needed:
        need = sorted({(tab_for(r),) + windows(r) for r in rows if str(r.get("status") or "").lower() == "ok"
                       and num((r.get("metrics") or {}).get("visits")) and num((r.get("metrics") or {}).get("prev_visits"))
                       and int(num(r.get("effective_days")) or 0) >= R["min_days"]})
        out = json.dumps([{"tool": "get_discovery_performance", "tab": t, "compare_start_date": f"{p0[:4]}-{p0[4:6]}-{p0[6:]}",
                           "compare_end_date": f"{p1[:4]}-{p1[4:6]}-{p1[6:]}", "start_date": f"{n0[:4]}-{n0[4:6]}-{n0[6:]}",
                           "end_date": f"{n1[:4]}-{n1[4:6]}-{n1[6:]}"} for t, p0, p1, n0, n1 in need], indent=2) + "\n"
    else:
        controls = load_controls(a.control)
        shared = shared_targets(rows)
        results = [score(r, controls, shared.get(f"{r.get('rule_type')} {r.get('rule_id')}", set()), R) for r in rows]
        results.sort(key=lambda r: (ORDER.index(r["verdict"]), -abs(r.get("revenue_per_30_days") or 0),
                                    r["rule_type"] or "", r["rule_id"]))
        out = json.dumps({"rules": results, "rows_read": len(rows), "total": total}, indent=2) + "\n" if a.json \
            else render(results, len(rows), total)
    sys.stdout.write(out)
    if a.out:
        try:
            Path(a.out).write_text(out, encoding="utf-8")
        except OSError as e:
            fail(f"can't write {a.out}: {e}")


if __name__ == "__main__":
    main()
