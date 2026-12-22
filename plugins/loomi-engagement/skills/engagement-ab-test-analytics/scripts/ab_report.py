#!/usr/bin/env python3
"""Full results report for one Engagement A/B test, from aggregate counts.

Standard library only. No network access. Thresholds come from
references/rules.json. Prints a short Markdown report. --details adds the full
statistics, --json prints everything as data.

Run with --example for the input format (--example one_off for a single send
that has finished). Per variant, every count is unique
customers who were in that variant only:
    reached       delivered (email), shown (weblayer), assigned (scenario split)
    buyers        bought inside the attribution window
    orders, revenue, revenue_sq (sum of each order value squared)
    opened, clicked, unsubscribed, complained, bounced    optional
    goal          reached a goal other than a purchase, such as signing up (with metric "goal")
For the whole test:
    schedule        ongoing (still sending: needs days_run, and planned_days if set)
                    or one_off (sent once, or a scenario or campaign that has stopped
                    sending: needs days_since_last_send and attribution_days)
For the whole test, optional:
    traffic         customers or deliveries per variant in each period, oldest first
    differences     what differs between the variants, as short phrases
    distribution    fixed, auto-winner, auto-traffic, or ai-chosen (contextual personalisation)
    test_phase_only true when every count covers only an automatic winner's evaluation period
    control_sees_nothing  true for a built-in control group that is never shown anything
    same_content    true when two variants turned out to be identical
"""
import argparse
import json
import math
import sys
from itertools import combinations
from pathlib import Path
from statistics import NormalDist

RULES = Path(__file__).resolve().parent.parent / "references" / "rules.json"
NORM = NormalDist()
COUNTS = ("reached", "opened", "clicked", "goal", "buyers", "orders", "unsubscribed", "complained", "bounced")
METRICS = {"conversion": "buyers", "click": "clicked", "goal": "goal", "revenue": "revenue"}
HEADLINES = {
    "not_ab_test": "Not an A/B test: no winner",
    "fix_first": "Fix before deciding",
    "stop_harm": "Stop early: likely harm",
    "keep_running": "Keep running",
    "wait": "Wait for the attribution window to close",
    "keep_control": "Keep the control",
    "call_winner": "Call the winner",
    "tied_winners": "No single winner: the leading variants are too close to separate",
    "trade_off": "Don't roll out yet: the winner costs you elsewhere",
    "inconclusive": "Inconclusive: no winner",
}
EXAMPLE = {
    "name": "Welcome email: discount vs no discount",
    "metric": "conversion",
    "control": "Control",
    "schedule": "ongoing",
    "days_run": 28,
    "planned_days": 28,
    "looks": 1,
    "attribution_days": 7,
    "distribution": "fixed",
    "currency": "$",
    "declared_variants": ["Control", "10% off"],
    "total_reached": 41350,
    "rollout_customers": 15000,
    "traffic": [{"Control": 10150, "10% off": 10210}, {"Control": 10250, "10% off": 10100}],
    "differences": ["button text: \"Start shopping\" became \"Get 10% off\"", "added a 10% discount code"],
    "same_content": False,
    "variants": [
        {"name": "Control", "planned_share": 50, "reached": 20400, "opened": 8160, "clicked": 1430, "buyers": 612,
         "orders": 655, "revenue": 52400, "revenue_sq": 6288000, "unsubscribed": 61, "complained": 12},
        {"name": "10% off", "planned_share": 50, "reached": 20310, "opened": 8205, "clicked": 1726, "buyers": 731,
         "orders": 789, "revenue": 60750, "revenue_sq": 7001000, "unsubscribed": 66, "complained": 14},
    ],
}
EXAMPLE_ONE_OFF = {
    **{k: v for k, v in EXAMPLE.items() if k not in ("days_run", "planned_days", "looks", "traffic")},
    "name": "Spring sale email: two subject lines",
    "schedule": "one_off",
    "days_since_last_send": 12,
    "attribution_days": 7,
}


def fail(msg):
    sys.exit(f"error: {msg}")


# ---------- input ----------

