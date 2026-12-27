#!/usr/bin/env python3
"""Multi-touch revenue attribution for Bloomreach Engagement.

  queries  writes the EQL queries for a setup file
  report   turns the saved query results into the report

The queries make Engagement split each order's revenue between the channels
clicked before it, so only totals come back. Standard library only, no network.
"""
import argparse
import json
import math
import os
import re
import sys

RULES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "references", "rules.json")
DAY = 86400
FAR = 1000000000000  # seconds: stands for "no click in the window"
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
MODELS = [("last", "Last touch"), ("first", "First touch"), ("linear", "Linear"), ("decay", "Time decay"), ("position", "Position-based")]
MULTI = ("linear", "decay", "position")  # the models that can share one order between channels
CAMPAIGN_MODELS = ("last", "linear", "decay")

PRESETS = {
    "email": ("Email", "campaign", [["action_type", "=", "email"], ["status", "=", "clicked"]], "campaign_name"),
    "sms": ("SMS", "campaign", [["action_type", "in", ["sms", "mms"]], ["status", "=", "clicked"]], "campaign_name"),
    "mobile_push": ("Mobile push", "campaign", [["action_type", "=", "mobile notification"], ["status", "=", "clicked"]], "campaign_name"),
    "browser_push": ("Browser push", "campaign", [["action_type", "=", "browser notification"], ["status", "=", "clicked"]], "campaign_name"),
    "in_app_message": ("In-app message", "banner", [["type", "=", "in-app message"], ["action", "=", "click"]], "banner_name"),
    "in_app_content_block": ("In-app content block", "banner", [["type", "=", "in-app content block"], ["action", "=", "click"]], "banner_name"),
    "weblayer": ("Weblayer", "banner", [["type", "has no value"], ["action", "=", "click"]], "banner_name"),
}

EXAMPLE = {
    "start": "2026-11-01",
    "end": "2026-12-01",
    "currency": "$",
    "order_event": "purchase",
    "revenue_property": "total_price",
    "order_filters": [["purchase_status", "=", "success"]],
    "window_days": 7,
    "channels": [
        "email", "sms", "mobile_push", "in_app_message", "weblayer",
        {"key": "paid_search", "name": "Paid search", "event": "session_start",
         "filters": [["utm_medium", "in", ["cpc", "ppc"]]], "campaign_property": "utm_campaign"},
    ],
    "campaigns_for": ["email"],
    "time_decay": False,
}


def fail(message):
    print("Error: " + message, file=sys.stderr)
    sys.exit(2)


def load_json(path):
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return json.load(handle)
    except OSError as error:
        fail("can't read {}: {}".format(path, error.strerror))
    except ValueError as error:
        fail("{} isn't valid JSON: {}".format(path, error))


# ---------------------------------------------------------------- setup

def name_ok(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_ .\-]+", value) is not None


def quote(value):
    return json.dumps(value, ensure_ascii=False)


