import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "plugins/loomi-engagement/skills/engagement-ab-test-analytics"
SCRIPT = SKILL / "scripts/ab_report.py"
sys.path.insert(0, str(SCRIPT.parent))
import ab_report  # noqa: E402

RULES = json.loads((SKILL / "references/rules.json").read_text(encoding="utf-8"))


def variant(name, reached=10000, buyers=300, **extra):
    """10,000 customers, 300 buyers with one 50.00 order each, unless told otherwise."""
    v = {"name": name, "planned_share": 50, "reached": reached, "buyers": buyers, "orders": buyers,
         "revenue": buyers * 50, "revenue_sq": buyers * 50 * 50 * 1.25}
    v.update(extra)
    return v


def config(*variants, **extra):
    cfg = {"control": "A", "days_run": 28, "planned_days": 28,
           "total_reached": sum(v["reached"] for v in variants), "variants": list(variants)}
    cfg.update(extra)
    return cfg


def run(cfg, *flags):
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "counts.json").write_text(json.dumps(cfg), encoding="utf-8")
        return subprocess.run([sys.executable, str(SCRIPT), "counts.json", *flags], cwd=tmp,
                              capture_output=True, text=True, encoding="utf-8")


def analyse(cfg):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "counts.json"
        path.write_text(json.dumps(cfg), encoding="utf-8")
        return ab_report.analyse(ab_report.load(path), RULES)