def number(value, where, whole=False):
    """None, or a finite number of 0 or more. Anything else stops the run."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        fail(f"{where} must be a number of 0 or more, not {value!r}")
    if whole and value != int(value):
        fail(f"{where} must be a whole number, not {value!r}")
    return int(value) if whole else float(value)


def load(path):
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as e:
        fail(f"can't read {path}: {e.strerror}")
    except ValueError as e:
        fail(f"{path} isn't valid JSON: {e}")
    if not isinstance(raw, dict) or not isinstance(raw.get("variants"), list) or len(raw["variants"]) < 2:
        fail("give an object with at least two variants")
    cfg = {"name": "A/B test", "metric": "conversion", "schedule": "ongoing", "distribution": "fixed",
           "currency": "", **raw}
    for key, allowed in (("metric", tuple(METRICS)), ("schedule", ("ongoing", "one_off")),
                         ("distribution", ("fixed", "auto-winner", "auto-traffic", "ai-chosen"))):
        if cfg[key] not in allowed:
            fail(f"{key} must be one of {', '.join(allowed)}")
    for key in ("days_run", "planned_days", "looks", "days_since_last_send", "attribution_days",
                "total_reached", "rollout_customers"):
        cfg[key] = number(cfg.get(key), key)
    cfg["variants"] = [load_variant(v) for v in raw["variants"]]
    if not isinstance(cfg.get("goal_label") or "", str):
        fail("goal_label must be text")
    cfg["goal_label"] = cfg.get("goal_label") or "Reached the goal"
    names = [v["name"] for v in cfg["variants"]]
    cfg["traffic"] = [{n: number(period.get(n, 0), f"traffic {n}") or 0 for n in names}
                      for period in raw.get("traffic") or []]
    if len(set(names)) != len(names):
        fail("variant names must be different")
    if cfg.get("control") is not None and cfg["control"] not in names:
        fail(f"control {cfg['control']!r} is not one of the variants")
    cfg["switched"] = None
    if cfg["schedule"] == "ongoing" and cfg["days_since_last_send"] is not None:
        if cfg["attribution_days"] is None:
            fail("days_since_last_send was given for an ongoing test: give attribution_days too, so the script can "
                 "tell whether it has stopped sending")
    if cfg["schedule"] == "ongoing" and cfg["days_run"] is None:
        fail("an ongoing test needs days_run")
    if cfg["schedule"] == "one_off" and None in (cfg["days_since_last_send"], cfg["attribution_days"]):
        fail("a one-off send needs days_since_last_send (whole days since the last customer entered the test) "
             "and attribution_days (the attribution window, such as 7); run --example one_off for the format")
    return cfg


def load_variant(raw):
    if not isinstance(raw, dict) or not isinstance(raw.get("name"), str) or not raw["name"]:
        fail("every variant needs a name")
    name = raw["name"]
    v = {"name": name, "planned_share": number(raw.get("planned_share"), f"{name} planned_share")}
    for key in COUNTS:
        v[key] = number(raw.get(key), f"{name} {key}", whole=True)
    for key in ("revenue", "revenue_sq"):
        v[key] = number(raw.get(key), f"{name} {key}")
    for key in ("opened", "clicked", "goal", "buyers", "unsubscribed", "complained", "bounced"):
        if v[key] is not None and v["reached"] is not None and v[key] > v["reached"]:
            fail(f"{name}: {key} ({v[key]}) is more than reached ({v['reached']}); both must count the same customers")
    if v["orders"] is not None and v["buyers"] is not None and v["orders"] < v["buyers"]:
        fail(f"{name}: fewer orders than buyers")
    return v


# ---------- statistics ----------

def ratio(a, b):
    return a / b if a is not None and b else None


def compare(diff, base, se_test, se_ci, alpha):
    """Two-sided z-test of a difference, with the expected gain if better and loss if worse."""
    def rel(x):
        return x / base if base else None

    z = diff / se_test if se_test > 0 else 0.0
    half = NORM.inv_cdf(1 - alpha / 2) * se_ci
    better = NORM.cdf(diff / se_ci) if se_ci > 0 else 0.5
    density = se_ci * NORM.pdf(diff / se_ci) if se_ci > 0 else 0.0
    p = 2 * NORM.cdf(-abs(z))
    return {"diff": diff, "low": diff - half, "high": diff + half,
            "lift": rel(diff), "lift_low": rel(diff - half), "lift_high": rel(diff + half),
            "p": p, "chance_better": better,
            "gain_if_better": rel(diff + density / better) if better > 1e-9 else None,
            "loss_if_worse": rel(diff - density / (1 - better)) if better < 1 - 1e-9 else None,
            "better": p < alpha and diff > 0, "worse": p < alpha and diff < 0}


def compare_rate(a, b, key, alpha, min_events):
    """Rate of b against rate of a. None when there's too little data to test."""
    n1, n2, c1, c2 = a["reached"], b["reached"], a[key], b[key]
    if not n1 or not n2 or c1 is None or c2 is None:
        return None
    pool = (c1 + c2) / (n1 + n2)
    if min(n1, n2) * min(pool, 1 - pool) < min_events:
        return None
    p1, p2 = c1 / n1, c2 / n2
    return compare(p2 - p1, p1, math.sqrt(pool * (1 - pool) * (1 / n1 + 1 / n2)),
                   math.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2), alpha)


def revenue_variance(v, order_cv):
    """Variance of revenue per reached customer, from aggregates.

    Treats order values as independent, and a buyer's orders after the first as Poisson.
    """
    buyers, orders = v["buyers"], v["orders"] or v["buyers"]
    mean_order, per_buyer = v["revenue"] / orders, orders / buyers
    if v["revenue_sq"] is not None:
        var_order = max(v["revenue_sq"] / orders - mean_order ** 2, 0.0)
    else:
        var_order = (order_cv * mean_order) ** 2
    second_moment = per_buyer * var_order + mean_order ** 2 * (per_buyer ** 2 + per_buyer - 1)
    return max(buyers / v["reached"] * second_moment - (v["revenue"] / v["reached"]) ** 2, 0.0)


def compare_revenue(a, b, alpha, rules):
    if any(not v["reached"] or v["revenue"] is None or (v["buyers"] or 0) < rules["min_events"] for v in (a, b)):
        return None
    cv = rules["default_order_cv"]
    se = math.sqrt(revenue_variance(a, cv) / a["reached"] + revenue_variance(b, cv) / b["reached"])
    base = a["revenue"] / a["reached"]
    return compare(b["revenue"] / b["reached"] - base, base, se, se, alpha)


def compare_metric(metric, a, b, alpha, rules):
    if metric == "revenue":
        return compare_revenue(a, b, alpha, rules)
    return compare_rate(a, b, METRICS[metric], alpha, rules["min_events"])


def sample_needed(metric, base, alpha, rules):
    """Customers per variant needed to detect min_lift over the baseline variant."""
    zs = NORM.inv_cdf(1 - alpha / 2) + NORM.inv_cdf(rules["power"])
    if metric == "revenue":
        if not base["buyers"] or not base["revenue"]:
            return None
        delta = base["revenue"] / base["reached"] * rules["min_lift"]
        return math.ceil(2 * revenue_variance(base, rules["default_order_cv"]) * zs ** 2 / delta ** 2)
    p = ratio(base[METRICS[metric]], base["reached"])
    if not p or p * (1 + rules["min_lift"]) >= 1:
        return None
    p2 = p * (1 + rules["min_lift"])
    return math.ceil((p * (1 - p) + p2 * (1 - p2)) * zs ** 2 / (p2 - p) ** 2)


def chi2_tail(x, dof):
    """Upper tail of chi-square, by the recurrence on degrees of freedom."""
    if x <= 0:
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


def split_check(variants):
    if any(not v["planned_share"] or not v["reached"] for v in variants):
        return None
    total, shares = sum(v["reached"] for v in variants), sum(v["planned_share"] for v in variants)
    planned = [v["planned_share"] / shares for v in variants]
    stat = sum((v["reached"] - total * s) ** 2 / (total * s) for v, s in zip(variants, planned))
    return {"p": chi2_tail(stat, len(variants) - 1),
            "shares": [{"name": v["name"], "actual": v["reached"] / total, "planned": s}
                       for v, s in zip(variants, planned)]}