def number_ok(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def condition(item):
    """One EQL event condition from [property, operator, value]."""
    if not isinstance(item, list) or len(item) not in (2, 3) or not name_ok(item[0]):
        fail("a filter must look like [\"property\", \"=\", \"value\"], got {}".format(json.dumps(item)))
    prop = "." + (item[0] if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", item[0]) else quote(item[0]))
    operator = item[1]
    if len(item) == 2:
        if operator not in ("has value", "has no value"):
            fail("a filter without a value must use \"has value\" or \"has no value\", got {}".format(json.dumps(item)))
        return "{} {}".format(prop, operator)
    value = item[2]
    if operator in ("in", "not in"):
        if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value):
            fail("\"{}\" needs a list of text values, got {}".format(operator, json.dumps(item)))
        if len(value) == 1:
            return "{} {} {}".format(prop, "=" if operator == "in" else "!=", quote(value[0]))
        return "{} is {} [{}]".format(prop, operator, ", ".join(quote(v) for v in value))
    if operator not in ("=", "!=", "contains", "does not contain", "starts with", "ends with"):
        fail("unknown filter operator {}".format(json.dumps(operator)))
    if not isinstance(value, str) and not number_ok(value):
        fail("a filter value must be text or a number, got {}".format(json.dumps(item)))
    return "{} {} {}".format(prop, operator, quote(value))


def conditions(items):
    if not isinstance(items, list):
        fail("filters must be a list")
    return " and ".join(condition(item) for item in items)


def read_setup(raw, rules):
    if not isinstance(raw, dict):
        fail("the setup must be a JSON object; run with --example to see one")
    for key in ("start", "end"):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(raw.get(key, ""))):
            fail("\"{}\" must be a date like 2026-11-01".format(key))
    if raw["start"] >= raw["end"]:
        fail("\"start\" must be before \"end\"")
    default_window = raw.get("window_days", rules["window_days"])
    channels, seen = [], set()
    if not isinstance(raw.get("channels"), list) or not raw["channels"]:
        fail("\"channels\" must list at least one channel")
    if len(raw["channels"]) > rules["max_channels"]:
        fail("at most {} channels: group the small ones together".format(rules["max_channels"]))
    for item in raw["channels"]:
        if isinstance(item, str):
            item = {"key": item}
        if not isinstance(item, dict) or not re.fullmatch(r"[a-z][a-z0-9_]*", str(item.get("key", ""))):
            fail("each channel needs a \"key\" in lower case, such as \"paid_search\"")
        key = item["key"]
        if key in seen:
            fail("channel \"{}\" is listed twice".format(key))
        seen.add(key)
        preset = PRESETS.get(key)
        if preset is None and ("event" not in item or not item.get("filters")):
            fail("\"{}\" isn't a built-in channel, so it needs \"event\" and \"filters\". Built in: {}".format(
                key, ", ".join(PRESETS)))
        name, event, filters, campaign = preset or (key, None, None, None)
        filters = item.get("filters", filters)
        if not isinstance(filters, list):
            fail("\"filters\" for \"{}\" must be a list".format(key))
        extra = item.get("extra_filters", [])
        if not isinstance(extra, list):
            fail("\"extra_filters\" for \"{}\" must be a list".format(key))
        channel = {
            "key": key,
            "name": str(item.get("name", name)),
            "event": item.get("event", event),
            "filters": conditions(filters + extra),
            "campaign": item.get("campaign_property", campaign),
            "window": item.get("window_days", default_window),
            "letter": LETTERS[len(channels)],
        }
        if not name_ok(channel["event"]):
            fail("channel \"{}\" has an unusable event name".format(key))
        if channel["campaign"] is not None and not name_ok(channel["campaign"]):
            fail("channel \"{}\" has an unusable campaign_property".format(key))
        if not number_ok(channel["window"]) or not 0 < channel["window"] <= 365:
            fail("the window for \"{}\" must be a number of days from just above 0 to 365".format(key))
        channels.append(channel)
    campaigns_for = raw.get("campaigns_for", [])
    if not isinstance(campaigns_for, list):
        fail("\"campaigns_for\" must be a list of channel keys")
    for key in campaigns_for:
        match = [c for c in channels if c["key"] == key]
        if not match:
            fail("\"campaigns_for\" names \"{}\", which isn't in \"channels\"".format(key))
        if not match[0]["campaign"]:
            fail("channel \"{}\" needs a \"campaign_property\" to be split by campaign".format(key))
    order_event = raw.get("order_event", "purchase")
    revenue = raw.get("revenue_property", "total_price")
    if not name_ok(order_event) or not name_ok(revenue):
        fail("\"order_event\" and \"revenue_property\" must be plain names")
    longest = max(c["window"] for c in channels)
    half_life = raw.get("half_life_days", longest * rules["half_life_share_of_window"])
    if not number_ok(half_life) or half_life <= 0:
        fail("\"half_life_days\" must be a number above 0")
    # it takes about one query per channel, so it's off unless asked for, or a half-life is given
    time_decay = raw.get("time_decay", "half_life_days" in raw)
    if not isinstance(time_decay, bool):
        fail("\"time_decay\" must be true or false")
    return {
        "models": [(key, label) for key, label in MODELS if time_decay or key != "decay"],
        "start": raw["start"], "end": raw["end"], "currency": str(raw.get("currency", "")),
        "order_event": order_event, "revenue": revenue,
        "order_filters": conditions(raw.get("order_filters", [])),
        "channels": channels, "campaigns_for": campaigns_for, "half_life": half_life,
    }


# ---------------------------------------------------------------- queries

def number(value):
    return "{:.6f}".format(value).rstrip("0").rstrip(".")


def event_ref(name):
    return name if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) else quote(name)


def nest(function, parts):
    text = parts[0]
    for part in parts[1:]:
        text = "{}({}, {})".format(function, text, part)
    return text


