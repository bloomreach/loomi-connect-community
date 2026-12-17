"""Tests for discovery-change-scorecard's change_scorecard.py. All fixtures are synthetic: made-up rules, queries and
figures in the shape list_discovery_rule_impact and get_discovery_performance return."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "plugins/loomi-discovery/skills/discovery-change-scorecard"
SCRIPT = SKILL / "scripts/change_scorecard.py"
FX = ROOT / "tests/fixtures/discovery/change-scorecard"
BASE = ("--rules", FX / "impact.json", "--control", FX / "control_search.json")


def run(*args):
    """Run the script by its full path from an empty folder, as the assistant would."""
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True,
                           encoding="utf-8", cwd=tmp, timeout=60)
        assert not any(Path(tmp).iterdir()), "the script wrote to the working folder"
    return r


def scored(*args):
    r = run(*BASE, "--json", *args)
    assert r.returncode == 0, r.stderr
    return {(x["rule_type"], x["rule_id"]): x for x in json.loads(r.stdout)["rules"]}


class ChangeScorecardTest(unittest.TestCase):
    def test_help(self):
        self.assertEqual(run("--help").returncode, 0)

    def test_every_verdict(self):
        s = scored()
        expected = {("ranking", "9001"): "hurt", ("synonym", "9002"): "helped", ("ranking", "9003"): "too little data",
                    ("ranking", "9004"): "no clear effect", ("synonym", "9005"): "looks redirected",
                    ("redirect", "9005"): "can't measure", ("ranking", "9007"): "can't measure",
                    ("ranking", "9008"): "needs control", ("ranking", "9009"): "can't measure",
                    ("ranking", "9010"): "can't measure"}
        self.assertEqual({k: v["verdict"] for k, v in s.items()}, expected)
        self.assertEqual(s[("ranking", "9003")]["leaning"], "worse")
        self.assertNotIn("leaning", s[("ranking", "9004")])

    def test_effects_are_relative_to_the_site(self):
        s = scored()
        boots = s[("ranking", "9001")]
        self.assertAlmostEqual(boots["effect"]["conversion"], -0.5)
        lo, hi = boots["conversion_range"]
        self.assertLess(hi, 0)
        self.assertLess(lo, -0.5)
        self.assertAlmostEqual(boots["revenue_per_30_days"], -6000)

    def test_a_site_wide_swing_is_not_credited_to_the_rule(self):
        # the whole site's conversion doubled too, so the boots rule (half the orders) is now a far bigger drop,
        # and the trainers synonym (+75% raw) is a drop relative to the site
        ctl = json.loads((FX / "control_search.json").read_text(encoding="utf-8"))
        ctl["data"]["current"]["conversions"] = 50000
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "ctl.json"
            p.write_text(json.dumps(ctl), encoding="utf-8")
            r = subprocess.run([sys.executable, str(SCRIPT), "--rules", str(FX / "impact.json"), "--control", str(p),
                                "--json"], capture_output=True, text=True, encoding="utf-8")
        s = {(x["rule_type"], x["rule_id"]): x for x in json.loads(r.stdout)["rules"]}
        self.assertAlmostEqual(s[("synonym", "9002")]["effect"]["conversion"], 1.75 / 2 - 1)

    def test_redirect_and_synonym_on_one_query_are_flagged_together(self):
        s = scored()
        self.assertTrue(any("redirect 9005" in n for n in s[("synonym", "9005")]["notes"]))
        self.assertTrue(any("synonym 9005" in n for n in s[("redirect", "9005")]["notes"]))
        self.assertTrue(any("landing page" in n for n in s[("redirect", "9005")]["notes"]))
        self.assertEqual(s[("redirect", "9005")]["redirect_to"], "https://shop.example.com/c/sparkle")

    def test_table_order_and_revenue_only_for_clear_verdicts(self):
        r = run(*BASE)
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = [l for l in r.stdout.splitlines() if l.startswith("| ") and l[2].isdigit()]
        verdicts = [l.split(" | ")[1] for l in rows]
        self.assertEqual(verdicts[:3], ["hurt", "helped", "too little data (leaning worse)"])
        self.assertTrue(rows[0].endswith("| -$6,000 |"))
        self.assertTrue(rows[2].endswith("| - |"), "no revenue figure without a clear verdict")
        self.assertIn("30100, 30110, 30120 +1 more", r.stdout)
        self.assertIn("NEXT_WINDOW_PARTIAL on 10 rule(s)", r.stdout)
        self.assertIn("need a control file", r.stdout)

    def test_controls_needed_skips_rules_that_cant_be_measured(self):
        r = run("--rules", FX / "impact.json", "--controls-needed")
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = json.loads(r.stdout)
        self.assertEqual([(c["tab"], c["start_date"], c["compare_start_date"]) for c in calls],
                         [("category", "2026-11-01", "2026-10-01"), ("search", "2026-11-01", "2026-10-01")])

    def test_out_writes_the_same_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "scorecard.md"
            r = subprocess.run([sys.executable, str(SCRIPT), *map(str, BASE), "--out", str(out)],
                               capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(out.read_text(encoding="utf-8"), r.stdout)

    def test_error_returned_as_data_stops_without_the_url(self):
        r = run("--rules", FX / "denied.json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout, "")
        self.assertIn("[ACCESS_DENIED]", r.stderr)
        self.assertNotIn("internal.example", r.stderr)

    def test_wrong_files_fail_cleanly(self):
        r = run("--rules", FX / "control_search.json")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no rows", r.stderr)
        r = run("--rules", FX / "impact.json", "--control", FX / "impact.json")
        self.assertEqual(r.returncode, 1)
        self.assertIn("isn't a get_discovery_performance response", r.stderr)
        r = run("--rules", "missing.json")
        self.assertEqual(r.returncode, 1)
        self.assertIn("can't read", r.stderr)

    def test_every_rule_has_a_note(self):
        rules = json.loads((SKILL / "references/rules.json").read_text(encoding="utf-8"))
        keys = set(rules) - {"about", "notes"}
        self.assertEqual(keys, set(rules["notes"]))


if __name__ == "__main__":
    unittest.main()
