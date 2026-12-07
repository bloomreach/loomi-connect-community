"""Catches skills, scripts and docs that name Loomi Connect tools that don't exist any more.

Loomi Connect renames and retires tools (in December 2026 the Discovery performance tables became
get_discovery_performance_table). CI can't reach Loomi Connect, so the live list comes in through
docs/published-tools.txt: refresh it with scripts/update_published_tools.py after a live list_all_tools, and
anything still naming a tool that went is reported here.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PUBLISHED = ROOT / "docs" / "published-tools.txt"
RETIRED = ROOT / "docs" / "retired-tools.txt"
SCHEMAS = ROOT / "docs" / "tool-schemas.txt"
SCANNED = ["plugins", "docs", "templates", "scripts"]
TOP_LEVEL = ["README.md", "CONTRIBUTING.md", "SKILLS.md", "CHARTER.md"]
SUFFIXES = {".md", ".py", ".json", ".txt", ".yaml", ".yml"}
# The lists themselves, and this repo's record of what changed.
SKIPPED = {PUBLISHED, RETIRED, SCHEMAS}
# Every Discovery tool is named this way, so any such name must be one Loomi Connect publishes.
DISCOVERY_TOOL = re.compile(r"(?<![A-Za-z0-9_])((?:get|list|search)_discovery_[a-z0-9_]*[a-z0-9])(?![A-Za-z0-9_])")


def published():
    names = set()
    for line in PUBLISHED.read_text(encoding="utf-8").splitlines():
        if line.startswith("# internal:"):
            names |= {n for n in line.split(":", 1)[1].strip().split(",") if n}
        elif line.strip() and not line.startswith("#"):
            names.add(line.split("\t")[0].strip())
    return names


def retired():
    if not RETIRED.exists():
        return {}
    out = {}
    for line in RETIRED.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            name, _, rest = line.partition("\t")
            out[name.strip()] = rest.partition("\t")[2].strip()
    return out


def scanned_files():
    files = [ROOT / f for f in TOP_LEVEL if (ROOT / f).exists()]
    for top in SCANNED:
        files += [f for f in sorted((ROOT / top).rglob("*")) if f.is_file() and f.suffix in SUFFIXES and "__pycache__" not in f.parts]
    return [f for f in files if f not in SKIPPED]


class ToolNamesTest(unittest.TestCase):
    def test_no_file_names_a_retired_tool(self):
        gone = retired()
        found = []
        for f in scanned_files():
            text = f.read_text(encoding="utf-8", errors="replace")
            for name, replacement in gone.items():
                if re.search(r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])", text):
                    found.append(f"{f.relative_to(ROOT).as_posix()}: {name}" + (f" (use {replacement})" if replacement else ""))
        self.assertEqual(found, [], "These name Loomi Connect tools that were retired (docs/retired-tools.txt):\n" + "\n".join(found))

    def test_every_discovery_tool_named_is_published(self):
        tools = published()
        found = []
        for f in scanned_files():
            for name in sorted(set(DISCOVERY_TOOL.findall(f.read_text(encoding="utf-8", errors="replace")))):
                if name not in tools:
                    found.append(f"{f.relative_to(ROOT).as_posix()}: {name}")
        self.assertEqual(found, [], "These name Discovery tools Loomi Connect doesn't publish (docs/published-tools.txt). "
                         "If Loomi Connect changed its tools, refresh the list with scripts/update_published_tools.py:\n"
                         + "\n".join(found))

    def test_retired_tools_are_not_published(self):
        both = sorted(set(retired()) & published())
        self.assertEqual(both, [], "A retired tool is published again: rerun scripts/update_published_tools.py")


if __name__ == "__main__":
    unittest.main()