class Formulas:
    """EQL pieces for one order. `running` is what limits them to clicks before it."""

    def __init__(self, setup):
        self.setup = setup
        self.channels = setup["channels"]
        self.revenue = "." + (setup["revenue"] if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", setup["revenue"])
                              else quote(setup["revenue"]))

    def age(self, channel):
        """Seconds from the customer's latest click on this channel to the order."""
        return "timestamp - running last[event {} timestamp where {}]".format(
            event_ref(channel["event"]), channel["filters"])

    def inside(self, channel, yes, no):
        return "if {} < {} then {} else {} end".format(
            self.age(channel), number(channel["window"] * DAY), yes, no)

    def stamp(self, channel, missing):
        """Whole seconds x 10 + the channel's number, so the smallest or largest
        stamp says how long ago and, in its last digit, which channel."""
        place = LETTERS.index(channel["letter"]) + 1
        return self.inside(channel, "floor({}) * 10 + {}".format(self.age(channel), place), missing)

    def path(self, end):
        """A code such as A-C3: clicked A and C, and channel 3 was the last (or first) of them."""
        marks = [self.inside(c, quote(c["letter"]), quote("-")) for c in self.channels]
        pick, missing = ("min", FAR) if end == "last" else ("max", 0)
        return nest("concat", marks + ["{} % 10".format(nest(pick, [self.stamp(c, missing) for c in self.channels]))])

    def earlier(self):
        """R if the customer had an earlier order, N if not."""
        where = " where " + self.setup["order_filters"] if self.setup["order_filters"] else ""
        return "if running first[event {} timestamp{}] < timestamp then \"R\" else \"N\" end".format(
            event_ref(self.setup["order_event"]), where)

    def buyer(self):
        """A code such as NA-C: no earlier order (N), and clicked A and C."""
        return nest("concat", [self.earlier()] + [self.inside(c, quote(c["letter"]), quote("-")) for c in self.channels])

    def days_since(self, most):
        """Whole days from the latest click on any channel to the order. most + 1 means longer ago, or never."""
        latest = nest("min", ["ifnull({}, {})".format(self.age(c), FAR) for c in self.channels])
        return "min({}, floor({} / {}))".format(most + 1, latest, DAY)

    def weight(self, channel):
        return "(" + self.inside(channel, "power(0.5, ({}) / {})".format(
            self.age(channel), number(self.setup["half_life"] * DAY)), 0) + ")"

    def last(self, channel):
        return "if {} = {} then {} else 0 end".format(
            nest("min", [self.stamp(c, FAR) for c in self.channels]) + " % 10",
            LETTERS.index(channel["letter"]) + 1, self.revenue)

    def linear(self, channel):
        count = " + ".join("(" + self.inside(c, 1, 0) + ")" for c in self.channels)
        return self.inside(channel, "{} / ({})".format(self.revenue, count), 0)

    def decay(self, channel):
        # max() only guards against dividing by 0 when no channel was clicked
        total = " + ".join(self.weight(c) for c in self.channels)
        return "{} * {} / max({}, 0.000001)".format(self.revenue, self.weight(channel), total)


def longest_step(setup, rules):
    """How many days back the timing query looks."""
    return max([math.ceil(c["window"]) for c in setup["channels"]] + rules["window_steps"])


def build_queries(setup, rules):
    """The queries as {name, columns, query}. A long query fails with an unhelpful error,
    so the credit columns are split over as many queries as it takes."""
    formulas = Formulas(setup)
    event = event_ref(setup["order_event"])
    where = " where " + setup["order_filters"] if setup["order_filters"] else ""
    dates = "since {}T00:00:00Z until {}T00:00:00Z".format(setup["start"], setup["end"])
    limit = rules["max_query_characters"]
    queries = []

    def total(formula):
        return "sum event {} ({}){}".format(event, formula, where)

    def add(name, columns, by):
        """columns: [(key, metric)]"""
        groups, group = [], []
        write = lambda metrics: "select {} {} {}".format(", ".join(m for _, m in metrics), by, dates)
        for column in columns:
            if group and len(write(group + [column])) > limit:
                groups.append(group)
                group = []
            group.append(column)
        groups.append(group)
        for place, metrics in enumerate(groups, 1):
            query = write(metrics)
            if len(query) > limit:
                fail("the \"{}\" query would be {} characters and Engagement refuses long ones (the limit here is {}). "
                     "Use fewer channels or shorter filters".format(name, len(query), limit))
            queries.append({"name": name if len(groups) == 1 else "{}_{}".format(name, place),
                            "part_of": name, "columns": [key for key, _ in metrics], "query": query})

    orders = [("orders", "count event {}{}".format(event, where)), ("revenue", total(formulas.revenue))]
    # with one or two channels the last one also says which was first
    def by_code(code):
        return "by event {} ({}) grouping top {}".format(event, code, rules["max_paths"])

    # new and returning buyers come from the same query as the last click, unless that makes it too long
    joined = by_code("concat({}, {})".format(formulas.earlier(), formulas.path("last")))
    fits = len("select {} {} {}".format(", ".join(m for _, m in orders), joined, dates)) <= limit
    add("paths_last", orders, joined if fits else by_code(formulas.path("last")))
    if len(setup["channels"]) > 2:
        add("paths_first", orders, by_code(formulas.path("first")))
    if not fits:
        add("buyers", orders, by_code(formulas.buyer()))
    models = [key for key, _ in setup["models"]]
    if "decay" in models:
        add("decay", [(c["key"], total(formulas.decay(c))) for c in setup["channels"]],
            'by event {} (concat("all", "")) grouping top 2'.format(event))
    most = longest_step(setup, rules)
    add("timing", orders, "by event {} ({}) grouping top {}".format(event, formulas.days_since(most), most + 10))
    for key in setup["campaigns_for"]:
        channel = [c for c in setup["channels"] if c["key"] == key][0]
        prop = channel["campaign"]
        prop = prop if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", prop) else quote(prop)
        add("campaigns_" + key,
            [(name, total(f(channel))) for name, f in
             (("last", formulas.last), ("linear", formulas.linear), ("decay", formulas.decay)) if name in models],
            "by event {} running last[event {}.{} where {}] grouping top {} with null".format(
                event, event_ref(channel["event"]), prop, channel["filters"], rules["max_campaign_rows"]))
    return queries


# ---------------------------------------------------------------- results