def traffic_shift(periods):
    """How far the variants' shares of traffic moved between the first and last period."""
    if len(periods) < 2:
        return None
    first, last = periods[0], periods[-1]
    n1, n2 = sum(first.values()), sum(last.values())
    if not n1 or not n2:
        return None
    stat = 0.0
    for name in first:
        both = first[name] + last[name]
        for got, n in ((first[name], n1), (last[name], n2)):
            if both:
                stat += (got - both * n / (n1 + n2)) ** 2 / (both * n / (n1 + n2))
    return {"p": chi2_tail(stat, len(first) - 1),
            "moved": max(abs(first[name] / n1 - last[name] / n2) for name in first)}


def compare_order_value(a, b, alpha, rules):
    """Average order value. Needs revenue_sq: the spread can't be assumed here.

    The evidence is counted in buyers, not orders: one order can write several purchase events, and those
    aren't independent. Too few buyers are never tested, so no line contradicts the note under the table.
    """
    if any(v["revenue_sq"] is None or not v["revenue"] or not v["orders"]
           or (v["buyers"] or 0) < rules["min_buyers_money"] for v in (a, b)):
        return None
    mean = [v["revenue"] / v["orders"] for v in (a, b)]
    se = math.sqrt(sum(max(v["revenue_sq"] / v["orders"] - m ** 2, 0.0) / v["buyers"] for v, m in zip((a, b), mean)))
    return compare(mean[1] - mean[0], mean[0], se, se, alpha)


# ---------- decision ----------

def data_problems(cfg, split, mixed, shift, rules):
    """Reasons the figures can't be judged at all."""
    key, names, out = METRICS[cfg["metric"]], [v["name"] for v in cfg["variants"]], []
    if cfg.get("same_content"):
        out.append("**Identical versions.** At least two variants have exactly the same content, so neither can truly "
                   "beat the other.")
    for v in cfg["variants"]:
        if not v["reached"]:
            out.append(f"**No customers in {v['name']}.** Check the variant name and that it's tracked.")
        elif v[key] is None or (cfg["metric"] == "revenue" and v["buyers"] is None):
            out.append(f"**Missing figures.** {v['name']} has none for the primary metric ({cfg['metric']}).")
    control = next((v for v in cfg["variants"] if v["name"] == cfg.get("control")), None)
    if control and cfg["metric"] in ("click", "goal") and control["reached"] and not control[key] \
            and any(v[key] for v in cfg["variants"] if v is not control):
        out.append(f"**The control can't do this.** {control['name']} has no {primary_label(cfg).lower()} figures. A "
                   "built-in control group sees no change, so there's nothing for it to click. Use purchases or revenue "
                   "instead.")
    if control and cfg.get("control_sees_nothing") and any(control[k] for k in ("opened", "clicked", "goal")):
        out.append(f"**The control group has clicks.** {control['name']} is shown nothing, so it can't open, click or "
                   "sign up. Tracking is broken, or it's a custom control: find out which first.")
    declared = cfg.get("declared_variants")
    if declared:
        extra = [n for n in names if n not in declared]
        missing = [n for n in declared if n not in names]
        if extra:
            verb = "was used but isn't" if len(extra) == 1 else "were used but aren't"
            out.append(f"**Unexpected version.** {listed(extra)} {verb} in the test's current setup.")
        if missing:
            out.append(f"**Missing version.** {', '.join(missing)} is in the test's setup but not in these figures.")
    moved = shift and shift["p"] < rules["split_alpha"] and shift["moved"] > rules["shift_share"]
    if split and split["p"] < rules["split_alpha"] and not moved:
        out.append("**Uneven split.** The actual split doesn't match the planned split, so assignment or tracking may "
                   "be broken.")
    phase_only = cfg.get("test_phase_only") is True
    if moved and not phase_only and cfg["distribution"] != "auto-traffic":
        out.append("**Traffic moved during the test.** The variants' shares changed part-way, so they were seen at "
                   "different times. Use only the figures from before the change.")
    elif cfg["distribution"] == "auto-winner" and not phase_only and not shift:
        out.append("**Automatic winner not checked.** Engagement may have moved most traffic to one variant part-way. "
                   "Add the traffic per period, or use only the test phase.")
    if mixed and mixed["share"] > rules["mixed_block_share"]:
        out.append(f"**Mixed customers.** {mixed['share']:.0%} were in more than one variant. They're left out, so the "
                   "rest may not represent the audience.")
    return out


def guardrails(base, best, metric, rules):
    """Other figures on which the winner is significantly worse."""
    alpha, events = rules["alpha"], rules["min_events"]
    checks = [("revenue per customer", metric != "revenue" and compare_revenue(base, best, alpha, rules), "worse"),
              ("conversion", metric != "conversion" and compare_rate(base, best, "buyers", alpha, events), "worse"),
              # A higher rate is the bad direction for these two.
              ("unsubscribes", compare_rate(base, best, "unsubscribed", alpha, events), "better"),
              ("complaints", compare_rate(base, best, "complained", alpha, events), "better")]
    return [label for label, result, bad in checks if result and result[bad]]


STEPS = {
    "opens": "what people see before opening: subject line, sender, preheader or send time",
    "clicks": "the content itself: offer, wording, images, layout or button",
    "goal": "the content itself: offer, wording, images, layout, button or form",
    "purchases": "the offer, or what happens after the click",
    "order value": "the offer or the products shown: discount size, minimum spend or price level",
}


