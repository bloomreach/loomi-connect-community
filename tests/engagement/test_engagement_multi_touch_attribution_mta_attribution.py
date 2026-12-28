"""Tests for engagement-multi-touch-attribution's mta_attribution.py. All data is made up."""
import contextlib
import importlib.util
import io
import json
import random
import re
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[2] / "plugins/loomi-engagement/skills/engagement-multi-touch-attribution"
spec = importlib.util.spec_from_file_location("mta_attribution", SKILL / "scripts/mta_attribution.py")
mta = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mta)
RULES = json.loads((SKILL / "references/rules.json").read_text(encoding="utf-8"))
DAY = 86400


def raw(**changes):
    setup = {"start": "2026-11-01", "end": "2026-12-01", "currency": "$",
             "channels": ["email", "sms", "weblayer"], "time_decay": True}
    setup.update(changes)
    return setup


def setup(**changes):
    return mta.read_setup(raw(**changes), RULES)


def response(rows):
    return {"success": True, "data": {"rows": [
        {"headers": [{"type": "other"} if label == "<other>" else {"type": "single", "value": label}], "values": values}
        for label, values in rows]}}


def results(paths, decay, one=None, buyers=None, timing=None, **more):
    """Query responses, split up the way the script splits the queries for this setup.

    paths: [("A-C31", [orders, revenue])] - clicked A and C, last on channel 3, first on channel 1.
    decay: [credit for each channel]
    buyers, timing: rows for those queries. Left out: every buyer is new, and every click came on the day of the order.
    """
    tables = {}
    for end, digit in (("last", -2), ("first", -1)):
        joined = {}
        for code, values in paths:
            key = code if code == "<other>" else code[:-2] + code[digit]
            row = joined.setdefault(key, [0, 0])
            row[0] += values[0]
            row[1] += values[1]
        tables["paths_" + end] = list(joined.items())
    new, soon = {}, {}
    for code, values in paths:
        for table, key in ((new, "N" + code[:-2]), (soon, 0 if code[-2] != "0" else 31)):
            row = table.setdefault(key, [0, 0])
            row[0] += values[0]
            row[1] += values[1]
    buyers = buyers or list(new.items())
    tables["buyers"] = buyers
    tables["timing"] = timing or list(soon.items())
    one = one or setup(campaigns_for=[name[10:] for name in more])
    names = [query["name"] for query in mta.build_queries(one, RULES)]
    if "buyers" not in names:
        # paths_last says who is new as well: share each path between them, new buyers first
        left, joined = {code: list(values) for code, values in buyers}, []
        for code, values in tables["paths_last"]:
            if code == "<other>" or "N" + code[:-1] not in left and "R" + code[:-1] not in left:
                joined.append((code if code == "<other>" else "N" + code, values))
                continue
            for kind in "NR":
                have = left.get(kind + code[:-1], [0, 0])
                part = [min(a, b) for a, b in zip(have, values)]
                joined.append((kind + code, part))
                values = [a - b for a, b in zip(values, part)]
                left[kind + code[:-1]] = [a - b for a, b in zip(have, part)]
        tables["paths_last"] = joined
    out = {}
    for query in mta.build_queries(one, RULES):
        name, part = query["name"], query["part_of"]
        if part == "decay":
            keys = [c["key"] for c in one["channels"]]
            out[name] = response([("all", [decay[keys.index(c)] for c in query["columns"]])])
        elif part in more:
            places = [("last", "linear", "decay").index(c) for c in query["columns"]]
            out[name] = response([(label, [values[p] for p in places]) for label, values in more[part]])
        else:
            out[name] = response(tables[name])
    return out


# 100 orders with no click; 40 email only; 40 email then weblayer; 20 email, SMS, weblayer in that order.
PATHS = [("---00", [100, 10000]), ("A--11", [40, 4000]), ("A-C31", [40, 4000]), ("ABC31", [20, 2000])]
DECAY = [6000, 600, 3400]