def rows_of(raw, name, width):
    """Rows as [label or None, is_other, values] from a saved execute_analytics_eql response."""
    if isinstance(raw, dict) and isinstance(raw.get("result"), dict):
        raw = raw["result"]
    if isinstance(raw, dict) and raw.get("success") is False:
        fail("the \"{}\" query failed: {}".format(name, raw.get("error")))
    data = raw.get("data", raw) if isinstance(raw, dict) else None
    rows = data.get("rows") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        fail("the \"{}\" result has no rows: save the whole query response".format(name))
    out = []
    for row in rows:
        try:
            header, values = row["headers"][0], row["values"]
            values = [float(v or 0) for v in values]
        except (KeyError, IndexError, TypeError, ValueError):
            fail("the \"{}\" result has a row this script can't read".format(name))
        if len(values) != width:
            fail("the \"{}\" result has {} numbers in a row, expected {}: was it run with this setup?".format(
                name, len(values), width))
        out.append((header.get("value"), header.get("type") == "other", values))
    return out


def read_paths(raw, end, channels, buyers=False):
    """{(channels clicked, last or first channel): [orders, revenue]} from a "paths" result.
    With buyers, the codes start with N or R and the keys end with "is a new buyer"."""
    name, size, out = "paths_" + end, len(channels), {}
    for label, other, values in rows_of(raw, name, 2):
        if not any(values):
            continue
        if other:
            fail("the \"{}\" result was cut off at its row limit: use fewer channels or a shorter period".format(name))
        match = re.fullmatch(r"(%s)([A-Z-]{%d})(\d)(?:\.0)?" % ("[NR]" if buyers else "", size), str(label))
        if not match or any(mark not in ("-", c["letter"]) for mark, c in zip(match.group(2), channels)):
            fail("the \"{}\" result has a code this setup can't have ({}): was it run with this setup?".format(name, label))
        members = tuple(i for i, mark in enumerate(match.group(2)) if mark != "-")
        at = int(match.group(3)) - 1 if members else None
        if members and at not in members:
            fail("the \"{}\" result has a code that contradicts itself ({})".format(name, label))
        row = out.setdefault((members, at, match.group(1) == "N") if buyers else (members, at), [0.0, 0.0])
        row[0] += values[0]
        row[1] += values[1]
    return out


def read_buyers(raw, channels):
    """{(channels clicked, is a new buyer): [orders, revenue]} from the "buyers" result."""
    out = {}
    for label, other, values in rows_of(raw, "buyers", 2):
        if not any(values):
            continue
        if other:
            fail("the \"buyers\" result was cut off at its row limit: use fewer channels or a shorter period")
        match = re.fullmatch(r"([NR])([A-Z-]{%d})" % len(channels), str(label))
        if not match or any(mark not in ("-", c["letter"]) for mark, c in zip(match.group(2), channels)):
            fail("the \"buyers\" result has a code this setup can't have ({}): was it run with this setup?".format(label))
        members = tuple(i for i, mark in enumerate(match.group(2)) if mark != "-")
        row = out.setdefault((members, match.group(1) == "N"), [0.0, 0.0])
        row[0] += values[0]
        row[1] += values[1]
    return out


def read_timing(raw):
    """[(whole days since the latest click, orders, revenue)] from the "timing" result."""
    out = []
    for label, other, values in rows_of(raw, "timing", 2):
        if not any(values):
            continue
        try:
            day = float(label)
        except (TypeError, ValueError):
            day = -1
        if other or day < 0 or day != int(day):
            fail("the \"timing\" result has a row this script can't read ({}): was it run with this setup?".format(label))
        out.append((int(day), values[0], values[1]))
    return out


def add_up(rows, places):
    """The same rows with only these places of their keys, added together."""
    out = {}
    for key, values in rows.items():
        row = out.setdefault(tuple(key[p] for p in places), [0.0, 0.0])
        row[0] += values[0]
        row[1] += values[1]
    return out


def same_orders(one, two):
    return set(one) == set(two) and all(
        one[m][0] == two[m][0] and abs(one[m][1] - two[m][1]) <= 0.01 for m in one)


def by_members(paths):
    out = {}
    for (members, _), (orders, revenue) in paths.items():
        row = out.setdefault(members, [0.0, 0.0])
        row[0] += orders
        row[1] += revenue
    return out


def read_columns(results, queries, part_of):
    """{column: {(label, is other): value}} joined from the queries that share a name."""
    out = {}
    for query in queries:
        if query["part_of"] != part_of:
            continue
        rows = rows_of(results[query["name"]], query["name"], len(query["columns"]))
        for place, column in enumerate(query["columns"]):
            cells = out.setdefault(column, {})
            for label, other, values in rows:
                cells[(label, other)] = cells.get((label, other), 0.0) + values[place]
    return out


