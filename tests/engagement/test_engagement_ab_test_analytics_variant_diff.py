import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "plugins/loomi-engagement/skills/engagement-ab-test-analytics/scripts/variant_diff.py"


def email(name, subject="Autumn picks", body="<p>Hello</p>", sender="a@example.com", **data):
    return {"id": 1, "name": name, "percentage": 50, "design": {"type": "beefree", "data": {
        "subject": subject, "preheader": None, "sender_email": sender, "file_ids": [], "jinja_html": body,
        "beefree_template": f"editor copy of {name}", **data}}}


def campaign(*variants):
    return {"result": {"success": True, "data": {"name": "Test", "split": {"variants": list(variants)}}}}


def weblayer(name, button, style=".a{}"):
    return {"id": 0, "name": name, "html": f"<b>[[ {button} ]]</b>", "params": {"ButtonText": button, "Delay": "0"},
            "parametrized_parts": {"html": f"<button>{button}</button><p>Same</p>"}, "style": style, "script": "x"}


def in_app(name, heading, share=33):
    return {"id": 0, "name": name, "percentage": share, "enabled": True, "is_html": True, "payload": None,
            "beefree_template": f"editor copy of {name}", "translations": {},
            "payload_html": f"<html><style>h1{{color:#fff}}</style><body><h1>{heading}</h1><span>Action</span></body></html>"}


def run(data, *flags):
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "result.json").write_text(json.dumps(data), encoding="utf-8")
        return subprocess.run([sys.executable, str(SCRIPT), "result.json", *flags], cwd=tmp,
                              capture_output=True, text=True, encoding="utf-8")


class VariantDiffTest(unittest.TestCase):
    def diffs(self, data):
        r = run(data, "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_in_app_messages(self):
        same = self.diffs({"result": {"data": {"variants": [in_app("Variant A", "Book a tour"), in_app("Variant B", "Book a tour")]}}})
        self.assertTrue(same["same_content"])
        out = self.diffs({"result": {"data": {"variants": [in_app("Variant A", "Book a tour"), in_app("Variant B", "Book now")]}}})
        self.assertFalse(out["same_content"])
        self.assertEqual(out["pairs"][0]["differences"], ["removed text: Book a tour", "added text: Book now"])

    def test_identical_emails(self):
        data = campaign(email("A"), email("B"))
        self.assertTrue(self.diffs(data)["same_content"])
        self.assertIn("**B is identical to A.**", run(data).stdout)

    def test_subject_and_body(self):
        out = self.diffs(campaign(email("A"), email("B", subject="20 % off – today", body="<p>Hello</p><a href='/x'>Buy</a>")))
        diffs = out["pairs"][0]["differences"]
        self.assertIn('subject: "Autumn picks" became "20 % off – today"', diffs)
        self.assertIn("added link: /x", diffs)
        self.assertIn("added text: Buy", diffs)
        self.assertFalse(out["same_content"])

    def test_sender_address_is_not_printed(self):
        r = run(campaign(email("A"), email("B", sender="b@example.com")))
        self.assertIn("sender email: changed", r.stdout)
        self.assertNotIn("example.com", r.stdout)

    def test_missing_body_is_never_called_identical(self):
        a, b = email("A"), email("B")
        del a["design"]["data"]["jinja_html"], b["design"]["data"]["jinja_html"]
        self.assertFalse(self.diffs(campaign(a, b))["same_content"])
        self.assertIn("include_design=true", run(campaign(a, b)).stdout)

    def test_weblayer_setting_is_reported_once(self):
        out = self.diffs({"data": {"variants": [weblayer("A", "Join"), weblayer("B", "Get 10% off")]}})
        self.assertEqual(out["pairs"][0]["differences"], ['ButtonText: "Join" became "Get 10% off"'])

    def test_styling_only(self):
        out = self.diffs({"data": {"variants": [weblayer("A", "Join"), weblayer("B", "Join", ".a{color:red}")]}})
        self.assertIn("only the code or styling", out["pairs"][0]["differences"][0])
        self.assertFalse(out["same_content"])

    def test_bad_input(self):
        for data in ({"data": {}}, {"data": {"variants": [weblayer("A", "Join")]}}):
            r = run(data)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("error:", r.stderr)
            self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()