def explain(base, best, rules, goal_label="Reached the goal"):
    """Where in the journey the two differ, and what that points to. Evidence, not proof."""
    def rate(v, key, of):
        return {"reached": v[of], key: v[key]}

    events, tests = rules["min_events"], []
    opens = all(v["opened"] for v in (base, best))
    clicks = all(v["clicked"] is not None for v in (base, best))
    after_open = opens and clicks and all(v["clicked"] <= v["opened"] for v in (base, best))
    if opens:
        tests.append(("opens", "opened", "reached", "Opened"))
    if clicks:
        tests.append(("clicks", "clicked", "opened" if after_open else "reached",
                      "Clicked, of those who opened" if after_open else "Clicked"))
    if all(v["goal"] is not None for v in (base, best)):
        tests.append(("goal", "goal", "reached", goal_label))
    if all(v["buyers"] is not None for v in (base, best)):
        tests.append(("purchases", "buyers", "reached", "Bought"))
    alpha, steps = rules["alpha"] / (len(tests) + 1), []
    for step, key, of, label in tests:
        r = compare_rate(rate(base, key, of), rate(best, key, of), key, alpha, events)
        if r:
            steps.append({"step": step, "label": label, "from": base[key] / base[of], "to": best[key] / best[of],
                          "lift": r["lift"], "better": r["better"], "worse": r["worse"]})
    r = compare_order_value(base, best, alpha, rules)
    if r:
        steps.append({"step": "order value", "label": "Average order", "from": base["revenue"] / base["orders"],
                      "to": best["revenue"] / best["orders"], "lift": r["lift"],
                      "better": r["better"], "worse": r["worse"]})
    # The earliest step that moved. Purchases alone only say something once opens or clicks are ruled out.
    first = next((x["step"] for x in steps if x["better"]), None) or next((x["step"] for x in steps if x["worse"]), None)
    if first == "purchases" and not opens and not clicks and base["goal"] is None:
        first = None
    return {"from": base["name"], "to": best["name"], "steps": steps, "points_to": STEPS.get(first)}


def fading_lift(cfg, best, base):
    """Reason text when the last period's lift is under half the first's."""
    lifts = []
    for period in cfg.get("periods") or []:
        pair = [period.get(base), period.get(best)]
        if all(isinstance(x, list) and len(x) == 2 and x[0] and x[1] is not None for x in pair) and pair[0][1]:
            (n1, c1), (n2, c2) = pair
            lifts.append(c2 / n2 / (c1 / n1) - 1)
    if len(lifts) >= 2 and lifts[0] > 0 and lifts[-1] < lifts[0] / 2:
        return (f"{best} is ahead, but its lift went from {lifts[0]:+.0%} in the first period to {lifts[-1]:+.0%} "
                "in the last. It may be a novelty effect: run two more weeks and read it again.")
    return None


