#!/usr/bin/env python3
"""Report on one Engagement contextual personalisation (CP) test, from aggregate counts.

Standard library only. No network access. Thresholds come from
references/rules.json. Prints a short Markdown report. --details adds p-values
and every stand-in, --json prints everything as data.

Run with --example for the input format. Every count is customers in the
evaluated period (the learning period left out), each counted once:
    groups        per group ("cp", "comparison"), per variant: customers, goals
    weekly        CP decisions per variant per week, oldest first, learning period included
    categories    per data category: ticked, and stand-in measures, each with bands;
                  per band, cp and comparison counts per variant, and optionally weekly
                  CP decisions per variant
    combined      optional: stand-ins made of two measures (for example orders and device)
    values        optional: the value weight of each variant (only the ratio matters)
    checks        optional: what the setup says (see EXAMPLE)
    still_sending optional, default true: false once the scenario, campaign or weblayer
                  has stopped deciding, or was finished, so no more customers are coming
    days_since_last_decision  optional: whole days since the last CP decision. The script
                  then works out for itself that a test has stopped
"""
import argparse
import json
import math
import sys
from pathlib import Path
from statistics import NormalDist

RULES = Path(__file__).resolve().parent.parent / "references" / "rules.json"
NORM = NormalDist()
HEADLINES = {
    "cant_evaluate": "Can't evaluate",
    "fix_first": "Fix before deciding",
    "too_early": "Too early",
    "too_few_goals": "Too few goals to judge",
    "keep_cp": "Keep contextual personalisation",
    "switch": "Switch to {best}",
    "no_clear_gain": "No clear winner yet",
}


def band(name, cp, comparison):
    return {"band": name, "cp": {"Variant A": {"customers": cp[0], "goals": cp[1]},
                                 "Variant B": {"customers": cp[2], "goals": cp[3]}},
            "comparison": {"Variant A": {"customers": comparison[0], "goals": comparison[1]},
                           "Variant B": {"customers": comparison[2], "goals": comparison[3]}}}


EXAMPLE = {
    "name": "Browse abandonment: free shipping vs 10% off",
    "channel": "scenario email",
    "mode": "optimized",
    "goal_label": "Clicked",
    "planned": {"cp": 80, "comparison": 20},
    "weeks_run": 8,
    "still_sending": True,
    "learning_weeks_left_out": 2,
    "variants": ["Variant A", "Variant B"],
    "values": {"Variant A": 1, "Variant B": 1},
    "checks": {"variant_type_tracked": True, "timing_between": False, "changed_mid_test": False,
               "finished": False, "one_off": False, "distribute_hours": None},
    "groups": {
        "cp": {"Variant A": {"customers": 31200, "goals": 1590}, "Variant B": {"customers": 16800, "goals": 1240}},
        "comparison": {"Variant A": {"customers": 6020, "goals": 318}, "Variant B": {"customers": 5980, "goals": 282}},
    },
    "weekly": [{"Variant A": 4100, "Variant B": 3900}, {"Variant A": 5000, "Variant B": 3000},
               {"Variant A": 5200, "Variant B": 2800}, {"Variant A": 5250, "Variant B": 2750}],
    "categories": [
        {"category": "Purchase history", "ticked": True, "stand_ins": [
            {"name": "Orders", "bands": [band("0-1", (28800, 1300, 3200, 90), (4100, 205, 4050, 140)),
                                         band("2+", (2400, 290, 13600, 1150), (1920, 113, 1930, 142))]}]},
        {"category": "Session activity", "ticked": False, "stand_ins": []},
    ],
}


def fail(msg):
    sys.exit(f"error: {msg}")


# ---------- input ----------

def count(value, where):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0 \
            or value != int(value):
        fail(f"{where} must be a whole number of 0 or more, not {value!r}")
    return int(value)