def analyse(setup, results, rules):
    channels = setup["channels"]
    size = len(channels)
    queries = build_queries(setup, rules)
    for query in queries:
        if query["name"] not in results:
            fail("the \"{}\" result is missing".format(query["name"]))
    models = [key for key, _ in setup["models"]]
    multi = [key for key in MULTI if key in models]
    if any(query["name"] == "buyers" for query in queries):
        lasts = read_paths(results["paths_last"], "last", channels)
        buyers = read_buyers(results["buyers"], channels)
    else:
        both = read_paths(results["paths_last"], "last", channels, buyers=True)
        lasts, buyers = add_up(both, (0, 1)), add_up(both, (0, 2))
    groups = by_members(lasts)
    if size > 2:
        firsts = read_paths(results["paths_first"], "first", channels)
        if not same_orders(groups, by_members(firsts)):
            fail("the \"paths_last\" and \"paths_first\" results cover different orders. Run them again, close together, "
                 "with an end date in the past")
    else:
        # the one that wasn't last was first
        firsts = {(m, m[0] if len(m) == 1 else m[1 - m.index(last)] if m else None): list(v)
                  for (m, last), v in lasts.items()}
    if not same_orders(groups, by_members(buyers)):
        fail("the \"paths_last\" and \"buyers\" results cover different orders. Run them again, close together, "
             "with an end date in the past")
    all_orders = sum(v[0] for v in groups.values())
    all_revenue = sum(v[1] for v in groups.values())
    totals = {key: [0.0] * size for key in models}
    if "decay" in models:
        decay = read_columns(results, queries, "decay")
        totals["decay"] = [sum(decay[c["key"]].values()) for c in channels]
    touched_orders, touched_revenue = [0.0] * size, [0.0] * size
    by_count = {}
    for (members, last), (_, revenue) in lasts.items():
        if members:
            totals["last"][last] += revenue
    for (members, first), (_, revenue) in firsts.items():
        if members:
            totals["first"][first] += revenue
    for members, (orders, revenue) in groups.items():
        count = len(members)
        by_count[count] = by_count.get(count, 0) + orders
        # position-based: everyone starts with a middle share, and the ends are topped up to theirs
        middle = 1 / count if 0 < count <= 2 else (
            (1 - rules["position_first"] - rules["position_last"]) / (count - 2) if count else 0)
        for i in members:
            touched_orders[i] += orders
            touched_revenue[i] += revenue
            totals["linear"][i] += revenue / count
            totals["position"][i] += revenue * middle
            if count > 2:
                totals["position"][i] += lasts.get((members, i), [0, 0])[1] * (rules["position_last"] - middle)
                totals["position"][i] += firsts.get((members, i), [0, 0])[1] * (rules["position_first"] - middle)
    combos = [{"channels": list(k), "orders": v[0], "revenue": v[1]} for k, v in groups.items() if k]
    journeys = []
    for members, (orders, revenue) in groups.items():
        if len(members) == 2:
            for last in members:
                got = lasts.get((members, last))
                if got:
                    journeys.append({"channels": [m for m in members if m != last] + [last], "ordered": True,
                                     "orders": got[0], "revenue": got[1]})
        elif members:
            ends = []
            for side in (firsts, lasts):
                often = max(members, key=lambda i: side.get((members, i), [0])[0])
                ends.append(often if side.get((members, often), [0])[0] > orders / 2 else None)
            journeys.append({"channels": list(members), "ordered": False, "usual_first": ends[0], "usual_last": ends[1],
                             "orders": orders, "revenue": revenue})
    journeys.sort(key=lambda j: (-j["revenue"], j["channels"]))
    counts = {}
    for members, (orders, revenue) in groups.items():
        if members:
            row = counts.setdefault(len(members), [0.0, 0.0])
            row[0] += orders
            row[1] += revenue
    # new and returning buyers: revenue from all orders, and each channel's linear credit
    new_all = [sum(v[1] for (_, new), v in buyers.items() if new is side) for side in (True, False)]
    new_credit = [[0.0, 0.0] for _ in channels]
    for (members, new), (_, revenue) in buyers.items():
        for i in members:
            new_credit[i][0 if new else 1] += revenue / len(members)
    influenced = sum(c["revenue"] for c in combos)
    for key, label in setup["models"]:
        gap = abs(sum(totals[key]) - influenced)
        if gap > max(0.01, abs(influenced) * rules["reconcile_tolerance"]):
            fail("{} shares out {:.2f} of {:.2f} influenced revenue, so the numbers can't be used. "
                 "Check the results are complete, and run the queries again close together, with an end date in "
                 "the past".format(label, sum(totals[key]), influenced))
    influenced_orders = sum(c["orders"] for c in combos)
    timing = read_timing(results["timing"])
    if sum(t[1] for t in timing) != all_orders:
        fail("the \"paths_last\" and \"timing\" results cover different orders. Run them again, close together, "
             "with an end date in the past")
    windows = {c["window"] for c in channels}
    used = int(max(windows)) if len(windows) == 1 and max(windows) == int(max(windows)) else None
    steps = []
    for step in sorted(set(rules["window_steps"]) | ({used} if used else set())):
        steps.append({"days": step, "used": step == used, "orders": sum(t[1] for t in timing if t[0] < step),
                      "revenue": sum(t[2] for t in timing if t[0] < step)})
        if step == used and steps[-1]["orders"] != influenced_orders:
            fail("the \"timing\" and \"paths_last\" results disagree on how many orders had a click in the window. "
                 "Run them again, close together, with an end date in the past")
    multi_orders = sum(n for count, n in by_count.items() if count >= 2)
    moves = []
    for i, channel in enumerate(channels):
        last = totals["last"][i]
        others = [totals[key][i] for key in multi]
        verdict = "similar"
        if touched_orders[i] < rules["min_channel_orders"]:
            verdict = "few"
        elif last <= 0:
            verdict = "gains" if min(others) > 0 else "similar"
        elif min(others) >= last * (1 + rules["min_change_share"]):
            verdict = "gains"
        elif max(others) <= last * (1 - rules["min_change_share"]):
            verdict = "loses"
        moves.append(verdict)
    combos.sort(key=lambda c: (-c["revenue"], c["channels"]))
    campaigns = []
    split = [model for model in CAMPAIGN_MODELS if model in models]
    for key in setup["campaigns_for"]:
        name = "campaigns_" + key
        index = [c["key"] for c in channels].index(key)
        cells = read_columns(results, queries, name)
        labels = list(dict.fromkeys(label for column in cells.values() for label in column))
        rows = [(label, other, [cells[m].get((label, other), 0.0) for m in split])
                for label, other in labels]
        for place, model in enumerate(split):
            gap = abs(sum(v[place] for _, _, v in rows) - totals[model][index])
            if gap > max(0.01, abs(influenced) * rules["reconcile_tolerance"]):
                fail("the \"{}\" results add up to a different {} total from the main queries. Run them again, "
                     "close together, with an end date in the past".format(name, model))
        kept = [("Other campaigns" if other else "No campaign name" if label is None else str(label), values)
                for label, other, values in rows if any(values)]
        kept.sort(key=lambda r: (r[0] in ("Other campaigns", "No campaign name"), -r[1][1], r[0]))
        named = [r for r in kept if r[0] not in ("Other campaigns", "No campaign name")]
        spare = named[rules["top_campaigns"]:]
        if spare:
            kept = named[:rules["top_campaigns"]] + [r for r in kept if r not in named]
            kept.append(("Smaller campaigns ({})".format(len(spare)),
                         [sum(r[1][n] for r in spare) for n in range(len(split))]))
        campaigns.append({"channel": channels[index]["name"], "rows": kept})
    return {
        "orders": all_orders, "revenue": all_revenue,
        "influenced_orders": influenced_orders, "influenced_revenue": influenced,
        "multi_orders": multi_orders, "totals": totals, "moves": moves,
        "touched_orders": touched_orders, "touched_revenue": touched_revenue,
        "journeys": journeys, "channel_counts": counts, "buyers_all": new_all, "buyers_credit": new_credit,
        "windows": steps, "campaigns": campaigns,
    }