class Fails(unittest.TestCase):
    def assertFails(self, text, function, *args):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stop:
            function(*args)
        self.assertEqual(stop.exception.code, 2)
        self.assertIn(text, err.getvalue())


class Queries(Fails):
    def queries(self, **changes):
        return {q["name"]: q["query"] for q in mta.build_queries(setup(**changes), RULES)}

    def test_every_lookup_is_limited_to_clicks_before_the_order(self):
        for name, query in self.queries(campaigns_for=["email"]).items():
            self.assertEqual(len(re.findall(r"last\[", query)), len(re.findall(r"running last\[", query)), name)

    def test_no_relative_dates_inside_the_brackets(self):
        # "in last 7 days" there means before today, not before the order
        for query in self.queries().values():
            self.assertNotIn("in last", query)

    def test_brackets_and_ifs_are_balanced(self):
        for query in self.queries(campaigns_for=["email"]).values():
            for one, two in ("()", "[]"):
                self.assertEqual(query.count(one), query.count(two))
            self.assertEqual(len(re.findall(r"\bif\b", query)), len(re.findall(r"\bend\b", query)))

    def test_one_breakdown_and_dates_in_utc(self):
        for query in self.queries().values():
            self.assertEqual(len(re.findall(r"\bby event\b", query)), 1)
            self.assertTrue(query.endswith("since 2026-11-01T00:00:00Z until 2026-12-01T00:00:00Z"))

    def test_only_clicks(self):
        for key, (_, event, filters, _) in mta.PRESETS.items():
            self.assertIn(filters[1], (["status", "=", "clicked"], ["action", "=", "click"]), key)

    def test_order_filter_is_on_every_metric(self):
        queries = self.queries(channels=["email", "sms"], order_filters=[["purchase_status", "=", "success"]])
        self.assertEqual({n: q.count('where .purchase_status = "success"') for n, q in queries.items()},
                         {"paths_last": 3, "decay": 2, "timing": 2})

    def test_window_and_half_life(self):
        self.assertIn("< 604800 ", self.queries()["decay"])
        self.assertIn("/ 302400)", self.queries()["decay"])
        query = self.queries(window_days=30, half_life_days=7)["decay"]
        self.assertIn("< 2592000 ", query)
        self.assertIn("/ 604800)", query)

    def test_window_per_channel(self):
        query = self.queries(channels=["email", {"key": "weblayer", "window_days": 0.125}])["paths_last"]
        self.assertIn("< 604800 ", query)
        self.assertIn("< 10800 ", query)

    def test_values_are_escaped(self):
        self.assertEqual(mta.condition(["utm_source", "=", 'a" or "b']), '.utm_source = "a\\" or \\"b"')
        self.assertEqual(mta.condition(["utm_medium", "in", ["cpc"]]), '.utm_medium = "cpc"')
        self.assertEqual(mta.condition(["user-agent", "has value"]), '."user-agent" has value')

    def test_seven_channels_stay_short_enough(self):
        extra = [{"key": "paid", "event": "session_start", "filters": [["utm_medium", "in", ["cpc", "ppc"]]]}]
        queries = self.queries(channels=["email", "sms", "mobile_push", "browser_push", "in_app_message", "weblayer"] + extra,
                               order_filters=[["purchase_status", "=", "success"]], campaigns_for=["email", "weblayer"])
        # Engagement refused a query of about 4,200 characters and ran one of about 3,500
        self.assertLessEqual(max(map(len, queries.values())), 3500)
        self.assertEqual(sum(name.startswith("decay") for name in queries), 7)

    def test_a_query_that_cant_be_split_is_refused(self):
        long = [{"key": k, "extra_filters": [["url", "does not contain", "x" * 300]]} for k in ("email", "sms", "weblayer")]
        self.assertFails("refuses long ones", mta.build_queries, setup(channels=long), RULES)

    def test_two_channels_need_no_first_click_query(self):
        self.assertEqual(sorted(self.queries(channels=["email", "sms"])), ["decay", "paths_last", "timing"])

    def test_timing_looks_back_past_the_window(self):
        self.assertIn("(min(31, floor(", self.queries()["timing"])
        self.assertIn("(min(46, floor(", self.queries(window_days=45)["timing"])

    def test_bad_setups(self):
        for text, changes in [
            ("must be before", {"end": "2026-10-01"}),
            ("must be a date", {"start": "last month"}),
            ("listed twice", {"channels": ["email", "email"]}),
            ("isn't a built-in channel", {"channels": ["carrier_pigeon"]}),
            ("at most 7", {"channels": ["c{}".format(n) for n in range(8)]}),
            ("isn't in \"channels\"", {"campaigns_for": ["mobile_push"]}),
            ("must be a number of days", {"window_days": 0}),
            ("must be a number of days", {"window_days": "7"}),
            ("above 0", {"half_life_days": 0}),
            ("unknown filter operator", {"order_filters": [["a", "or", "b"]]}),
        ]:
            with self.subTest(text=text):
                self.assertFails(text, mta.read_setup, raw(**changes), RULES)