def analyse(cfg, rules):
    quiet = cfg["days_since_last_send"] if cfg["schedule"] == "ongoing" else None
    if quiet is not None and quiet > rules["stopped_after_days"] and quiet >= cfg["attribution_days"]:
        # Entered as still sending, but the last exposure says otherwise: judge it as a finished send.
        cfg["schedule"], cfg["switched"] = "one_off", quiet
    variants, metric, key = cfg["variants"], cfg["metric"], METRICS[cfg["metric"]]
    control = next((v for v in variants if v["name"] == cfg.get("control")), None)
    tests = [v for v in variants if v is not control]
    ongoing, days, warnings = cfg["schedule"] == "ongoing", cfg["days_run"], []
    if cfg["switched"] is not None:
        warnings.append(f"Entered as still sending, but the last customer entered {cfg['switched']:g} days ago, so it "
                        "is judged as a send that has finished.")
    elif quiet:
        warnings.append(f"The last customer entered {quiet:g} day{'' if quiet == 1 else 's'} ago. It is judged as still "
                        "sending: if it has stopped, run the report again as one_off.")

    if cfg["distribution"] == "ai-chosen":
        # Contextual personalisation picks a variant per customer, so the groups were never comparable.
        # Nothing is tested, so no lift or p-value can be quoted from --json or --details either.
        names = [v["name"] for v in variants]
        return {"name": cfg["name"], "metric": metric, "decision": "not_ab_test",
                "headline": HEADLINES["not_ab_test"],
                "reason": "AI chose which variant each customer got, so these figures can't show which one is better.",
                "winners": [], "leader": names[0], "rival": names[1], "confidence": None, "comparisons": [],
                "split": None, "mixed": None, "traffic_shift": None, "problems": [],
                "sample": {"have": None, "need": None, "days_to_go": None}, "warnings": [], "why": []}

    mixed = None
    if cfg["total_reached"]:
        left_out = int(cfg["total_reached"]) - sum(v["reached"] or 0 for v in variants)
        if left_out < 0:
            fail("total_reached is less than the variants added together; it must count every customer reached once")
        mixed = {"customers": left_out, "share": left_out / cfg["total_reached"]}
        if rules["mixed_warn_share"] < mixed["share"] <= rules["mixed_block_share"]:
            warnings.append(f"{mixed['share']:.0%} of customers were in more than one variant, so the result is "
                            "less reliable.")
    else:
        warnings.append("Customers who were in more than one variant weren't counted.")
    if cfg["distribution"] == "auto-traffic":
        warnings.append("Traffic moves between variants automatically, so they were seen at different times and the "
                        "planned split can't be checked. Treat the result as a guide.")
    split = split_check(variants) if cfg["distribution"] != "auto-traffic" else None
    shift = traffic_shift(cfg["traffic"])
    problems = data_problems(cfg, split, mixed, shift, rules)

    # Compare on the primary metric: against the control, or every pair when there isn't one.
    pairs = [(control, v) for v in tests] if control else list(combinations(variants, 2))
    alpha = rules["alpha"]
    if ongoing and (cfg["looks"] or 1) > 1 and not cfg["planned_days"]:
        alpha = rules["peeking_alpha"]
        warnings.append("Checked more than once with no planned end, so the bar is raised to 99% confidence.")
    alpha /= len(pairs)
    results = [{"from": a["name"], "to": b["name"], "result": compare_metric(metric, a, b, alpha, rules)}
               for a, b in pairs]
    for a, b in pairs:
        for x, y in ((a, b), (b, a)):
            r = compare_rate(x, y, "bounced", alpha, rules["min_events"])
            if r and r["better"]:  # a higher bounce rate is the bad direction
                warnings.append(f"{y['name']} bounced more than {x['name']} ({ratio(y['bounced'], y['reached']):.1%} against "
                                f"{ratio(x['bounced'], x['reached']):.1%}). That points to deliverability, not content: "
                                "check the sender, links and spam triggers.")
    busy = [v for v in variants if (ratio(v["clicked"], v["reached"]) or 0) > rules["high_click_share"]]
    if busy:
        rates = ", ".join("{:.0%} for {}".format(v["clicked"] / v["reached"], v["name"]) for v in busy)
        warnings.append(f"Clicked is unusually high ({rates}). "
                        "Automatic link previews and security scanners can register clicks, so many may not be people"
                        + (": this test is judged on clicks, so treat its result with care." if metric == "click" else
                           ". Judge on purchases or a goal instead."))
    heavy = [v for v in variants if v["buyers"] and v["orders"] and v["orders"] / v["buyers"] > rules["orders_per_buyer_warn"]]
    if heavy:
        warnings.append(f"Each buyer averaged {max(v['orders'] / v['buyers'] for v in heavy):.1f} orders in the window. If "
                        "the project writes a purchase event at each order status change, orders and revenue are "
                        "counted more than once: count one status only (step 3).")
    if not problems and any(r["result"] is None for r in results):
        warnings.append("There's too little data to test every comparison.")

    def beats(a, b):
        result = compare_metric(metric, b, a, alpha, rules)
        return bool(result and result["better"])

    ranked = sorted(variants, key=lambda v: ratio(v[key], v["reached"]) or 0.0, reverse=True)
    baseline = control or ranked[-1]
    # For the reader: the leader against the control, or against the runner-up when there isn't one.
    leader = next(v for v in ranked if v is not control)
    rival = control or ranked[1]
    have = min(v["reached"] or 0 for v in variants)
    need = None if problems else sample_needed(metric, baseline, alpha, rules)
    wait = math.ceil((need - have) * days / have) if ongoing and need and days and need > have else None
    out = {"name": cfg["name"], "metric": metric, "confidence": 1 - alpha, "comparisons": results, "split": split,
           "mixed": mixed, "traffic_shift": shift, "problems": problems, "leader": leader["name"],
           "rival": rival["name"], "sample": {"have": have, "need": need, "days_to_go": wait}, "warnings": warnings,
           "why": [], "small_win": None, "fragile": False, "not_worse": []}

    def done(code, reason, winners=()):
        ahead = [v for v in variants if v["name"] in winners and v is not rival] or [leader]
        why = [] if problems else [explain(rival, v, rules, cfg["goal_label"]) for v in ahead]
        return {**out, "decision": code, "headline": HEADLINES[code], "reason": reason, "winners": list(winners),
                "why": why}

    if problems:
        return done("fix_first", "No variant has won: these figures can't be compared fairly.")

    # Has it finished?
    if ongoing:
        if days % 7 and days < rules["whole_weeks_days"]:
            warnings.append(f"{days:g} days isn't a whole number of weeks, so weekdays aren't evenly covered.")
        target = max(rules["min_days"], cfg["planned_days"] or 0)
        if days < target:
            if control and days >= rules["min_days_harm"]:
                level = rules["harm_alpha"] / len(tests)
                harmed = [v["name"] for v in tests
                          if (compare_metric(metric, control, v, level, rules) or {}).get("worse")]
                if len(harmed) == len(tests):
                    return done("stop_harm", f"{' and '.join(harmed)} {'is' if len(harmed) == 1 else 'are'} clearly "
                                "worse than the control, beyond early randomness.")
                if harmed:
                    warnings.append(f"Already clearly worse than the control: {', '.join(harmed)}.")
            return done("keep_running", f"{days:g} of {target:g} days done. Calling it now risks a false result, "
                        "whatever the figures say.")
    elif cfg["days_since_last_send"] < cfg["attribution_days"]:
        return done("wait", f"{cfg['days_since_last_send']:g} of {cfg['attribution_days']:g} days have passed since "
                    "the last send, so results are still coming in.")

    # Who won?
    contenders = [v for v in ranked if v is not baseline and beats(v, baseline)]
    if control and not contenders and all(beats(control, v) for v in tests):
        return done("keep_control", "The control is significantly better than every variant.", [control["name"]])
    if contenders:
        best = contenders[0]
        fading = ongoing and fading_lift(cfg, best["name"], baseline["name"])
        if fading:
            return done("keep_running", fading)
        hurt = guardrails(baseline if control else ranked[1], best, metric, rules)
        if hurt:
            return done("trade_off", f"{best['name']} wins on {metric} but is significantly worse on "
                        f"{' and '.join(hurt)}.", [best["name"]])
        ties = [v["name"] for v in (contenders if control else ranked) if v is not best and not beats(best, v)]
        if ties:
            group = [best["name"]] + ties
            out["not_worse"] = not_worse(variants, control, ranked, metric, alpha, rules, group)
            return done("tied_winners", f"{' and '.join(group)} can't be separated. Pick the cheaper or simpler one, "
                        "or test them against each other.", group)
        won = compare_metric(metric, baseline if control else ranked[1], best, alpha, rules)
        if won["lift"] is not None and won["lift"] < rules["min_worthwhile_lift"]:
            out["small_win"] = won["lift"]
        if won["p"] > alpha * rules["fragile_p_ratio"]:
            out["fragile"] = True
            warnings.append("Only just significant. Winners like this usually do worse once rolled out, so plan on the "
                            "cautious end of the range.")
        return done("call_winner", f"{best['name']} is significantly better than "
                    f"{control['name'] if control else 'every other variant'}.", [best["name"]])
    out["not_worse"] = not_worse(variants, control, ranked, metric, alpha, rules)
    if need and have >= need:
        return done("inconclusive", f"There was enough data to find a {rules['min_lift']:.0%} lift and none showed, "
                    "so any real difference is probably small.")
    if wait and wait <= rules["max_wait_days"]:
        return done("keep_running", f"Not significant yet. About {wait} more days would reach the sample needed.")
    return done("inconclusive", "The difference could be chance."
                + (f" The smallest variant reached {have:,} customers, and finding a {rules['min_lift']:.0%} lift "
                   f"needs about {need:,} in each." if need else ""))