# ---------------------------------------------------------------- report

def share(part, whole):
    if not whole:
        return "0%"
    value = 100.0 * part / whole
    if 0 < value < 1:
        return "under 1%"
    return "{:.0f}%".format(value)


def cell(text):
    return re.sub(r"\s+", " ", str(text)).replace("|", "\\|").strip()


def join(names):
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def days(value):
    if value < 1:
        hours = value * 24
        return "{} hour{}".format(number(round(hours, 2)), "" if hours == 1 else "s")
    return "{} day{}".format(number(value), "" if value == 1 else "s")


def write_report(setup, found, rules):
    channels, models = setup["channels"], setup["models"]
    multi_models = [(key, label) for key, label in models if key in MULTI]

    def money(value):
        return "{}{:,.0f}".format(setup["currency"], value)

    windows = sorted({c["window"] for c in channels})
    same_window = len(windows) == 1
    lines = ["# Multi-touch attribution, {} to {}".format(setup["start"], setup["end"]), ""]
    lines.append("(The end date isn't included. Times are UTC.)")
    lines.append("")
    if not found["influenced_orders"]:
        lines.append("**None of the {:,.0f} orders had a click on these channels in the time allowed before it, so there "
                     "is no credit to share.** Check that the channels record clicks, and that the clicks "
                     "belong to the same customers as the orders.".format(found["orders"]))
        return "\n".join(lines) + "\n"
    multi = found["multi_orders"] / found["influenced_orders"]
    lines.append("**{} of {} revenue ({}) came from orders with a click on at least one channel {}.** "
                 "Of those {:,.0f} orders, {:,.0f} ({}) had clicks on two or more channels.".format(
                     money(found["influenced_revenue"]), money(found["revenue"]),
                     share(found["influenced_revenue"], found["revenue"]),
                     "in the {} before".format(days(windows[0])) if same_window else "in the time allowed before",
                     found["influenced_orders"], found["multi_orders"],
                     share(found["multi_orders"], found["influenced_orders"])))
    lines.append("")
    gains = [c["name"] for c, m in zip(channels, found["moves"]) if m == "gains"]
    loses = [c["name"] for c, m in zip(channels, found["moves"]) if m == "loses"]
    if multi < rules["few_multi_channel_share"]:
        lines.append("Almost every order had clicks on only one channel, so the choice of model hardly matters here: "
                     "last touch is enough.")
    elif gains or loses:
        if gains:
            lines.append("- **Last touch gives too little credit to {}** compared with every multi-touch model: "
                         "customers often click there, then on another channel, before they buy.".format(join(gains)))
        if loses:
            lines.append("- **Last touch gives more credit to {}** than any multi-touch model does: it's often the "
                         "final click after other channels.".format(join(loses)))
    else:
        lines.append("No channel moves far from last touch under all the models, so last touch gives a fair picture here.")
    lines += ["", "## Revenue credited to each channel", "",
              "Each column shares out the same {} in a different way.".format(money(found["influenced_revenue"])), "",
              "| Channel | " + " | ".join(label for _, label in models) + " | Multi-touch compared with last touch |",
              "|---|" + "---:|" * len(models) + "---|"]
    order = sorted(range(len(channels)), key=lambda i: (-found["totals"]["linear"][i], i))
    for i in order:
        last = found["totals"]["last"][i]
        others = [found["totals"][key][i] for key, _ in multi_models]
        if found["moves"][i] == "few":
            note = "Too few orders to say"
        elif last <= 0:
            note = "Only gets credit from multi-touch" if max(others) > 0 else "No credit"
        else:
            low, high = [round(100 * (v / last - 1)) for v in (min(others), max(others))]
            spread = "{:+d}%".format(low) if low == high else "{:+d}% to {:+d}%".format(low, high)
            note = {"gains": "Higher: ", "loses": "Lower: ", "similar": "Similar: "}[found["moves"][i]] + spread
        lines.append("| {} | {} | {} |".format(
            cell(channels[i]["name"]), " | ".join(money(found["totals"][key][i]) for key, _ in models), note))
    lines.append("| **Total** | " + " | ".join(
        "**{}**".format(money(sum(found["totals"][key]))) for key, _ in models) + " | |")
    lines += ["", "- **Last touch:** all to the last channel clicked before the order.",
              "- **First touch:** all to the channel that comes first, going by the latest click on each. It shows where "
              "journeys tend to start.",
              "- **Linear:** an equal share to every channel clicked."]
    if "decay" in found["totals"]:
        lines.append("- **Time decay:** more to recent clicks. A click {} before the order counts half as much as one "
                     "just before it.".format(days(setup["half_life"])))
    lines += ["- **Position-based:** {:.0f}% to the first channel, {:.0f}% to the last, and the rest split between those "
              "in the middle. With two channels, half each.".format(
                  100 * rules["position_first"], 100 * rules["position_last"]),
              "", "The last column compares {} with last touch.".format(join([label.lower() for _, label in multi_models])),
              "", "## How often each channel helps", "",
              "| Channel | Orders it was clicked before | Revenue from those orders | It was the first click | It was the last click |",
              "|---|---:|---:|---:|---:|"]
    for i in order:
        lines.append("| {} | {:,.0f} | {} | {} | {} |".format(
            cell(channels[i]["name"]), found["touched_orders"][i], money(found["touched_revenue"][i]),
            *(share(found["totals"][end][i], found["touched_revenue"][i])
              if found["touched_revenue"][i] else "-" for end in ("first", "last"))))
    lines += ["", "An order with several channels is counted once for each, so these rows add up to more than the total. "
              "The last two columns are shares of the revenue next to them. An order with one channel counts as both.",
              "", "## How many channels before an order", "",
              "| Channels clicked | Orders | Share of these orders | Revenue | Average order |", "|---|---:|---:|---:|---:|"]
    for count, (orders, revenue) in sorted(found["channel_counts"].items()):
        lines.append("| {} | {:,.0f} | {} | {} | {} |".format(
            count, orders, share(orders, found["influenced_orders"]), money(revenue),
            money(revenue / orders) if orders else "-"))
    lines += ["", "## Which channels work together, and in what order", "",
              "| Channels clicked before the order | Orders | Revenue | Share of influenced revenue |",
              "|---|---:|---:|---:|"]
    shown = found["journeys"][:rules["top_combinations"]]
    rest = found["journeys"][rules["top_combinations"]:]
    def usual(combo):
        ends = []
        for side in ("first", "last"):
            if combo["usual_" + side] is not None:
                ends.append("{} {}".format(cell(channels[combo["usual_" + side]]["name"]), side))
        return " (usually {})".format(", ".join(ends)) if ends else ""

    for combo in shown:
        names = [cell(channels[i]["name"]) for i in combo["channels"]]
        lines.append("| {} | {:,.0f} | {} | {} |".format(
            names[0] + " only" if len(names) == 1 else ", then ".join(names) if combo["ordered"]
            else " + ".join(names) + usual(combo),
            combo["orders"], money(combo["revenue"]), share(combo["revenue"], found["influenced_revenue"])))
    if rest:
        revenue = sum(c["revenue"] for c in rest)
        lines.append("| {} other journey{} | {:,.0f} | {} | {} |".format(
            len(rest), "" if len(rest) == 1 else "s", sum(c["orders"] for c in rest), money(revenue),
            share(revenue, found["influenced_revenue"])))
    if any(not combo["ordered"] and len(combo["channels"]) > 1 for combo in shown):
        lines += ["", "With three or more channels, only the first and last are known. They're named when they were the same "
                  "in more than half the orders."]
    new, returning = found["buyers_all"]
    lines += ["", "## New and returning buyers", "",
              "| Channel | Credit from new buyers | Credit from returning buyers | New buyers' share |", "|---|---:|---:|---:|"]
    for i in order:
        one, two = found["buyers_credit"][i]
        lines.append("| {} | {} | {} | {} |".format(
            cell(channels[i]["name"]), money(one), money(two), share(one, one + two) if one + two else "-"))
    lines.append("| **All orders, with or without a click** | **{}** | **{}** | **{}** |".format(
        money(new), money(returning), share(new, new + returning)))
    lines += ["", "Credit here is linear. A higher share than the bottom row means the channel is clicked more before first orders "
              "than usual. A new buyer has no earlier order on record, so if old orders have been deleted from the project, "
              "some returning buyers will look new.",
              "", "## How soon after a click customers buy", "",
              "| If a click counted for | Orders with a click before them | Share of all orders | Revenue |",
              "|---|---:|---:|---:|"]
    for step in found["windows"]:
        mark = "**" if step["used"] else ""
        lines.append("| {0}{1}{2}{0} | {3:,.0f} | {4} | {5} |".format(
            mark, days(step["days"]), " (used here)" if step["used"] else "", step["orders"],
            share(step["orders"], found["orders"]), money(step["revenue"])))
    lines += ["", "This counts from the latest click on any channel. A longer window always catches more orders, so a bigger "
              "number doesn't make it the right one. If the number is still climbing quickly after the window used here, "
              "customers may take longer to decide than the window allows."]
    split = [label for key, label in models if key in CAMPAIGN_MODELS]
    for block in found["campaigns"]:
        lines += ["", "## Campaigns: {}".format(block["channel"]), "",
                  "| Campaign | " + " | ".join(split) + " |", "|---|" + "---:|" * len(split)]
        for name, values in block["rows"]:
            lines.append("| {} | {} |".format(cell(name), " | ".join(money(v) for v in values)))
        if not block["rows"]:
            lines.append("| No credit |" + " - |" * len(split))
        else:
            lines += ["", "Each order's credit goes to the campaign behind the customer's most recent click on this channel."]
    lines += ["", "## How to read this", "",
              "- **These models share out credit. They don't prove a channel caused the sale.** Some of these customers "
              "would have bought anyway. To measure that, hold back a random group from the channel and compare.",
              "- **Only clicks count,** and only the most recent click on each channel: three email clicks before one "
              "order count as one."]
    if same_window:
        lines.append("- **Window:** a click counts for {} on every channel.".format(days(windows[0])))
    else:
        lines.append("- **Windows:** " + "; ".join("{} {}".format(c["name"], days(c["window"])) for c in channels) + ".")
    few = [c["name"] for c, m in zip(channels, found["moves"]) if m == "few"]
    if few:
        lines.append("- **Too few orders to compare models** (under {}): {}.".format(rules["min_channel_orders"], join(few)))
    if "decay" not in found["totals"]:
        lines.append("- **Time decay,** which gives more credit to recent clicks, isn't in this report. It can be added, "
                     "but takes about one more query for each channel.")
    lines.append("- **Check:** all {} models add up to the same {}.".format(
        "five" if len(models) == 5 else "four", money(found["influenced_revenue"])))
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- command line