class DecisionTest(unittest.TestCase):
    def check(self, decision, *variants, **extra):
        out = analyse(config(*variants, **extra))
        self.assertEqual(out["decision"], decision, out["reason"])
        return out

    def test_call_winner(self):
        out = self.check("call_winner", variant("A"), variant("B", buyers=400))
        self.assertEqual(out["winners"], ["B"])

    def test_early_win_is_not_called(self):
        self.check("keep_running", variant("A"), variant("B", buyers=400), days_run=2)

    def test_planned_end_not_reached(self):
        self.check("keep_running", variant("A"), variant("B", buyers=400), days_run=21)

    def test_early_harm(self):
        self.check("stop_harm", variant("A"), variant("B", buyers=180), days_run=10)

    def test_no_harm_call_in_first_days(self):
        self.check("keep_running", variant("A"), variant("B", buyers=180), days_run=3)

    def test_one_harmful_variant_of_two_is_only_a_warning(self):
        out = self.check("keep_running", variant("A"), variant("B", buyers=150), variant("C"), days_run=10)
        self.assertTrue(any("Already clearly worse than the control: B" in w for w in out["warnings"]))

    def test_keep_control(self):
        self.check("keep_control", variant("A"), variant("B", buyers=200))

    def test_split_mismatch(self):
        out = self.check("fix_first", variant("A"), variant("B", reached=8000, buyers=340))
        self.assertIn("planned split", out["problems"][0])

    def test_mixed_customers(self):
        pair = variant("A"), variant("B", buyers=400)
        self.check("fix_first", *pair, total_reached=40000)
        out = self.check("call_winner", *pair, total_reached=22000)
        self.assertTrue(any("less reliable" in w for w in out["warnings"]))

    def test_undeclared_variant(self):
        out = self.check("fix_first", variant("A"), variant("B"), variant("C"), declared_variants=["A", "B"])
        self.assertIn("C was used", out["problems"][0])

    def test_declared_variant_without_figures(self):
        self.check("fix_first", variant("A"), variant("B"), declared_variants=["A", "B", "C"])

    def test_empty_variant_and_missing_primary(self):
        self.check("fix_first", variant("A"), variant("B", reached=0, buyers=0, orders=0, revenue=0, revenue_sq=0))
        self.check("fix_first", variant("A"), variant("B"), metric="click")

    def test_revenue_loss_blocks_a_conversion_winner(self):
        out = self.check("trade_off", variant("A"), variant("B", buyers=400, revenue=8000, revenue_sq=200000))
        self.assertIn("revenue per customer", out["reason"])

    def test_unsubscribes_block_a_click_winner(self):
        out = self.check("trade_off", variant("A", clicked=500, unsubscribed=20),
                         variant("B", clicked=700, unsubscribed=80), metric="click")
        self.assertIn("unsubscribes", out["reason"])

    def test_two_winners_that_cannot_be_separated(self):
        out = self.check("tied_winners", variant("A"), variant("B", buyers=420), variant("C", buyers=425))
        self.assertEqual(set(out["winners"]), {"B", "C"})

    def test_best_of_two_winners(self):
        out = self.check("call_winner", variant("A"), variant("B", buyers=400), variant("C", buyers=600))
        self.assertEqual(out["winners"], ["C"])

    def test_without_a_control_the_winner_must_beat_everyone(self):
        self.check("call_winner", variant("A"), variant("B", buyers=400), control=None)
        self.check("tied_winners", variant("A"), variant("B", buyers=420), variant("C", buyers=425), control=None)

    def test_fading_lift(self):
        periods = [{"A": [5000, 150], "B": [5000, 250]}, {"A": [5000, 150], "B": [5000, 155]}]
        out = self.check("keep_running", variant("A"), variant("B", buyers=405), periods=periods)
        self.assertIn("novelty", out["reason"])

    def test_not_significant(self):
        # 10,000 of about 53,000 needed: months away, so inconclusive
        self.check("inconclusive", variant("A"), variant("B", buyers=310))
        # a 20% baseline needs about 6,500: close enough to wait
        self.check("keep_running", variant("A", reached=5000, buyers=1000), variant("B", reached=5000, buyers=1010))
        out = self.check("inconclusive", variant("A", buyers=2000), variant("B", buyers=2010))
        self.assertIn("enough data", out["reason"])

    def test_repeated_looks_raise_the_bar(self):
        pair = variant("A"), variant("B", buyers=355)  # p is about 0.03
        self.check("call_winner", *pair)
        self.check("inconclusive", *pair, looks=4, planned_days=None)

    def test_one_off_send(self):
        one_off = {"schedule": "one_off", "days_run": None, "planned_days": None, "attribution_days": 7}
        pair = variant("A"), variant("B", buyers=400)
        self.check("wait", *pair, days_since_last_send=3, **one_off)
        self.check("call_winner", *pair, days_since_last_send=8, **one_off)
        self.check("inconclusive", variant("A"), variant("B", buyers=310), days_since_last_send=8, **one_off)

    def test_auto_winner_needs_the_test_phase(self):
        pair = variant("A"), variant("B", buyers=400)
        self.check("fix_first", *pair, distribution="auto-winner")
        self.check("call_winner", *pair, distribution="auto-winner", test_phase_only=True)
        self.check("call_winner", *pair, distribution="auto-winner", test_phase_only=True,
                   traffic=[{"A": 10000, "B": 10000}])

    def test_auto_winner_passes_when_traffic_never_moved(self):
        pair = variant("A"), variant("B", buyers=400)
        level = [{"A": 5000, "B": 5050}, {"A": 5000, "B": 4950}]
        self.check("call_winner", *pair, distribution="auto-winner", traffic=level)
        moved = [{"A": 5000, "B": 5000}, {"A": 300, "B": 9000}]
        out = self.check("fix_first", *pair, distribution="auto-winner", traffic=moved)
        self.assertIn("Traffic moved", out["problems"][0])
        self.check("call_winner", *pair, distribution="auto-winner", traffic=moved, test_phase_only=True)

    def test_shares_changed_in_a_fixed_test(self):
        moved = [{"A": 8000, "B": 2000}, {"A": 2000, "B": 8000}]
        self.check("fix_first", variant("A"), variant("B", buyers=400), traffic=moved)

    def test_small_drift_in_a_big_test_is_not_a_change(self):
        drift = [{"A": 500000, "B": 500000}, {"A": 520000, "B": 480000}]  # significant, but only 2 points
        self.check("call_winner", variant("A"), variant("B", buyers=400), traffic=drift)

    def test_identical_variants_never_win(self):
        out = self.check("fix_first", variant("A"), variant("B", buyers=400), same_content=True)
        self.assertIn("Identical", out["problems"][0])

    def test_auto_traffic_skips_the_split_check(self):
        out = self.check("call_winner", variant("A"), variant("B", reached=20000, buyers=800),
                         distribution="auto-traffic")
        self.assertIsNone(out["split"])

    def test_ai_chosen_variants_never_win(self):
        # The same figures are a clear win when the split is random.
        out = self.check("not_ab_test", variant("A"), variant("B", buyers=400), distribution="ai-chosen")
        self.assertEqual((out["winners"], out["comparisons"], out["why"]), ([], [], []))

    def test_ai_chosen_comes_before_every_other_problem(self):
        # Customers are in several variants by design, so the reached counts can add up to more than the total.
        self.check("not_ab_test", variant("A"), variant("B", buyers=400), distribution="ai-chosen",
                   total_reached=12000, same_content=True, declared_variants=["A"])

    def test_goal_metric(self):
        a, b = variant("A", goal=300), variant("B", goal=400)
        out = self.check("call_winner", a, b, metric="goal", goal_label="Signed up")
        self.assertEqual(out["why"][0]["steps"][0]["step"], "goal")
        text = run(config(a, b, metric="goal", goal_label="Signed up")).stdout
        self.assertIn("**Winner: B.** 4.0% signed up", text)
        self.assertIn("| **Signed up** | **3.0%** | **4.0%** |", text)
        self.check("fix_first", variant("A"), variant("B"), metric="goal")

    def test_control_that_cannot_click(self):
        out = self.check("fix_first", variant("A", clicked=0), variant("B", clicked=900), metric="click")
        self.assertIn("The control can't do this", out["problems"][0])

    def test_control_that_sees_nothing_cannot_click(self):
        a, b = variant("A", clicked=100), variant("B", clicked=200)
        out = self.check("fix_first", a, b, metric="click", control_sees_nothing=True)
        self.assertIn("The control group has clicks", out["problems"][0])
        self.check("call_winner", variant("A"), variant("B", buyers=400), control_sees_nothing=True)

    def test_long_test_needs_no_whole_weeks(self):
        out = self.check("call_winner", variant("A"), variant("B", buyers=400), days_run=277)
        self.assertFalse(any("whole number of weeks" in w for w in out["warnings"]))
        out = self.check("call_winner", variant("A"), variant("B", buyers=400), days_run=30, planned_days=30)
        self.assertTrue(any("whole number of weeks" in w for w in out["warnings"]))

    def test_small_win_is_called_small(self):
        a, b = variant("A", reached=3000000, buyers=90000), variant("B", reached=3000000, buyers=91500)
        out = self.check("call_winner", a, b)
        self.assertAlmostEqual(out["small_win"], 1 / 60, places=4)
        self.assertFalse(out["fragile"])
        self.assertIn("significant, but small: check it's worth the change.", run(config(a, b)).stdout)

    def test_win_that_only_just_passed_expects_less(self):
        a, b = variant("A"), variant("B", buyers=350)
        out = self.check("call_winner", a, b)
        self.assertTrue(out["fragile"])
        self.assertIsNone(out["small_win"])
        text = run(config(a, b, rollout_customers=50000)).stdout
        self.assertIn("**Expect less:**", text)
        self.assertNotIn("**Expect less:**", run(config(variant("A"), variant("B", buyers=400), rollout_customers=50000)).stdout)

    def test_safe_to_switch_when_nothing_wins(self):
        a, b = variant("A", reached=200000, buyers=6000), variant("B", reached=200000, buyers=6000)
        out = self.check("inconclusive", a, b)
        self.assertEqual([x["name"] for x in out["not_worse"]], ["B"])
        self.assertIn("**Safe to switch:** B is unlikely to be more than 5% worse than A", run(config(a, b)).stdout)
        # Too little data to rule out a 5% loss.
        self.assertEqual(self.check("inconclusive", variant("A"), variant("B"))["not_worse"], [])

    def test_bounces_are_flagged(self):
        out = self.check("call_winner", variant("A", bounced=100), variant("B", buyers=400, bounced=300))
        self.assertTrue(any(w.startswith("B bounced more than A") for w in out["warnings"]))
        self.assertIn("| Bounced | 1.00% | 3.00% |", run(config(variant("A", bounced=100), variant("B", buyers=400, bounced=300))).stdout)

    def test_revenue_metric(self):
        self.check("call_winner", variant("A"), variant("B", buyers=450), metric="revenue")
        self.check("inconclusive", variant("A"), variant("B", buyers=310), metric="revenue")

    def test_zero_conversions_in_one_variant_is_still_tested(self):
        self.check("keep_control", variant("A"), variant("B", buyers=0))

    def test_too_few_conversions_is_not_tested(self):
        out = self.check("inconclusive", variant("A", buyers=2), variant("B", buyers=9))
        self.assertIsNone(out["comparisons"][0]["result"])