def not_worse(variants, control, ranked, metric, alpha, rules, among=None):
    """Variants that are at most not_worse_margin worse than the reference: safe to switch to when nothing wins."""
    ref = control or ranked[0]
    if among:
        ref = next(v for v in ranked if v["name"] in among)
    found = []
    for v in variants:
        if v is ref or (among and v["name"] not in among):
            continue
        r = compare_metric(metric, ref, v, alpha, rules)
        if r and r["lift_low"] is not None and r["lift_low"] > -rules["not_worse_margin"] and not r["worse"]:
            found.append({"name": v["name"], "than": ref["name"], "low": r["lift_low"], "high": r["lift_high"]})
    return found


def revenue_impact(cfg, out, rules):
    """Bloomreach's revenue uplift: (RPV variant - RPV baseline) x reach of the variant."""
    if out["decision"] == "fix_first":
        return []
    by_name, rows = {v["name"]: v for v in cfg["variants"]}, []
    for c in out["comparisons"]:
        a, b = by_name[c["from"]], by_name[c["to"]]
        r = compare_revenue(a, b, 1 - out["confidence"], rules)
        if r:
            scale = {"during": b["reached"], "rollout": cfg["rollout_customers"]}
            rows.append({"from": a["name"], "to": b["name"],
                         **{k: [r[x] * n for x in ("diff", "low", "high")] for k, n in scale.items() if n}})
    return rows


# ---------- output ----------

PRIMARY = {"conversion": "Bought", "click": "Clicked", "revenue": "Revenue per customer"}


def primary_label(cfg):
    return cfg["goal_label"] if cfg["metric"] == "goal" else PRIMARY[cfg["metric"]]


def pct(x, digits=1):
    return "n/a" if x is None else f"{x:.{digits}%}"


def signed(x, digits=0):
    if x is None:
        return "n/a"
    text = f"{x:+.{digits}%}"
    return text[1:] if float(text[1:-1]) == 0 else text


def cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def listed(items):
    items = list(items)
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


