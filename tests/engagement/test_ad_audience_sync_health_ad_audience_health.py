import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "plugins/loomi-engagement/skills/ad-audience-sync-health"
SCRIPT = SKILL / "scripts/ad_audience_health.py"
FIX = ROOT / "tests/fixtures/engagement/ad-audience-sync-health"


def f(name):
    return str(FIX / name)


def run(*args):
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=tmp, capture_output=True, text=True, encoding="utf-8")
    return r.returncode, r.stdout


def full(*extra):
    code, out = run("--external", f("external.json"), "--segmentations", f("segmentations.json"),
                    "--segmentation-detail", f("seg_detail_1.json"), "--segmentation-detail", f("seg_detail_3.json"),
                    "--integrations", f("integrations.json"), "--consent-settings", f("consent_settings.json"),
                    "--scenario", f("scenario_1.json"), "--scenario", f("scenario_2.json"),
                    "--autosegments", f("autosegments.json"), "--autosegment-detail", f("autoseg_detail_1.json"),
                    "--autosegment-detail", f("autoseg_detail_2.json"), "--autosegment-detail", f("autoseg_detail_4.json"),
                    "--size", "ext1=0", "--size", "scn000000000000000000001:3=50", "--last-sync", "ext1=2026-11-03",
                    "--today", "2026-11-04", *extra)
    if code:
        raise AssertionError(out)
    return json.loads(out)


def kinds(item):
    return {x["kind"]: x["priority"] for x in item["findings"]}


def audience(out, key):
    return next(a for a in out["audiences"] if a["key"] == key)