def load_cells(raw, variants, where):
    """Per variant {customers, goals}; a missing variant counts as nobody."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        fail(f"{where} must be an object of variants")
    for name in raw:
        if name not in variants:
            fail(f"{where}: {name!r} is not one of the variants")
    cells = {}
    for v in variants:
        cell = raw.get(v) or {}
        n, g = count(cell.get("customers", 0), f"{where} {v} customers"), count(cell.get("goals", 0), f"{where} {v} goals")
        if g > n:
            fail(f"{where} {v}: goals ({g}) are more than customers ({n}); count customers who reached the goal")
        cells[v] = {"customers": n, "goals": g}
    return cells


def load_weekly(raw, variants, where):
    if not isinstance(raw or [], list):
        fail(f"{where} must be a list of weeks")
    return [{v: count((week or {}).get(v, 0), f"{where} week {i + 1} {v}") for v in variants}
            for i, week in enumerate(raw or [])]


def load_stand_in(raw, variants, where):
    if not isinstance(raw, dict) or not isinstance(raw.get("name"), str) or not raw["name"]:
        fail(f"every stand-in in {where} needs a name")
    bands = []
    for b in raw.get("bands") or []:
        if not isinstance(b, dict) or not isinstance(b.get("band"), str):
            fail(f"every band of {raw['name']} needs a band name")
        here = f"{raw['name']} {b['band']}"
        bands.append({"band": b["band"], "cp": load_cells(b.get("cp"), variants, here + " cp"),
                      "comparison": load_cells(b.get("comparison"), variants, here + " comparison"),
                      "weekly": load_weekly(b.get("weekly"), variants, here + " weekly")})
    return {"name": raw["name"], "bands": bands}


def load(path):
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as e:
        fail(f"can't read {path}: {e.strerror}")
    except ValueError as e:
        fail(f"{path} isn't valid JSON: {e}")
    if not isinstance(raw, dict):
        fail("give an object")
    variants = raw.get("variants")
    if not isinstance(variants, list) or len(variants) < 2 or not all(isinstance(v, str) and v for v in variants) \
            or len(set(variants)) != len(variants):
        fail("variants must list at least two different variant names")
    if raw.get("mode", "optimized") not in ("optimized", "custom"):
        fail("mode must be optimized or custom")
    cfg = {"name": "Contextual personalisation test", "channel": "", "mode": "optimized", "goal_label": "Goal",
           **raw}
    groups = raw.get("groups") or {}
    cfg["groups"] = {g: load_cells(groups.get(g), variants, g) for g in ("cp", "comparison")}
    cfg["weekly"] = load_weekly(raw.get("weekly"), variants, "weekly")
    values = raw.get("values") or {}
    cfg["values"] = {}
    for v in variants:
        w = values.get(v, 1)
        if isinstance(w, bool) or not isinstance(w, (int, float)) or not math.isfinite(w) or w < 0:
            fail(f"value of {v} must be a number of 0 or more")
        cfg["values"][v] = float(w)
    cfg["weighted"] = len(set(cfg["values"].values())) > 1
    cats = []
    for c in raw.get("categories") or []:
        if not isinstance(c, dict) or not isinstance(c.get("category"), str):
            fail("every category needs a category name")
        cats.append({"category": c["category"], "ticked": c.get("ticked", True) is not False,
                     "stand_ins": [load_stand_in(s, variants, c["category"]) for s in c.get("stand_ins") or []]})
    cfg["categories"] = cats
    cfg["combined"] = [load_stand_in(s, variants, "combined") for s in raw.get("combined") or []]
    cfg["checks"] = raw.get("checks") or {}
    if not isinstance(raw.get("still_sending", True), bool):
        fail("still_sending must be true or false")
    cfg["still_sending"] = raw.get("still_sending", True) and not cfg["checks"].get("finished")
    if raw.get("days_since_last_decision") is not None:
        cfg["days_since_last_decision"] = count(raw["days_since_last_decision"], "days_since_last_decision")
    planned = raw.get("planned") or {}
    cfg["planned"] = {g: planned.get(g) for g in ("cp", "comparison")}
    for g, share in cfg["planned"].items():
        if share is not None and (isinstance(share, bool) or not isinstance(share, (int, float)) or share < 0):
            fail(f"planned {g} must be a number of 0 or more")
    split = raw.get("comparison_split") or {}
    cfg["comparison_split"] = {v: split.get(v, 1) for v in variants}
    return cfg


# ---------- statistics ----------

def outcome(cells, values):
    """Customers, mean value per customer and its variance, for one group of cells."""
    n = sum(c["customers"] for c in cells.values())
    if not n:
        return {"customers": 0, "goals": 0, "mean": None, "var": None}
    s1 = sum(c["goals"] * values[v] for v, c in cells.items())
    s2 = sum(c["goals"] * values[v] ** 2 for v, c in cells.items())
    mean = s1 / n
    return {"customers": n, "goals": sum(c["goals"] for c in cells.values()), "mean": mean,
            "var": max(s2 / n - mean * mean, 0.0)}


def one(cells, v):
    return {v: cells[v]}


def compare(a, b, alpha):
    """b against a: difference in mean per customer, unpooled z-test, likely range at 1 - alpha."""
    if not a["customers"] or not b["customers"] or a["mean"] is None or b["mean"] is None:
        return None
    se = math.sqrt(a["var"] / a["customers"] + b["var"] / b["customers"])
    diff = b["mean"] - a["mean"]
    z = diff / se if se > 0 else 0.0
    p = 2 * NORM.cdf(-abs(z)) if se > 0 else 1.0
    half = NORM.inv_cdf(1 - alpha / 2) * se

    def rel(x):
        return x / a["mean"] if a["mean"] else None

    return {"diff": diff, "lift": rel(diff), "lift_low": rel(diff - half), "lift_high": rel(diff + half), "p": p,
            "better": p < alpha and diff > 0, "worse": p < alpha and diff < 0,
            "chance": NORM.cdf(z) if se > 0 else 0.5, "level": 1 - alpha}


def too_few(a, b, rules):
    """Too few goals (or too few customers without one) for the z-test, or no goals to measure a lift from."""
    n = a["customers"] + b["customers"]
    if not n or not a["goals"]:
        return True
    pooled = (a["goals"] + b["goals"]) / n
    return min(a["customers"], b["customers"]) * min(pooled, 1 - pooled) < rules["min_events"]


def judge(a, b, alpha, rules):
    """compare(), but never significant on too few goals."""
    c = compare(a, b, alpha)
    if c:
        c["few"] = too_few(a, b, rules)
        if c["few"]:
            c["better"] = c["worse"] = False
    return c


def chi2_tail(x, dof):
    """Upper tail of chi-square, by the recurrence on degrees of freedom."""
    if x <= 0 or dof < 1:
        return 1.0
    if dof % 2:
        tail, term, k = math.erfc(math.sqrt(x / 2)), math.sqrt(2 * x / math.pi) * math.exp(-x / 2), 1
    else:
        tail, term, k = math.exp(-x / 2), x / 2 * math.exp(-x / 2), 2
    while k < dof:
        tail += term
        k += 2
        term *= x / k
    return min(tail, 1.0)


def goodness_of_fit(observed, planned):
    """p-value that observed counts came from the planned shares."""
    pairs = [(o, s) for o, s in zip(observed, planned) if s]
    total, shares = sum(o for o, _ in pairs), sum(s for _, s in pairs)
    if not total or len(pairs) < 2:
        return None
    stat = sum((o - total * s / shares) ** 2 / (total * s / shares) for o, s in pairs)
    return chi2_tail(stat, len(pairs) - 1)


def cramers_v(table):
    """Strength of the link between rows (bands) and columns (variants): 0 none, 1 complete."""
    rows = [r for r in table if sum(r)]
    cols = [j for j in range(len(table[0]) if table else 0) if sum(r[j] for r in rows)]
    if len(rows) < 2 or len(cols) < 2:
        return 0.0
    n = sum(sum(r) for r in rows)
    col_tot = [sum(r[j] for r in rows) for j in cols]
    stat = 0.0
    for r in rows:
        rt = sum(r)
        for j, ct in zip(cols, col_tot):
            expected = rt * ct / n
            stat += (r[j] - expected) ** 2 / expected
    return math.sqrt(stat / (n * (min(len(rows), len(cols)) - 1)))


def shares(counts):
    total = sum(counts.values())
    return {v: (n / total if total else 0.0) for v, n in counts.items()}


def cp_counts(cells):
    return {v: c["customers"] for v, c in cells.items()}


# ---------- analysis ----------

def checks(cfg, rules):
    """Blocking problems (can't evaluate / fix first) and warnings."""
    chk, groups, variants = cfg["checks"], cfg["groups"], cfg["variants"]
    cant, fix, warn = [], [], []
    n_cp, n_cmp = (sum(c["customers"] for c in groups[g].values()) for g in ("cp", "comparison"))
    if not n_cmp:
        cant.append("there's no comparison group (the Comparative A/B test switch is off, or no customers reached it), "
                    "so there's nothing fair to compare CP with")
    if chk.get("variant_type_tracked") is False:
        cant.append("the events don't record variant_type, so CP and the comparison group can't be told apart")
    if chk.get("timing_between"):
        cant.append("an optimal send time or dynamic wait sits between the CP node and the message, which breaks "
                    "attribution: goals can't be credited to the right decision")
    split = None
    if n_cp and n_cmp and cfg["planned"]["cp"] and cfg["planned"]["comparison"]:
        split = goodness_of_fit([n_cp, n_cmp], [cfg["planned"]["cp"], cfg["planned"]["comparison"]])
        if split is not None and split < rules["split_alpha"]:
            fix.append(f"CP got {n_cp / (n_cp + n_cmp):.0%} of customers but was set to "
                       f"{cfg['planned']['cp'] / (cfg['planned']['cp'] + cfg['planned']['comparison']):.0%}: "
                       "the traffic split was changed part-way or something is filtering one group")
    if n_cmp:
        inner = goodness_of_fit([groups["comparison"][v]["customers"] for v in variants],
                                [cfg["comparison_split"][v] for v in variants])
        if inner is not None and inner < rules["split_alpha"]:
            fix.append("the comparison group's variants aren't split the way the setup says, so it isn't a fair "
                       "random split")
    if chk.get("changed_mid_test"):
        fix.append("the setup changed part-way (variants, values or features): report on the period after the change")
    if chk.get("one_off") and chk.get("distribute_hours") is not None \
            and chk["distribute_hours"] < rules["short_distribute_hours"]:
        warn.append(f"a one-off send distributed over {chk['distribute_hours']:g} hours gives CP almost no batches to "
                    "learn from, so it behaves much like a plain A/B test")
    if not cfg.get("learning_weeks_left_out") and (cfg.get("weeks_run") or 0) >= 2:
        warn.append("the learning period is included; Bloomreach suggests leaving out the first part of the run "
                    "(for example the first of four weeks)")
    if cfg.get("stopped_by_date"):
        warn.append(f"entered as still sending, but the last decision was {cfg['days_since_last_decision']} days ago, "
                    "so it is judged as a test that has stopped")
    if "click" in cfg["goal_label"].lower() and "weblayer" not in str(cfg["channel"]).lower():
        both = {v: [groups[g][v] for g in groups] for v in variants}
        rates = {v: sum(c["goals"] for c in x) / n for v, x in both.items() if (n := sum(c["customers"] for c in x))}
        busy = ", ".join(f"{r:.0%} for {v}" for v, r in rates.items() if r > rules["high_click_share"])
        if busy:
            warn.append(f"the click rate is unusually high ({busy}): link previews and security scanners can register "
                        "clicks, so many may not be people, and the AI may be learning from them too")
    if chk.get("finished"):
        warn.append("the test has been finished in Bloomreach; this covers the period before it finished")
    return {"cant": cant, "fix": fix, "warn": warn, "split_p": split, "selections": n_cp + n_cmp}


def personalising(cfg, rules):
    """Is CP mixing variants, or has it settled on one?"""
    weekly = cfg["weekly"]
    learn = cfg.get("learning_weeks_left_out") or 0
    after = weekly[learn:] if len(weekly) > learn else weekly
    total = {v: sum(w[v] for w in after) for v in cfg["variants"]} if after else cp_counts(cfg["groups"]["cp"])
    mix = shares(total)
    top = max(mix, key=mix.get)
    state = ("converged" if mix[top] >= rules["converged_share"] else
             "mostly_one" if mix[top] >= rules["mostly_share"] else "personalising")
    trend, moved = None, None
    if len(weekly) >= 4:
        before, last = shares(sum_weeks(weekly[-4:-2])), shares(sum_weeks(weekly[-2:]))
        moved = max(cfg["variants"], key=lambda v: abs(last[v] - before[v]))
        trend = "shifting" if abs(last[moved] - before[moved]) > rules["settled_shift"] else "steady"
        moved = {"variant": moved, "from": before[moved], "to": last[moved]}
    return {"state": state, "mix": mix, "top": top, "trend": trend, "moved": moved,
            "weekly_mix": [shares(w) for w in weekly]}


def sum_weeks(weeks):
    out = {}
    for w in weeks:
        for v, n in w.items():
            out[v] = out.get(v, 0) + n
    return out


def strength(v, rules):
    for label, key in (("strong", "strong_v"), ("moderate", "moderate_v"), ("slight", "slight_v")):
        if v >= rules[key]:
            return label
    return "none"


def stand_in_link(si, variants, overall, rules):
    """Cramer's V of band by chosen variant within CP, and the bands that differ most from the overall mix."""
    table = [[b["cp"][v]["customers"] for v in variants] for b in si["bands"]]
    v_stat = cramers_v(table)
    marks = []
    for b in si["bands"]:
        counts = cp_counts(b["cp"])
        n = sum(counts.values())
        if n < rules["min_band_customers"]:
            continue
        mix = shares(counts)
        var = max(variants, key=lambda x: abs(mix[x] - overall[x]))
        if mix[var] < overall[var]:
            var = max(variants, key=lambda x: mix[x] - overall[x])
        marks.append({"band": b["band"], "customers": n, "variant": var, "share": mix[var],
                      "overall": overall[var], "weight": n * abs(mix[var] - overall[var])})
    marks.sort(key=lambda m: -m["weight"])
    return {"name": si["name"], "v": v_stat, "strength": strength(v_stat, rules), "highlights": marks}


def who_got_what(cfg, rules):
    overall = shares(cp_counts(cfg["groups"]["cp"]))
    ranked, unticked = [], []
    for cat in cfg["categories"]:
        if not cat["ticked"]:
            unticked.append(cat["category"])
            continue
        links = sorted((stand_in_link(si, cfg["variants"], overall, rules) for si in cat["stand_ins"]),
                       key=lambda x: -x["v"])
        if not links:
            continue
        ranked.append({"category": cat["category"], "v": links[0]["v"], "strength": links[0]["strength"],
                       "best": links[0], "stand_ins": links})
    ranked.sort(key=lambda c: -c["v"])
    combined = sorted((stand_in_link(si, cfg["variants"], overall, rules) for si in cfg["combined"]),
                      key=lambda x: -x["v"])
    return {"overall": overall, "categories": ranked, "unticked": unticked, "combined": combined}


def check_bands(cfg, rules, links):
    """For the bands of the most telling stand-ins: is the AI right, and where does CP gain?"""
    variants, values, alpha = cfg["variants"], cfg["values"], rules["alpha"]
    source = {si["name"]: si for cat in cfg["categories"] for si in cat["stand_ins"]}
    source.update({si["name"]: si for si in cfg["combined"]})
    rows = []
    for link in links:
        for b in source[link["name"]]["bands"]:
            counts = cp_counts(b["cp"])
            n_cp = sum(counts.values())
            mix = shares(counts)
            fav = max(variants, key=mix.get)
            row = {"stand_in": link["name"], "band": b["band"], "cp_customers": n_cp, "favoured": fav,
                   "favoured_share": mix[fav], "agreement": None, "gain": None}
            if n_cp < rules["min_band_customers"]:
                row["agreement"] = "not enough data"
                rows.append(row)
                continue
            cmp = {v: outcome(one(b["comparison"], v), values) for v in variants}
            if any(cmp[v]["customers"] < rules["min_band_customers"] for v in variants):
                row["agreement"] = "not enough data"
            elif mix[fav] < rules["favoured_share"]:
                row["agreement"] = "mixed"
            else:
                best_other = max((v for v in variants if v != fav), key=lambda v: cmp[v]["mean"])
                if too_few(cmp[best_other], cmp[fav], rules):
                    row["agreement"] = "not enough data"
                else:
                    row["test"] = (cmp[best_other], cmp[fav])
                    row["best_other"] = best_other
                    row["best_in_comparison"] = max(variants, key=lambda v: cmp[v]["mean"])
            whole_cmp, whole_cp = outcome(b["comparison"], values), outcome(b["cp"], values)
            if whole_cmp["customers"] >= rules["min_band_customers"] and not too_few(whole_cmp, whole_cp, rules):
                row["gain"] = (whole_cmp, whole_cp)
            rows.append(row)
    # Many bands are checked at once, so each uses alpha / (number of bands): ranges widen and one lucky band
    # doesn't read as a pattern (Bonferroni).
    tested = [r for r in rows if r.get("test")]
    for r in tested:
        r["test"] = compare(*r["test"], alpha / len(tested))
        diff, clear = r["test"]["diff"], r["test"]["better"] or r["test"]["worse"]
        r["agreement"] = ("agrees" if diff > 0 else "disagrees") if clear else ("leans same" if diff > 0 else "leans other")
    gains = [r for r in rows if r.get("gain")]
    for r in gains:
        r["gain"] = compare(*r["gain"], alpha / len(gains))
    return rows


def missed(cfg, rules):
    """Bands where the comparison group clearly prefers a variant that the AI doesn't send to most of them."""
    variants, values, found, tests = cfg["variants"], cfg["values"], [], []
    every = [(cat["category"], si) for cat in cfg["categories"] for si in cat["stand_ins"]]
    every += [("Combined", si) for si in cfg["combined"]]
    for category, si in every:
        for b in si["bands"]:
            cmp = {v: outcome(one(b["comparison"], v), values) for v in variants}
            if any(cmp[v]["customers"] < rules["min_band_customers"] for v in variants):
                continue
            ranked = sorted(variants, key=lambda v: -cmp[v]["mean"])
            if too_few(cmp[ranked[1]], cmp[ranked[0]], rules):
                continue
            tests.append((category, si["name"], b, ranked[0], cmp[ranked[1]], cmp[ranked[0]], ranked[1]))
    for category, name, b, best, second, top, runner in tests:
        t = compare(second, top, rules["alpha"] / len(tests))
        mix = shares(cp_counts(b["cp"]))
        n_cp = sum(cp_counts(b["cp"]).values())
        if t and t["better"] and n_cp >= rules["min_band_customers"] and mix[best] < rules["missed_share"]:
            found.append({"category": category, "stand_in": name, "band": b["band"], "best": best, "runner": runner,
                          "test": t, "ai_share": mix[best], "cp_customers": n_cp})
    found.sort(key=lambda m: -m["cp_customers"] * m["test"]["lift"])
    return found


def exploration(cfg, rules, links):
    """Share of decisions in the AI's surest bands that go against its usual choice, from the latest weeks."""
    k = len(cfg["variants"])
    source = {si["name"]: si for cat in cfg["categories"] for si in cat["stand_ins"]}
    source.update({si["name"]: si for si in cfg["combined"]})
    best = None
    for link in links:
        si = source[link["name"]]
        weeks = max((len(b["weekly"]) for b in si["bands"]), default=0)
        use_weekly = weeks >= rules["exploration_weeks"]
        if use_weekly:
            window = [sum_weeks(b["weekly"][-rules["exploration_weeks"]:]) for b in si["bands"]]
        else:
            window = [cp_counts(b["cp"]) for b in si["bands"]]
        minority, total, bands = 0, 0, []
        for b, counts in zip(si["bands"], window):
            n = sum(counts.values())
            if n < rules["min_band_customers"] / 2:
                continue
            top = max(counts.values())
            if top / n >= rules["decisive_share"]:
                minority, total = minority + n - top, total + n
                bands.append(b["band"])
        if not total:
            continue
        trend = []
        if use_weekly:
            for i in range(weeks):
                m = t = 0
                for b in si["bands"]:
                    if b["band"] in bands and i < len(b["weekly"]):
                        counts = b["weekly"][i]
                        t += sum(counts.values())
                        m += sum(counts.values()) - max(counts.values())
                trend.append(m / t if t else None)
        est = {"stand_in": si["name"], "bands": bands, "minority": minority / total, "customers": total,
               "rate": min(1.0, minority / total * k / (k - 1)), "weekly": use_weekly, "trend": trend}
        if best is None or est["minority"] < best["minority"]:
            best = est
    return best


def analyse(cfg, rules):
    alpha = rules["alpha"]
    days = cfg.get("days_since_last_decision")
    if cfg["still_sending"] and days is not None and days > rules["stopped_after_days"]:
        cfg["still_sending"], cfg["stopped_by_date"] = False, True
    out = {"checks": checks(cfg, rules)}
    values, groups = cfg["values"], cfg["groups"]
    cp = outcome(groups["cp"], values)
    per_variant = {v: outcome(one(groups["comparison"], v), values) for v in cfg["variants"]}
    random_pick = outcome(groups["comparison"], values)
    out["cp"], out["comparison"], out["random"] = cp, per_variant, random_pick
    have = [v for v in cfg["variants"] if per_variant[v]["customers"]]
    best = max(have, key=lambda v: per_variant[v]["mean"]) if have else None
    out["best"] = best
    out["vs_best"] = judge(per_variant[best], cp, alpha, rules) if best else None
    out["vs_random"] = judge(random_pick, cp, alpha, rules) if random_pick["customers"] else None
    out["personalising"] = personalising(cfg, rules)
    out["who"] = who_got_what(cfg, rules)
    telling = [c["best"] for c in out["who"]["categories"] if c["strength"] in ("strong", "moderate")]
    out["bands"] = check_bands(cfg, rules, telling[:rules["max_checked"]])
    for c in out["who"]["categories"]:
        rows = [r for r in out["bands"] if r["stand_in"] == c["best"]["name"]]
        verdicts = {r["agreement"] for r in rows}
        c["backed"] = (None if not rows else "no" if "disagrees" in verdicts else
                       "yes" if "agrees" in verdicts else "not clear")
    out["missed"] = missed(cfg, rules)
    every = [link for c in out["who"]["categories"] for link in c["stand_ins"]] + out["who"]["combined"]
    out["exploration"] = exploration(cfg, rules, every)
    out["decision"] = decide(out, rules)
    return out


def decide(out, rules):
    chk, vs = out["checks"], out["vs_best"]
    if chk["cant"] or vs is None:
        return "cant_evaluate"
    if chk["fix"]:
        return "fix_first"
    if chk["selections"] < rules["min_selections"]:
        return "too_early"
    if vs["few"]:
        return "too_few_goals"
    if vs["better"]:
        return "keep_cp"
    if vs["worse"]:
        return "switch"
    return "no_clear_gain"


# ---------- report ----------

def pct(x, digits=1):
    return "-" if x is None else f"{x * 100:.{digits}f}%"


def signed(x, digits=0):
    if x is None:
        return "-"
    s = f"{x * 100:+.{digits}f}%"
    return s.replace("+-", "-").replace("-0%", "0%").replace("+0%", "0%")


def change(x):
    """A relative difference in words: 12% better, 5% worse, no different."""
    if x is None:
        return "-"
    v = round(x * 100)
    return f"{v}% better" if v > 0 else f"{-v}% worse" if v < 0 else "no different"


def likely(c, digits=0):
    return f"could be anywhere from {change(c['lift_low'])} to {change(c['lift_high'])}"


def span(c):
    """The confidence range, short enough for a table cell."""
    return f"{change(c['lift_low'])} to {change(c['lift_high'])}".replace("no different", "0%")


def chance_text(x):
    """A probability that never claims certainty."""
    return "over 99%" if x > 0.99 else "under 1%" if x < 0.01 else pct(x, 0)


def does(x):
    """'does 3% better', 'does 5% worse', 'does no better'."""
    c = change(x)
    return "does no better" if c == "no different" else f"does {c}"


def weeks(n):
    return "week" if n == 1 else f"{n} weeks"


def p_text(p):
    return "p < 0.001" if p < 0.001 else f"p = {p:.3f}" if p < 0.01 else f"p = {p:.2f}"


def significant(c, with_p=True):
    """'Yes (p = 0.004)' or 'No (p = 0.70)'."""
    if not c:
        return "-"
    if c.get("few"):
        return "Too few to test"
    word = "Yes" if c["better"] or c["worse"] else "No"
    return f"{word} ({p_text(c['p'])})" if with_p else word


def times(c, other):
    """A large lift as 'n times as well as', which reads better than +400%."""
    return (f"{1 + c['lift']:.1f} times as well as {other} (likely {1 + c['lift_low']:.1f} to "
            f"{1 + c['lift_high']:.1f} times)")


def sentence(text):
    return text[:1].upper() + text[1:] + "."


def cell(text):
    return str(text).replace("|", "/").replace("\n", " ")


def measure(cfg, o):
    if o["mean"] is None:
        return "-"
    return f"{o['mean']:.3f} per customer" if cfg["weighted"] else pct(o["mean"])


def rate(cfg, o):
    """'5.8% clicked' or '0.123 value per customer'."""
    return measure(cfg, o) if cfg["weighted"] else f"{measure(cfg, o)} {cfg['goal_label'].lower()}"


def group_name(stand_in, band):
    return f"{stand_in}: {band}"


def headline(cfg, out, rules):
    d, vs, best = out["decision"], out["vs_best"], out["best"]
    title = HEADLINES[d].format(best=best)
    if d == "no_clear_gain" and not cfg["still_sending"]:
        title = "No clear winner"
    chk = out["checks"]
    if d == "cant_evaluate":
        return f"**{title}.** " + sentence("; ".join(chk["cant"] or ["the comparison group has no customers"]))
    if d == "fix_first":
        return f"**{title}.** " + sentence("; ".join(chk["fix"]))
    if d == "too_early":
        if not cfg["still_sending"]:
            return (f"**Too small to judge.** It stopped sending at {chk['selections']:,} customers, fewer than the "
                    f"{rules['min_selections']:,} Bloomreach suggests before judging CP, and no more are coming. "
                    "Rerun it on a bigger audience or for longer before deciding.")
        return (f"**{title}.** {chk['selections']:,} customers so far; Bloomreach suggests waiting for "
                f"{rules['min_selections']:,} before judging CP.")
    if d == "too_few_goals":
        n, k = (sum(o["goals"] for o in (out["cp"], out["random"])), out["comparison"][best]["goals"])
        then = ("Keep it running until there are more." if cfg["still_sending"] else
                "It has stopped sending, so rerun it on a bigger audience, or with a goal more customers reach.")
        return (f"**{title}.** Only {n:,} customers reached the goal, {k:,} of them in the comparison group with {best}. "
                f"That is too few to tell a real difference from chance. {then}")
    facts = (f"Customers who got the AI's pick: {rate(cfg, out['cp'])}. Customers who got {best}, the best single "
             f"variant: {rate(cfg, out['comparison'][best])}.")
    if d == "keep_cp":
        small = (" The gain is small, though: check it's worth keeping CP's extra moving parts."
                 if vs["lift"] < rules["min_worthwhile_lift"] else "")
        return (f"**{title}.** It does {pct(vs['lift'], 0)} better than sending everyone the best single variant "
                f"({best}), and the difference is **statistically significant** ({p_text(vs['p'])}). {facts} We can "
                f"be 95% confident the true gain is between {change(vs['lift_low'])} and "
                f"{change(vs['lift_high'])}.{small}")
    if d == "switch":
        return (f"**{title}.** Sending everyone {best} would do better: the AI's pick {does(vs['lift'])}, "
                f"and the difference is **statistically significant** ({p_text(vs['p'])}). {facts} We can be 95% "
                f"confident the true difference is between {change(vs['lift_low'])} and {change(vs['lift_high'])}. "
                "The AI isn't finding customers who do better with something else.")
    conv = out["personalising"]["state"] == "converged"
    if vs["lift_high"] is not None and vs["lift_high"] < rules["meaningful_gain"]:
        tail = f" The AI is unlikely to do more than {rules['meaningful_gain']:.0%} better than sending everyone {best}."
    elif not cfg["still_sending"]:
        tail = (f" It has stopped sending, so more time won't settle it: treat the AI's pick and {best} as about the "
                f"same, and choose the simpler one, sending everyone {best}, unless the patterns below are worth "
                "testing again.")
    else:
        tail = " There isn't enough data yet to tell, so keep it running."
    if conv:
        tail += (f" It has also settled on {out['personalising']['top']} for nearly everyone, so a plain winner "
                 "would do the same job more simply.")
    return (f"**{title}.** {facts} So the AI's pick {does(vs['lift'])}, but that is **not statistically "
            f"significant** ({p_text(vs['p'])}): we can be 95% confident the true difference is somewhere between "
            f"{span(vs).replace(' to ', ' and ')}, so it could go either way. The chance the AI's "
            f"pick is really better is {chance_text(vs['chance'])}.{tail}")


def scorecard(cfg, out, rules):
    goal = cfg["goal_label"]
    head = "Value per customer" if cfg["weighted"] else goal
    plan = cfg["planned"]
    split = (f"{plan['cp']:g}% of customers got the AI's pick; the other {plan['comparison']:g}% (the comparison group) "
             "got a variant at random. " if plan["cp"] and plan["comparison"] else
             "Most customers got the AI's pick; the rest (the comparison group) got a variant at random. ")
    running = cfg["still_sending"]
    lines = ["", "### Results", "",
             split + "The comparison group shows how each variant does on its own, so it is the fair benchmark.", "",
             "How to read the last four columns:",
             "- **AI's pick against this:** how much better or worse the AI's customers did than this row's, "
             + ("in the data so far." if running else "over the whole test."),
             ("- **95% confidence range:** where the true difference almost certainly lies. It narrows as more data "
              "comes in. While it runs from worse to better, we can't yet say which is better." if running else
              "- **95% confidence range:** where the true difference almost certainly lies. The test has stopped, so "
              "this is final: where it runs from worse to better, the test can't say which is better."),
             "- **Statistically significant?** Yes when the whole range is on one side (p below 0.05): the difference "
             "is very unlikely to be chance.",
             "- **Chance the AI is better:** how likely the AI's pick is to truly beat this row. 50% is a coin toss; "
             "about 97.5% or more goes with significance.", "",
             f"| Customers who got | Customers | {cell(head)} | AI's pick against this | 95% confidence range | "
             "Statistically significant? | Chance the AI is better |",
             "|---|---|---|---|---|---|---|",
             f"| **The AI's pick** | {out['cp']['customers']:,} | {measure(cfg, out['cp'])} | - | - | - | - |"]

    def row(label, o, vs):
        if not vs:
            lines.append(f"| {label} | {o['customers']:,} | {measure(cfg, o)} | - | - | - | - |")
            return
        if vs["few"]:
            lines.append(f"| {label} | {o['customers']:,} | {measure(cfg, o)} | - | - | Too few to test | - |")
            return
        lines.append(f"| {label} | {o['customers']:,} | {measure(cfg, o)} | {change(vs['lift'])} | {span(vs)} | "
                     f"{significant(vs)} | {chance_text(vs['chance'])} |")

    for v in cfg["variants"]:
        o = out["comparison"][v]
        if not o["customers"]:
            continue
        vs = judge(o, out["cp"], rules["alpha"], rules) if v != out["best"] else out["vs_best"]
        row(f"{cell(v)}{' (best single variant)' if v == out['best'] else ''}", o, vs)
    r = out["random"]
    if r["customers"]:
        row("A random variant (whole comparison group)", r, out["vs_random"])
    note = ["", "Bloomreach's own advice is to judge the AI against the best single variant, not the average."]
    if cfg["weighted"]:
        note.append("Values are set per variant, so the outcome is value-weighted goals per customer.")
    return lines + note


def personalising_section(cfg, out):
    p = out["personalising"]
    mix = ", ".join(f"{v} {pct(s, 0)}" for v, s in sorted(p["mix"].items(), key=lambda x: -x[1]))
    if p["state"] == "converged":
        line = (f"**One winner for everyone.** The AI sends {p['top']} to {pct(p['mix'][p['top']], 0)} of customers ({mix}). It "
                "has in effect found one winner for everyone, which a plain A/B test does more simply.")
    elif p["state"] == "mostly_one":
        line = (f"**Mostly one variant.** The AI sends {p['top']} to {pct(p['mix'][p['top']], 0)} of customers "
                f"({mix}). It may be heading towards a single winner rather than tailoring by customer.")
    else:
        line = (f"**Yes, it is personalising.** The AI sends different variants to different customers: {mix} "
                "overall." if cfg["still_sending"] else
                f"**Yes, it was personalising.** The AI sent different variants to different customers: {mix} "
                "overall.")
    if p["trend"] == "shifting":
        m = p["moved"]
        if cfg["still_sending"]:
            line += (f" The mix is still shifting: {m['variant']} went from {pct(m['from'], 0)} to "
                     f"{pct(m['to'], 0)} of picks over the last four weeks, so the AI is still learning.")
        else:
            line += (f" The mix was still shifting when it stopped: {m['variant']} went from {pct(m['from'], 0)} to "
                     f"{pct(m['to'], 0)} of picks over its last four weeks, so the AI hadn't settled.")
    elif p["trend"] == "steady":
        line += (" The mix has held steady over the last four weeks, so the AI has settled." if cfg["still_sending"]
                 else " The mix held steady over its last four weeks, so the AI had settled before it stopped.")
    lines = ["", "### Is the AI tailoring the variant to each customer?", "", line]
    if p["weekly_mix"]:
        lead = cfg["variants"][0] if p["top"] != cfg["variants"][0] else p["top"]
        learn = cfg.get("learning_weeks_left_out") or 0
        lines += ["", f"Share of the AI's picks that were {lead}, week by week: " +
                  ", ".join(pct(w.get(lead), 0) for w in p["weekly_mix"]) +
                  (f" (the first {weeks(learn)} {'was' if learn == 1 else 'were'} the AI's learning period, left out "
                   "of the results)" if learn else "") + "."]
    return lines


STRENGTH = {"strong": "A lot", "moderate": "Somewhat", "slight": "A little", "none": "No difference"}


def mark_text(si, m):
    return (f"{group_name(si, m['band'])} got {m['variant']} {pct(m['share'], 0)} of the time "
            f"(everyone: {pct(m['overall'], 0)})")


def who_section(cfg, out, rules):
    who = out["who"]
    intro = ("These are the features chosen in the Custom setup. For each one we split customers into groups and "
             "checked whether the AI sends each group a different mix of variants."
             if cfg["mode"] == "custom" else
             "The AI picks a variant from several kinds of customer data. For each kind we split customers into "
             "groups using matching data from the project (for example, number of past orders for purchase "
             "history) and checked whether the AI sends each group a different mix of variants. A big difference "
             "means the AI's picks follow that kind of data.")
    lines = ["", "### What the AI's picks follow", "", intro, "",
             "| Kind of data | How much the AI's picks differ by it | Clearest example | Does the comparison group agree? |",
             "|---|---|---|---|"]
    shown = who["categories"][:max(rules["max_highlights"] + 2, 6)]
    for c in shown:
        sign = mark_text(c["best"]["name"], c["best"]["highlights"][0]) \
            if c["strength"] != "none" and c["best"]["highlights"] else "-"
        backed = {"yes": "Yes", "no": "No: see below",
                  "not clear": "Not proven yet" if cfg["still_sending"] else "Not proven", None: "-"}[c.get("backed")]
        lines.append(f"| {cell(c['category'])} | {STRENGTH[c['strength']]} | {cell(sign)} | {backed} |")
    lines += ["", "**A lot** means groups get very different mixes; **No difference** means every group gets about the "
                  "same mix as everyone else."]
    if who["unticked"]:
        lines += ["", "Not used (unticked in the setup): " + ", ".join(who["unticked"]) + "."]
    linked = any(c["strength"] in ("strong", "moderate") for c in who["categories"])
    if not linked and out["personalising"]["state"] != "personalising":
        lines += ["", f"The AI sends {out['personalising']['top']} to most customers, so there's little difference "
                      "between groups to explain."]
    elif not linked:
        lines += ["", "The AI's picks don't follow any data we can measure here. It may be using data outside the "
                      "project's reports, such as last-session behaviour, " +
                      ("still be mostly exploring" if cfg["still_sending"] else "have been mostly exploring") +
                      ", or the variants may work about the same for everyone."]
    elif not any(c.get("backed") == "yes" for c in who["categories"]):
        lines += ["", "**Careful:** a pattern alone doesn't prove the AI is right. It can settle on a variant for a "
                      "group early on by chance, so the next section checks each pattern against the comparison "
                      "group."]
    top = [c for c in who["categories"] if c["strength"] in ("strong", "moderate")][:1]
    for c in top:
        more = [m for m in c["best"]["highlights"][:rules["max_highlights"]]
                if abs(m["share"] - m["overall"]) >= 0.1]
        if more:
            lines += ["", f"**{c['category']}**, group by group:"] + [f"- {mark_text(c['best']['name'], m)}"
                                                                     for m in more]
    for comb in who["combined"][:1] if linked else []:
        if comb["strength"] in ("strong", "moderate") and comb["highlights"]:
            picks = comb["highlights"][:rules["max_highlights"]]
            lines += ["", f"**Combined ({comb['name']}):** " +
                      "; ".join(f"{m['band']} got {m['variant']} {pct(m['share'], 0)} of the time" for m in picks) + "."]
    return lines


AGREE = {"agrees": "✓ agrees", "leans same": "~ probably, not significant yet",
         "leans other": "? possibly not, not significant", "disagrees": "✗ another variant does better",
         "mixed": "AI sends a mix here", "not enough data": "not enough data"}


def right_section(cfg, out, rules):
    rows = [r for r in out["bands"]]
    head = ["", "### Is the AI sending each group the right variant?", ""]
    if not rows:
        return head + ["No kind of data shapes the AI's picks strongly enough to check group by group."] + \
            missed_lines(cfg, out, rules)
    lines = head + [
        "In the comparison group, customers in each group got a variant at random, so it shows which variant "
        "really works best for that group.", "",
        "| Group | The AI mostly sends | What worked best in the comparison group | Statistically significant? | "
        "Is the AI right? |",
        "|---|---|---|---|---|"]
    for r in rows:
        sends = f"{r['favoured']} ({pct(r['favoured_share'], 0)} of the time)"
        if r.get("test"):
            t = r["test"]
            says = f"{r['favoured']} did {change(t['lift'])} than {r['best_other']} (could be {span(t)})"
        else:
            says = "-"
        sig = significant(r["test"], with_p=False) if r.get("test") else "-"
        verdict = AGREE[r["agreement"]] if cfg["still_sending"] else AGREE[r["agreement"]].replace(" yet", "")
        lines.append(f"| {cell(group_name(r['stand_in'], r['band']))} | {cell(sends)} | {cell(says)} | {sig} | "
                     f"{verdict} |")
    lines += ["", f"The comparison group is small, so these ranges are wide. Because {len(rows)} groups are checked "
                  "at once, each one needs stronger evidence to count as significant (a stricter cut-off than p below "
                  "0.05), so one lucky group doesn't look like a pattern."]
    lines += missed_lines(cfg, out, rules)
    bad = [r for r in rows if r["agreement"] == "disagrees"]
    if bad:
        lines += ["", "**Watch:** " + "; ".join(f"in {group_name(r['stand_in'], r['band'])} the AI mostly sends "
                                                 f"{r['favoured']}, but {r['best_in_comparison']} does better there"
                                                 for r in bad) + "."]
    return lines


def missed_lines(cfg, out, rules):
    found = out["missed"][:rules["max_highlights"]]
    if not found:
        return []
    lines = ["", "**Missed opportunity:** in the comparison group these customers do better with one variant, by a "
                 "statistically significant margin, but the AI often sends them another:"]
    for m in found:
        t = m["test"]
        how = times(t, m["runner"]) if t["lift"] >= 1 else f"{change(t['lift'])} than {m['runner']} ({span(t)})"
        lines.append(f"- {group_name(m['stand_in'], m['band'])}. {m['best']} does {how}, but the "
                     f"AI sends them {m['best']} only {pct(m['ai_share'], 0)} of the time.")
    hidden = {m["category"] for m in found} & set(out["who"]["unticked"])
    tip = ("That kind of data is unticked in the setup." if hidden else
           ("The AI may not use this data, or may not have learned it yet. " if cfg["still_sending"] else
            "The AI may not use this data, or hadn't learned it before the test stopped. ") +
           "If it matters, consider a Custom setup that includes it, or a separate rule for these customers.")
    return lines + ["", tip]


def gain_section(cfg, out):
    rows = [r for r in out["bands"] if r.get("gain")]
    if not rows:
        return []
    lines = ["", "### Where the AI helps most", "",
             "For each group: customers who got the AI's pick, compared with customers in the same group who got a "
             "random variant.", "",
             "| Group | Customers who got the AI's pick | Against a random variant | Confidence range | "
             "Statistically significant? |",
             "|---|---|---|---|---|"]
    for r in rows:
        g = r["gain"]
        lines.append(f"| {cell(group_name(r['stand_in'], r['band']))} | {r['cp_customers']:,} | {change(g['lift'])} "
                     f"| {span(g)} | {significant(g, with_p=False)} |")
    worse = [r for r in rows if r["gain"]["worse"]]
    if worse:
        lines += ["", "**The AI does worse than random in:** " +
                  ", ".join(group_name(r["stand_in"], r["band"]) for r in worse) + "."]
    return lines


def exploration_section(cfg, out):
    e = out["exploration"]
    lines = ["", "### How often the AI tries something new", "",
             "To keep learning, the AI sometimes picks a variant at random (exploration). Those picks aren't marked "
             "separately, so this is an estimate from the groups where the AI is surest.", ""]
    if not e:
        if not cfg["still_sending"]:
            return lines + ["Can't estimate: no group got one variant almost every time (90% or more) in the test's "
                            "last two weeks."]
        return lines + ["Not enough to estimate yet: no group gets one variant almost every time (90% or more) in the "
                        "last two weeks."]
    groups = f"{len(e['bands'])} groups" if len(e["bands"]) > 1 else "the group"
    line = (f"**Up to about {pct(e['rate'], 0)} of decisions look like random exploration.** In the {groups} where the AI "
            f"is surest (by {e['stand_in']}), {pct(e['minority'], 1)} of its picks in the last two weeks went against its usual "
            "choice. A random pick sometimes lands on the usual choice too, so the true rate is a little higher than "
            "that share. It is an upper bound: some of those picks may be the AI still unsure.")
    trend = [t for t in e["trend"] if t is not None]
    if len(trend) >= 3:
        line += f" The share fell from {pct(trend[0], 0)} in the first week to {pct(trend[-1], 0)} in the last."
    return lines + [line, "", "This doesn't change the verdict: the results above already include the cost of "
                              "exploring."]


def checks_section(cfg, out, rules):
    chk, plan = out["checks"], cfg["planned"]
    lines = ["", "### Checks before deciding", ""]
    items = []
    if chk["split_p"] is not None:
        set_up = f" ({plan['cp']:g}% / {plan['comparison']:g}%)" if plan["cp"] and plan["comparison"] else ""
        items.append(("✓" if chk["split_p"] >= rules["split_alpha"] else "✗") +
                     f" The AI's group and the comparison group are the sizes set up{set_up}")
    items.append(("✓" if chk["selections"] >= rules["min_selections"] else "✗") +
                 f" {chk['selections']:,} customers in the period checked (Bloomreach suggests at least "
                 f"{rules['min_selections']:,})")
    if cfg.get("learning_weeks_left_out"):
        learn = cfg["learning_weeks_left_out"]
        items.append(f"✓ The AI's learning period is left out (the first {weeks(learn)})")
    items += [f"✗ {sentence(x)[:-1]}" for x in chk["cant"] + chk["fix"]] + [f"⚠ {sentence(x)[:-1]}" for x in chk["warn"]]
    return lines + [f"- {i}" for i in items]


def details_section(cfg, out, rules):
    lines = ["", "### Details", ""]
    vs, vr = out["vs_best"], out["vs_random"]
    if vs:
        lines.append(f"- CP against {out['best']}: z-test on mean per customer, p = {vs['p']:.4f}.")
    if vr:
        lines.append(f"- CP against random: p = {vr['p']:.4f}.")
    lines.append("- Link strength is Cramer's V of band by chosen variant within CP; a category's score is its "
                 "strongest stand-in.")
    for c in out["who"]["categories"]:
        lines.append(f"- {c['category']}: " + ", ".join(f"{s['name']} V = {s['v']:.2f}" for s in c["stand_ins"]))
    for comb in out["who"]["combined"]:
        lines.append(f"- Combined {comb['name']}: V = {comb['v']:.2f}")
    for r in out["bands"]:
        if r.get("test"):
            lines.append(f"- {r['stand_in']} {r['band']}: agreement p = {r['test']['p']:.4f} "
                         f"(judged at {rules['alpha']} / {sum(1 for x in out['bands'] if x.get('test'))})")
    return lines


def render(cfg, out, rules, details=False):
    lines = [f"## Contextual personalisation report: {cell(cfg['name'])}", "", headline(cfg, out, rules)]
    if out["decision"] == "cant_evaluate" and out["checks"]["cant"]:
        lines += who_section(cfg, out, rules) + personalising_section(cfg, out) + checks_section(cfg, out, rules)
        return "\n".join(lines)
    lines += scorecard(cfg, out, rules)
    if out["decision"] == "fix_first":
        lines += checks_section(cfg, out, rules)
        return "\n".join(lines)
    lines += (personalising_section(cfg, out) + who_section(cfg, out, rules) + right_section(cfg, out, rules) +
              gain_section(cfg, out) + exploration_section(cfg, out) + checks_section(cfg, out, rules))
    if details:
        lines += details_section(cfg, out, rules)
    return "\n".join(lines)


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # names can hold any character; Windows consoles default to cp1252
    ap = argparse.ArgumentParser(description="Report on one Engagement contextual personalisation test (prints Markdown).")
    ap.add_argument("counts", nargs="?", help="JSON file of counts per group, variant and band")
    ap.add_argument("--example", action="store_true", help="print an example input file and exit")
    ap.add_argument("--details", action="store_true", help="add p-values and every stand-in's link strength")
    ap.add_argument("--json", action="store_true", help="print the result as JSON instead of Markdown")
    args = ap.parse_args()
    if args.example:
        print(json.dumps(EXAMPLE, indent=2))
        return
    if not args.counts:
        ap.error("give a counts JSON file, or --example")
    rules = json.loads(RULES.read_text(encoding="utf-8"))
    cfg = load(args.counts)
    out = analyse(cfg, rules)
    if args.json:
        print(json.dumps(out, indent=2))
    else:
        print(render(cfg, out, rules, args.details))


if __name__ == "__main__":
    main()
