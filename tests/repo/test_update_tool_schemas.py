"""scripts/update_tool_schemas.py: fingerprints tool schemas from saved search_tools responses and reports changes."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "update_tool_schemas.py"


def tool(**changes):
    t = {
        "name": "get_discovery_performance_table",
        "description": "Synthetic description.",
        "inputSchema": {
            "type": "object",
            "required": ["entity"],
            "properties": {
                "entity": {"type": "string", "enum": ["query", "category"]},
                "days": {"anyOf": [{"type": "integer"}, {"type": "null"}], "default": 7},
                "fields": {"type": "array", "items": {"type": "string"}},
            },
        },
        "outputSchema": {
            "type": "object",
            "required": ["success"],
            "$defs": {"Row": {"type": "object", "required": ["query"],
                              "properties": {"query": {"type": "string"}, "visits": {"type": "number"}}}},
            "properties": {
                "success": {"type": "boolean"},
                "data": {"type": "array", "items": {"$ref": "#/$defs/Row"}},
            },
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    }
    t.update(changes)
    return t


class UpdateToolSchemasTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.out = self.dir / "tool-schemas.txt"

    def tearDown(self):
        self.tmp.cleanup()

    def run_script(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], cwd=self.dir,
                              capture_output=True, text=True, encoding="utf-8")

    def save(self, name, data):
        path = self.dir / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_fingerprint_lines(self):
        r = self.run_script(self.save("a.json", {"result": [tool()]}), "--out", self.out, "--today", "2026-12-07")
        self.assertEqual(r.returncode, 0, r.stderr)
        text = self.out.read_text(encoding="utf-8")
        self.assertIn("get_discovery_performance_table\tchecked 2026-12-07", text)
        self.assertIn("  hints: readOnly\n", text)
        self.assertIn('  in: entity string required enum="category","query"', text)
        self.assertIn("  in: days integer|null = 7", text)
        self.assertIn("  in: fields array<string>", text)
        self.assertIn("  out: data[].query string required", text)
        self.assertIn("  out: data[].visits number", text)
        self.assertNotIn("Synthetic description", text)
        self.assertIn("1 new", r.stdout)

    def test_reports_changes_and_keeps_tools_not_reread(self):
        other = tool(name="list_synonyms_user")
        self.run_script(self.save("a.json", {"result": [tool(), other]}), "--out", self.out, "--today", "2026-12-01")
        changed = tool()
        changed["inputSchema"]["properties"]["days"]["default"] = 30
        changed["outputSchema"]["$defs"]["Row"]["properties"]["sessions"] = {"type": "number"}
        r = self.run_script(self.save("b.json", [changed]), "--out", self.out, "--today", "2026-12-07")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Changed: get_discovery_performance_table (last checked 2026-12-01)", r.stdout)
        self.assertIn("  - in: days integer|null = 7", r.stdout)
        self.assertIn("  + in: days integer|null = 30", r.stdout)
        self.assertIn("  + out: data[].sessions number", r.stdout)
        text = self.out.read_text(encoding="utf-8")
        self.assertIn("list_synonyms_user\tchecked 2026-12-01", text)
        self.assertIn("get_discovery_performance_table\tchecked 2026-12-07", text)

    def test_check_does_not_write(self):
        r = self.run_script(self.save("a.json", tool()), "--out", self.out, "--check")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.out.exists())

    def test_description_change_is_reported(self):
        self.run_script(self.save("a.json", [tool()]), "--out", self.out)
        r = self.run_script(self.save("b.json", [tool(description="Different.")]), "--out", self.out, "--check")
        self.assertIn("Changed: get_discovery_performance_table", r.stdout)
        self.assertIn("+ desc: sha256:", r.stdout)

    def test_not_since_leaves_out_tools_checked_in_this_sweep(self):
        self.run_script(self.save("a.json", [tool(), tool(name="list_synonyms_user")]), "--out", self.out,
                        "--today", "2026-12-07")
        r = self.run_script("--due", "500", "--not-since", "2026-12-07", "--out", self.out)
        self.assertEqual(r.returncode, 0, r.stderr)
        names = r.stdout.split()
        self.assertNotIn("get_discovery_performance_table", names)
        self.assertNotIn("list_synonyms_user", names)
        r = self.run_script("--due", "500", "--not-since", "2026-12-08", "--out", self.out)
        self.assertIn("get_discovery_performance_table", r.stdout.split())

    def test_drops_tools_that_are_not_published(self):
        r = self.run_script(self.save("a.json", [tool(), tool(name="not_a_published_tool")]), "--out", self.out)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Dropped fingerprints of tools that aren't published", r.stdout)
        text = self.out.read_text(encoding="utf-8")
        self.assertNotIn("not_a_published_tool", text)
        self.assertIn("get_discovery_performance_table\t", text)

    def test_rejects_response_without_schemas(self):
        r = self.run_script(self.save("a.json", {"total": 1, "tools": [{"name": "x", "tags": []}]}), "--out", self.out)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no tool definitions", r.stderr)

    def test_due_lists_unfingerprinted_tools_first(self):
        self.run_script(self.save("a.json", [tool()]), "--out", self.out, "--today", "2026-12-01")
        r = self.run_script("--due", "500", "--out", self.out)
        self.assertEqual(r.returncode, 0, r.stderr)
        names = r.stdout.split()
        self.assertGreater(len(names), 50)
        self.assertEqual(names[-1], "get_discovery_performance_table")
        self.assertNotIn("whoami", names)


if __name__ == "__main__":
    unittest.main()