class Report:
    def __init__(self, cfg, out, rules):
        self.cfg, self.out, self.rules = cfg, out, rules
        self.variants, self.currency = cfg["variants"], cell(cfg["currency"])
        self.by_name = {v["name"]: v for v in self.variants}
        self.leader, self.rival = self.by_name[out["leader"]], self.by_name[out["rival"]]

    def money(self, x, digits=2):
        return "n/a" if x is None else f"{self.currency}{x:,.{digits}f}"

    def change(self, triple):
        mid, low, high = (f"{'-' if x < 0 else '+'}{self.currency}{abs(x):,.0f}" for x in triple)
        return f"{mid} (likely {low} to {high})"

    def primary_value(self, v, unit=True):
        if self.cfg["metric"] == "revenue":
            return f"{self.money(ratio(v['revenue'], v['reached']))}{' per customer' * unit}"
        rate = pct(ratio(v[METRICS[self.cfg["metric"]]], v["reached"]))
        return f"{rate} {primary_label(self.cfg).lower()}" if unit else rate

    def pair(self, a, b):
        """The comparison of b with a, whichever way round it was worked out."""
        return compare_metric(self.cfg["metric"], a, b, 1 - self.out["confidence"], self.rules)

    def headline(self):
        out = self.out
        if out["decision"] == "call_winner":
            lift = self.pair(self.rival, self.leader)["lift"]
            size = f", a {signed(lift).lstrip('+')} improvement" if lift is not None else ""
            return (f"**Winner: {cell(self.leader['name'])}.** {self.primary_value(self.leader)}, against "
                    f"{self.primary_value(self.rival, unit=False)} for {cell(self.rival['name'])}{size}. "
                    "The difference is statistically significant"
                    + (f", but small: check it's worth the change." if out["small_win"] is not None else "."))
        return f"**{out['headline']}.** {cell(out['reason'])}" + self.secondary()

    def secondary(self):
        """A significant difference on another step when the agreed metric found none: said, but not a winner."""
        if self.out["decision"] != "inconclusive" or not self.out["why"]:
            return ""
        primary = {"conversion": "purchases", "click": "clicks", "goal": "goal"}.get(self.cfg["metric"])
        moved = [x for w in self.out["why"] for x in w["steps"]
                 if (x["better"] or x["worse"]) and x["step"] not in (primary, "opens")]
        if not moved:
            return ""
        w = self.out["why"][0]

        def value(x, v):
            return self.money(v) if x["step"] == "order value" else pct(v)

        said = []
        for x in moved:
            hi, lo = (w["to"], w["from"]) if x["better"] else (w["from"], w["to"])
            top, low = (x["to"], x["from"]) if x["better"] else (x["from"], x["to"])
            said.append(f"{x['label']}: {cell(hi)} {value(x, top)} against {value(x, low)} for {cell(lo)} "
                        f"({signed(top / low - 1)})")
        agreed = {"conversion": "purchases", "click": "clicks", "revenue": "revenue per customer"}.get(
            self.cfg["metric"], self.cfg["goal_label"].lower())
        steps = "Another step differs" if len(said) == 1 else "Other steps differ"
        return (f" {steps} by a statistically significant margin. {listed(said)}. That doesn't make a winner: the "
                f"measure agreed before the test was {agreed}.")

    def scorecard(self):
        won = self.out["winners"] if self.out["decision"] != "trade_off" else []

        def share(key):
            return lambda v: pct(ratio(v[key], v["reached"]))

        rows = [("Customers", lambda v: "n/a" if v["reached"] is None else f"{v['reached']:,}"),
                ("Opened", share("opened")), ("Clicked", share("clicked")),
                (self.cfg["goal_label"], share("goal")), ("Bought", share("buyers")),
                ("Average order", lambda v: self.money(ratio(v["revenue"], v["orders"]))),
                ("Revenue per customer", lambda v: self.money(ratio(v["revenue"], v["reached"]))),
                ("Total revenue", lambda v: self.money(v["revenue"], 0)),
                ("Unsubscribed", lambda v: pct(ratio(v["unsubscribed"], v["reached"]), 2)),
                ("Bounced", lambda v: pct(ratio(v["bounced"], v["reached"]), 2)),
                ("Spam complaints", lambda v: pct(ratio(v["complained"], v["reached"]), 2))]
        names = [cell(v["name"]) + (" (winner)" if won == [v["name"]] else "") for v in self.variants]
        lines = ["| | " + " | ".join(names) + " |", "|---" * (len(names) + 1) + "|"]
        for label, show in rows:
            cells = [show(v) for v in self.variants]
            if all(c == "n/a" for c in cells):
                continue
            if label == primary_label(self.cfg):
                label, cells = f"**{label}**", [f"**{c}**" for c in cells]
            lines.append(f"| {label} | " + " | ".join(cells) + " |")
        few = [v for v in self.variants if v["buyers"] is not None and v["revenue"] is not None
               and v["buyers"] < self.rules["min_buyers_money"]]
        if few:
            counts = listed("{:,} buyers for {}".format(v["buyers"], cell(v["name"])) for v in few)
            lines += ["", f"*Only {counts}: average order "
                      "and revenue per customer rest on too few people to compare, so don't quote the difference.*"]
        return lines

    def is_it_real(self):
        if self.cfg.get("control"):
            pairs = [(self.rival, v) for v in self.variants if v is not self.rival]
        else:
            pairs = [(v, self.leader) for v in self.variants if v is not self.leader]
        lines = ["### Is the difference real?", "",
                 f"| {cell(primary_label(self.cfg))} | Lift | Likely range | Chance it's better | Statistically significant? |",
                 "|---|---|---|---|---|"]
        for a, b in pairs:
            r, head = self.pair(a, b), f"| {cell(b['name'])} vs {cell(a['name'])} | "
            if r is None:
                lines.append(head + "too little data | | | |")
                continue
            chance = min(max(r["chance_better"], 0.01), 0.99)
            verdict = "Yes" if r["better"] else "Yes, worse" if r["worse"] else "No"
            lines.append(head + f"{signed(r['lift'])} | {signed(r['lift_low'])} to {signed(r['lift_high'])} | "
                         f"{'over ' if r['chance_better'] > 0.99 else 'under ' if r['chance_better'] < 0.01 else ''}"
                         f"{chance:.0%} | {verdict} |")
        margin = self.rules["not_worse_margin"]
        for x in self.out.get("not_worse") or []:
            lines += ["", f"**Safe to switch:** {cell(x['name'])} is unlikely to be more than {margin:.0%} worse than "
                      f"{cell(x['than'])} (likely range {signed(x['low'])} to {signed(x['high'])})."]
        return lines

    def why(self):
        lines, several = [], len(self.out["why"]) > 1

        def show(x):
            values = [self.money(v) if x["step"] == "order value" else pct(v) for v in (x["to"], x["from"])]
            return f"{x['label'].lower()} ({values[0]} against {values[1]})"

        for why in self.out["why"]:
            steps, rival = why["steps"], cell(why["from"])
            better, worse = [x for x in steps if x["better"]], [x for x in steps if x["worse"]]
            level = [x for x in steps if not x["better"] and not x["worse"]]
            if several and steps:
                lines += [""] * bool(lines) + [f"**{cell(why['to'])}**", ""]
            if better:
                lines.append(f"- **Better than {rival} on:** {listed(show(x) for x in better)}.")
            if worse:
                lines.append(f"- **Worse than {rival} on:** {listed(show(x) for x in worse)}.")
            if level and (better or worse):
                lines.append(f"- **No clear difference on:** {listed(x['label'].lower() for x in level)}.")
            if steps and not better and not worse:
                lines.append(f"- **Against {rival}:** no clear difference at any step, so customers behaved much the same.")
            if why["points_to"]:
                lines.append(f"- **What that points to:** {why['points_to']}.")
        if not lines:
            return []
        differences = [cell(d) for d in self.cfg.get("differences") or []]
        lines += [""] * several
        bullet = "" if several else "- "
        if differences:
            lines.append(f"{bullet}**What was different:** {'; '.join(differences)}.")
            if len(differences) > 1 and self.out["winners"]:
                lines += [""] * several
                lines.append(f"{bullet}**Caution:** several things changed at once, so the test can't show which one "
                             "mattered.")
        else:
            lines.append(f"{bullet}**What was different:** the variants' content hasn't been compared.")
        title = "Why did it win?" if self.out["decision"] in ("call_winner", "trade_off") else "Why this result?"
        return ["", f"### {title}", ""] + lines

    def worth(self):
        winners = [n for n in self.out["winners"] if n != self.cfg.get("control")]
        rows = [i for i in revenue_impact(self.cfg, self.out, self.rules)
                if i["to"] in winners and i["from"] == self.rival["name"]
                or i["from"] in winners and i["to"] == self.rival["name"] and not self.cfg.get("control")]
        lines = []
        for i in rows:
            flip = i["to"] not in winners  # worked out the other way round when there's no control
            key = "rollout" if "rollout" in i else "during"
            triple = [-i[key][0], -i[key][2], -i[key][1]] if flip else i[key]
            name, other = (i["from"], i["to"]) if flip else (i["to"], i["from"])
            scope = f"for every {self.cfg['rollout_customers']:,.0f} customers" if key == "rollout" else "during the test"
            proven = "" if triple[1] > 0 or triple[2] < 0 else " Not proven: it could be zero."
            lines.append(f"- **{cell(name)}:** {self.change(triple)} revenue {scope}, compared with {cell(other)}.{proven}")
        if lines and self.out.get("fragile"):
            lines.append("- **Expect less:** the win only just passed, so the real gain is probably nearer the low end.")
        return ["", "### What is it worth?", ""] + lines if lines else []

    def trust(self):
        out, good, care = self.out, [], [cell(w) for w in self.out["warnings"]]
        if out["split"] and out["split"]["p"] >= self.rules["split_alpha"]:
            good.append("customers were split as planned")
        if out["mixed"] and out["mixed"]["share"] <= self.rules["mixed_warn_share"]:
            good.append("no one was in more than one variant" if not out["mixed"]["customers"] else
                        f"only {out['mixed']['share']:.1%} were in more than one variant (left out)")
        need = out["sample"]["need"]
        if need and out["sample"]["have"] >= need:
            good.append("there were enough customers")
        elif need and not out["winners"]:
            care.append(f"Finding a {self.rules['min_lift']:.0%} lift reliably needs about {need:,} customers per variant. "
                        f"The smallest here has {out['sample']['have']:,}.")
        if not out["split"] and not out["problems"] and self.cfg["distribution"] != "auto-traffic":
            care.append("The split wasn't checked: planned shares are missing.")
        lines = ["", "### Can you trust this test?", ""]
        if out["problems"]:
            return lines + ["**No.** Fix these first:", ""] + [f"{n}. {cell(p)}" for n, p in enumerate(out["problems"], 1)]
        checks = listed(good) if good else ""
        verdict = "**Mostly.**" if care else "**Yes.**"
        lines.append(f"{verdict} {checks[:1].upper()}{checks[1:]}." if checks else verdict)
        return lines + ([""] + [f"- {c}" for c in care] if care else [])

    def ai_chosen(self):
        lines = ["", "### Why can't this pick a winner?", "",
                 "- **The groups aren't alike.** AI gives each variant to the customers it expects to respond, so a higher "
                 "rate may come from who got it, not from the variant.",
                 "- **Customers can be in more than one column.** AI can choose a different variant each time."]
        if self.cfg.get("differences"):
            lines.append(f"- **What was different:** {'; '.join(cell(d) for d in self.cfg['differences'])}.")
        return lines + ["", "### What to do instead", "",
                        "- **To find the better variant:** run an A/B test that splits customers at random.",
                        "- **To judge the AI:** compare it with the best single variant from its random comparison group."]

    def details(self):
        out, rules = self.out, self.rules
        lines = ["", "### Detailed statistics", "",
                 "| Comparison | Lift | Range | p-value | Expected lift if better | Expected loss if worse |",
                 "|---|---|---|---|---|---|"]
        for c in out["comparisons"]:
            r, head = c["result"], f"| {cell(c['to'])} vs {cell(c['from'])} | "
            if r is None:
                lines.append(head + "not tested | | | | |")
                continue
            p = "<0.001" if r["p"] < 0.001 else f"{r['p']:.3f}"
            lines.append(head + f"{signed(r['lift'], 1)} | {signed(r['lift_low'], 1)} to {signed(r['lift_high'], 1)} | {p} | "
                         f"{signed(r['gain_if_better'], 1)} | {signed(r['loss_if_worse'], 1)} |")
        test = ("z-test on revenue per customer" if self.cfg["metric"] == "revenue" else
                "two-proportion z-test. With two variants it gives the same answer as a chi-square test")
        lines += ["", f"- **Test:** {test}.",
                  f"- **Confidence level:** {out['confidence']:.1%} per comparison"
                  + (f", stricter than {1 - rules['alpha']:.0%} because there are {len(out['comparisons'])}."
                     if len(out["comparisons"]) > 1 else ".")]
        if out["split"]:
            shares = ", ".join(f"{cell(x['name'])} {x['actual']:.1%} (planned {x['planned']:.0%})"
                               for x in out["split"]["shares"])
            lines.append(f"- **Split check (chi-square):** p = {out['split']['p']:.3f}. {shares}.")
        if out["traffic_shift"]:
            lines.append(f"- **Traffic over time (chi-square):** p = {out['traffic_shift']['p']:.3f}. Shares moved by up to "
                         f"{out['traffic_shift']['moved']:.1%} of traffic.")
        if out["mixed"]:
            lines.append(f"- **In more than one variant:** {out['mixed']['customers']:,} ({out['mixed']['share']:.1%}).")
        if any(v["revenue"] is not None for v in self.variants):
            measured = all(v["revenue_sq"] is not None for v in self.variants)
            lines.append("- **Order value spread:** " + ("measured from the orders." if measured else
                         f"assumed (standard deviation {rules['default_order_cv']:g} x the mean)."))
        for i in revenue_impact(self.cfg, out, rules):
            lines.append(f"- **Revenue, {cell(i['to'])} vs {cell(i['from'])}:** {self.change(i['during'])} during the test.")
        return lines