class Credit(Fails):
    def found(self, **more):
        return mta.analyse(setup(), results(PATHS, DECAY, **more), RULES)

    def test_models_by_hand(self):
        totals = self.found()["totals"]
        self.assertEqual(totals["last"], [4000, 0, 6000])
        for got, want in zip(totals["linear"], [4000 + 2000 + 2000 / 3, 2000 / 3, 2000 + 2000 / 3]):
            self.assertAlmostEqual(got, want)
        for got, want in zip(totals["position"], [4000 + 2000 + 800, 400, 2000 + 800]):
            self.assertAlmostEqual(got, want)

    def test_first_touch(self):
        self.assertEqual(self.found()["totals"]["first"], [10000, 0, 0])

    def test_first_touch_with_two_channels_comes_from_the_last_click(self):
        one = setup(channels=["email", "sms"])
        paths = [("AB12", [10, 1000]), ("AB21", [5, 300]), ("-B22", [1, 50]), ("--00", [4, 400])]
        found = mta.analyse(one, results(paths, [650, 700], one), RULES)
        self.assertEqual(found["totals"]["last"], [1000, 350])
        self.assertEqual(found["totals"]["first"], [300, 1050])
        self.assertEqual([(j["channels"], j["orders"]) for j in found["journeys"]], [([1, 0], 10), ([0, 1], 5), ([1], 1)])

    def test_channel_counts(self):
        self.assertEqual(self.found()["channel_counts"], {1: [40, 4000], 2: [40, 4000], 3: [20, 2000]})

    def test_new_and_returning_buyers(self):
        rows = [("N---", [60, 7000]), ("R---", [40, 3000]), ("RA--", [40, 4000]), ("NA-C", [40, 4000]), ("RABC", [20, 2000])]
        found = mta.analyse(setup(), results(PATHS, DECAY, buyers=rows), RULES)
        self.assertEqual(found["buyers_all"], [11000, 9000])
        for i, (new, returning) in enumerate([(2000, 4000 + 2000 / 3), (0, 2000 / 3), (2000, 2000 / 3)]):
            self.assertAlmostEqual(found["buyers_credit"][i][0], new)
            self.assertAlmostEqual(found["buyers_credit"][i][1], returning)

    def test_separate_buyers_query_when_the_joined_one_is_too_long(self):
        one = setup(order_filters=[["note", "=", "x" * 700]])
        self.assertIn("buyers", [q["name"] for q in mta.build_queries(one, RULES)])
        rows = [("N---", [60, 7000]), ("R---", [40, 3000]), ("RA--", [40, 4000]), ("NA-C", [40, 4000]), ("RABC", [20, 2000])]
        long, short = [mta.analyse(s, results(PATHS, DECAY, s, buyers=rows), RULES) for s in (one, setup())]
        self.assertEqual(long["buyers_all"], [11000, 9000])
        self.assertEqual(long, short)
        for text, code in (("\"buyers\" results cover different", "NA--"), ("can't have", "XA--")):
            self.assertFails(text, mta.analyse, one, results(PATHS, DECAY, one, buyers=[(code, [200, 20000])]), RULES)

    def test_time_to_order(self):
        rows = [(0, [50, 5000]), (2, [30, 3000]), (6, [20, 2000]), (7, [10, 900]), (29, [5, 500]), (31, [85, 8600])]
        found = mta.analyse(setup(), results(PATHS, DECAY, timing=rows), RULES)
        self.assertEqual([(w["days"], w["orders"], w["used"]) for w in found["windows"]],
                         [(1, 50, False), (3, 80, False), (7, 100, True), (14, 110, False), (30, 115, False)])

    def test_new_results_must_cover_the_same_orders(self):
        for text, changes in [
            ("\"timing\" results cover different", {"timing": [(0, [100, 10000])]}),
            ("disagree on how many", {"timing": [(0, [101, 10000]), (31, [99, 10000])]}),
            ("can't read", {"timing": [("soon", [200, 20000])]}),
        ]:
            with self.subTest(text=text):
                self.assertFails(text, mta.analyse, setup(), results(PATHS, DECAY, **changes), RULES)

    def test_counts(self):
        found = self.found()
        self.assertEqual((found["orders"], found["influenced_orders"], found["multi_orders"]), (200, 100, 60))
        self.assertEqual(found["touched_orders"], [100, 20, 60])
        self.assertEqual(found["influenced_revenue"], 10000)

    def test_moves(self):
        # SMS touched only 20 orders, under the minimum of 30
        self.assertEqual(self.found()["moves"], ["gains", "few", "loses"])

    def test_paths_with_the_same_channels_in_another_order_are_one_combination(self):
        paths = PATHS + [("ABC12", [10, 1000])]
        found = mta.analyse(setup(), results(paths, [6400, 900, 3700]), RULES)
        self.assertIn(([0, 1, 2], 30, 3000), [(j["channels"], j["orders"], j["revenue"]) for j in found["journeys"]])

    def test_a_model_that_loses_revenue_stops_the_report(self):
        self.assertFails("Time decay shares out", mta.analyse, setup(), results(PATHS, [6000, 600, 3000]), RULES)

    def test_different_orders_stop_the_report(self):
        for late in (PATHS + [("A--11", [1, 50])], PATHS + [("---00", [1, 0])], PATHS + [("AB-21", [1, 50])]):
            mixed = results(PATHS, DECAY)
            mixed["paths_first"] = results(late, DECAY)["paths_first"]
            self.assertFails("different orders", mta.analyse, setup(), mixed, RULES)

    def test_cut_off_result(self):
        self.assertFails("cut off", mta.analyse, setup(), results(PATHS + [("<other>", [1, 5])], DECAY), RULES)

    def test_wrong_or_impossible_codes(self):
        for code in ("A-11", "Z--11", "A--31", "A-C22", "A-C30", "<b>"):
            with self.subTest(code=code), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                mta.analyse(setup(), results([(code, [200, 10000])], DECAY), RULES)

    def test_failed_query_and_missing_result(self):
        bad = results(PATHS, DECAY)
        bad["decay"] = {"success": False, "error": "Query blocked"}
        self.assertFails("Query blocked", mta.analyse, setup(), bad, RULES)
        self.assertFails("missing", mta.analyse, setup(), {"paths_last": results(PATHS, DECAY)["paths_last"]}, RULES)

    def test_campaigns_must_match_the_channel(self):
        one = setup(campaigns_for=["email"])
        good = [("Newsletter", [3000, 4000, 3600]), (None, [1000, 2666, 2400])]
        found = mta.analyse(one, results(PATHS, DECAY, campaigns_email=good), RULES)
        self.assertEqual([r[0] for r in found["campaigns"][0]["rows"]], ["Newsletter", "No campaign name"])
        bad = [("Newsletter", [3000, 4000, 3600])]
        self.assertFails("different last total", mta.analyse, one, results(PATHS, DECAY, campaigns_email=bad), RULES)

    def test_long_campaign_lists_are_added_together(self):
        rows = [("C{:02d}".format(n), [250, 20000 / 3 / 16 + 7.5 - n, 375]) for n in range(16)]
        found = mta.analyse(setup(campaigns_for=["email"]), results(PATHS, DECAY, campaigns_email=rows), RULES)
        got = found["campaigns"][0]["rows"]
        self.assertEqual(len(got), 11)
        self.assertEqual(got[-1][0], "Smaller campaigns (6)")
        self.assertEqual(sum(r[1][0] for r in got), 4000)