class WhyTest(unittest.TestCase):
    def why(self, a, b, **extra):
        out = analyse(config(variant("A", **a), variant("B", **b), **extra))
        return out["why"][0], out

    def test_clicks_explain_the_win(self):
        why, _ = self.why({"opened": 4000, "clicked": 700}, {"opened": 4010, "clicked": 950, "buyers": 400})
        self.assertEqual([x["step"] for x in why["steps"] if x["better"]], ["clicks", "purchases"])
        self.assertIn("content itself", why["points_to"])

    def test_opens_explain_the_win(self):
        # the same share of openers click, so the gain starts at the open
        why, _ = self.why({"opened": 4000, "clicked": 800}, {"opened": 4800, "clicked": 960, "buyers": 400})
        self.assertIn("subject line", why["points_to"])
        self.assertFalse(why["steps"][1]["better"])

    def test_purchases_alone_need_opens_or_clicks_to_mean_anything(self):
        self.assertIsNone(self.why({}, {"buyers": 400})[0]["points_to"])
        why, _ = self.why({"clicked": 800}, {"clicked": 805, "buyers": 400})
        self.assertIn("after the click", why["points_to"])

    def test_order_value(self):
        why, _ = self.why({}, {"revenue": 22500, "revenue_sq": 22500 * 75 * 1.25})  # 75.00 an order, not 50.00
        self.assertTrue(why["steps"][-1]["better"])

    def test_several_purchase_events_per_order_are_not_extra_evidence(self):
        def arm(name, order, events):
            n = 200 * events
            return variant(name, buyers=200, orders=n, revenue=n * order, revenue_sq=n * order * order * 1.5)

        def result(events):
            return ab_report.compare_order_value(arm("A", 50, events), arm("B", 56, events), 0.05, RULES)

        self.assertFalse(result(1)["better"])
        self.assertFalse(result(3)["better"])
        self.assertAlmostEqual(result(1)["p"], result(3)["p"])

    def test_average_order_is_not_tested_on_few_buyers(self):
        few = [variant(n, buyers=17, orders=51, revenue=51 * v, revenue_sq=51 * v * v * 1.01)
               for n, v in (("A", 50), ("B", 90))]
        out = run(config(*few, schedule="one_off", days_since_last_send=20, attribution_days=7)).stdout
        self.assertIn("Only 17 buyers for A and 17 buyers for B", out)
        self.assertNotIn("average order (", out)
        self.assertNotIn("Average order:", out)

    def test_no_explanation_for_unfair_data(self):
        out = analyse(config(variant("A"), variant("B", buyers=400), same_content=True))
        self.assertEqual(out["why"], [])

    def test_every_tied_winner_is_explained(self):
        out = analyse(config(variant("A"), variant("B", buyers=420), variant("C", buyers=425)))
        self.assertEqual([w["to"] for w in out["why"]], ["B", "C"])

    def test_report_warns_when_several_things_changed(self):
        cfg = config(variant("A"), variant("B", buyers=400), differences=["subject: x", "button: y"])
        self.assertIn("can't show which one mattered", run(cfg).stdout)
        cfg["differences"] = ["subject: x"]
        self.assertNotIn("can't show which one mattered", run(cfg).stdout)