def write_out(path, text):
    try:
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    except OSError as error:
        fail("can't write {}: {}".format(path, error.strerror))


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Multi-touch revenue attribution for Bloomreach Engagement.")
    parser.add_argument("--example", action="store_true", help="print an example setup file and stop")
    commands = parser.add_subparsers(dest="command")
    one = commands.add_parser("queries", help="write the EQL queries for a setup")
    one.add_argument("--setup", required=True, help="setup JSON file")
    one.add_argument("--only", help="print just this query, as plain text")
    two = commands.add_parser("report", help="turn saved query results into the report")
    two.add_argument("--setup", required=True, help="the same setup JSON file")
    two.add_argument("--result", action="append", default=[], metavar="NAME=FILE",
                     help="a saved query response, for example paths_last=paths_last.json; repeat for each query")
    two.add_argument("--json", action="store_true", help="print the numbers as JSON instead of the report")
    two.add_argument("--out", help="write to this file instead of the screen")
    args = parser.parse_args(argv)
    if args.example:
        print(json.dumps(EXAMPLE, indent=2))
        return 0
    if not args.command:
        parser.error("choose queries or report")
    rules = load_json(RULES_PATH)
    setup = read_setup(load_json(args.setup), rules)
    if args.command == "queries":
        queries = build_queries(setup, rules)
        if args.only:
            match = [q for q in queries if q["name"] == args.only]
            if not match:
                fail("no query called \"{}\"; there are: {}".format(args.only, ", ".join(q["name"] for q in queries)))
            print(match[0]["query"])
        else:
            print(json.dumps({"queries": queries}, indent=2, ensure_ascii=False))
        return 0
    results = {}
    for item in args.result:
        name, sep, path = item.partition("=")
        if not sep or not path:
            fail("--result must look like paths_last=paths_last.json")
        results[name] = load_json(path)
    found = analyse(setup, results, rules)
    text = json.dumps(found, indent=2, ensure_ascii=False) + "\n" if args.json else write_report(setup, found, rules)
    if args.out:
        write_out(args.out, text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
