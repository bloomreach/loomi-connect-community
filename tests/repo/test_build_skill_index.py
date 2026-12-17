import datetime as dt
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "scripts" / "build_skill_index.py"
UPDATE = ROOT / "scripts" / "update_published_tools.py"


def load(path, name):
    old = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.dont_write_bytecode = old


def run(script, *args):
    with tempfile.TemporaryDirectory() as tmp:
        return subprocess.run([sys.executable, str(script), *map(str, args)], cwd=tmp,
                              capture_output=True, text=True, encoding="utf-8")


class BuildSkillIndexTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = load(BUILD, "build_skill_index")
        cls.data = cls.b.collect(ROOT)

    def test_skills_md_is_up_to_date(self):
        r = run(BUILD, "--check", "--today", "2026-11-04")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def test_every_skill_is_listed_once_with_its_access(self):
        md = self.b.render_markdown(self.data)
        skill_files = sorted(ROOT.glob("plugins/*/skills/*/SKILL.md"))
        self.assertEqual(len(self.data["skills"]), len(skill_files))
        for path in skill_files:
            name, plugin = path.parent.name, path.parts[-4]
            rows = [l for l in md.splitlines() if l.startswith(f"| [{name}](plugins/{plugin}/skills/{name}/)")]
            self.assertEqual(len(rows), 1, name)
            writes = "access: writes" in path.read_text(encoding="utf-8")
            self.assertEqual(rows[0].endswith("| **Writes** |"), writes, name)

    def test_totals_add_up(self):
        counts = self.b.plugin_counts(self.data)
        self.assertEqual(sum(c["skills"] for c in counts.values()), len(self.data["skills"]))
        self.assertEqual(sum(c["writes"] for c in counts.values()), sum(s["writes"] for s in self.data["skills"]))

    def test_tool_list_has_no_internal_tools_and_coverage_uses_it(self):
        self.assertTrue(self.data["tools"])
        self.assertFalse([t for t in self.data["tools"] if "internal" in t["tags"]])
        self.assertTrue(any(t["skills"] for t in self.data["tools"]))

    def test_helper_tools_stay_out_of_the_tool_map(self):
        self.assertIn("list_all_tools", self.data["helpers"])
        self.assertFalse([t for t in self.data["tools"] if "meta" in t["tags"]])

    def test_site_builds_with_every_skill_and_no_email_addresses(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = run(BUILD, "--check", "--site", Path(tmp) / "site", "--today", "2026-11-04")
            self.assertEqual(r.returncode, 0, r.stderr)
            out = Path(tmp) / "site"
            for f in ("index.html", "skills.html", "quickstart.html", "tools.html", "assets/bloomreach-logo-icon.svg", "assets/theme.js", ".nojekyll"):
                self.assertTrue((out / f).exists(), f)
            page = (out / "index.html").read_text(encoding="utf-8")
            self.assertNotIn("__DATA__", page)
            self.assertNotIn("__LOGO__", page)
            navs = {}
            for f in ("index", "skills", "quickstart", "tools"):
                html = (out / f"{f}.html").read_text(encoding="utf-8")
                self.assertNotIn("__NAV__", html)
                navs[f] = re.search(r'<nav aria-label="Site">.*?</nav>', html).group(0)
            self.assertEqual(len({n.replace(' aria-current="page"', "") for n in navs.values()}), 1, "every page has the same menu")
            self.assertIn('href="tools.html" aria-current="page"', navs["tools"])
            for f in ("index", "skills", "quickstart", "tools"):
                html = (out / f"{f}.html").read_text(encoding="utf-8")
                self.assertNotRegex(html, r"\b(Discovery|Engagement)\b", f"{f}.html uses the old product names")
            skills = (out / "skills.html").read_text(encoding="utf-8")
            self.assertIn('"loomi-discovery":"search","loomi-engagement":"marketing"', skills, "plugin pills use the current product names")
            payload = json.loads(re.search(r"const D=(\{.*?\});\n", page, re.S).group(1))
            self.assertEqual({s["name"] for s in payload["skills"]}, {s["name"] for s in self.data["skills"]})
            self.assertNotRegex(json.dumps(payload["contributors"]), r"@")
            zips = sorted((out / "downloads").glob("*.zip"))
            self.assertEqual({z.stem for z in zips}, {s["name"] for s in self.data["skills"]})
            with zipfile.ZipFile(out / "downloads" / "loomi-project-overview.zip") as z:
                names = z.namelist()
            self.assertIn("loomi-project-overview/SKILL.md", names)
            self.assertFalse([n for n in names if "__pycache__" in n or not n.startswith("loomi-project-overview/")])

    def test_site_shows_each_skills_version_and_last_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = run(BUILD, "--check", "--site", Path(tmp) / "site", "--today", "2026-11-04")
            self.assertEqual(r.returncode, 0, r.stderr)
            page = (Path(tmp) / "site" / "skills.html").read_text(encoding="utf-8")
        payload = json.loads(re.search(r"const D=(\{.*?\});\n", page, re.S).group(1))
        for s in payload["skills"]:
            self.assertRegex(s["version"], r"^\d+\.\d+\.\d+$", s["name"])
            # a skill not committed yet has no date; every other one has a date
            self.assertRegex(s["updated"], r"^(\d{4}-\d{2}-\d{2})?$", s["name"])
        self.assertGreater(sum(1 for s in payload["skills"] if s["updated"]), len(payload["skills"]) // 2)
        self.assertIn('class="ver"', page)

    def test_skill_dates_take_the_latest_commit_per_skill(self):
        def git(cwd, *args, date=None):
            env = {"GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "T",
                   "GIT_COMMITTER_EMAIL": "t@example.com", "PATH": __import__("os").environ.get("PATH", "")}
            if date:
                env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date
            subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            git(root, "init", "-q")
            for name, date in (("alpha", "2026-01-02T10:00:00"), ("beta", "2026-02-03T10:00:00"),
                               ("alpha", "2026-03-04T10:00:00")):
                f = root / "plugins" / "p" / "skills" / name / "SKILL.md"
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(date, encoding="utf-8")
                git(root, "add", "-A")
                git(root, "commit", "-q", "-m", name, date=date)
            (root / "README.md").write_text("x", encoding="utf-8")
            git(root, "add", "-A")
            git(root, "commit", "-q", "-m", "outside", date="2026-04-05T10:00:00")
            self.assertEqual(self.b.skill_dates(root), {"alpha": "2026-03-04", "beta": "2026-02-03"})
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.b.skill_dates(Path(tmp)), {}, "no git history means no dates, not a failure")

    def test_tool_areas_is_up_to_date(self):
        self.assertEqual((ROOT / "docs" / "tool-areas.json").read_text(encoding="utf-8"), self.b.render_tool_areas(ROOT, self.data))

    def test_every_tool_is_in_an_area_and_every_skill_uses_one(self):
        areas = self.b.tool_areas(ROOT, self.data)
        listed = set(areas["always"]).union(*map(set, areas["areas"].values()))
        self.assertEqual({t["name"] for t in self.data["tools"]} - listed, set())
        self.assertTrue({"search_tools", "call_tool"} <= set(areas["always"]))
        self.assertEqual({s["name"] for s in self.data["skills"]}, set(areas["skills"]))
        self.assertEqual([n for n, a in areas["skills"].items() if not a], [], "every skill names at least one tool")

    def test_skill_areas_follow_their_tools_and_playbooks_their_stages(self):
        areas = self.b.tool_areas(ROOT, self.data)["skills"]
        self.assertEqual(areas["discovery-zero-results-triage"], ["discovery"])
        self.assertIn("engagement", areas["engagement-weblayer-builder"])
        for stage in self.b.playbook_stages(ROOT)["playbook-onsite-test"]:
            self.assertTrue(set(areas[stage]) <= set(areas["playbook-onsite-test"]), stage)

    def test_old_tool_list_warns(self):
        self.assertIsNone(self.b.tool_list_age_warning("2026-11-01", dt.date(2026, 11, 4)))
        self.assertIn("days ago", self.b.tool_list_age_warning("2026-09-01", dt.date(2026, 11, 4)))
        self.assertIn("no valid", self.b.tool_list_age_warning(None, dt.date(2026, 11, 4)))


class UpdatePublishedToolsTest(unittest.TestCase):
    def test_writes_sorted_list_without_internal_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "tools.json", Path(tmp) / "out.txt"
            src.write_text(json.dumps({"tools": [
                {"name": "search_scenarios", "tags": ["scenario", "engagement"]},
                {"name": "whoami", "tags": ["debug", "internal"]},
                {"name": "list_projects", "tags": ["engagement", "bootstrap"]}]}), encoding="utf-8")
            r = run(UPDATE, src, "--today", "2026-11-04", "--out", out)
            self.assertEqual(r.returncode, 0, r.stderr)
            lines = out.read_text(encoding="utf-8").splitlines()
            self.assertIn("# checked: 2026-11-04", lines)
            self.assertEqual([l for l in lines if not l.startswith("#")],
                             ["list_projects\tbootstrap,engagement", "search_scenarios\tengagement,scenario"])

    def test_records_retired_tools_and_names_internal_ones(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "tools.json", Path(tmp) / "published-tools.txt"
            out.write_text("# checked: 2026-11-04\nget_discovery_query_performance\tdiscovery\nlist_projects\tengagement\n", encoding="utf-8")
            src.write_text(json.dumps({"tools": [
                {"name": "get_discovery_performance_table", "tags": ["discovery"]},
                {"name": "whoami", "tags": ["debug", "internal"]},
                {"name": "list_projects", "tags": ["engagement"]}]}), encoding="utf-8")
            r = run(UPDATE, src, "--today", "2026-12-04", "--out", out,
                    "--replacement", 'get_discovery_query_performance=get_discovery_performance_table(entity="query")')
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("Retired: get_discovery_query_performance", r.stdout)
            self.assertIn("# internal: whoami", out.read_text(encoding="utf-8").splitlines())
            retired = (Path(tmp) / "retired-tools.txt").read_text(encoding="utf-8").splitlines()
            self.assertIn('get_discovery_query_performance\t2026-12-04\tget_discovery_performance_table(entity="query")', retired)
            # A tool that comes back is taken off the retired list.
            src.write_text(json.dumps({"tools": [{"name": "get_discovery_query_performance", "tags": ["discovery"]}]}), encoding="utf-8")
            r = run(UPDATE, src, "--today", "2026-12-05", "--out", out)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("get_discovery_query_performance", (Path(tmp) / "retired-tools.txt").read_text(encoding="utf-8"))

    def test_reports_new_and_retagged_tools_and_guide_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, out, guides = Path(tmp) / "tools.json", Path(tmp) / "published-tools.txt", Path(tmp) / "guides.json"
            src.write_text(json.dumps({"tools": [{"name": "list_projects", "tags": ["engagement"]}]}), encoding="utf-8")
            guides.write_text(json.dumps({"success": True, "guides": [
                {"name": "navigation", "size_bytes": 7911}, {"name": "discovery-synonyms", "size_bytes": 3639}]}),
                encoding="utf-8")
            r = run(UPDATE, src, "--today", "2026-12-07", "--out", out, "--guides", guides)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("# guides: discovery-synonyms=3639,navigation=7911", out.read_text(encoding="utf-8").splitlines())
            # Without --guides the line is kept as it was.
            r = run(UPDATE, src, "--today", "2026-12-08", "--out", out)
            self.assertIn("# guides: discovery-synonyms=3639,navigation=7911", out.read_text(encoding="utf-8").splitlines())
            src.write_text(json.dumps({"tools": [{"name": "list_projects", "tags": ["engagement", "bootstrap"]},
                                                 {"name": "search_scenarios", "tags": ["engagement"]}]}), encoding="utf-8")
            guides.write_text(json.dumps({"guides": [
                {"name": "navigation", "size_bytes": 8120}, {"name": "scenario-exploration", "size_bytes": 4442}]}),
                encoding="utf-8")
            r = run(UPDATE, src, "--today", "2026-12-14", "--out", out, "--guides", guides)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("New: search_scenarios (engagement)", r.stdout)
            self.assertIn("Re-tagged: list_projects (engagement -> bootstrap,engagement)", r.stdout)
            self.assertIn("Guide changed: navigation (7911 -> 8120 bytes)", r.stdout)
            self.assertIn("Guide new: scenario-exploration (4442 bytes)", r.stdout)
            self.assertIn("Guide gone: discovery-synonyms", r.stdout)

    def test_rejects_a_guides_response_without_guides(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, guides = Path(tmp) / "tools.json", Path(tmp) / "guides.json"
            src.write_text(json.dumps({"tools": [{"name": "list_projects", "tags": ["engagement"]}]}), encoding="utf-8")
            guides.write_text('{"success": true, "content": "a single guide"}', encoding="utf-8")
            r = run(UPDATE, src, "--out", Path(tmp) / "out.txt", "--guides", guides)
            self.assertEqual(r.returncode, 1)
            self.assertIn("no 'guides' list", r.stderr)

    def test_rejects_a_response_without_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "bad.json"
            src.write_text('{"success": false}', encoding="utf-8")
            r = run(UPDATE, src, "--out", Path(tmp) / "out.txt")
            self.assertEqual(r.returncode, 1)
            self.assertIn("no 'tools' list", r.stderr)


if __name__ == "__main__":
    unittest.main()
