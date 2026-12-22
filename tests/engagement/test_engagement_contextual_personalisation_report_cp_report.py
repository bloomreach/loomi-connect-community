import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "plugins/loomi-engagement/skills/engagement-contextual-personalisation-report"
SCRIPT = SKILL / "scripts/cp_report.py"
sys.path.insert(0, str(SCRIPT.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cp_report  # noqa: E402
import cp_simulation  # noqa: E402

RULES = json.loads((SKILL / "references/rules.json").read_text(encoding="utf-8"))
A, B = "Variant A", "Variant B"


def cells(a, b):
    """a and b are (customers, goals)."""
    return {A: {"customers": a[0], "goals": a[1]}, B: {"customers": b[0], "goals": b[1]}}


def config(cp, comparison, **extra):
    cfg = {"name": "Test", "variants": [A, B], "goal_label": "Clicked", "planned": {"cp": 80, "comparison": 20},
           "weeks_run": 6, "learning_weeks_left_out": 1, "groups": {"cp": cp, "comparison": comparison}}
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
        loaded = cp_report.load(path)
    return loaded, cp_report.analyse(loaded, RULES)


def report(cfg):
    loaded, out = analyse(cfg)
    return out, cp_report.render(loaded, out, RULES)


# A plain, fair test: 40,000 in CP at 6%, 5,000 per variant in the comparison group at 5% and 4%.
FAIR_CP = cells((24000, 1440), (16000, 960))
FAIR_CMP = cells((5000, 250), (5000, 200))


class SimulatedTests(unittest.TestCase):
    """Simulated CP tests with planted answers: does the report find what was planted?"""

    @classmethod
    def setUpClass(cls):
        cls.sims = {}
        for name in ("personalising", "one_winner", "no_preference", "hidden_driver"):
            cls.sims[name] = report(cp_simulation.simulate(name))

    def test_planted_preferences_are_found_and_backed(self):
        out, text = self.sims["personalising"]
        self.assertEqual(out["decision"], "keep_cp")
        top = out["who"]["categories"][0]
        self.assertEqual(top["category"], "Purchase history")
        self.assertEqual(top["strength"], "strong")
        self.assertEqual(top["backed"], "yes")
        self.assertEqual(top["best"]["name"], "Orders")
        repeat = {r["band"]: r for r in out["bands"] if r["stand_in"] == "Orders"}
        self.assertEqual(repeat["2-4"]["favoured"], B)
        self.assertEqual(repeat["0"]["favoured"], A)
        self.assertNotIn("disagrees", {r["agreement"] for r in out["bands"]})
        self.assertEqual(out["missed"], [])
        self.assertIn("Keep contextual personalisation", text)

    def test_exploration_estimate_is_an_upper_bound_near_the_truth(self):
        out, _ = self.sims["personalising"]
        truth = cp_simulation.simulate.__defaults__[4]
        self.assertGreaterEqual(out["exploration"]["rate"], truth * 0.8)
        self.assertLessEqual(out["exploration"]["rate"], truth * 2.5)

    def test_one_better_variant_is_not_called_personalising(self):
        out, text = self.sims["one_winner"]
        self.assertEqual(out["best"], B)
        self.assertIn(out["personalising"]["state"], ("mostly_one", "converged"))
        self.assertNotEqual(out["decision"], "keep_cp")
        self.assertFalse(any(c["strength"] == "strong" for c in out["who"]["categories"]))

    def test_no_preferences_means_no_gain_and_no_backed_link(self):
        out, text = self.sims["no_preference"]
        self.assertEqual(out["decision"], "no_clear_gain")
        self.assertFalse(any(c.get("backed") == "yes" for c in out["who"]["categories"]))
        self.assertEqual(out["missed"], [])

    def test_preference_the_model_cant_see_is_reported_as_missed(self):
        out, text = self.sims["hidden_driver"]
        self.assertTrue(out["missed"])
        self.assertEqual((out["missed"][0]["stand_in"], out["missed"][0]["band"], out["missed"][0]["best"]),
                         ("Country", "DE", A))
        self.assertIn("**Missed opportunity:**", text)

    def test_no_comparison_group_cant_be_evaluated(self):
        out, text = report(cp_simulation.simulate("personalising", customers=20000, cp_share=1.0))
        self.assertEqual(out["decision"], "cant_evaluate")
        self.assertIn("no comparison group", text)
        self.assertIn("### What the AI's picks follow", text)

    def test_a_stopped_test_never_suggests_waiting(self):
        for name in ("personalising", "one_winner", "no_preference", "hidden_driver"):
            cfg = cp_simulation.simulate(name, customers=30000)
            cfg["still_sending"] = False
            _, text = report(cfg)
            for phrase in (" yet", "so far", "keep it running", "more data comes in", "still learning", "recent"):
                self.assertNotIn(phrase, text.lower(), f"{name}: {phrase!r}")

    def test_simulation_is_repeatable(self):
        self.assertEqual(cp_simulation.simulate("personalising", customers=3000),
                         cp_simulation.simulate("personalising", customers=3000))


class VerdictTests(unittest.TestCase):
    def test_keep_cp(self):
        out, text = report(config(FAIR_CP, FAIR_CMP))
        self.assertEqual(out["decision"], "keep_cp")
        self.assertEqual(out["best"], A)
        self.assertAlmostEqual(out["vs_best"]["lift"], 0.2)
        self.assertIn("20% better than sending everyone the best single variant (Variant A)", text)
        self.assertIn("**statistically significant** (p = 0.002)", text)
        self.assertIn("| Statistically significant? | Chance the AI is better |", text)
        self.assertGreater(out["vs_best"]["chance"], 0.99)
        self.assertIn("| Yes (p = 0.002) | over 99% |", text)
        self.assertIn("(the first week)", text)

    def test_no_clear_gain_says_not_significant(self):
        out, text = report(config(cells((24000, 1200), (16000, 800)), cells((5000, 250), (5000, 200))))
        self.assertIn("**not statistically significant**", text)
        self.assertRegex(text, r"\| No \(p = 1\.00\) \| 50% \|")
        self.assertIn("the AI's pick does no better", text)

    def test_switch_when_the_best_variant_beats_cp(self):
        out, text = report(config(cells((24000, 960), (16000, 640)), cells((5000, 300), (5000, 200))))
        self.assertEqual(out["decision"], "switch")
        self.assertIn("**Switch to Variant A.**", text)

    def test_no_clear_gain_when_cp_matches_the_best(self):
        out, text = report(config(cells((24000, 1200), (16000, 800)), cells((5000, 250), (5000, 200))))
        self.assertEqual(out["decision"], "no_clear_gain")

    def test_small_win_is_called_small(self):
        # CP at 5.09% against the best variant at 5.00%: a 1.8% gain, clear only because the test is huge.
        cp = cells((2000000, 101800), (2000000, 101800))
        out, text = report(config(cp, cells((500000, 25000), (500000, 20000))))
        self.assertEqual(out["decision"], "keep_cp")
        self.assertIn("The gain is small", text)

    def test_too_early(self):
        out, text = report(config(cells((3000, 180), (2000, 120)), cells((600, 30), (600, 24))))
        self.assertEqual(out["decision"], "too_early")
        self.assertIn("10,000", text)

    def test_too_small_once_it_has_stopped_sending(self):
        out, text = report(config(cells((3000, 180), (2000, 120)), cells((600, 30), (600, 24)), still_sending=False))
        self.assertEqual(out["decision"], "too_early")
        self.assertIn("**Too small to judge.** It stopped sending at", text)
        self.assertNotIn("customers so far", text)

    def test_no_keep_running_once_it_has_stopped_sending(self):
        cmp_cells = cells((5000, 250), (5000, 200))
        _, running = report(config(cells((24000, 1200), (16000, 800)), cmp_cells))
        self.assertIn("keep it running", running)
        out, stopped = report(config(cells((24000, 1200), (16000, 800)), cmp_cells, still_sending=False))
        self.assertEqual(out["decision"], "no_clear_gain")
        self.assertNotIn("keep it running", stopped)
        self.assertIn("It has stopped sending, so more time won't settle it", stopped)
        self.assertIn("**No clear winner.**", stopped)

    def test_still_sending_must_be_true_or_false(self):
        r = run(config(FAIR_CP, FAIR_CMP, still_sending="no"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("still_sending must be true or false", r.stderr)

    def test_split_off_plan_is_fixed_first(self):
        out, text = report(config(cells((12000, 720), (8000, 480)), cells((10000, 500), (10000, 400))))
        self.assertEqual(out["decision"], "fix_first")
        self.assertIn("was set to 80%", text)

    def test_comparison_group_split_unevenly_is_fixed_first(self):
        out, _ = report(config(FAIR_CP, cells((7000, 350), (3000, 120))))
        self.assertEqual(out["decision"], "fix_first")

    def test_setup_changed_mid_test_is_fixed_first(self):
        out, _ = report(config(FAIR_CP, FAIR_CMP, checks={"changed_mid_test": True}))
        self.assertEqual(out["decision"], "fix_first")

    def test_timing_between_node_and_message_cant_be_evaluated(self):
        out, text = report(config(FAIR_CP, FAIR_CMP, checks={"timing_between": True}))
        self.assertEqual(out["decision"], "cant_evaluate")
        self.assertIn("breaks attribution", text)

    def test_missing_variant_type_cant_be_evaluated(self):
        out, _ = report(config(FAIR_CP, FAIR_CMP, checks={"variant_type_tracked": False}))
        self.assertEqual(out["decision"], "cant_evaluate")

    def test_values_change_the_winner(self):
        # B converts less but is worth three times as much, so B is the best single variant by value.
        out, text = report(config(FAIR_CP, FAIR_CMP, values={A: 1, B: 3}))
        self.assertEqual(out["best"], B)
        self.assertIn("Value per customer", text)


class WarningTests(unittest.TestCase):
    def test_warnings(self):
        cfg = config(FAIR_CP, FAIR_CMP, learning_weeks_left_out=0,
                     checks={"one_off": True, "distribute_hours": 2, "finished": True})
        out, text = report(cfg)
        self.assertEqual(out["decision"], "keep_cp")
        self.assertIn("learning period is included", text)
        self.assertIn("plain A/B test", text)
        self.assertIn("has been finished", text)


def band(name, cp, comparison, weekly=None):
    b = {"band": name, "cp": cp, "comparison": comparison}
    if weekly:
        b["weekly"] = weekly
    return b


class BandTests(unittest.TestCase):
    def categories(self, repeat_cmp):
        orders = {"name": "Orders", "bands": [
            band("0-1", cells((21000, 1300), (3000, 120)), cells((3500, 200), (3500, 130))),
            band("2+", cells((3000, 140), (13000, 840)), repeat_cmp)]}
        device = {"name": "Device", "bands": [
            band("Mobile", cells((14400, 864), (9600, 576)), cells((3000, 150), (3000, 120))),
            band("Desktop", cells((9600, 576), (6400, 384)), cells((2000, 100), (2000, 80)))]}
        return [{"category": "Purchase history", "stand_ins": [orders]},
                {"category": "Session activity", "stand_ins": [device]},
                {"category": "Customer profile", "ticked": False, "stand_ins": []}]

    def test_agreement_and_unticked(self):
        out, text = report(config(FAIR_CP, FAIR_CMP, categories=self.categories(cells((1500, 60), (1500, 120)))))
        top = out["who"]["categories"][0]
        self.assertEqual(top["category"], "Purchase history")
        self.assertEqual(top["backed"], "yes")
        self.assertEqual(out["who"]["unticked"], ["Customer profile"])
        self.assertIn("Not used (unticked in the setup): Customer profile.", text)
        self.assertIn("✓ agrees", text)

    def test_disagreement_is_flagged(self):
        out, text = report(config(FAIR_CP, FAIR_CMP, categories=self.categories(cells((1500, 120), (1500, 50)))))
        rows = {r["band"]: r for r in out["bands"]}
        self.assertEqual(rows["2+"]["agreement"], "disagrees")
        self.assertEqual(out["who"]["categories"][0]["backed"], "no")
        self.assertIn("✗ another variant does better", text)
        self.assertIn("**Watch:**", text)

    def test_small_bands_are_not_judged(self):
        out, _ = report(config(FAIR_CP, FAIR_CMP, categories=self.categories(cells((100, 4), (100, 8)))))
        rows = {r["band"]: r for r in out["bands"]}
        self.assertEqual(rows["2+"]["agreement"], "not enough data")

    def test_exploration_from_decisive_bands(self):
        weekly_a = [{A: 500, B: 500}, {A: 900, B: 100}, {A: 960, B: 40}, {A: 970, B: 30}]
        weekly_b = [{A: 500, B: 500}, {A: 100, B: 900}, {A: 40, B: 960}, {A: 30, B: 970}]
        cats = [{"category": "Purchase history", "stand_ins": [{"name": "Orders", "bands": [
            band("0-1", cells((2900, 170), (100, 4)), cells((500, 25), (500, 20)), weekly_a),
            band("2+", cells((100, 4), (2900, 170)), cells((500, 20), (500, 25)), weekly_b)]}]}]
        out, text = report(config(FAIR_CP, FAIR_CMP, categories=cats))
        e = out["exploration"]
        self.assertAlmostEqual(e["minority"], 0.035)
        self.assertAlmostEqual(e["rate"], 0.07)
        self.assertIn("Up to about 7% of decisions", text)
        self.assertIn("fell from 50% in the first week to 3% in the last", text)


class PersonalisingTests(unittest.TestCase):
    def test_converged(self):
        weekly = [{A: 500, B: 500}] + [{A: 950, B: 50}] * 4
        out, text = report(config(FAIR_CP, FAIR_CMP, weekly=weekly))
        self.assertEqual(out["personalising"]["state"], "converged")
        self.assertIn("**One winner for everyone.**", text)

    def test_shifting(self):
        weekly = [{A: 500, B: 500}, {A: 500, B: 500}, {A: 500, B: 500}, {A: 650, B: 350}, {A: 700, B: 300}]
        out, text = report(config(FAIR_CP, FAIR_CMP, weekly=weekly))
        self.assertEqual(out["personalising"]["trend"], "shifting")
        self.assertIn("still learning", text)


class FewGoalsTests(unittest.TestCase):
    def test_one_goal_in_the_comparison_group_is_not_a_win(self):
        out, text = report(config(cells((4000, 14), (4400, 16)), cells((1050, 1), (1050, 0)), goal_label="Bought"))
        self.assertEqual(out["decision"], "too_few_goals")
        self.assertIn("**Too few goals to judge.** Only 31 customers reached the goal, 1 of them", text)
        self.assertIn("Too few to test", text)
        self.assertIn("Keep it running", text)
        self.assertNotIn("275%", text)

    def test_no_goals_in_the_comparison_group_does_not_crash(self):
        for goals in (14, 900):
            out, _ = report(config(cells((4000, goals), (4400, goals)), cells((1050, 0), (1050, 0))))
            self.assertEqual(out["decision"], "too_few_goals")

    def test_too_few_goals_once_stopped_does_not_say_keep_running(self):
        _, text = report(config(cells((4000, 14), (4400, 16)), cells((1050, 1), (1050, 0)), still_sending=False))
        self.assertNotIn("keep it running", text.lower())
        self.assertIn("rerun it on a bigger audience", text)

    def test_bands_with_too_few_goals_are_not_judged(self):
        band = {"cp": cells((9000, 20), (100, 0)), "comparison": cells((400, 3), (400, 0))}
        other = {"cp": cells((100, 0), (9000, 20)), "comparison": cells((400, 0), (400, 3))}
        out, _ = report(config(FAIR_CP, FAIR_CMP, categories=[{"category": "Purchase history", "stand_ins": [
            {"name": "Orders", "bands": [{"band": "0", **band}, {"band": "1+", **other}]}]}]))
        self.assertEqual([r["agreement"] for r in out["bands"]], ["not enough data"] * 2)
        self.assertEqual([r["gain"] for r in out["bands"]], [None, None])
        self.assertEqual(out["missed"], [])


class StoppedAndClicksTests(unittest.TestCase):
    UNCLEAR = (cells((4000, 200), (4400, 220)), cells((1050, 50), (1050, 51)))

    def test_an_old_last_decision_means_it_has_stopped(self):
        _, text = report(config(*self.UNCLEAR, still_sending=True, days_since_last_decision=32))
        self.assertIn("**No clear winner.**", text)
        self.assertIn("last decision was 32 days ago", text)
        self.assertNotIn("keep it running", text)
        _, text = report(config(*self.UNCLEAR, days_since_last_decision=7))
        self.assertIn("keep it running", text)
        self.assertNotIn("judged as a test that has stopped", text)

    def test_a_finished_test_has_stopped(self):
        _, text = report(config(*self.UNCLEAR, checks={"finished": True}))
        self.assertIn("**No clear winner.**", text)
        self.assertNotIn("keep it running", text)

    def test_very_high_click_rate_is_flagged_except_on_weblayers(self):
        busy = (cells((4000, 2000), (4400, 2200)), cells((1050, 500), (1050, 510)))
        self.assertIn("click rate is unusually high (50% for Variant A", report(config(*busy))[1])
        self.assertNotIn("unusually high", report(config(*busy, channel="weblayer"))[1])
        self.assertNotIn("unusually high", report(config(*busy, goal_label="Opened"))[1])
        self.assertNotIn("unusually high", report(config(*self.UNCLEAR))[1])


class InputTests(unittest.TestCase):
    def test_goals_above_customers_is_refused(self):
        r = run(config(cells((100, 200), (100, 5)), FAIR_CMP))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("more than customers", r.stderr)

    def test_unknown_variant_is_refused(self):
        r = run(config({"Variant C": {"customers": 5, "goals": 1}}, FAIR_CMP))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not one of the variants", r.stderr)

    def test_json_and_details(self):
        r = run(config(FAIR_CP, FAIR_CMP), "--json")
        self.assertEqual(json.loads(r.stdout)["decision"], "keep_cp")
        self.assertIn("### Details", run(config(FAIR_CP, FAIR_CMP), "--details").stdout)

    def test_example_round_trip(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "--example"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        out = run(json.loads(r.stdout))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("## Contextual personalisation report", out.stdout)

    def test_every_rule_has_a_note(self):
        self.assertEqual(set(RULES) - {"about", "notes"}, set(RULES["notes"]))


if __name__ == "__main__":
    unittest.main()