class StatisticsTest(unittest.TestCase):
    def test_known_values(self):
        r = ab_report.compare_rate({"reached": 10400, "buyers": 312}, {"reached": 10310, "buyers": 361},
                                   "buyers", 0.05, 10)
        self.assertAlmostEqual(r["p"], 0.0414, places=3)
        self.assertAlmostEqual(r["lift"], 0.1672, places=3)
        for x, dof in ((3.841, 1), (5.991, 2), (7.815, 3), (9.488, 4), (11.070, 5)):
            self.assertAlmostEqual(ab_report.chi2_tail(x, dof), 0.05, places=4)

    def test_gain_and_loss_have_opposite_signs(self):
        r = ab_report.compare_rate({"reached": 5000, "buyers": 150}, {"reached": 5000, "buyers": 160},
                                   "buyers", 0.05, 10)
        self.assertGreater(r["gain_if_better"], 0)
        self.assertLess(r["loss_if_worse"], 0)

    def test_revenue_variance_single_orders_is_exact(self):
        # two of four customers buy once, for 10 and 30: totals 0, 0, 10, 30
        v = {"reached": 4, "buyers": 2, "orders": 2, "revenue": 40, "revenue_sq": 1000}
        self.assertAlmostEqual(ab_report.revenue_variance(v, 1.0), 150)

    def test_every_rule_has_a_note(self):
        self.assertEqual(set(RULES) - {"about", "notes"}, set(RULES["notes"]))