class RandomOrders(unittest.TestCase):
    """Every model against a plain order-by-order calculation."""

    def test_against_order_by_order(self):
        rng = random.Random(7)
        keys = ["email", "sms", "weblayer", "mobile_push"]
        one = setup(channels=keys)
        half = one["half_life"] * DAY
        want = {m: [0.0] * 4 for m in ("last", "first", "linear", "decay", "position")}
        buyers, timing, credit = {}, {}, [[0.0, 0.0] for _ in range(4)]
        paths, decay = {}, [0.0] * 4
        for _ in range(2000):
            price = rng.randint(10, 200)
            ages = {i: rng.randint(0, 7 * DAY - 1) for i in range(4) if rng.random() < 0.5}
            newest = sorted(ages, key=lambda i: (ages[i], i))
            n = len(newest)
            code = "".join("ABCD"[i] if i in ages else "-" for i in range(4))
            code += "{}{}".format(newest[0] + 1, newest[-1] + 1) if n else "00"
            row = paths.setdefault(code, [0, 0])
            row[0] += 1
            row[1] += price
            weights = {i: 0.5 ** (ages[i] / half) for i in ages}
            new = rng.random() < 0.6
            days = min(ages.values()) // DAY if n else 31
            for table, key in ((buyers, ("N" if new else "R") + code[:-2]), (timing, days)):
                row = table.setdefault(key, [0, 0])
                row[0] += 1
                row[1] += price
            for place, i in enumerate(newest):
                credit[i][0 if new else 1] += price / n
                want["first"][i] += price if place == n - 1 else 0
                want["last"][i] += price if place == 0 else 0
                want["linear"][i] += price / n
                want["decay"][i] += price * weights[i] / sum(weights.values())
                decay[i] += price * weights[i] / sum(weights.values())
                want["position"][i] += price * (
                    1 / n if n <= 2 else 0.4 if place in (0, n - 1) else 0.2 / (n - 2))
        found = mta.analyse(one, results(sorted(paths.items()), decay, one, list(buyers.items()),
                                             list(timing.items())), RULES)
        for got, expected in zip(found["buyers_credit"], credit):
            self.assertAlmostEqual(got[0], expected[0], places=4)
            self.assertAlmostEqual(got[1], expected[1], places=4)
        for model, values in want.items():
            for got, expected in zip(found["totals"][model], values):
                self.assertAlmostEqual(got, expected, places=4, msg=model)