def render(cfg, out, rules, details=False):
    r = Report(cfg, out, rules)
    lines = [f"## A/B test results: {cell(cfg['name'])}", "", r.headline(), ""] + r.scorecard()
    if out["decision"] == "not_ab_test":
        return "\n".join(lines + r.ai_chosen())
    if out["problems"]:
        # Gaps in unfair data aren't results, so no lifts are shown.
        lines += r.trust()
    else:
        lines += [""] + r.is_it_real() + r.why() + r.worth() + r.trust()
    return "\n".join(lines + (r.details() if details else []))


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # names can hold any character; Windows consoles default to cp1252
    ap = argparse.ArgumentParser(description="Results report for one Engagement A/B test (prints Markdown).")
    ap.add_argument("counts", nargs="?", help="JSON file of counts per variant")
    ap.add_argument("--example", nargs="?", const="ongoing", choices=("ongoing", "one_off"),
                    help="print an example input file and exit: ongoing (default) or one_off")
    ap.add_argument("--details", action="store_true", help="add p-values, test names and every comparison")
    ap.add_argument("--json", action="store_true", help="print the result as JSON instead of Markdown")
    args = ap.parse_args()
    if args.example:
        print(json.dumps(EXAMPLE if args.example == "ongoing" else EXAMPLE_ONE_OFF, indent=2))
        return
    if not args.counts:
        ap.error("give a counts JSON file, or --example")
    rules = json.loads(RULES.read_text(encoding="utf-8"))
    cfg = load(args.counts)
    out = analyse(cfg, rules)
    if args.json:
        print(json.dumps({**out, "revenue_impact": revenue_impact(cfg, out, rules)}, indent=2))
    else:
        print(render(cfg, out, rules, args.details))


if __name__ == "__main__":
    main()