class CommandTest(unittest.TestCase):
    def test_example_round_trip(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "--example"], capture_output=True, text=True)
        out = run(json.loads(r.stdout))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("**Winner: 10% off.** 3.6% bought, against 3.0% for Control, a 20% improvement.", out.stdout)
        self.assertIn("**Yes.**", out.stdout)

    def test_one_off_example_round_trip(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "--example", "one_off"], capture_output=True, text=True)
        cfg = json.loads(r.stdout)
        self.assertEqual(cfg["schedule"], "one_off")
        self.assertNotIn("days_run", cfg)
        out = run(cfg)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("**Winner: 10% off.**", out.stdout)

    def test_finished_scenario_is_judged_as_one_off_not_kept_running(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "--example"], capture_output=True, text=True)
        cfg = json.loads(r.stdout)
        for k in ("days_run", "planned_days", "looks", "traffic"):
            cfg.pop(k)
        cfg.update(schedule="ongoing", days_run=3, planned_days=14)
        self.assertIn("3 of 14 days done", run(cfg).stdout)
        cfg.update(schedule="one_off", days_since_last_send=30, attribution_days=7)
        out = run(cfg).stdout
        self.assertNotIn("days done", out)
        self.assertIn("**Winner: 10% off.**", out)
        cfg.update(days_since_last_send=3)
        self.assertIn("3 of 7 days have passed since the last send", run(cfg).stdout)

    def test_ongoing_with_a_finished_send_is_judged_as_one_off(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "--example"], capture_output=True, text=True)
        cfg = json.loads(r.stdout)
        cfg.update(days_run=3, planned_days=14, days_since_last_send=32, attribution_days=7)
        out = run(cfg).stdout
        self.assertNotIn("days done", out)
        self.assertIn("**Winner: 10% off.**", out)
        self.assertIn("last customer entered 32 days ago", out)
        # A live weekly send, a weblayer with a quiet day, and a window that is still open are not finished.
        for quiet, window in ((7, 7), (1, 1), (2, 7), (10, 14)):
            cfg.update(days_since_last_send=quiet, attribution_days=window)
            out = run(cfg).stdout
            self.assertIn("3 of 14 days done", out)
            self.assertIn("if it has stopped, run the report again as one_off", out)
        cfg.update(days_since_last_send=0)
        self.assertNotIn("run the report again as one_off", run(cfg).stdout)
        cfg.pop("attribution_days")
        out = run(cfg)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("attribution_days", out.stderr)

    def test_headline_names_a_significant_secondary_result(self):
        cfg = config(variant("A", buyers=300, clicked=1000), variant("B", buyers=300, clicked=1300),
                     schedule="one_off", days_since_last_send=20, attribution_days=7)
        cfg.pop("control")
        out = run(cfg).stdout
        self.assertIn("**Inconclusive: no winner.**", out)
        head = out.splitlines()[2]
        self.assertIn("Clicked: B 13.0% against 10.0% for A (+30%)", head)
        self.assertIn("the measure agreed before the test was purchases", head)

    def test_no_secondary_sentence_when_nothing_else_moved(self):
        cfg = config(variant("A", clicked=1000), variant("B", clicked=1010),
                     schedule="one_off", days_since_last_send=20, attribution_days=7)
        self.assertNotIn("statistically significant margin", run(cfg).stdout)

    def test_money_on_few_buyers_carries_a_note(self):
        out = run(config(variant("A", buyers=17), variant("B", buyers=17))).stdout
        self.assertIn("Only 17 buyers for A and 17 buyers for B", out)
        self.assertNotIn("Only", run(config(variant("A"), variant("B"))).stdout)

    def test_very_high_click_rate_is_flagged(self):
        out = run(config(variant("A", clicked=5000), variant("B", clicked=5200))).stdout
        self.assertIn("Clicked is unusually high (50% for A, 52% for B)", out)

    def test_several_orders_per_buyer_is_flagged(self):
        for orders in (600, 900):  # two and three events per order
            out = run(config(variant("A", orders=orders), variant("B", orders=orders))).stdout
            self.assertIn("orders and revenue are counted more than once", out)
        out = run(config(variant("A", orders=345), variant("B", orders=345))).stdout  # 15% repeat buyers
        self.assertNotIn("counted more than once", out)

    def test_one_off_without_its_inputs_says_what_is_missing(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "--example", "one_off"], capture_output=True, text=True)
        cfg = json.loads(r.stdout)
        cfg.pop("days_since_last_send")
        out = run(cfg)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("days_since_last_send", out.stderr)
        self.assertIn("--example one_off", out.stderr)

    def test_names_cannot_break_the_table(self):
        out = run(config(variant("A"), variant("B | 10 € off", buyers=400)))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("B \\| 10 € off", out.stdout)

    def test_short_by_default_and_details_on_request(self):
        cfg = config(variant("A"), variant("B", buyers=400), variant("C"))
        short, full = run(cfg).stdout, run(cfg, "--details").stdout
        self.assertNotIn("p-value", short)
        self.assertIn("p-value", full)
        self.assertIn("chi-square", full)
        self.assertTrue(full.startswith(short.rstrip()))

    def test_unfair_data_shows_no_lifts(self):
        out = run(config(variant("A"), variant("B", buyers=400), same_content=True)).stdout
        self.assertNotIn("Is the difference real", out)
        self.assertNotIn("(winner)", out)

    def test_ai_chosen_report_shows_no_lifts_even_with_details(self):
        cfg = config(variant("A"), variant("B", buyers=400), distribution="ai-chosen", differences=["new image"])
        for flags in ([], ["--details"]):
            text = run(cfg, *flags).stdout
            self.assertIn("**Not an A/B test: no winner.**", text)
            self.assertIn("**What was different:** new image.", text)
            for word in ("Lift", "p-value", "(winner)", "What is it worth", "Can you trust"):
                self.assertNotIn(word, text)
        self.assertEqual(json.loads(run(cfg, "--json").stdout)["revenue_impact"], [])

    def test_without_a_control_the_winner_is_shown_against_the_runner_up(self):
        out = run(config(variant("A", buyers=400), variant("B"), control=None)).stdout
        self.assertIn("**Winner: A.** 4.0% bought, against 3.0% for B, a 33% improvement.", out)
        self.assertIn("| A vs B | +33% |", out)
        self.assertIn("- **A:** +5,000 (likely +", out)

    def test_revenue_impact(self):
        out = json.loads(run(config(variant("A"), variant("B", buyers=400), rollout_customers=5000), "--json").stdout)
        impact = out["revenue_impact"][0]
        self.assertAlmostEqual(impact["during"][0], 5000)  # (2.00 - 1.50) x 10,000
        self.assertAlmostEqual(impact["rollout"][0], 2500)
        blocked = json.loads(run(config(variant("A"), variant("B"), total_reached=90000), "--json").stdout)
        self.assertEqual(blocked["revenue_impact"], [])

    def test_bad_input_is_refused(self):
        a, b = variant("A"), variant("B")
        for cfg, message in (
            (config(a, variant("B", buyers=20000)), "more than reached"),
            (config(a, {**b, "buyers": "300"}), "must be a number"),
            (config(a, variant("B", orders=10)), "fewer orders than buyers"),
            (config(a, b, total_reached=100), "total_reached is less"),
            (config(a, variant("A")), "must be different"),
            (config(a, b, control="Z"), "not one of the variants"),
            (config(a, b, metric="opens"), "metric must be one of"),
            (config(a, b, days_run=None), "needs days_run"),
            (config(a, b, schedule="one_off"), "needs days_since_last_send"),
            ({"variants": [a]}, "at least two variants"),
        ):
            with self.subTest(message=message):
                r = run(cfg)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(message, r.stderr)
                self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()