class Quick(Fails):
    """The default: no time decay."""

    def test_off_unless_asked_for(self):
        plain = {k: v for k, v in raw().items() if k != "time_decay"}
        for extra, on in (({}, False), ({"time_decay": True}, True), ({"half_life_days": 2}, True),
                          ({"half_life_days": 2, "time_decay": False}, False)):
            one = mta.read_setup(dict(plain, **extra), RULES)
            names = [q["name"] for q in mta.build_queries(one, RULES)]
            self.assertEqual("decay" in names, on)
        self.assertFails("true or false", mta.read_setup, dict(plain, time_decay="yes"), RULES)

    def test_same_numbers_without_time_decay(self):
        rows = [("Newsletter", [3000, 4000, 3600]), (None, [1000, 2666, 2400])]
        one, full = [setup(time_decay=on, campaigns_for=["email"]) for on in (False, True)]
        self.assertNotIn("power(", " ".join(q["query"] for q in mta.build_queries(one, RULES)))
        quick, all_five = [mta.analyse(s, results(PATHS, DECAY, s, campaigns_email=rows), RULES) for s in (one, full)]
        self.assertEqual(sorted(quick["totals"]), ["first", "last", "linear", "position"])
        for model, values in quick["totals"].items():
            self.assertEqual(values, all_five["totals"][model])
        text = mta.write_report(one, quick, RULES)
        self.assertIn("| Campaign | Last touch | Linear |\n|---|---:|---:|\n| Newsletter | $3,000 | $4,000 |", text)
        self.assertIn("all four models", text)
        self.assertIn("The last column compares linear and position-based with last touch", text)
        self.assertIn("Time decay,** which gives more credit to recent clicks, isn't in this report", text)
        self.assertNotIn("isn't in this report", mta.write_report(full, all_five, RULES))