class AdAudienceHealthTest(unittest.TestCase):
    def test_rules_every_key_has_a_note(self):
        rules = json.loads((SKILL / "references/rules.json").read_text(encoding="utf-8"))
        self.assertEqual(set(rules) - {"about", "notes"}, set(rules["notes"]))

    def test_ads_destinations_and_consent_category(self):
        out = full()
        self.assertEqual([d["type"] for d in out["ads_destinations"]], ["facebook-ads", "google-adwords"])  # not the mail integration
        self.assertEqual(out["consent"]["advertising_categories"], ["advertising"])

    def test_ad_step_found_by_integration_id_and_path(self):
        out = full()
        a = audience(out, "scn000000000000000000001:3")
        self.assertEqual(a["matched_by"], "ads integration id")
        self.assertEqual(a["sources"], ["seg000000000000000000003"])
        self.assertEqual(a["consent"], ["newsletter"])  # from the segmentation detail, not advertising
        k = kinds(a)
        self.assertEqual(k["no_ad_consent"], "high")  # live scenario
        self.assertEqual(k["too_small"], "medium")
        self.assertEqual(a["min_size_rule_of_thumb"], 100)
        keys = {x["key"] for x in out["audiences"]}
        self.assertNotIn("scn000000000000000000001:4", keys)  # an email step is never an ad audience

    def test_duplicate_destination_and_source(self):
        out = full()
        self.assertEqual(out["duplicates"][0]["audiences"], ["scn000000000000000000001:3", "scn000000000000000000002:3"])
        b = audience(out, "scn000000000000000000002:3")
        self.assertNotIn("no_ad_consent", kinds(b))  # its own condition filters on advertising consent

    def test_native_add_and_remove_share_a_source_but_are_not_duplicates(self):
        data = json.loads(Path(f("scenario_1.json")).read_text(encoding="utf-8"))["result"]["data"]
        for node, operation in zip(data["nodes"][2:], ("add_customers", "remove_customers")):
            node.update(type="add-to-ads-audience", operation=operation, ad_integration_id="int0000000000000000000fb1")
        add, remove = (data["_id"] + suffix for suffix in (":3", ":4"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scenario.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            code, raw = run("--scenario", str(path), "--integrations", f("integrations.json"),
                            "--consent-settings", f("consent_settings.json"), "--today", "2026-11-04",
                            "--size", add + "=50", "--size", remove + "=0", "--last-sync", remove + "=2026-10-01")
        self.assertEqual(code, 0, raw)
        out = json.loads(raw)
        self.assertEqual(out["duplicates"], [])
        self.assertEqual(audience(out, add)["operation"], "add_customers")
        self.assertEqual(kinds(audience(out, add))["no_ad_consent"], "high")
        self.assertIn("too_small", kinds(audience(out, add)))
        self.assertEqual(audience(out, remove)["operation"], "remove_customers")
        self.assertEqual(kinds(audience(out, remove)), {"review_removal": "low", "stale": "high"})

    def test_removal_gated_by_its_own_consent_category(self):
        base = json.loads(Path(f("scenario_1.json")).read_text(encoding="utf-8"))["result"]["data"]
        gate, general = {"general_consent": False, "consent_category": "all"}, {"general_consent": True, "consent_category": None}
        cases = [("remove_customers", gate, "active", "high"), ("remove_customers", gate, "inactive", "medium"),
                 ("remove_customers", general, "active", None), ("remove_customers", {}, "active", None),
                 ("remove_customers", {"consent_category": "all"}, "active", "high"),  # general_consent wasn't saved
                 ("add_customers", gate, "active", None)]
        for operation, consent, status, expected in cases:
            with self.subTest(operation=operation, consent=consent, status=status), tempfile.TemporaryDirectory() as tmp:
                data = json.loads(json.dumps(base))
                data["status"] = status
                data["nodes"][2].update(type="add-to-ads-audience", operation=operation, **consent)
                path = Path(tmp) / "scenario.json"
                path.write_text(json.dumps(data), encoding="utf-8")
                code, raw = run("--scenario", str(path), "--integrations", f("integrations.json"), "--today", "2026-11-04")
                self.assertEqual(code, 0, raw)
                step = audience(json.loads(raw), data["_id"] + ":3")
                self.assertEqual(kinds(step).get("removal_needs_consent"), expected)
                self.assertEqual(step["step_consent"], "all" if expected else None)

    def test_removal_nothing_leads_to(self):
        base = json.loads(Path(f("scenario_1.json")).read_text(encoding="utf-8"))["result"]["data"]
        link = lambda a, b: {"source": {"node_id": a, "connector_index": 1}, "destination": {"node_id": b, "connector_index": 0}}
        for operation, connections, status, expected in [
                ("remove_customers", [link(1, 2)], "active", "high"),
                ("remove_customers", [link(1, 2)], "inactive", "medium"),
                ("remove_customers", [link(1, 2), link(9, 3)], "active", "high"),  # its branch doesn't start at a trigger
                ("remove_customers", [link(1, 2), link(2, 3)], "active", None),
                ("remove_customers", [], "active", "high"),  # saved, and nothing is connected
                ("remove_customers", None, "active", None),  # connections weren't saved: nothing to conclude
                ("add_customers", [link(1, 2)], "active", None)]:
            with self.subTest(operation=operation, connections=connections, status=status), tempfile.TemporaryDirectory() as tmp:
                data = json.loads(json.dumps(base))
                data.update(status=status, connections=connections)
                if connections is None:
                    del data["connections"]
                data["nodes"].append({"id": 9, "type": "condition", "name": "Loose end"})
                data["nodes"][2].update(type="add-to-ads-audience", operation=operation)
                path = Path(tmp) / "scenario.json"
                path.write_text(json.dumps(data), encoding="utf-8")
                code, raw = run("--scenario", str(path), "--integrations", f("integrations.json"), "--today", "2026-11-04")
                self.assertEqual(code, 0, raw)
                self.assertEqual(kinds(audience(json.loads(raw), data["_id"] + ":3")).get("removal_not_connected"), expected)

    def test_removal_behind_a_switched_off_trigger_is_connected(self):
        # A run-once trigger switches itself off after it has fired, so "never runs" would be wrong.
        data = json.loads(Path(f("scenario_1.json")).read_text(encoding="utf-8"))["result"]["data"]
        data["nodes"][0].update(type="now-trigger", active=False)
        data["nodes"][2].update(type="add-to-ads-audience", operation="remove_customers")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scenario.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            code, raw = run("--scenario", str(path), "--integrations", f("integrations.json"), "--today", "2026-11-04")
        self.assertEqual(code, 0, raw)
        self.assertNotIn("removal_not_connected", kinds(audience(json.loads(raw), data["_id"] + ":3")))

    def test_removal_without_a_condition(self):
        data = json.loads(Path(f("scenario_1.json")).read_text(encoding="utf-8"))["result"]["data"]
        data["nodes"][2].update(type="add-to-ads-audience", operation="remove_customers")
        link = lambda a, b: {"source": {"node_id": a, "connector_index": 1}, "destination": {"node_id": b, "connector_index": 0}}
        for connections, expected in [([link(1, 3)], "low"), ([link(1, 2), link(2, 3)], None),
                                      ([link(1, 2)], None),  # nothing reaches it: that's the finding
                                      (None, None)]:  # connections weren't saved: the path is unknown
            with self.subTest(connections=connections), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "scenario.json"
                saved = {k: v for k, v in data.items() if k != "connections"}
                if connections is not None:
                    saved["connections"] = connections
                path.write_text(json.dumps(saved), encoding="utf-8")
                code, raw = run("--scenario", str(path), "--integrations", f("integrations.json"), "--today", "2026-11-04")
                self.assertEqual(code, 0, raw)
                self.assertEqual(kinds(audience(json.loads(raw), data["_id"] + ":3")).get("no_audience_filter"), expected)

    def test_external_segments(self):
        out = full()
        self.assertEqual(kinds(audience(out, "ext2"))["source_archived"], "high")
        self.assertEqual(kinds(audience(out, "ext1")), {"empty": "medium"})
        self.assertIn("no_linked_segmentation", kinds(audience(out, "ext3")))
        k = kinds(audience(out, "ext4"))
        self.assertEqual(k["failing"], "high")
        self.assertEqual(k["stale"], "medium")
        self.assertEqual(k["too_small"], "medium")  # 250 under the google rule of thumb
        self.assertEqual(k["no_ad_consent"], "medium")

    def test_autosegments(self):
        out = full()
        a = {x["id"]: kinds(x) for x in out["autosegments"]}
        self.assertNotIn("as4", a)  # archived
        self.assertEqual(a["as1"], {"failed": "medium"})
        self.assertEqual(a["as2"], {"stale": "low", "unused": "low"})
        self.assertEqual(a["as3"], {"never_run": "low", "use_not_checked": "low"})

    def test_highest_priority_first(self):
        out = full()
        self.assertEqual(out["audiences"][0]["findings"][0]["priority"], "high")
        self.assertEqual(out["summary"]["duplicates"], 1)

    def test_context_error_stops_and_url_is_redacted(self):
        code, out = run("--external", f("denied.json"))
        self.assertEqual(code, 1)
        self.assertIn("ACCESS_DENIED", out)
        self.assertNotIn("token=", out)

    def test_size_from_eql_reads_the_count_column_only(self):
        out = full("--size", f"ext3={f('eql_size.json')}")
        a = audience(out, "ext3")
        self.assertEqual(a["size"], 800)  # 700 + 100, not the second column
        self.assertIn("too_small", kinds(a))

    def test_size_must_be_a_number_or_a_json_path(self):
        code, _ = run("--external", f("external.json"), "--size", "ext1=lots")
        self.assertEqual(code, 1)
        code, out = run("--external", f("external.json"), "--size", "ext1=nothere.json")
        self.assertEqual(code, 1)
        self.assertIn("can't read", out)

    def test_needs_an_input(self):
        code, out = run("--today", "2026-11-04")
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
