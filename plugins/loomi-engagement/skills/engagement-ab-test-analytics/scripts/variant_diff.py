#!/usr/bin/env python3
"""Show what differs between the variants of one A/B test.

Standard library only. No network access. Input is the saved result of
search_email_campaigns (with campaign_id and include_design=true) or
search_banners (with banner_id). Prints Markdown, or JSON with --json.
"""
import argparse
import difflib
import json
import os
import sys
from html.parser import HTMLParser

# Not content: identifiers, traffic shares, and the editor's own copy of a design.
IGNORE = {"id", "name", "percentage", "group", "enabled", "created_by_llm", "file_ids", "beefree_template",
          "parametrized_parts", "template_id", "source_mode", "uses_2tnn"}
PRIVATE = {"sender_email", "reply_to"}  # reported as changed, never printed
CODE = {"html", "jinja_html", "payload_html", "style", "script"}
MAX_TEXT, MAX_ITEMS = 160, 12


def fail(msg):
    sys.exit(f"error: {msg}")


class Visible(HTMLParser):
    """Collects what a reader sees: text, links and images, in order."""

    def __init__(self):
        super().__init__()
        self.items, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("style", "script", "title"):
            self.hidden += 1
        elif tag == "a" and attrs.get("href"):
            self.items.append(f"link: {attrs['href']}")
        elif tag == "img":
            self.items.append(f"image: {attrs.get('alt') or attrs.get('src') or 'no description'}"
                              f" ({(attrs.get('src') or '').rsplit('/', 1)[-1]})")

    def handle_endtag(self, tag):
        if tag in ("style", "script", "title") and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.items.append("text: " + " ".join(data.split()))


def visible(html):
    parser = Visible()
    parser.feed(html or "")
    parser.close()
    return parser.items


def find_variants(node):
    """The first list of named variants anywhere in a tool result."""
    if isinstance(node, dict):
        found = node.get("variants")
        if isinstance(found, list) and found and all(isinstance(v, dict) and v.get("name") for v in found):
            return found
        node = list(node.values())
    if isinstance(node, list):
        for child in node:
            found = find_variants(child)
            if found:
                return found
    return None


def leaves(node, path=()):
    """Every setting as {"a.b": value}, without ignored keys."""
    if isinstance(node, dict):
        out = {}
        for key, value in node.items():
            if key not in IGNORE:
                out.update(leaves(value, path + (key,)))
        return out
    return {".".join(path): node}


def read_variant(v):
    settings = {k: x for k, x in leaves(v).items() if x not in (None, "", [], {})}
    code = {k: settings.pop(k) for k in list(settings) if k.rsplit(".", 1)[-1] in CODE}
    # A weblayer keeps its final content, with the settings filled in, in parametrized_parts.
    html = (v.get("parametrized_parts") or {}).get("html") or next(
        (x for k, x in code.items() if k.rsplit(".", 1)[-1] in ("jinja_html", "payload_html", "html")), None)
    return {"name": v["name"], "settings": settings, "code": code, "html": html}


def short(value):
    text = " ".join(str(value).split())
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT - 3] + "..."


def label(path):
    return path.rsplit(".", 1)[-1].replace("_", " ")


def compare(a, b):
    """Differences between two variants, as plain sentences."""
    out = []
    for key in sorted(set(a["settings"]) | set(b["settings"])):
        x, y = a["settings"].get(key), b["settings"].get(key)
        if x == y:
            continue
        if key.rsplit(".", 1)[-1] in PRIVATE:
            out.append(f"{label(key)}: changed")
        else:
            out.append(f"{label(key)}: \"{short(x) if x is not None else 'none'}\" became "
                       f"\"{short(y) if y is not None else 'none'}\"")
    seen = len(out)
    if a["html"] != b["html"]:
        for line in difflib.ndiff(visible(a["html"]), visible(b["html"])):
            # A setting already reported can change the text too: don't report it twice.
            if line[:2] in ("- ", "+ ") and not any(line[2:].split(": ", 1)[-1][:60] in s for s in out[:seen]):
                out.append(("removed " if line[0] == "-" else "added ") + short(line[2:]))
    if not out and any(a["code"].get(k) != b["code"].get(k) for k in set(a["code"]) | set(b["code"])):
        out.append("only the code or styling differs (colours, layout or behaviour)")
    return out


def analyse(raw):
    variants = find_variants(raw)
    if not variants or len(variants) < 2:
        fail("no list of two or more variants found. A weblayer tested against the built-in control group has only "
             "one: the difference is seeing it or not.")
    read = [read_variant(v) for v in variants]
    pairs = [{"from": read[0]["name"], "to": v["name"], "differences": compare(read[0], v)} for v in read[1:]]
    body = all(v["html"] for v in read)
    return {"compared_body": body, "pairs": pairs,
            "same_content": body and any(not p["differences"] for p in pairs)}


def render(out):
    lines = []
    for p in out["pairs"]:
        diffs = p["differences"]
        if diffs:
            lines.append(f"**{p['to']} compared with {p['from']}: {len(diffs)} difference{'s' * (len(diffs) > 1)}**")
            lines += [f"- {d}" for d in diffs[:MAX_ITEMS]]
            if len(diffs) > MAX_ITEMS:
                lines.append(f"- and {len(diffs) - MAX_ITEMS} more")
        elif out["compared_body"]:
            lines.append(f"**{p['to']} is identical to {p['from']}.** Neither can truly beat the other.")
        else:
            lines.append(f"**{p['to']} has the same settings as {p['from']}**, but the body wasn't compared.")
    if not out["compared_body"]:
        lines.append("\nThe message body isn't in this file. Fetch the campaign with include_design=true.")
    return "\n".join(lines)


def load(path):
    path = os.path.abspath(path)
    if sys.platform == "win32" and not path.startswith("\\\\"):
        path = "\\\\?\\" + path  # apps save tool results under paths longer than Windows' usual limit
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except OSError as e:
        fail(f"can't read the file: {e.strerror}")
    except ValueError as e:
        fail(f"the file isn't valid JSON: {e}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # content can hold any character; Windows consoles default to cp1252
    ap = argparse.ArgumentParser(description="Show what differs between the variants of one A/B test.")
    ap.add_argument("result", help="saved JSON result of search_email_campaigns or search_banners for one test")
    ap.add_argument("--json", action="store_true", help="print the result as JSON instead of Markdown")
    args = ap.parse_args()
    out = analyse(load(args.result))
    print(json.dumps(out, indent=2, ensure_ascii=False) if args.json else render(out))


if __name__ == "__main__":
    main()