class ReportText(unittest.TestCase):
    def report(self, paths=PATHS, decay=DECAY, **changes):
        one = setup(**changes)
        return mta.write_report(one, mta.analyse(one, results(paths, decay, one), RULES), RULES)

    def test_headline_and_tables(self):
        text = self.report()
        self.assertIn("**$10,000 of $20,000 revenue (50%) came from orders with a click", text)
        self.assertIn("60 (60%) had clicks on two or more channels", text)
        self.assertIn("too little credit to Email", text)
        self.assertIn("more credit to Weblayer", text)
        self.assertIn("| **Total** | **$10,000** | **$10,000** | **$10,000** | **$10,000** | **$10,000** | |", text)
        self.assertIn("Too few orders to say", text)

    def test_order_of_clicks(self):
        text = self.report()
        self.assertIn("| Email, then Weblayer | 40 |", text)
        self.assertIn("| Email + SMS + Weblayer (usually Email first, Weblayer last) | 20 |", text)
        self.assertIn("| 7 days (used here)** | 100 |", text.replace("**7", "7"))

    def test_always_says_it_isnt_proof(self):
        self.assertIn("They don't prove a channel caused the sale", self.report())

    def test_no_clicks(self):
        text = self.report([("---00", [10, 500])], [0, 0, 0])
        self.assertIn("no credit to share", text)
        self.assertNotIn("| Channel |", text)

    def test_one_channel_per_order(self):
        text = self.report([("A--11", [100, 1000]), ("-B-22", [50, 500])], [1000, 500, 0])
        self.assertIn("last touch is enough", text)

    def test_different_windows_are_listed(self):
        text = self.report(channels=["email", "sms", {"key": "weblayer", "window_days": 0.125}])
        self.assertIn("Email 7 days; SMS 7 days; Weblayer 3 hours", text)

    def test_names_cant_break_the_table(self):
        text = self.report(channels=[{"key": "email", "name": "Email | news\nletter"}, "sms", "weblayer"])
        self.assertIn("| Email \\| news letter |", text)

    def test_plain_hyphens_only(self):
        self.assertIsNone(re.search("[\u2013\u2014\u2212]", self.report()))


class CommandLine(unittest.TestCase):
    def test_from_files(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "setup.json").write_text(json.dumps(raw()), encoding="utf-8")
            for name, content in results(PATHS, DECAY).items():
                (base / (name + ".json")).write_text(json.dumps(content), encoding="utf-8")
            out = base / "report.md"
            files = [part for name in results(PATHS, DECAY)
                     for part in ("--result", "{}={}".format(name, base / (name + ".json")))]
            mta.main(["report", "--setup", str(base / "setup.json")] + files + ["--out", str(out)])
            self.assertTrue(out.read_text(encoding="utf-8").startswith("# Multi-touch attribution, 2026-11-01"))

    def test_example_is_a_valid_setup(self):
        self.assertEqual(len(mta.read_setup(mta.EXAMPLE, RULES)["channels"]), 6)

    def test_every_rule_has_a_note(self):
        self.assertEqual(set(RULES) - {"about", "notes"}, set(RULES["notes"]))


if __name__ == "__main__":
    unittest.main()
