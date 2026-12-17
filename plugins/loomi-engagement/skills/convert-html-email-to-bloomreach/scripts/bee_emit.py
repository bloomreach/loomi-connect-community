"""Shared back end of the convert-*-email-to-bloomreach skills: Visual Builder (BEE) template, jinja_html,
create_scenario payload, write plan, lint, render check and verify.

Each converter ships an identical copy of this file next to its own script (scripts/validate_skills.py checks
they stay identical) and keeps its own parser and Translator. A converter calls bootstrap_venv() first, then
build() with a block model and a Translator, and render_check() / verify() for those subcommands.

The block model (model.json) is a dict with rows -> columns -> blocks; see build() for the fields each block type
uses. The Translator turns block text into live Bloomreach Jinja and must provide:
  translate(text) -> str        block HTML, labels, hrefs, alt text
  translate_meta(text) -> str   subject and preheader from meta.json
  note(rule) / errors / warnings / log
and may provide:
  source_text(text) -> str      the source form of a translated string (used to look image sources up in image_map)
  lint(email) -> None           converter-specific checks; email is a dict (see build())
  emitted                       a set of every Jinja tag the Translator produced; when present, any other Jinja tag
                                in the output is an error (nothing reaches the email without going through it)

Standard library only, except beautifulsoup4 (build) and jinja2 (lint and render-check), imported when used.
"""
import copy
import datetime
import hashlib
import html as htmllib
import json
import os
import re
import secrets
import sys
import time
import uuid

# ----------------------------------------------------------------------------------------------
# virtual environment: create it (setup), or re-run the converter with its Python (--venv)
# ----------------------------------------------------------------------------------------------
def venv_python(venv):
    return os.path.join(venv, "Scripts", "python.exe") if os.name == "nt" else os.path.join(venv, "bin", "python3")


def inside(path, folder):
    """True when path is folder or inside it. Paths on different Windows drives are never inside each other."""
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:
        return False


def bootstrap_venv(argv, script):
    """setup --venv DIR creates the venv; any other subcommand with --venv DIR re-runs script with its Python."""
    if "--venv" not in argv or argv.index("--venv") + 1 >= len(argv):
        return
    venv = os.path.realpath(argv[argv.index("--venv") + 1])
    skill_dir = os.path.realpath(os.path.join(os.path.dirname(script), ".."))
    if inside(venv, skill_dir):
        sys.exit(json.dumps({"ok": False, "error": "Put the venv in your working folder, not inside the skill's folder"}))
    if len(argv) > 1 and argv[1] == "setup":
        import venv as venvlib
        try:
            venvlib.create(venv, with_pip=True)
        except Exception as e:
            sys.exit(json.dumps({"ok": False, "error": f"Couldn't create the venv: {e}"}))
        pip = os.path.join(os.path.dirname(venv_python(venv)), "pip")
        say(json.dumps({"ok": True, "venv": venv, "next": f"{pip} install beautifulsoup4 jinja2"}))
        sys.exit(0)
    if os.path.realpath(sys.prefix) != venv:
        py = venv_python(venv)
        if not os.path.exists(py):
            sys.exit(json.dumps({"ok": False, "error": f"No venv at {venv}; run setup --venv {venv} first"}))
        if os.name == "nt":
            # On Windows os.execv starts a new process and this one exits with code 0, which would hide the
            # build's lint failures (exit 1). Run the venv's Python as a child and pass its exit code on.
            import subprocess
            sys.exit(subprocess.run([py, os.path.realpath(script)] + argv[1:]).returncode)
        os.execv(py, [py, os.path.realpath(script)] + argv[1:])


def say(text):
    """Print to stdout as UTF-8 whatever the console's encoding (Windows consoles default to cp1252)."""
    sys.stdout.reconfigure(encoding="utf-8")
    print(text)


def need_bs4():
    """BeautifulSoup, NavigableString and Comment, or a JSON error when the package is missing."""
    try:
        from bs4 import BeautifulSoup, NavigableString, Comment
    except ImportError:
        sys.exit(json.dumps({"ok": False, "error": "beautifulsoup4 isn't installed: run setup --venv <work>/.venv, "
                                                   "install with its pip, then pass --venv"}))
    return BeautifulSoup, NavigableString, Comment


def read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError) as e:
        sys.exit(json.dumps({"ok": False, "error": f"{path}: can't read it as JSON ({e})"}))


def write_text(path, text):
    try:
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    except OSError as e:
        sys.exit(json.dumps({"ok": False, "error": f"{path}: can't write it ({e})"}))


# ----------------------------------------------------------------------------------------------
# style helpers
# ----------------------------------------------------------------------------------------------
def uid():
    return str(uuid.uuid4())


def parse_style(s):
    """Inline CSS -> dict. margin/padding shorthands are expanded into longhands in declaration order, so merging
    two style dicts can't let a shorthand silently override a later longhand (or the other way round)."""
    out = {}
    s = re.sub(r"/\*.*?\*/", "", s or "", flags=re.S)  # display:/**/none is display:none
    for part in s.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            k, v = k.strip().lower(), v.strip().replace('"', "'")
            if k and v:
                out.pop(k, None)
                out[k] = re.sub(r"'(serif|sans-serif|monospace|cursive)'", r"\1", v)
    if "margin" not in out and "padding" not in out:
        return out
    exp = {}
    for k, v in out.items():
        if k in ("margin", "padding"):
            parts = v.replace("!important", "").split()
            if not parts or len(parts) > 4:
                exp.pop(k, None)
                exp[k] = v
                continue
            if len(parts) == 1:
                parts = parts * 4
            elif len(parts) == 2:
                parts = parts * 2
            elif len(parts) == 3:
                parts = parts + [parts[1]]
            for side, val in zip(("top", "right", "bottom", "left"), parts):
                exp.pop(f"{k}-{side}", None)
                exp[f"{k}-{side}"] = val
        else:
            exp.pop(k, None)
            exp[k] = v
    return exp


def style_str(d):
    return ";".join(f"{k}:{v}" for k, v in d.items() if v not in (None, ""))


def px(v, default="0px"):
    if v is None or v == "":
        return default
    v = str(v).strip()
    if re.fullmatch(r"-?\d+(\.\d+)?", v):
        return f"{v}px"
    return v


def padding_of(st):
    """Padding shorthand + longhands -> a 4-side dict, applied in source order (CSS cascade)."""
    p = {"top": "0px", "right": "0px", "bottom": "0px", "left": "0px"}
    for k, v in st.items():
        v = v.replace("!important", "").strip()
        if k == "padding":
            parts = v.split()
            if len(parts) == 1:
                parts *= 4
            elif len(parts) == 2:
                parts = [parts[0], parts[1], parts[0], parts[1]]
            elif len(parts) == 3:
                parts = [parts[0], parts[1], parts[2], parts[1]]
            for side, val in zip(("top", "right", "bottom", "left"), parts[:4]):
                p[side] = px(val)
        elif k.startswith("padding-") and k[8:] in p:
            p[k[8:]] = px(v)
    return p


def add_px(a, b):
    def n(x):
        m = re.match(r"-?\d+(\.\d+)?", str(x) or "0")
        return float(m.group(0)) if m else 0.0
    t = n(a) + n(b)
    return f"{int(t) if t.is_integer() else t}px"


def css_px(v, default=0.0):
    m = re.match(r"(-?\d+(?:\.\d+)?)", str(v or ""))
    return float(m.group(1)) if m else default


JINJA_RE = re.compile(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}", re.S)
CONTROL_RE = re.compile(r"\{%\s*(for|if|catalog|with|ifequal|ifnotequal)\b")
JINJA_OPEN = re.compile(r"\{\{|\{%|\{#")


def flatten_markup(text):
    """Text with markup removed and entities decoded: what a tag split by empty elements or hidden as entities
    becomes if an editor drops the empty elements or decodes the entities."""
    t = re.sub(r"<!--.*?-->", "", text or "", flags=re.S)
    t = re.sub(r"<[^>]*>", "", t)
    return htmllib.unescape(t)


def design_strings(obj):
    """Every string in a nested structure (the Visual Builder design: texts, labels, links, alt text)."""
    if isinstance(obj, dict):
        for v in obj.values():
            yield from design_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from design_strings(v)
    elif isinstance(obj, str):
        yield obj


# ------------------------------------------------------------------------------
# HIDDEN CONTENT and TEMPLATE SYNTAX HIDDEN BY ENCODING (shared by both parsers)
# ------------------------------------------------------------------------------
ZERO_LEN = re.compile(r"^-?0*(?:\.0*)?(?:px|pt|em|rem|%)?$")


def _zero(v):
    return bool(v) and bool(ZERO_LEN.match(v.strip()))


def css_len(v, base=16.0, viewport=600.0):
    """A CSS length in px, roughly: px/pt/em/rem/vw/vh/%, and the first length inside calc(). None if unknown."""
    v = (v or "").replace("!important", "").strip().lower()
    mo = re.search(r"(-?\d*\.?\d+)\s*(px|pt|em|rem|vw|vh|%)?", v)
    if not mo:
        return None
    n, unit = float(mo.group(1)), mo.group(2) or "px"
    return n * {"px": 1, "pt": 4 / 3, "em": base, "rem": base, "vw": viewport / 100, "vh": viewport / 100,
                "%": viewport / 100}[unit]


def transparent_colour(v):
    v = (v or "").replace("!important", "").strip().lower()
    mo = re.match(r"(?:rgba|hsla)\((.*)\)$", v)
    if mo:
        parts = re.split(r"[\s,/]+", mo.group(1).strip())
        try:
            a = parts[-1]
            return len(parts) >= 4 and (float(a[:-1]) / 100 if a.endswith("%") else float(a)) <= 0.1
        except ValueError:
            return False
    return v == "transparent" or bool(re.fullmatch(r"#[0-9a-f]{6}00|#[0-9a-f]{3}0", v))


def text_hidden(st):
    """Text that can't be read even though its element shows: a font size under 1px, or a transparent colour."""
    fs = st.get("font-size")
    if fs is not None:
        n = css_len(fs)
        if _zero(fs.replace("!important", "")) or (n is not None and n < 1):
            return True
    return transparent_colour(st.get("color"))


def is_hidden(el):
    """Hidden from readers in every client. Each case is a named check below, with a test:
    display:none (comments inside the value ignored), visibility:hidden or collapse, the hidden attribute, opacity of
    0.1 or less, overflow hidden or clip with a width or height of 1px or less (the preheader and screen-reader-only
    patterns), an element moved off-screen (absolute or fixed position at -600px or further, the email's width, in px,
    em, vw or %, or inside calc(); or a text-indent or negative margin that far), clipped to nothing (clip:rect(0 0 0 0),
    clip-path:inset(50%) or more), scaled to nothing (transform:scale(0)) or translated off-screen
    (transform:translateX(-9999px)).
    mso-hide:all on its own isn't hidden: it hides content from Outlook only, and bulletproof buttons use it for the
    version every other client shows. Unreadable text (font size under 1px, transparent colour) is handled by
    drop_hidden, on text only, because images in such cells still show."""
    if getattr(el, "attrs", None) is None:
        return False
    st = {k: v.replace("!important", "").strip().lower() for k, v in parse_style(el.get("style")).items()}
    if el.has_attr("hidden") or st.get("display") == "none" or st.get("visibility") in ("hidden", "collapse"):
        return True
    op = st.get("opacity", "")
    try:
        if op and (float(op[:-1]) / 100 if op.endswith("%") else float(op)) <= 0.1:
            return True
    except ValueError:
        pass
    if re.search(r"\b(?:hidden|clip)\b", st.get("overflow", "") + " " + st.get("overflow-x", "") + " " + st.get("overflow-y", "")):
        for k in ("height", "max-height", "width", "max-width"):
            n = css_len(st.get(k))
            if _zero(st.get(k, "")) or (n is not None and n <= 1 and not st.get(k, "").endswith("%")):
                return True
    far = lambda k: (css_len(st.get(k)) or 0) <= -600  # moved further than the email is wide
    if st.get("position") in ("absolute", "fixed") and any(far(k) for k in ("left", "top", "right", "bottom")):
        return True
    if far("text-indent") or far("margin-left") or far("margin-top"):
        return True
    if re.match(r"rect\(\s*0\w*[\s,]+0\w*[\s,]+0\w*[\s,]+0\w*\s*\)", st.get("clip", "")):
        return True
    mo = re.match(r"inset\(\s*(\d+(?:\.\d+)?)%", st.get("clip-path", ""))
    if mo and float(mo.group(1)) >= 50:
        return True
    if re.search(r"scale[xy]?\(\s*0(?:\.0+)?\s*(?:[,)]|,\s*0)", st.get("transform", "")):
        return True
    # moved off-screen with a transform: translate(-9999px), translateX(), translateY(), translate3d()
    for mo in re.finditer(r"translate(?:3d|x|y)?\(([^)]*)\)", st.get("transform", "")):
        if any((css_len(v) or 0) <= -600 for v in mo.group(1).split(",")):
            return True
    return False


BG_RULE_ATTR = "data-br-rule-background"  # set by apply_hiding_rules, read and removed by drop_hidden


def drop_hidden(root, page_bg="#ffffff", removed_text=None):
    """Remove hidden elements anywhere under root, and text that can't be read (font size under 1px, a transparent
    colour, or the same colour as the background behind it; page_bg when nothing sets one), then links left with
    nothing to show. Images in such cells stay: that pattern is common around images. Text is only judged against a
    background whose colour can be read: a background image, a gradient, a named or hsl() colour, or any other value
    colour_of doesn't know stops the search and the text stays. Text removed for its colour is added to removed_text (a list),
    so the build can show it. Returns how many were removed."""
    from bs4 import Comment, NavigableString
    hidden = [el for el in root.find_all(True) if is_hidden(el)
              and not any(is_hidden(p) for p in el.parents if getattr(p, "name", None))]
    for el in hidden:
        el.decompose()
    n = len(hidden)
    for t in list(root.find_all(string=True)):
        if isinstance(t, Comment) or not str(t).strip() or (t.parent is not None and t.parent.name in ("style", "script")):
            continue
        # the nearest font-size, colour and background decide
        fs = col = bg = None
        for p in t.parents:
            if getattr(p, "attrs", None) is None:
                continue
            st = parse_style(p.get("style"))
            if fs is None and "font-size" in st:
                fs = st["font-size"]
            if col is None and (st.get("color") or (p.name == "font" and p.get("color"))):
                col = st.get("color") or p.get("color")
            if bg is None:
                raw = st.get("background-color") or st.get("background") or p.get("bgcolor") or p.get(BG_RULE_ATTR) or ""
                if re.search(r"url\(|gradient\(", st.get("background", "") + " " + st.get("background-image", "") + " " +
                             (p.get(BG_RULE_ATTR) or ""), re.I) or p.get("background"):
                    # text over a background image or a gradient (linear, radial, conic, repeating-*): its contrast
                    # can't be judged from one colour, so it stays
                    bg = "unknown"
                elif raw.strip() and raw.strip().lower() not in ("none", "inherit", "initial", "unset") and not clear_bg(raw):
                    # a background is set: judge against it if its colour can be read, otherwise the text stays
                    bg = colour_of(raw) or "unknown"
            if fs is not None and col is not None and bg is not None:
                break
        same = col is not None and bg != "unknown" and colours_match(col, bg or page_bg)
        if same or text_hidden({k: v for k, v in (("font-size", fs), ("color", col)) if v is not None}):
            if same and removed_text is not None:
                removed_text.append(re.sub(r"\s+", " ", str(t)).strip()[:80])
            t.replace_with(NavigableString(""))
            n += 1
    for el in root.find_all(attrs={BG_RULE_ATTR: True}):
        del el[BG_RULE_ATTR]
    for a in root.find_all("a"):
        if not a.get_text(strip=True) and not a.find("img"):
            a.decompose()
    return n


def applicable_css(css):
    """The CSS from <style> blocks that applies when the email is shown on a desktop screen, in source order:
    @media blocks whose query list has a query without a max-width/height, print-only, dark-mode or orientation
    condition are unwrapped (all, screen, "all and (min-width:0)", "screen, print"; case doesn't matter), as are
    @supports blocks; every other @-rule is dropped."""
    css = re.sub(r"/\*.*?\*/", "", css or "", flags=re.S)

    def media(mo):
        for q in mo.group(1).lower().split(","):
            q = q.strip()
            if re.search(r"max-(?:device-)?(?:width|height)|prefers-color-scheme|orientation", q):
                continue
            if re.match(r"(?:only\s+)?(?:print|speech)\b|not\b", q):
                continue
            return mo.group(2)
        return ""
    block = r"\{((?:[^{}]*\{[^{}]*\})*[^{}]*)\}"
    css = re.sub(r"@media([^{]*)" + block, media, css, flags=re.I)
    css = re.sub(r"@supports[^{]*" + block, r"\1", css, flags=re.I)
    return re.sub(r"@[\w-]+[^{;]*(?:;|\{(?:[^{}]*\{[^{}]*\})*[^{}]*\})", "", css)


def css_rules(soup):
    """(specificity, order, selector, declarations, !important property names) for each selector in the email's
    <style> blocks that applies on a desktop screen (applicable_css). Pseudo-class selectors other than :not() depend
    on state (hover, visited) and are skipped, as are * and client-specific hacks."""
    css = applicable_css(" ".join(st.get_text() for st in soup.find_all("style")))
    rules = []
    for order, (sel, body) in enumerate(re.findall(r"([^{}]+)\{([^{}]*)\}", css)):
        important = {k for k, v in parse_style(body).items() if "!important" in v}
        decl = parse_style(body.replace("!important", ""))
        if not decl:
            continue
        for one in sel.split(","):
            one = one.strip()
            if not one or re.search(r":(?!not\()", one) or "*" in one or re.search(r"\.(?:ExternalClass|ReadMsgBody|apple-|yshortcuts)", one):
                continue
            spec = (one.count("#"), one.count(".") + one.count("["), len(re.findall(r"(?:^|[\s>+~])[a-zA-Z]", one)))
            rules.append((spec, order, one, decl, important))
    return rules


def cascade(soup, skip=("style", "script", "head", "title", "meta", "link")):
    """Each element's styles from the <style> rules, cascaded like a browser: rules in specificity then source order,
    the element's inline style over normal rules, and !important rule declarations over the inline style (unless the
    inline value is !important too). Returns {id(element): (element, merged style dict)} for the elements a rule
    matched."""
    normal, important = {}, {}
    for spec, order, sel, decl, imp in sorted(css_rules(soup), key=lambda r: (r[0], r[1])):
        try:
            found = soup.select(sel)
        except Exception:
            continue
        for el in found:
            if el.name in skip:
                continue
            normal.setdefault(id(el), (el, {}))[1].update({k: v for k, v in decl.items() if k not in imp})
            important.setdefault(id(el), (el, {}))[1].update({k: v for k, v in decl.items() if k in imp})
    out = {}
    for key, (el, norm) in normal.items():
        inline = parse_style(el.get("style"))
        imp = {k: v for k, v in important[key][1].items() if "!important" not in inline.get(k, "")}
        out[key] = (el, {**norm, **inline, **imp})
    return out


def apply_hiding_rules(soup):
    """For an export whose <style> rules aren't inlined (Klaviyo): mark the elements those rules hide, so
    drop_hidden removes them. Returns how many were marked."""
    n = 0
    for el, st in cascade(soup).values():
        # a background from a rule: drop_hidden judges text against it (and doesn't look past it)
        inline = parse_style(el.get("style"))
        rule_bg = st.get("background-color") or st.get("background") or st.get("background-image")
        if rule_bg and not (inline.get("background-color") or inline.get("background") or inline.get("background-image")):
            el[BG_RULE_ATTR] = rule_bg
        fake = soup.new_tag("x", attrs={"style": style_str(st)})
        if is_hidden(fake) and not is_hidden(el):
            el["hidden"] = ""
            n += 1
        elif text_hidden({k: v for k, v in st.items() if k in ("font-size", "color")}) and not text_hidden(parse_style(el.get("style"))):
            el["style"] = style_str({**parse_style(el.get("style")), "font-size": "0px"})
            n += 1
    return n


def tag_key(t):
    """A template tag compared by what it says: entities decoded, whitespace collapsed."""
    return re.sub(r"\s+", " ", htmllib.unescape(t)).strip()


def plain_tags(raw):
    """How many times each template tag appears in the export as plain text."""
    from collections import Counter
    return Counter(tag_key(t) for t in JINJA_RE.findall(raw))


def hidden_tags(raw, root):
    """Template tags in the parsed document, after hidden content was removed, beyond the number of times each one
    appears in the export as plain text: tags hidden as HTML entities (&#123;&#123;...&#125;&#125;) or percent-encoding,
    or formed when content between their characters was removed ({<span hidden>x</span>{ x }}). Counted per
    occurrence, so an encoded copy of a tag that is also in the copy as plain text is caught. Sorted."""
    from collections import Counter
    from urllib.parse import unquote
    plain = plain_tags(raw)
    doc = str(root)
    seen = Counter(tag_key(t) for t in JINJA_RE.findall(htmllib.unescape(doc)))
    joined = Counter(tag_key(t) for t in JINJA_RE.findall(flatten_markup(doc)))
    for el in root.find_all(True):
        for v in el.attrs.values():
            if isinstance(v, str):
                u = unquote(htmllib.unescape(v))
                if u != htmllib.unescape(v):
                    seen.update(Counter(tag_key(t) for t in JINJA_RE.findall(u)) -
                                Counter(tag_key(t) for t in JINJA_RE.findall(htmllib.unescape(v))))
    return sorted(t for t in set(seen) | set(joined) if max(seen[t], joined[t]) > plain[t])


# ----------------------------------------------------------------------------------------------
# HTML clean-up for the Visual Builder (TinyMCE)
# ----------------------------------------------------------------------------------------------
def jinja_safe(fn):
    """Run an HTML rewrite with every Jinja tag swapped out, so the parser can't escape '<', '>' or '&' inside them."""
    def wrapped(html, *a):
        if "⟦J" in html:  # already protected by an outer call
            return fn(html, *a)
        tags = []

        def keep(mo):
            tags.append(mo.group(0))
            return "⟦J%d⟧" % (len(tags) - 1)
        out = fn(JINJA_RE.sub(keep, html), *a)
        return re.sub("⟦J(\\d+)⟧", lambda mo: tags[int(mo.group(1))], out)
    return wrapped


@jinja_safe
def mce(html):
    """Mirror every style="X" with data-mce-style="X" (the Visual Builder rejects a save without it)."""
    BeautifulSoup, _, _ = need_bs4()
    soup = BeautifulSoup(html, "html.parser")
    for el in soup.find_all(True):
        if el.has_attr("style"):
            el["data-mce-style"] = el["style"]
        elif el.has_attr("data-mce-style"):
            del el["data-mce-style"]
    return str(soup)


@jinja_safe
def inline_head_rules(html, rules):
    """Push head-level h1-h6/p/a rules onto the elements (the Visual Builder drops <head> CSS)."""
    BeautifulSoup, _, _ = need_bs4()
    soup = BeautifulSoup(html, "html.parser")
    for el in soup.find_all(re.compile(r"^(h[1-6]|p)$")):
        base = dict(rules.get(el.name, {}))
        if el.name == "p":
            base = {k: v for k, v in base.items() if k in ("margin", "margin-top", "margin-bottom", "padding-bottom", "line-height")}
        merged = {**base, **parse_style(el.get("style"))}
        merged.pop("margin-left", None)
        merged.pop("margin-right", None)
        if merged:
            el["style"] = style_str(merged)
    for a in soup.find_all("a"):
        st = parse_style(a.get("style"))
        if "color" not in st and rules.get("a", {}).get("color"):
            st["color"] = rules["a"]["color"]
            a["style"] = style_str(st)
    return str(soup)


TYPO = ("font-family", "font-size", "font-weight", "font-style", "color", "letter-spacing", "text-transform", "line-height")
BLOCK_TAGS = ("p", "div", "table", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6")


def pct_lh(v):
    """Unitless line-height -> percent (the Visual Builder converts it anyway)."""
    v = str(v or "").strip()
    return f"{float(v) * 100:g}%" if re.fullmatch(r"\d+(\.\d+)?", v) else v


@jinja_safe
def normalize_text(html, rules):
    """Make exported text HTML survive TinyMCE: inline head CSS, hoist a single wrapping span's typography onto
    its block (the editor strips fonts it doesn't know from spans), and turn top-level <div>s into <p>s (TinyMCE
    wraps loose divs in <p>, adding blank lines)."""
    BeautifulSoup, NavigableString, _ = need_bs4()
    soup = BeautifulSoup(inline_head_rules(html, rules), "html.parser")
    for el in soup.find_all(re.compile(r"^(h[1-6]|p)$")):
        kids = [c for c in el.contents if not (isinstance(c, NavigableString) and not c.strip())]
        if len(kids) == 1 and getattr(kids[0], "name", None) == "span":
            sp = kids[0]
            sst = parse_style(sp.get("style"))
            est = parse_style(el.get("style"))
            moved = {k: v for k, v in sst.items() if k in TYPO}
            if moved:
                est.update(moved)
                el["style"] = style_str(est)
                rest = {k: v for k, v in sst.items() if k not in TYPO}
                if rest:
                    sp["style"] = style_str(rest)
                else:
                    sp.unwrap()
    for el in list(soup.find_all("div", recursive=False)):
        if not el.find(BLOCK_TAGS):
            el.name = "p"
            st = parse_style(el.get("style"))
            if not any(k.startswith("margin") for k in st):
                st.update({"margin-top": "0", "margin-bottom": "0"})
            el["style"] = style_str(st)
    return str(soup)


def single_heading(html):
    """Return the heading tag if the text block is exactly one <h1>-<h6>, else None."""
    BeautifulSoup, NavigableString, _ = need_bs4()
    soup = BeautifulSoup(html, "html.parser")
    kids = [c for c in soup.contents if not (isinstance(c, NavigableString) and not c.strip())]
    if len(kids) == 1 and getattr(kids[0], "name", "") and re.fullmatch(r"h[1-6]", kids[0].name):
        return kids[0]
    return None


GOOGLE_FONTS = {"Poppins", "Montserrat", "Lato", "Open Sans", "Roboto", "Raleway", "Oswald", "Playfair Display",
                "Merriweather", "Nunito", "Nunito Sans", "Inter", "Work Sans", "DM Sans", "Source Sans Pro", "Ubuntu",
                "Bitter", "Cabin", "Karla", "Rubik", "Mulish", "Josefin Sans", "Libre Baskerville", "Lora",
                "PT Sans", "PT Serif", "Noto Sans", "Noto Serif", "Quicksand", "Barlow", "Manrope", "Archivo",
                "Cormorant Garamond", "EB Garamond", "Space Grotesk", "Outfit", "Jost", "Figtree", "Plus Jakarta Sans"}


def web_fonts(text):
    """BEE webFonts entries (+ <link> hrefs) for Google fonts actually used, so the editor keeps them."""
    names = []
    for stack in re.findall(r"font-family\W{1,4}([^;\"}]+)", text):
        first = stack.split(",")[0].strip().strip("'\\\" ")
        if first in GOOGLE_FONTS and first not in names:
            names.append(first)
    return [{"fontFamily": f"'{n}', sans-serif", "name": n,
             "url": f"https://fonts.googleapis.com/css?family={n.replace(' ', '+')}:300,400,500,600,700,800,900"} for n in names]


def static_href(h):
    """A link for the Visual Builder design. Template tags are kept: saving in the Visual Builder rebuilds the HTML
    from the design, so a link reduced to "#" here would be lost then (an unsubscribe link in a button, say)."""
    return h or "#"


def row_type(cols):
    n = len(cols)
    grids = [max(1, round(c["pct"] * 12 / 100)) for c in cols]
    if sum(grids) != 12:
        grids[-1] += 12 - sum(grids)
    if n == 1:
        return "one-column-empty", [12]
    if n == 2:
        if grids == [4, 8]:
            return "two-columns-4-8-empty", grids
        if grids == [8, 4]:
            return "two-columns-8-4-empty", grids
        return "two-columns-6-6-empty", [6, 6]
    if n == 3:
        return "three-columns-empty", [4, 4, 4]
    if n == 4:
        return "four-columns-empty", [3, 3, 3, 3]
    return "one-column-empty", [12]


PERC = {1: 100, 2: 94, 3: 96, 4: 94}

# Line spacing for body text. Exports set it in px on every element (30px on 16px copy); in the Visual Builder that
# reads as double-spaced and the editor's own line-height control fights the inline values. A reviewer corrected a
# live migration to one relative line-height on the module and none inside, so body text gets that. Text this big
# or bigger is a heading and keeps the source's line-height.
BODY_LINE_HEIGHT = "150%"
HEADING_MIN_PX = 32
FONT_PX = re.compile(r"font-size\s*:\s*(\d+(?:\.\d+)?)px", re.I)
STYLE_ATTR = re.compile(r'(\bstyle=")([^"]*)(")', re.I)


def text_px(b):
    """Largest font size in a text block, in px (16 when none is set)."""
    sizes = [float(x) for x in FONT_PX.findall(style_str(b.get("wrapper_style", {})) + " " + (b.get("html") or ""))]
    return max(sizes) if sizes else 16.0


def drop_line_heights(html):
    """Remove line-height from every inline style, so the text inherits the module's line spacing."""
    def fix(mo):
        st = {k: v for k, v in parse_style(mo.group(2)).items() if k != "line-height"}
        return mo.group(1) + style_str(st) + mo.group(3)
    return STYLE_ATTR.sub(fix, html)


def body_spacing(b, wst, html):
    """For body text (smaller than HEADING_MIN_PX): BODY_LINE_HEIGHT on the wrapper, no line-height inside."""
    if text_px(b) >= HEADING_MIN_PX:
        return wst, html
    return {**wst, "line-height": BODY_LINE_HEIGHT}, drop_line_heights(html)


def same_colour(colour):
    """The spellings of one colour that exports use (#fff, #ffffff, white, rgb(255, 255, 255)), lower-cased."""
    c = re.sub(r"\s+", "", str(colour or "").strip().lower())
    mo = re.fullmatch(r"rgba?\((\d+),(\d+),(\d+)(?:,(?:1|1\.0+))?\)", c)
    if mo:
        c = "#" + "".join(f"{min(int(x), 255):02x}" for x in mo.groups())
    names = {"#ffffff": "white", "#000000": "black"}
    full = "#" + "".join(ch * 2 for ch in c[1:]) if re.fullmatch(r"#[0-9a-f]{3}", c) else c
    out = {c, full}
    if full in names:
        out.add(names[full])
    for hex_, name in names.items():
        if c == name:
            out |= {hex_, hex_[:2] + hex_[3] + hex_[5]}
    if re.fullmatch(r"#([0-9a-f])\1([0-9a-f])\2([0-9a-f])\3", full):
        out.add("#" + full[1] + full[3] + full[5])
    return out


def colour_of(value):
    """The colour in a CSS colour or background value ("#fff url(x.png) no-repeat" gives "#fff"), or None."""
    mo = re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)|\b(?:white|black)\b", str(value or ""))
    return mo.group(0) if mo else None


def colours_match(a, b):
    """True when two colour values are the same colour (#fff, #ffffff, white and rgb(255,255,255) match)."""
    a, b = colour_of(a), colour_of(b)
    return bool(a and b and same_colour(a) & same_colour(b))


def clear_bg(bg):
    return str(bg or "transparent").strip().lower() in ("transparent", "none", "")


def collapse_spacers(blocks):
    """Adjacent spacers in one column become one spacer of their total height."""
    out = []
    for b in blocks:
        prev = out[-1] if out else None
        if (b["type"] == "spacer" and prev and prev["type"] == "spacer"
                and b.get("visibility", "all") == prev.get("visibility", "all")):
            prev["height"] = f"{css_px(prev['height']) + css_px(b['height']):g}px"
            continue
        out.append(copy.deepcopy(b))
    return out


def merge_bands(rows, note=lambda m: None):
    """One Visual Builder row per section of the export. Rows arrive one per source section; two adjustments:
    one-column rows that share a background colour, with the spacer-only rows between them, are one coloured band and
    become one row (exports often build a coloured footer as separate tables with white gaps between; as separate
    rows the background shows as strips), and a spacer-only row on the page background joins the row above it.
    Spacers are kept as spacer modules."""
    def one_col(r):
        return len(r["columns"]) == 1

    # The email's own content background (the most common row background, e.g. the white 600px container on a grey
    # page) isn't a band: rows on it are separate sections.
    bgs = [str(r.get("background") or "transparent").strip().lower() for r in rows]
    base = max(set(bgs), key=bgs.count) if bgs else "transparent"

    def plain(bg):
        return clear_bg(bg) or str(bg).strip().lower() == base

    def spacer_only(r):
        blocks = r["columns"][0]["blocks"] if one_col(r) else []
        return (blocks and all(x["type"] == "spacer" for x in blocks) and plain(r.get("background"))
                and clear_bg(r["columns"][0].get("background")))

    rows = copy.deepcopy(rows)
    out, i = [], 0
    while i < len(rows):
        r = rows[i]
        bg = str(r.get("background") or "").lower()
        if not one_col(r) or plain(bg):
            out.append(r)
            i += 1
            continue
        run, pending, j, last = [r], [], i + 1, i
        while j < len(rows):
            n = rows[j]
            if spacer_only(n):
                pending.append(n)
            elif (one_col(n) and str(n.get("background") or "").lower() == bg
                  and n["columns"][0].get("background") == r["columns"][0].get("background")):
                run += pending + [n]
                pending, last = [], j
            else:
                break
            j += 1
        if len(run) > 1:
            merged = copy.deepcopy(r)
            merged["columns"][0]["blocks"] = [x for row in run for x in row["columns"][0]["blocks"]]
            out.append(merged)
            note(f"{len(run)} rows with background {bg} merged into one row")
        else:
            out.append(r)
        i = last + 1
    # A spacer-only row on the page background is the gap between two sections, not a section: it joins the section
    # above (or below, at the top) as a spacer module, so the Visual Builder shows the export's sections as rows.
    folded = []
    for k, r in enumerate(out):
        if spacer_only(r):
            prev = folded[-1] if folded else None
            nxt = next((n for n in out[k + 1:] if not spacer_only(n)), None)
            if prev is not None and one_col(prev) and plain(prev.get("background")) and clear_bg(prev["columns"][0].get("background")):
                prev["columns"][0]["blocks"] = prev["columns"][0]["blocks"] + r["columns"][0]["blocks"]
                continue
            if prev is None and nxt is not None and one_col(nxt) and plain(nxt.get("background")) \
                    and clear_bg(nxt["columns"][0].get("background")):
                nxt["columns"][0]["blocks"] = r["columns"][0]["blocks"] + nxt["columns"][0]["blocks"]
                continue
        folded.append(r)
    for row in folded:
        for col in row["columns"]:
            col["blocks"] = collapse_spacers(col["blocks"])
    return folded


def row_label(row, n, unsub=""):
    """A name for a Visual Builder row that says which section of the email it is (shown in the editor's row list)."""
    blocks = [b for c in row["columns"] for b in c["blocks"] if b.get("visibility") != "mobile"]
    kinds = [b["type"] for b in blocks if b["type"] != "spacer"]

    def clean(t):
        t = re.sub(r"<(?=/?(?:p|h[1-6]|div|br|li|tr|td|table)\b)", " <", t or "", flags=re.I)  # "Title" + "Text", not "TitleText"
        t = re.sub(r"\s+", " ", re.sub(r"\{[{%#].*?[}%#]\}|⟦T\d+⟧", " ", flatten_markup(t)))
        t = re.sub(r"(?:\s*[,.;:]\s*)+(?=[,.;:]|$)", "", t)  # punctuation left where a template tag was
        return re.sub(r"^[\W_]+", "", t).strip()
    if row.get("label_hint"):
        detail = clean((row.get("label_detail") or "").replace("…", " "))
        return f"{row['label_hint']} - {detail[:40]}" if detail else row["label_hint"]
    texts = [clean(b.get("html") or b.get("label")) for b in blocks if b["type"] in ("text", "html", "button")]
    texts = [t for t in texts if t]
    whole = " ".join(texts) + " " + " ".join(str(b.get("html") or "") + str(b.get("href") or "") for b in blocks)
    ncols = len(row["columns"])
    detail = texts[0] if texts else ""
    if not kinds:
        kind = "Spacer"
    elif ncols >= 2:
        prices = sum(1 for c in row["columns"] if any(PRICE.search(flatten_markup(b.get("html"))) for b in c["blocks"] if b.get("html")))
        kind = "Product grid" if prices >= 2 else f"{ncols} columns"
    elif re.search(r"unsubscribe|manage\s+(?:your\s+)?preferences|opt[\s-]?out", whole, re.I) or (unsub and unsub in whole):
        kind = "Footer"
    elif set(kinds) == {"image"}:
        img = next(b for b in blocks if b["type"] == "image")
        w = css_px(img.get("width"), 0)
        kind = "Logo" if n == 0 and w and w < 400 else ("Hero image" if n <= 2 and (not w or w >= 480) else "Image")
        detail = clean(img.get("alt"))
    elif set(kinds) == {"button"}:
        kind = "Button"
    elif set(kinds) == {"nav"}:
        kind, detail = "Navigation", " | ".join(clean(link.get("text")) for b in blocks for link in b.get("links", []))
    elif set(kinds) == {"social"}:
        kind = "Social"
    elif set(kinds) == {"divider"}:
        kind = "Divider"
    elif "image" in kinds and len(kinds) > 1:
        kind = "Image and text"
    else:
        kind = "Text" if "button" not in kinds else "Text and button"
    return f"{kind} - {detail[:40]}" if detail and kind not in ("Spacer", "Divider", "Footer") else kind


def attr(v, ctx=None, what=None):
    """Escape a value for a double-quoted HTML attribute, leaving Jinja tags as they are.
    With ctx and what, also warn when Jinja appears where none is expected."""
    v = str(v or "")
    if what and ctx and JINJA_RE.search(v):
        ctx["warn"](f"Template tags inside an image {what} attribute ({v[:60]!r}); check it renders as intended")
    out, last = [], 0
    for mo in JINJA_RE.finditer(v):
        out.append(htmllib.escape(v[last:mo.start()], quote=True))
        out.append(mo.group(0))
        last = mo.end()
    out.append(htmllib.escape(v[last:], quote=True))
    return "".join(out)


# ----------------------------------------------------------------------------------------------
# blocks -> Visual Builder modules (static) and jinja_html (live)
# ----------------------------------------------------------------------------------------------
def bee_module(b, ctx):
    pad = {f"padding-{k}": v for k, v in b["padding"].items()}
    hide = {"hideContentOnMobile": b.get("visibility") == "desktop" and ctx["keep_mobile"]}
    t = b["type"]
    if t == "image":
        w = b["width"]
        dims = ctx["dims"](b.get("src"))
        nat_w, nat_h = (f"{dims[0]}px", f"{dims[1]}px") if dims else (w, "auto")
        col_px = ctx["col_px"]
        perc = PERC.get(ctx["ncols"], 100)
        if css_px(w) and col_px and css_px(w) < col_px * 0.9:
            perc = max(1, round(css_px(w) / col_px * 100))
        if col_px:
            w = f"{round(col_px * perc / 100)}px"  # the Visual Builder sizes the image from percWidth of the column
        align = b.get("align", "center")
        return {"type": "mailup-bee-newsletter-modules-image", "locked": False, "uuid": uid(), "align": "left",
                "descriptor": {"computedStyle": {"class": f"{align} fixedwidth", "width": w, **hide},
                               "image": {"alt": b.get("alt", ""), "href": static_href(b.get("live_href", b.get("href"))),
                                         "src": b["bee_src"], "target": "_blank", "width": nat_w, "height": nat_h,
                                         "prefix": "", "percWidth": perc},
                               "style": {**pad, "width": "100%", "text-align": align}}}
    if t in ("text", "nav", "html"):
        if t == "nav":
            sep = '<span style="display:inline-block;width:24px" data-mce-style="display:inline-block;width:24px">&nbsp;</span>'
            parts = []
            for link in b["links"]:
                st = {k: v for k, v in link["style"].items()
                      if k in ("color", "font-family", "font-size", "font-weight", "letter-spacing", "text-transform")}
                st["text-decoration"] = "none"
                parts.append(f'<a href="{attr(static_href(link.get("live_href", link.get("href"))))}" style="{style_str(st)}">{link["text"]}</a>')
            inner = f'<p style="text-align:center;margin:0">{sep.join(parts)}</p>'
            wst = {"font-family": ctx["font"], "line-height": "1.3", "text-align": "center"}
        else:
            inner = inline_head_rules(b["bee_html"], ctx["rules"]) if t == "html" else normalize_text(b["bee_html"], ctx["rules"])
            wst = {k: v for k, v in b.get("wrapper_style", {}).items()
                   if k in ("font-family", "font-size", "font-style", "font-weight", "letter-spacing", "line-height", "text-align", "color")}
            if "line-height" in wst:
                wst["line-height"] = pct_lh(wst["line-height"])
            h = single_heading(inner) if t == "text" else None
            if h is not None:
                hst = {**{k: v for k, v in wst.items() if k in TYPO or k == "text-align"}, **parse_style(h.get("style"))}
                return {"type": "mailup-bee-newsletter-modules-heading", "locked": False, "uuid": uid(),
                        "descriptor": {"computedStyle": {"hideContentOnDesktop": False, "hideContentOnMobile": hide["hideContentOnMobile"]},
                                       "heading": {"title": h.name,
                                                   "text": mce(f'<span class="tinyMce-placeholder">{h.decode_contents().strip()}</span>'),
                                                   "style": {"color": hst.get("color", "#000000"), "direction": "ltr",
                                                             "font-family": hst.get("font-family", ctx["font"]),
                                                             "font-size": hst.get("font-size", "24px"), "font-weight": hst.get("font-weight", "400"),
                                                             "letter-spacing": px(hst.get("letter-spacing", "0px")),
                                                             "line-height": pct_lh(hst.get("line-height", "120%")),
                                                             "link-color": ctx["link_color"], "text-align": hst.get("text-align", "left"),
                                                             **({"text-transform": hst["text-transform"]} if hst.get("text-transform") else {}),
                                                             **({"font-style": hst["font-style"]} if hst.get("font-style") else {})}},
                                       "style": {**pad, "text-align": hst.get("text-align", "left"), "width": "100%"}}}
        if t == "html":
            return {"type": "mailup-bee-newsletter-modules-html", "locked": False, "uuid": uid(),
                    "descriptor": {"computedStyle": {"hideContentOnMobile": hide["hideContentOnMobile"]},
                                   "html": {"html": inner}, "style": pad}}
        if t == "text":
            wst, inner = body_spacing(b, wst, inner)
        html = mce(f'<div class="txtTinyMce-wrapper" style="{style_str(wst)}">{inner}</div>')
        return {"type": "mailup-bee-newsletter-modules-text", "locked": False, "uuid": uid(), "align": "left",
                "descriptor": {"computedStyle": hide, "style": pad,
                               "text": {"computedStyle": {"linkColor": ctx["link_color"]}, "html": html,
                                        "style": {"color": wst.get("color", "#000000"), "font-family": wst.get("font-family", ctx["font"]),
                                                  "font-weight": wst.get("font-weight", "400"), "line-height": pct_lh(wst.get("line-height", "150%"))}}}}
    if t == "button":
        ip = b["inner_padding"]
        label = mce(f'<div class="txtTinyMce-wrapper" style=""><p style="word-break:break-word;margin:0"><span class="tinyMce-placeholder" style="">{b["label"]}</span></p></div>')
        fs = css_px(b["font_size"], 16)
        height = round(fs * 1.2 + css_px(ip["top"]) + css_px(ip["bottom"]))
        width = max(60, round(len(b["label"]) * fs * 0.6 + css_px(ip["left"]) + css_px(ip["right"])))
        return {"type": "mailup-bee-newsletter-modules-button", "locked": False, "uuid": uid(), "align": "left",
                "descriptor": {"button": {"label": label,
                                          "style": {"background-color": b["bg"], "border-bottom": b.get("border_bottom") or "0px solid transparent",
                                                    "border-left": "0px solid transparent", "border-radius": b["radius"], "border-right": "0px solid transparent",
                                                    "border-top": "0px solid transparent", "color": b["color"], "direction": "ltr",
                                                    "font-family": b["font_family"], "font-size": b["font_size"], "font-weight": b["font_weight"],
                                                    "letter-spacing": b["letter_spacing"], "line-height": "120%",
                                                    "padding-bottom": ip["bottom"], "padding-left": ip["left"], "padding-right": ip["right"], "padding-top": ip["top"],
                                                    "text-align": "center", "width": "auto"},
                                          "href": static_href(b.get("live_href", b["href"])), "target": "_blank"},
                               "computedStyle": {"width": width, "widthType": "px", "height": height},
                               # a plain string: the {name, target, type} object form lost the link when the email
                               # was saved in the Visual Builder (sandbox, 2026-12-07)
                               "href": static_href(b.get("live_href", b["href"])), "target": "_blank",
                               "style": {**pad, "text-align": b.get("align", "center")}}}
    if t == "divider":
        return {"type": "mailup-bee-newsletter-modules-divider", "locked": False, "uuid": uid(),
                "descriptor": {"computedStyle": {"align": "center", "hideContentOnMobile": hide["hideContentOnMobile"]},
                               "divider": {"style": {"border-top": b["border"], "width": b["width"]}}, "style": pad}}
    if t == "spacer":
        return {"type": "mailup-bee-newsletter-modules-spacer", "locked": False, "uuid": uid(),
                "descriptor": {"computedStyle": {"hideContentOnMobile": hide["hideContentOnMobile"]}, "spacer": {"style": {"height": b["height"]}}}}
    if t == "social":
        icons = [{"id": uid(), "name": i["name"], "type": "follow", "text": "",
                  "image": {"alt": i["name"], "href": static_href(i.get("live_href", i["href"])), "prefix": "", "src": ctx["img"](i["src"]),
                            "target": "_self", "title": i["name"]}} for i in b["icons"]]
        iw = int(re.sub(r"\D", "", b["icons"][0]["width"]) or 32)
        return {"type": "mailup-bee-newsletter-modules-social", "locked": False, "uuid": uid(), "align": "left",
                "descriptor": {"computedStyle": {"height": iw, "hideContentOnMobile": False, "iconsDefaultWidth": iw,
                                                 "padding": "0 5px 0 5px", "width": len(icons) * (iw + 10)},
                               "iconsList": {"icons": icons}, "style": {**pad, "text-align": "center"}}}
    raise ValueError(t)


def static_text(v):
    """Text for a Visual Builder attribute that can't hold Jinja (image alt): tags removed."""
    return re.sub(r"\s+", " ", JINJA_RE.sub("", str(v or ""))).strip()


def html_module(b, ctx):
    """Compact email-safe HTML for one block (jinja_html side)."""
    p = b["padding"]
    pad = f"padding:{p['top']} {p['right']} {p['bottom']} {p['left']}"
    t = b["type"]
    if t == "image":
        img = (f'<img src="{attr(b["live_src"])}" alt="{attr(b.get("alt"))}" width="{re.sub(r"[^0-9]", "", b["width"]) or 600}" '
               f'style="display:block;width:100%;max-width:{b["width"]};height:auto;border:0;margin:0 auto">')
        if b.get("href"):
            img = f'<a href="{attr(b["live_href"])}" target="_blank">{img}</a>'
        return f'<div style="{pad};text-align:{b.get("align", "center")}">{img}</div>'
    if t == "nav":
        links = "&nbsp;&nbsp;&nbsp;&nbsp;".join(
            f'<a href="{attr(link["live_href"] or "#")}" style="{style_str({k: v for k, v in link["style"].items() if k in ("color", "font-family", "font-size", "font-weight", "letter-spacing", "text-transform")})};text-decoration:none">{link["text"]}</a>'
            for link in b["links"])
        return f'<div style="{pad};text-align:center;font-family:{ctx["font"]}">{links}</div>'
    if t in ("text", "html"):
        wst = {k: v for k, v in b.get("wrapper_style", {}).items()
               if k in ("font-family", "font-size", "font-style", "font-weight", "letter-spacing", "line-height", "text-align", "color")}
        body = inline_head_rules(b["live_html"], ctx["rules"]) if t == "html" else normalize_text(b["live_html"], ctx["rules"])
        if t == "text" and single_heading(body) is None:
            wst, body = body_spacing(b, wst, body)  # same spacing as the Visual Builder version
        return f'<div style="{pad};{style_str(wst)}">{body}</div>'
    if t == "button":
        ip = b["inner_padding"]
        bb = f";border-bottom:{b['border_bottom']}" if b.get("border_bottom") else ""
        st = (f"display:inline-block;background:{b['bg']};color:{b['color']};font-family:{b['font_family']};font-size:{b['font_size']};"
              f"font-weight:{b['font_weight']};letter-spacing:{b['letter_spacing']};line-height:120%;text-decoration:none;"
              f"padding:{ip['top']} {ip['right']} {ip['bottom']} {ip['left']};border-radius:{b['radius']}{bb}")
        return f'<div style="{pad};text-align:{b.get("align", "center")}"><a href="{attr(b["live_href"] or "#")}" target="_blank" style="{st}">{b["label"]}</a></div>'
    if t == "divider":
        return f'<div style="{pad}"><div style="border-top:{b["border"]};width:{b["width"]};margin:0 auto;font-size:1px;line-height:1px">&nbsp;</div></div>'
    if t == "spacer":
        return f'<div style="height:{b["height"]};line-height:{b["height"]};font-size:1px">&nbsp;</div>'
    if t == "social":
        icons = "".join(f'<a href="{attr(i["live_href"] or "#")}" target="_blank" style="display:inline-block;margin:0 5px">'
                        f'<img src="{attr(ctx["img"](i["src"]))}" alt="{attr(i["name"])}" width="{re.sub(r"[^0-9]", "", i["width"]) or 32}" '
                        f'style="display:block;border:0"></a>' for i in b["icons"])
        return f'<div style="{pad};text-align:center">{icons}</div>'
    return ""


def spacer_row(h, label, width):
    return {"columns": [{"grid-columns": 12, "modules": [{"type": "mailup-bee-newsletter-modules-spacer", "locked": False, "uuid": uid(),
                                                         "descriptor": {"computedStyle": {"hideContentOnMobile": False}, "spacer": {"style": {"height": h}}}}],
                         "style": col_style("transparent"), "uuid": uid()}],
            "container": {"style": {"background-color": "transparent", "background-image": "none", "background-position": "top left", "background-repeat": "no-repeat"}},
            "content": {"computedStyle": {"hideContentOnDesktop": False, "hideContentOnMobile": False, "rowColStackOnMobile": True,
                                          "rowReverseColStackOnMobile": False, "verticalAlign": "top"},
                        "style": {"background-color": "transparent", "background-image": "none", "background-position": "top left",
                                  "background-repeat": "no-repeat", "color": "#000000", "width": f"{width}px"}},
            "empty": False, "locked": False,
            "metadata": {"_id": uid(), "name": label, "tags": [], "bee_assets_migrated": True, "initiative_id": None,
                         "is_global_object": False, "parentInitiativeId": None},
            "synced": False, "type": "one-column-empty", "uuid": uid()}


def col_style(bg):
    return {"background-color": bg, "border-bottom": "0px solid transparent", "border-left": "0px solid transparent",
            "border-right": "0px solid transparent", "border-top": "0px solid transparent", "padding-bottom": "0px",
            "padding-left": "0px", "padding-right": "0px", "padding-top": "0px"}


# ----------------------------------------------------------------------------------------------
# personal data a sent copy leaves in the HTML
# ----------------------------------------------------------------------------------------------
EMAIL_ADDR = re.compile(r"(?<![\w.%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
ID_PARAMS = ("e", "email", "uid", "subscriber", "subscriber_id", "subscriberid", "subscriberkey", "contact_id", "contactid",
             "user_id", "recipient", "recipient_id", "sid", "eid", "_hsenc", "mc_eid", "_kx", "mkt_tok", "qs", "_ri_")
# Names also used for product, campaign or file IDs: flagged only when the value has the shape of a per-recipient ID
# (16+ hex digits, a UUID, or 8+ digits). Campaign codes, slugs and mixed IDs (a Google Drive file) pass.
ID_PARAMS_SHAPED = ("id", "cid")
RECIPIENT_ID_SHAPE = re.compile(r"[0-9a-f]{16,}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|\d{8,}", re.I)


def mask(value):
    v = str(value)
    if "@" in v:
        user, _, dom = v.partition("@")
        return f"{user[:1]}***@{dom}"
    return v[:1] + "***" if len(v) > 2 else "***"


def personal_data(html, allowed=(), allowed_params=()):
    """Literal email addresses and recipient-ID query parameters (what a sent copy leaves behind), masked.
    Jinja tags are ignored; addresses in allowed (lower-case) are the brand's own and pass, and so do the query
    parameters named in allowed_params (mapping.allowed_url_params, once the user has confirmed they aren't
    per-recipient)."""
    allowed_params = {p.lower().replace("-", "_") for p in allowed_params}
    from urllib.parse import unquote
    text = JINJA_RE.sub(" ", html or "")
    text = text + " " + unquote(htmllib.unescape(text))  # ?ref=jane.doe%40example.com
    found = []
    for addr in sorted(set(EMAIL_ADDR.findall(text))):
        if addr.lower() not in allowed and not re.search(r"\.(png|jpe?g|gif|webp|svg)$", addr, re.I):
            found.append({"kind": "email address", "value": mask(addr)})
    for name, value in re.findall(r"[?&;](?:amp;)?([\w-]+)=([^&\"'#\s<>]+)", text):
        key = name.lower().replace("-", "_")
        if not value or re.fullmatch(r"x+|test|example|\*+", value, re.I):
            continue
        if key in allowed_params:
            continue
        if key in ID_PARAMS or (key in ID_PARAMS_SHAPED and RECIPIENT_ID_SHAPE.fullmatch(value)):
            found.append({"kind": f"recipient ID parameter '{name}='", "value": mask(value), "param": name})
    uniq = []
    for f in found:
        if f not in uniq:
            uniq.append(f)
    return uniq


# ----------------------------------------------------------------------------------------------
# BUILD: block model -> bee.json, email.html, payload.json, plan.json
# ----------------------------------------------------------------------------------------------
TRACKING_HOST = re.compile(r"^(?:click|clicks|links?|email|e|trk|track|tracking|go|r|t|url\d*|ct)\.[\w.-]+$|"
                           r"(?:^|\.)(?:hubspotlinks\.com|hs-sites\.com|klclick\d*\.com|klaviyomail\.com|list-manage\.com|"
                           r"exct\.net|sendgrid\.net|mandrillapp\.com|mailchi\.mp|rs6\.net|iterable\.com|braze\.com|"
                           r"activehosted\.com|lt\.acemlna\.com|cmail\d+\.com|createsend\d*\.com)$", re.I)


def host_of(url):
    mo = re.match(r"\s*https?://([^/?#:\s]+)", url or "", re.I)
    return mo.group(1).lower() if mo else ""


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def html_digest(html):
    """sha256 of an email's HTML with line endings and the whitespace at either end normalised, so a read-back that
    differs from the push only by a trailing newline or CRLF still matches."""
    return sha(re.sub(r"\r\n?", "\n", html or "").strip())


SEGMENTATION_ID = re.compile(r"[0-9a-f]{24}")


def audience_condition(aud, node_id):
    """A condition node that lets only one segment (or any segment) of a segmentation through."""
    seg = aud.get("segment")
    atom = {"type": "attribute", "attribute": {"type": "segmentation", "id": aud["segmentation_id"]},
            "constraint": {"type": "string", "operator": "equals" if seg else "has value",
                           "operands": [{"type": "constant", "value": seg or ""}]}}
    return {"id": node_id, "type": "condition", "name": aud.get("name") or f"Audience: {seg or 'segmentation ' + aud['segmentation_id']}",
            "x": 150, "y": 0, "customer_filter": {"filters": [atom], "formula": "F0"}}


# ----------------------------------------------------------------------------------------------
# PERSONALISED SECTIONS: product grids the old platform may have filled per recipient, and static codes
# ----------------------------------------------------------------------------------------------
# A grid the old platform filled from its own recommendations (Bluecore, Klaviyo, Braze catalogs...) arrives in the
# export as whatever products were in it when it was saved. The faithful migration of such a grid is a Bloomreach
# recommendation, not a copy of those products. analyze lists likely grids (find_sections) and the user says which
# were personalised, for each email; meta.personalise then tells build what to swap (apply_sections).
REC_HEADING = re.compile(
    r"(?:picked|chosen|selected|hand-?picked|curated)\s+(?:just\s+)?for\s+you|recommend|"
    r"you\s+(?:may|might|will|'ll)\s+(?:also\s+)?(?:like|love)|recently\s+viewed|"
    r"(?:still|keep)\s+(?:thinking|looking|browsing)|left\s+(?:in|behind)|back\s+in\s+stock|best[-\s]?sell|"
    r"trending|top\s+picks|just\s+for\s+you|inspired\s+by|more\s+to\s+(?:love|explore)|customers\s+(?:also|who)|"
    r"similar\s+(?:items|products|styles)|complete\s+the\s+look|new\s+arrivals|based\s+on\s+your", re.I)
PRICE = re.compile(r"(?:[$£€¥]\s?|\b(?:USD|EUR|GBP|CAD|AUD)\s?)(\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:[.,]\d{1,2})?)\b")
CTA = re.compile(r"^(?:shop|buy|view|see|get|discover|explore|learn|order|add)\b.{0,20}$|^(?:more|details)$", re.I)
ENGINE_ID = re.compile(r"[0-9a-f]{24}")  # a recommendation engine's ID, as search_recommendations returns it
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_ -]{0,79}", re.ASCII)  # a catalog field or voucher pool name (allow-list)


def block_text(b):
    return re.sub(r"\s+", " ", flatten_markup(b.get("html") or b.get("label") or "")).strip()


def find_sections(rows):
    """Product grids that may have been personalised: rows of 2+ columns where every column holds an image, grouped
    when consecutive rows have the same number of columns (a 3x2 grid is two rows). Each gets an id (grid-<first
    row>) that meta.personalise.sections refers to; ids are row positions in model.json, so an entry also records
    the heading and slot count the user approved, and build refuses a grid that doesn't match."""
    def shown(col):  # a mobile-only duplicate (Klaviyo) repeats the slot; look at the version every screen gets
        return [b for b in col["blocks"] if b.get("visibility") != "mobile"]

    def slot_ok(col):
        types = [b["type"] for b in shown(col)]
        return "image" in types and (any(t in ("text", "button") for t in types) or
                                     any(b.get("href") for b in shown(col) if b["type"] == "image"))
    grids, cur = [], None
    for ri, r in enumerate(rows):
        cols = r["columns"]
        if len(cols) >= 2 and all(slot_ok(c) for c in cols):
            if cur and cur["rows"][-1] == ri - 1 and len(rows[cur["rows"][-1]]["columns"]) == len(cols):
                cur["rows"].append(ri)
            else:
                cur = {"rows": [ri]}
                grids.append(cur)
        else:
            cur = None
    out = []
    for g in grids:
        first = g["rows"][0]
        heading = ""
        for back in (first - 1, first - 2):
            if back < 0:
                break
            texts = [block_text(b) for c in rows[back]["columns"] for b in c["blocks"] if b["type"] in ("text", "html")]
            texts = [t for t in texts if t]
            if texts:
                # a template tag in the heading is shown as "…", the same in the report and in build's check
                heading = re.sub(r"\s+", " ", re.sub(r"⟦T\d+⟧|\{[{%].*?[}%]\}", "…", texts[-1])).strip()[:120]
                break
        slots = [c for ri in g["rows"] for c in rows[ri]["columns"]]
        sample = []
        prices = 0
        for c in slots:
            texts = [block_text(b) for b in shown(c) if b["type"] in ("text", "html")]
            price = next((PRICE.search(t).group(0) for t in texts if PRICE.search(t)), "")
            prices += bool(price)
            title = next((t for t in texts if t and not PRICE.search(t) and not CTA.match(t)), "")
            img = next(b for b in shown(c) if b["type"] == "image")
            sample.append({"title": title[:80], "price": price, "image": (img.get("src") or "")[:160],
                           "link": (img.get("href") or next((b.get("href") for b in shown(c) if b.get("href")), "") or "")[:160]})
        why = []
        if REC_HEADING.search(heading):
            why.append(f"heading reads like a recommendation ({heading[:60]!r})")
        if prices:
            why.append(f"{prices} of {len(slots)} slots show a price")
        out.append({"id": f"grid-{first}", "rows": g["rows"], "slots": len(slots),
                    "layout": f"{len(g['rows'])} row(s) x {len(rows[first]['columns'])} columns",
                    "heading_above": heading, "confidence": "likely" if why else "possible", "why": why,
                    "slots_preview": sample[:6]})
    return out


def rec_token(engine, size, n, field, fmt=None):
    acc = f".{field}" if re.fullmatch(r"[A-Za-z_]\w*", field) else f"['{field}']"
    expr = f"recommendations('{engine}', {size}, fill_with_random=true)[{n}]{acc}"
    if fmt:
        return "{{ '%s' | format(%s | float) }}" % (fmt, expr)
    return "{{ %s }}" % expr


def apply_sections(model, meta, tr):
    """Swap the grids listed in meta.personalise.sections for recommendation tokens and the codes in
    meta.personalise.vouchers for a voucher pool. They live in meta.json, not mapping.json, because the user answers
    the question for each email: a mapping is reused across a batch. Each grid entry records what the user approved
    (heading_above and slots, copied from analyze); a grid that no longer matches is refused. Returns (model copy,
    list of what was swapped). Every tag written here is added to tr.emitted."""
    pers = meta.get("personalise") or {}
    if not isinstance(pers, dict):
        tr.errors.append("meta.personalise must be an object with \"sections\" and/or \"vouchers\"")
        return model, []
    secs, vouchers = pers.get("sections") or {}, pers.get("vouchers") or {}
    if not secs and not vouchers:
        return model, []
    BeautifulSoup, NavigableString, Comment = need_bs4()
    model = copy.deepcopy(model)
    rows = model["rows"]
    found = {g["id"]: g for g in find_sections(rows)}
    emitted = getattr(tr, "emitted", None)
    done = []

    def emit(tok):
        if emitted is not None:
            emitted.add(tok)
        return tok

    for sid, spec in secs.items():
        if not isinstance(spec, dict) or spec.get("keep"):
            continue
        g = found.get(sid)
        if not g:
            tr.errors.append(f"meta.personalise.sections: no product grid {sid!r} in this email (analyze lists them under "
                             "personalisation_candidates)")
            continue
        approved = (spec.get("heading_above"), spec.get("slots"))
        if approved != (g["heading_above"], g["slots"]):
            tr.errors.append(f"meta.personalise.sections[{sid!r}] was approved for {approved[0]!r} with {approved[1]} slot(s), "
                             f"but this email's {sid} is {g['heading_above']!r} with {g['slots']}. Ask the user about this "
                             "email's grid and copy heading_above and slots from its analyze report")
            continue
        engine = str(spec.get("recommendations") or "")
        if not ENGINE_ID.fullmatch(engine):
            tr.errors.append(f"meta.personalise.sections[{sid!r}].recommendations must be a recommendation engine ID from "
                             f"search_recommendations; it is {engine!r}")
            continue
        fields = {"image": "image", "title": "title", "price": "price", "url": "url", **(spec.get("fields") or {})}
        bad = [k for k, v in fields.items() if v is not None and not (isinstance(v, str) and NAME.fullmatch(v))]
        fmt = spec.get("price_format", "%.2f")
        if bad or (fmt and not re.fullmatch(r"%[0-9.,]*[dfs]", str(fmt))):
            tr.errors.append(f"meta.personalise.sections[{sid!r}]: invalid field name or price_format ({', '.join(bad) or fmt})")
            continue
        slots = [c for ri in g["rows"] for c in rows[ri]["columns"]]
        size = len(slots)
        for ri in g["rows"]:
            rows[ri]["label_hint"], rows[ri]["label_detail"] = "Recommendations", g["heading_above"]
        kept = []
        for n, col in enumerate(slots):
            def tok(role):
                f = fields.get(role)
                return emit(rec_token(engine, size, n, f, fmt if role == "price" else None)) if f else None
            ordered = ([x for x in col["blocks"] if x.get("visibility") != "mobile"] +
                       [x for x in col["blocks"] if x.get("visibility") == "mobile"])
            starts = {id(ordered[0]), next((id(x) for x in ordered if x.get("visibility") == "mobile"), None)}
            for b in ordered:
                if id(b) in starts:
                    img_done = title_done = price_done = False  # a mobile duplicate is filled like the original
                if b["type"] == "image" and not img_done and tok("image"):
                    b["src"] = tok("image")
                    b["alt"] = tok("title") or b.get("alt", "")
                    if b.get("href") and tok("url"):
                        b["href"] = tok("url")
                    img_done = True
                elif b["type"] == "button":
                    if tok("url"):
                        b["href"] = tok("url")
                elif b["type"] in ("text", "html"):
                    soup = BeautifulSoup(b.get("html") or "", "html.parser")
                    if tok("url"):
                        for a in soup.find_all("a", href=True):
                            if not re.match(r"(?:mailto|tel|sms):", a["href"], re.I):
                                a["href"] = tok("url")
                    strings = [t for t in soup.find_all(string=True)
                               if not isinstance(t, Comment) and t.strip() and t.parent.name not in ("style", "script")]
                    text = re.sub(r"\s+", " ", " ".join(strings)).strip()
                    if PRICE.search(text):
                        for t in strings:
                            struck = any(p.name in ("s", "del", "strike") for p in t.parents if getattr(p, "name", None))
                            mo = PRICE.search(t)
                            if mo and not price_done and not struck and tok("price"):
                                t.replace_with(t[:mo.start(1)] + tok("price") + t[mo.end(1):])
                                price_done = True
                            elif mo:
                                kept.append(f"slot {n + 1}: price {mo.group(0)!r}")
                    elif text and not CTA.match(text):
                        if not title_done and tok("title"):
                            strings[0].replace_with(tok("title"))
                            for t in strings[1:]:
                                t.replace_with("")
                            title_done = True
                        else:
                            kept.append(f"slot {n + 1}: text {text[:50]!r}")
                    b["html"] = str(soup)
                elif b["type"] == "image":
                    kept.append(f"slot {n + 1}: a second image")
        done.append({"section": sid, "heading_above": g["heading_above"], "replace_with": "recommendations",
                     "engine": engine, "slots": size,
                     "fields": {k: v for k, v in fields.items() if v}})
        tr.note(f"{sid}: {size} product slot(s) -> recommendations('{engine}') items 0-{size - 1}")
        if kept:
            tr.warnings.append(f"{sid}: left as in the source (check them in the Visual Builder): " + "; ".join(kept[:8]))

    for code, pool in vouchers.items():
        pool = str(pool or "")
        if not NAME.fullmatch(pool) or not re.fullmatch(r"[A-Za-z0-9_-]{3,40}", str(code), re.ASCII):
            tr.errors.append(f"meta.personalise.vouchers: invalid code or pool name ({code!r}: {pool!r})")
            continue
        tag = emit("{{ vouchers['%s'].assign_available() }}" % pool)
        hit = 0
        pat = re.compile(r"(?<![\w-])" + re.escape(code) + r"(?![\w-])")
        for r in rows:
            for c in r["columns"]:
                for b in c["blocks"]:
                    for key in ("html", "label"):
                        if b.get(key) and pat.search(b[key]):
                            soup = BeautifulSoup(b[key], "html.parser")
                            for t in soup.find_all(string=True):
                                if not isinstance(t, Comment) and pat.search(t):
                                    hit += len(pat.findall(t))
                                    t.replace_with(pat.sub(tag, t))
                            b[key] = str(soup)
                    if b.get("href") and pat.search(b["href"]):
                        tr.warnings.append(f"The code {code} is also in a link ({b['href'][:60]}); "
                                           "it was left there, so check the link still works")
        if not hit:
            tr.errors.append(f"meta.personalise.vouchers: the code {code!r} isn't in the email's text")
            continue
        done.append({"code": code, "replace_with": "voucher", "pool": pool, "occurrences": hit})
        tr.note(f"static code {code} -> a code from voucher pool {pool!r} ({hit} place(s))")
    return model, done


def build(args, model, mapping, meta, tr, esp_cdn=None):
    """Write bee.json, email.html, payload.json and plan.json to args.out_dir and print the result.
    esp_cdn is a hostname regex for the source ESP's image hosting (images to rehost)."""
    BeautifulSoup, _, _ = need_bs4()
    gone = model.get("colour_hidden_text") or []
    if gone:
        tr.warnings.append(f"{len(gone)} piece(s) of text were removed because they're the same colour as their background "
                           "(check them against the original): " + "; ".join(repr(t) for t in gone[:8]))
    model, swapped = apply_sections(model, meta, tr)
    keep_mobile = bool(mapping.get("keep_mobile_variants"))
    image_map = mapping.get("image_map", {})
    placeholder = mapping.get("placeholder_image", "https://placehold.co/600x300/png?text=Image")
    source_text = getattr(tr, "source_text", lambda s: s)
    missing_imgs = sum(1 for r in model["rows"] for c in r["columns"] for b in c["blocks"]
                       if b["type"] == "image" and not b.get("src") and (b.get("visibility", "all") != "mobile" or keep_mobile))

    def img(src):
        if not src:
            return placeholder
        v = image_map.get(src, src)
        return v["url"] if isinstance(v, dict) else v

    def dims(src):
        v = image_map.get(src) if src else None
        if isinstance(v, dict) and v.get("width") and v.get("height"):
            return int(v["width"]), int(v["height"])
        return None

    ctx = {"keep_mobile": keep_mobile, "font": model["default_font"], "link_color": model["link_color"],
           "rules": model["head_rules"], "img": img, "dims": dims, "warn": tr.warnings.append}
    subject = tr.translate_meta(meta["subject"])
    pre_src = meta.get("preheader") if meta.get("preheader") is not None else model.get("preheader_in_source", "")
    pre = tr.translate_meta(pre_src or "")

    rows_bee, rows_html, block_htmls, images = [], [], [], []
    dropped_mobile = 0
    for row in merge_bands(model["rows"], tr.note):
        rtype, grids = row_type(row["columns"])
        ctx["ncols"] = len(row["columns"])
        bee_cols, html_cols = [], []
        for ci, col in enumerate(row["columns"]):
            ctx["col_px"] = model["width"] * col["pct"] / 100
            mods, hmods = [], []
            # A column background is only safe when every block in the column shares it. Otherwise one block's
            # background (e.g. a coloured banner) would paint the whole column.
            shown = [x for x in col["blocks"] if not (x.get("visibility") == "mobile" and not keep_mobile)]
            bgs = {(x.get("background") or "transparent") for x in shown}
            col_bg = col.get("background") or (next(iter(bgs)) if len(bgs) == 1 and "transparent" not in bgs else None)
            for b in col["blocks"]:
                if b.get("visibility") == "mobile" and not keep_mobile:
                    dropped_mobile += 1
                    continue
                b = copy.deepcopy(b)
                b.setdefault("visibility", "all")
                own_bg = b.get("background") if b.get("background") not in (None, "", "transparent") else None
                if b["type"] in ("text", "html"):
                    live = tr.translate(b["html"])
                    b["live_html"] = live
                    if CONTROL_RE.search(live):
                        b["type"] = "html"  # control flow -> custom HTML module (same Jinja on both sides)
                        tr.note("block with Jinja control flow -> custom HTML module")
                    b["bee_html"] = live
                if b["type"] == "button":
                    b["label"] = tr.translate(b["label"])
                if "href" in b:
                    b["live_href"] = tr.translate(b["href"]) if b["href"] else ""
                for link in b.get("links", []) + b.get("icons", []):
                    link["live_href"] = tr.translate(link["href"]) if link.get("href") else ""
                if b["type"] == "image":
                    b["alt"] = tr.translate(b.get("alt", ""))
                    src = b.get("src") or ""
                    live_src = tr.translate(src) if src else ""
                    original = source_text(src)
                    if live_src != src or JINJA_OPEN.search(live_src):
                        # A template token as the image source. An image module can only hold a fixed source, and
                        # saving in the Visual Builder rebuilds the HTML from the design, which would drop the
                        # personalised one (sandbox, 2026-12-07). So the image becomes a custom-HTML module that
                        # holds the live tag on both sides.
                        b["live_src"] = live_src
                        tag = (f'<img src="{attr(live_src)}" alt="{attr(b.get("alt"))}" '
                               f'width="{re.sub(r"[^0-9]", "", b.get("width") or "") or 600}" '
                               f'style="display:block;width:100%;max-width:{b.get("width") or "600px"};height:auto;border:0;margin:0 auto">')
                        if b.get("href"):
                            tag = f'<a href="{attr(b["live_href"])}" target="_blank">{tag}</a>'
                        b["type"] = "html"
                        b["live_html"] = b["bee_html"] = f'<div style="text-align:{b.get("align", "center")}">{tag}</div>'
                        tr.note("image with a personalised source -> custom HTML module (keeps the source when saved in the Visual Builder)")
                    else:
                        b["live_src"] = b["bee_src"] = img(src)
                        if src:
                            images.append(src)
                if own_bg and not col_bg and own_bg.lower() not in (b.get("live_html") or b.get("bee_html") or "").lower():
                    tr.warnings.append(f"A {b['type']} block has background {own_bg} that couldn't be kept (other blocks in its column "
                                       "have none); add it in the Visual Builder if needed")
                mods.append(bee_module(b, ctx))
                hmods.append(html_module(b, ctx))
                block_htmls.append(hmods[-1])
                images += [i["src"] for i in b.get("icons", []) if i.get("src")]
            bee_cols.append({"grid-columns": grids[ci], "modules": mods, "style": col_style(col_bg or "transparent"), "uuid": uid()})
            html_cols.append(f'<td class="col" width="{col["pct"]:.2f}%" valign="top" style="width:{col["pct"]:.2f}%;vertical-align:top'
                             f'{";background:" + col_bg if col_bg else ""}">{"".join(hmods)}</td>')
        if not any(c["modules"] for c in bee_cols):
            continue
        name = row_label(row, len(rows_bee), mapping.get("unsubscribe_token", "{{ consent.page }}"))
        rows_bee.append({"columns": bee_cols,
                         "container": {"style": {"background-color": "transparent", "background-image": "none", "background-position": "top left", "background-repeat": "no-repeat"}},
                         "content": {"computedStyle": {"hideContentOnDesktop": False, "hideContentOnMobile": False, "rowColStackOnMobile": True,
                                                       "rowReverseColStackOnMobile": False, "verticalAlign": "top"},
                                     "style": {"background-color": row["background"], "background-image": "none", "background-position": "top left",
                                               "background-repeat": "no-repeat", "color": "#000000", "width": f"{model['width']}px"}},
                         "empty": False, "locked": False,
                         "metadata": {"_id": uid(), "name": name, "tags": [], "bee_assets_migrated": True, "initiative_id": None,
                                      "is_global_object": False, "parentInitiativeId": None},
                         "synced": False, "type": rtype, "uuid": uid()})
        rows_html.append(f'<tr><td style="background:{row["background"]}"><table role="presentation" width="100%" cellpadding="0" '
                         f'cellspacing="0" border="0"><tr>{"".join(html_cols)}</tr></table></td></tr>')

    # outer spacing of the source's content container (set by converters that read it)
    outer = model.get("outer_padding") or model["head_rules"].get("_outer", {})
    otop, obot = px(outer.get("padding-top", "0px")), px(outer.get("padding-bottom", "0px"))

    def spacer_tr(h):
        return f'<tr><td style="height:{h};line-height:{h};font-size:1px">&nbsp;</td></tr>'
    if css_px(otop) > 0:
        rows_bee.insert(0, spacer_row(otop, "Top spacing", model["width"]))
        rows_html.insert(0, spacer_tr(otop))
    if css_px(obot) > 0:
        rows_bee.append(spacer_row(obot, "Bottom spacing", model["width"]))
        rows_html.append(spacer_tr(obot))

    bee = {"page": {"body": {"container": {"style": {"background-color": model["body_background"]}},
                             "content": {"computedStyle": {"linkColor": model["link_color"], "messageBackgroundColor": "transparent",
                                                          "messageWidth": f"{model['width']}px"},
                                         "style": {"color": "#000000", "font-family": model["default_font"]}},
                             "type": "mailup-bee-page-properties", "webFonts": []},
                    "description": static_text(subject), "rows": rows_bee,
                    "template": {"name": "template-base", "type": "basic", "version": "2.0.0"}, "title": meta.get("node_name", "Email")},
           "comments": {}}
    W = model["width"]
    pre_html = f'<div style="display:none;max-height:0;overflow:hidden;mso-hide:all">{pre}</div>' if pre else ""
    wf = web_fonts(json.dumps(bee) + "".join(rows_html))
    bee["page"]["body"]["webFonts"] = wf
    links = "".join(f'<link href="{f["url"]}" rel="stylesheet" type="text/css">' for f in wf)
    email_html = ("<!DOCTYPE html><html><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">" + links +
                  f"<title>{subject}</title><style>body{{margin:0;padding:0}}table{{border-collapse:collapse}}img{{border:0;line-height:100%;outline:none;text-decoration:none}}"
                  f"p{{margin:0}}@media only screen and (max-width:{W + 20}px){{.wrap{{width:100%!important}}.col{{display:block!important;width:100%!important}}}}</style></head>"
                  f"<body style=\"margin:0;background:{model['body_background']}\">{pre_html}"
                  f"<table role=\"presentation\" width=\"100%\" cellpadding=\"0\" cellspacing=\"0\" border=\"0\" style=\"background:{model['body_background']}\"><tr><td align=\"center\">"
                  f"<table role=\"presentation\" class=\"wrap\" width=\"{W}\" cellpadding=\"0\" cellspacing=\"0\" border=\"0\" style=\"width:{W}px;max-width:{W}px\">"
                  + "".join(rows_html) + "</table></td></tr></table></body></html>")
    email_html = re.sub(r">\s+<", "><", email_html)
    email_html = re.sub(r'\sdata-mce-style="[^"]*"', "", email_html)  # BEE-only attribute
    bee_json = json.dumps(bee, separators=(",", ":"), ensure_ascii=False)

    # ---- lint
    unsub = mapping.get("unsubscribe_token", "{{ consent.page }}")
    if unsub not in email_html:
        tr.errors.append(f"No unsubscribe link ({unsub}) in the email - add one before sending")
    if missing_imgs:
        tr.warnings.append(f"{missing_imgs} image(s) had no source; a placeholder image was used - get the real images from the client")
    urls = re.findall(r'https?://[^"\')\s<>]+', email_html)
    if esp_cdn is not None:
        leftover = sorted({u for u in urls if esp_cdn.search(host_of(u))})
        if leftover:
            tr.warnings.append(f"{len(leftover)} image(s) or link(s) still on the old ESP's servers - rehost images with "
                               "import_media_file and add them to mapping.image_map")
    tracked = sorted({host_of(u) for u in re.findall(r'href="(https?://[^"]+)"', email_html) if TRACKING_HOST.search(host_of(u))})
    if tracked:
        tr.warnings.append("Links go through click-tracking hosts of the old platform (" + ", ".join(tracked[:5]) +
                           "); replace them with the real destination URLs, or they stop working when the old account closes")
    if dropped_mobile:
        tr.note(f"dropped {dropped_mobile} mobile-only duplicate block(s) (desktop version kept for all screens)")
    # browsers ignore tabs and line breaks inside a URL scheme (java&#9;script:), so they're removed before checking
    if re.search(r"""(?:href|src)\s*=\s*["']?\s*(?:javascript|vbscript|data:text/html)""",
                 re.sub(r"[\t\r\n\x00]|&#0*(?:9|10|13);|&#x0*(?:9|a|d);|&(?:Tab|NewLine);", "", email_html, flags=re.I), re.I):
        tr.errors.append("A link or image uses a javascript:, vbscript: or data:text/html URL; remove it from the export")
    if "#TODO" in email_html or 'href="#"' in email_html or 'href=""' in email_html:
        tr.warnings.append("Some links are empty ('#') because the source had none - add URLs before sending")
    allowed_addr = {a.lower() for a in mapping.get("allowed_literal_emails", [])}
    for f in personal_data(email_html + " " + subject + " " + (pre or ""), allowed_addr, mapping.get("allowed_url_params", [])):
        how = (f"; if the user confirms '{f['param']}=' is the same for every recipient (a campaign or content ID), "
               f"add \"{f['param']}\" to mapping.allowed_url_params") if f.get("param") else \
              " (or list a brand address in mapping.allowed_literal_emails)"
        tr.errors.append(f"Possible recipient data from a sent copy: {f['kind']} {f['value']}. Replace it with a "
                         f"template token in the export{how}")
    try:
        import jinja2
        env = jinja2.Environment()
        for label, piece in [("subject", subject), ("preheader", pre or "")] + [("block", m) for m in block_htmls]:
            try:
                env.parse(piece)
            except jinja2.TemplateSyntaxError as e:
                txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", piece)).strip()[:100]
                tr.errors.append(f"Jinja syntax error in a {label} ({e.message}): {txt!r} - "
                                 "a condition or loop may be split across blocks; see the SKILL.md build step")
    except ImportError:
        tr.errors.append("jinja2 isn't installed in the venv; install it to lint the template")
    # Backstop, always on: every Jinja tag in the email must have come out of the Translator. The email and every
    # text in the Visual Builder design are scanned as they are, and again with markup removed and entities decoded,
    # so a tag split by an empty element ({<span></span>{ x }}) or hidden as entities is caught before an editor
    # save could join it into a live tag.
    allowed = set(getattr(tr, "emitted", None) or ()) | set(JINJA_RE.findall(unsub))
    texts = [email_html, subject, pre or ""] + list(design_strings(bee))
    stray, open_left = set(), False
    for t in texts:
        for variant in (t, flatten_markup(t)):
            stray |= {x for x in JINJA_RE.findall(variant) if x not in allowed}
            open_left = open_left or bool(JINJA_OPEN.search(JINJA_RE.sub("", variant)))
    for t in sorted(stray)[:10]:
        tr.errors.append(f"Template tag that didn't come from a translated token: {t[:80]!r}. It may have been hidden in "
                         "the export (HTML-encoded, or split by an empty element); remove it from the export, or review "
                         "it and translate it in the mapping")
    if open_left:
        tr.errors.append("Unclosed or split template delimiter ({{, {% or {#) in the email; check the source text")
    for t in model.get("encoded_tags") or []:
        tr.errors.append(f"Template syntax hidden in the export as HTML or URL encoding: {t[:80]!r}. Remove it from "
                         "the export (or have it reviewed and replaced with a plain tag) and analyze again")
    trig = meta.get("trigger") or {"type": "now"}
    if trig["type"] != "event" and any(re.search(r"\bevent(?:_properties)?\s*[.\[|]", t) for t in JINJA_RE.findall(email_html + subject)):
        tr.errors.append("Email uses trigger-event data (event.*) but meta.trigger is 'now' - set an event trigger")
    if hasattr(tr, "lint"):
        tr.lint({"html": email_html, "subject": subject, "preheader": pre or "", "blocks": block_htmls})

    # ---- scenario payload. The frequency policy and the click and open tracking-consent fallbacks are left out, so
    # Bloomreach saves its defaults (frequency policy "Default", fallbacks off; see docs/known-tool-behaviour.md).
    # Identity transfer is set to first_click: left out, Bloomreach saves it as "disabled", so a click wouldn't
    # identify the customer (meta.transfer_user_identity overrides it).
    data = {"beefree_template": bee_json, "jinja_html": email_html, "subject": subject, "preheader": pre or None,
            "sender_name": meta["sender_name"], "sender_email": meta["sender_email"], "reply_to": None,
            "file_ids": [], "translations": {}}
    if meta.get("provider"):
        data["provider"] = meta["provider"]
    aud = meta.get("audience")
    def valid_audience(a):
        if a == "all":
            return True
        if not isinstance(a, dict) or not isinstance(a.get("segmentation_id"), str):
            return False
        seg = a.get("segment")
        return bool(SEGMENTATION_ID.fullmatch(a["segmentation_id"])) and (seg is None or (isinstance(seg, str) and seg.strip()))
    if aud is not None and not valid_audience(aud):
        tr.errors.append(f"meta.audience must be {{\"segmentation_id\": \"<24-character ID>\", \"segment\": \"<segment name>\"}} "
                         f"or exactly \"all\"; it is {json.dumps(aud, ensure_ascii=False)[:80]}. A segment or segmentation "
                         "name can't target anyone: look up the segmentation ID with search_segmentations")
        aud = {"invalid": aud}
    identity = meta.get("transfer_user_identity") or "first_click"
    email_id = 2 if isinstance(aud, dict) and aud.get("segmentation_id") else 1
    node = {"id": email_id, "type": "send-email-action", "name": meta["node_name"], "x": 300, "y": 0,
            "bee_free_html_output": "compact", "cached_email_hash": secrets.token_hex(32), "communication_type": "",
            "concurrency_limit": None, "consent_category": meta["consent_category"], "consent_category_tracking": None,
            "content_sources": [], "custom_event_properties": [], "custom_headers": None, "email_on_acid_test_id": None,
            "general_consent": False, "precedence_bulk": False, "recipient_email": None, "recipient_name": None,
            "template_id": None, "throughput_policy_id": None, "unsubscribe_list": None,
            "transfer_identity": identity != "disabled", "transfer_user_identity": identity,
            "url_params": None, "uses_2tnn": False, "design": {"type": "beefree", "data": data}}
    if trig["type"] == "event":
        tnode = {"id": 0, "type": "on-event-trigger", "x": 0, "y": 0, "delay_seconds": trig.get("delay_seconds", 30),
                 "event": {"type": trig["event"], "filter": trig.get("filter", [])}}
    else:
        tnode = {"id": 0, "type": "now-trigger", "x": 0, "y": 0}
    nodes, conns = [tnode], []
    if isinstance(aud, dict) and aud.get("segmentation_id"):
        nodes.append(audience_condition(aud, 1))
        conns.append({"source": {"node_id": 0, "connector_index": 0}, "destination": {"node_id": 1, "connector_index": 0}})
        conns.append({"source": {"node_id": 1, "connector_index": 1}, "destination": {"node_id": email_id, "connector_index": 0}})
    if not conns:
        conns.append({"source": {"node_id": 0, "connector_index": 0}, "destination": {"node_id": email_id, "connector_index": 0}})
    nodes.append(node)
    payload = {"name": meta["scenario_name"], "nodes": nodes, "connections": conns, "last_node_id": email_id}

    # ---- Visual Builder structural validation (the rules in references/bee-schema.md)
    ids = []
    for row in bee["page"]["rows"]:
        ids += [row["uuid"], row["metadata"]["_id"]]
        for col in row["columns"]:
            ids.append(col["uuid"])
            for mod in col["modules"]:
                ids.append(mod["uuid"])
                d, t = mod["descriptor"], mod["type"]
                if "mobileStyle" in d:
                    tr.errors.append("mobileStyle in module")
                if any(t.endswith(x) for x in ("heading", "spacer", "divider", "html")) and "align" in mod:
                    tr.errors.append(f"align not allowed on {t}")
                if t.endswith("-text"):
                    h = d["text"]["html"]
                    if "txtTinyMce-wrapper" not in h:
                        tr.errors.append("text module missing txtTinyMce-wrapper")
                    mc = len(re.findall(r"data-mce-style=", h))
                    if len(re.findall(r"\bstyle=", h)) - mc != mc:
                        tr.errors.append("style=/data-mce-style= mismatch in text module")
                if t.endswith("-button") and not (isinstance(d.get("href"), str) and isinstance(d["button"].get("href"), str)):
                    tr.errors.append("button href must be a plain string")
    if len(ids) != len(set(ids)):
        tr.errors.append("duplicate uuids")

    out_dir = args.out_dir
    os.makedirs(out_dir, exist_ok=True)
    write_text(os.path.join(out_dir, "bee.json"), bee_json)
    write_text(os.path.join(out_dir, "email.html"), email_html)
    payload_s = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    write_text(os.path.join(out_dir, "payload.json"), payload_s)
    errors, warnings = sorted(set(tr.errors)), sorted(set(tr.warnings))
    plan = write_plan(args, meta, payload, payload_s, images, image_map, esp_cdn, errors, trig, aud, email_html, swapped)
    write_text(os.path.join(out_dir, "plan.json"), json.dumps(plan, indent=1, ensure_ascii=False) + "\n")
    result = {"ok": not errors, "rows": len(rows_bee), "payload_chars": len(payload_s),
              "too_large_to_push": len(payload_s) > PUSH_LIMIT,
              "beefree_template_chars": len(bee_json), "jinja_html_chars": len(email_html),
              "plan": {"changes": len(plan["changes"]), "ready": sum(1 for c in plan["changes"] if c["status"] == "ready"),
                       "blocked": [c["n"] for c in plan["changes"] if c["status"] == "blocked"]},
              "personalised_sections": swapped, "changes": tr.log, "errors": errors, "warnings": warnings}
    say(json.dumps(result, indent=1, ensure_ascii=False))
    sys.exit(0 if result["ok"] else 1)


# ----------------------------------------------------------------------------------------------
# PLAN (the write plan in the repo's standard shape) and VERIFY
# ----------------------------------------------------------------------------------------------
# create_scenario takes the payload inline, so the assistant writes it out in full in one tool call. Above this many
# characters the scenario change is blocked: payloads up to about 30K were pushed intact, a 15-row newsletter was about
# 127K. Leaving jinja_html out doesn't help: create_scenario rejects an email node without it. The skill's docs defer
# to this number.
PUSH_LIMIT = 60000


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:40] or "email"


def write_plan(args, meta, payload, payload_s, images, image_map, esp_cdn, errors, trig, aud, email_html, swapped=()):
    changes, n = [], 0
    base = slug(meta.get("node_name") or meta["scenario_name"])
    seen = []
    for src in images:
        if src in seen or src in image_map or not src.startswith("http"):
            continue
        seen.append(src)
        if esp_cdn is not None and not esp_cdn.search(host_of(src)) and not getattr(args, "rehost_all", False):
            continue
        n += 1
        name = f"{base}-{len(seen)}"
        changes.append({"n": n, "status": "ready", "kind": "create", "target": f"media library image {name}",
                        "tool": "import_media_file", "payload": {"source_url": src, "name": name},
                        "before": None, "after": {"name": name, "source_url": src},
                        "undo": [], "undo_note": "Delete the image from the project's media library in the Engagement UI if it isn't wanted.",
                        "live_impact": "none", "problems": [], "warnings": []})
    problems = [f"build error: {e}" for e in errors]
    if len(payload_s) > PUSH_LIMIT:
        problems.append(f"too large to push ({len(payload_s)} characters; create_scenario takes the payload inline, and "
                        f"this skill pushes at most {PUSH_LIMIT}). Give the user email.html and bee.json instead, and say "
                        "why in the report")
    warn = []
    if images and n:
        warn.append("Rebuild after the image uploads (with their URLs in mapping.image_map) and push that payload.json")
    if trig["type"] != "event":
        if aud is None:
            problems.append("The trigger is 'now' and there's no audience. Once started, a now trigger streams every customer, "
                            "so the email would go to everyone with consent. Ask which segment to target (meta.audience), "
                            "or set meta.audience to \"all\" only if the user confirms the whole consented base")
        elif aud == "all":
            warn.append("Audience: every customer with consent for the category (confirmed by the user)")
        elif isinstance(aud, dict) and aud.get("segmentation_id") and not aud.get("segment"):
            warn.append(f"Audience: everyone in any segment of segmentation {aud['segmentation_id']} (no segment named); "
                        "say so in the step-6 plan")
        warn.append("The draft has a now trigger: starting it sends straight away to the audience")
    if payload["nodes"][-1]["transfer_user_identity"] != "disabled":
        warn.append(f"Identity transfer is set to {payload['nodes'][-1]['transfer_user_identity']} (Bloomreach saves "
                    "'disabled' when it's left out); say so in the step-6 plan")
    for sw in swapped:
        # each swap is a line of the step-6 plan, so what the user approves includes it
        if sw.get("replace_with") == "recommendations":
            warn.append(f"Personalised: {sw['heading_above'] or sw['section']} -> recommendations "
                        f"{sw['engine']} ({sw['slots']} slots); say so in the step-6 plan")
        else:
            warn.append(f"Personalised: code {sw['code']} -> voucher pool {sw['pool']} ({sw['occurrences']} place(s)); a "
                        "preview link or a test send uses a real code from the pool; say so in the step-6 plan")
    node_types = [nd["type"] for nd in payload["nodes"]]
    email = payload["nodes"][-1]
    cond = next((nd for nd in payload["nodes"] if nd["type"] == "condition"), None)
    after = {"name": payload["name"], "status": "draft", "node_types": node_types,
             "subject": email["design"]["data"]["subject"],
             "sender_email": email["design"]["data"]["sender_email"],
             "consent_category": email["consent_category"],
             "transfer_user_identity": email["transfer_user_identity"],
             "trigger": trig.get("event") if trig["type"] == "event" else "now",
             "audience": aud if aud is not None else None,
             "audience_filter": cond["customer_filter"] if cond else None,
             "design_type": "beefree", "jinja_html_sha256": html_digest(email_html),
             "personalised_sections": list(swapped)}
    n += 1
    change = {"n": n, "status": "blocked" if problems else "ready", "kind": "create",
              "target": f"draft scenario {payload['name']}", "tool": "create_scenario",
              "payload_file": os.path.join(args.out_dir, "payload.json"), "payload_sha256": sha(payload_s),
              "before": None, "after": after, "undo": [],
              "undo_note": "Nothing is sent: the scenario is saved as a draft. To remove it, archive or delete the "
                           "draft scenario in the Engagement UI.",
              "live_impact": "none", "problems": problems, "warnings": warn}
    changes.append(change)
    if problems:  # nothing for this email is uploaded until the whole plan can go ahead
        for c in changes[:-1]:
            c["status"] = "blocked"
            c["problems"] = ["The email's create_scenario change is blocked; fix that first"]
    ready_imgs = [c["n"] for c in changes if c["tool"] == "import_media_file" and c["status"] == "ready"]
    batches = ([ready_imgs] if ready_imgs else []) + ([[n]] if not problems else [])
    return {"ok": not problems, "project_id": getattr(args, "project_id", None), "project_name": getattr(args, "project_name", None),
            "changes": changes, "batches": batches}


NOT_FOUND = re.compile(r"not.?found|does not exist|doesn't exist|no such", re.I)
CONTEXT_ERROR = re.compile(r"\bproject\b|organi[sz]ation|\baccount\b|permission|\baccess\b|denied|forbidden|"
                           r"unauthori[sz]ed|\b40[13]\b|\b429\b|rate.?limit|too many", re.I)
NOT_STARTED = ("draft", "inactive")


def stop(msg):
    say(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
    sys.exit(1)


def unwrap(data):
    for key in ("result", "data"):
        if isinstance(data, dict) and isinstance(data.get(key), (dict, list)):
            data = data[key]
    return data


def tool_error(data):
    for d in (data, data.get("result") if isinstance(data, dict) else None):
        if isinstance(d, dict) and d.get("success") is False:
            return str(d.get("error") or "no error text")
    return None


def canon(obj):
    """A customer filter in a comparable form (key order and the empty defaults Bloomreach adds don't matter)."""
    return json.dumps(obj, sort_keys=True) if obj else None


def verify(args):
    """Compare saved read-backs with the plan: in_place or not_in_place per change."""
    plan = read_json(args.plan)
    by_n = {c.get("n"): c for c in plan.get("changes", []) if isinstance(c, dict)}
    results = []
    for spec in args.readback:
        n_s, _, path = spec.partition("=")
        if not n_s.isdigit() or not path:
            stop(f"--readback {spec!r}: use N=FILE, where N is the change number in the plan")
        n = int(n_s)
        ch = by_n.get(n)
        if ch is None or ch.get("status") != "ready":
            stop(f"--readback {n}: the plan has no ready change {n}")
        data = read_json(path)
        res = {"n": n, "tool": ch["tool"], "target": ch["target"]}
        err = tool_error(data)
        if err is not None:
            if CONTEXT_ERROR.search(err):
                stop(f"{path}: Loomi Connect returned an error about the project, access or rate limit ({err[:160]}). "
                     "Check the project and read it back again; don't treat it as 'not found'.")
            if not NOT_FOUND.search(err):
                stop(f"{path}: the tool returned an error ({err[:160]}). This check couldn't run.")
            res.update(state="not_in_place", note="Not found. Before creating it again, check whether an earlier call made it.")
            results.append(res)
            continue
        rec = unwrap(data)
        mism = []
        if ch["tool"] == "import_media_file":
            url = (((rec or {}).get("variants") or {}).get("original") or {}).get("url") if isinstance(rec, dict) else None
            if not url:
                mism.append({"field": "variants.original.url", "planned": "an uploaded image", "found": None})
            else:
                res["url"] = url
        else:
            if not isinstance(rec, dict) or not isinstance(rec.get("nodes"), list):
                stop(f"{path}: expected one search_scenarios scenario_id detail (include_node_designs=true)")
            want = ch.get("after") or {}
            nodes = [x for x in rec["nodes"] if isinstance(x, dict)]
            email = next((x for x in nodes if x.get("type") == "send-email-action"), {})
            design = email.get("design") if isinstance(email.get("design"), dict) else {}
            d = design.get("data") if isinstance(design.get("data"), dict) else {}
            have = {"name": str(rec.get("name") or "").strip(), "node_types": [x.get("type") for x in nodes],
                    "subject": d.get("subject"), "sender_email": d.get("sender_email"),
                    "consent_category": email.get("consent_category"), "design_type": design.get("type")}
            for k in ("name", "subject", "sender_email", "consent_category", "design_type"):
                if want.get(k) is not None and want.get(k) != have[k]:
                    mism.append({"field": k, "planned": want.get(k), "found": have[k]})
            if sorted(want.get("node_types") or []) != sorted(t for t in have["node_types"] if t):
                mism.append({"field": "node_types", "planned": want.get("node_types"), "found": have["node_types"]})
            if not d.get("beefree_template") or not d.get("jinja_html"):
                mism.append({"field": "design", "planned": "beefree_template and jinja_html", "found": "empty"})
            elif want.get("jinja_html_sha256") and html_digest(d["jinja_html"]) != want["jinja_html_sha256"]:
                mism.append({"field": "jinja_html", "planned": f"sha256 {want['jinja_html_sha256'][:12]}...",
                             "found": f"sha256 {html_digest(d['jinja_html'])[:12]}... (a different email)"})
            if want.get("transfer_user_identity") and email.get("transfer_user_identity") != want["transfer_user_identity"]:
                mism.append({"field": "transfer_user_identity", "planned": want["transfer_user_identity"],
                             "found": email.get("transfer_user_identity")})
            if want.get("audience_filter"):
                cond = next((x for x in nodes if x.get("type") == "condition"), {})
                if canon(cond.get("customer_filter")) != canon(want["audience_filter"]):
                    mism.append({"field": "audience condition", "planned": want["audience_filter"],
                                 "found": cond.get("customer_filter")})
            res["scenario_id"] = str(rec.get("_id") or rec.get("id") or "")
            res["saved_settings"] = {"frequency_policy": email.get("frequency_policy"),
                                     "transfer_user_identity": email.get("transfer_user_identity")}
            status = str(rec.get("status") or "").lower()
            if status and status not in NOT_STARTED:
                res["alert"] = (f"The scenario's status is {rec.get('status')!r}, not draft. Tell the user at once; this skill "
                                "never starts scenarios.")
                mism.append({"field": "status", "planned": "draft", "found": rec.get("status")})
        res["state"] = "not_in_place" if mism else "in_place"
        if mism:
            res["mismatches"] = mism
        results.append(res)
    done = {r["n"] for r in results}
    out = {"ok": True, "results": results,
           "not_checked": sorted(n for n, c in by_n.items() if c.get("status") == "ready" and n not in done),
           "next": "Show the user saved_settings: the frequency policy is what Bloomreach saves when it's left out "
                   "('Default'); identity transfer is set by this skill (first_click unless meta.json says otherwise). "
                   "Ask them to open the email once in the Visual Builder and save it."}
    s = json.dumps(out, indent=1, ensure_ascii=False)
    if args.out:
        write_text(args.out, s + "\n")
    say(s)


# ----------------------------------------------------------------------------------------------
# RENDER-CHECK
# ----------------------------------------------------------------------------------------------
def render_check(args):
    """Render email.html with Jinja's sandbox against real project data. Customer values are masked in the preview."""
    import jinja2
    import jinja2.sandbox
    BeautifulSoup, _, _ = need_bs4()
    ctxd = read_json(args.context)
    undefined = []

    class Rec(jinja2.ChainableUndefined):
        def __str__(self):
            undefined.append(self._undefined_name)
            return ""

    class Catalog:
        def __init__(self, items):
            self.items = items

        def item_by_id(self, i):
            return self.items.get(str(i))

    class Pool:
        def __init__(self, n):
            self.n = n

        def assign_available(self, cached=True):
            return f"TEST-{self.n.upper()[:6]}-CODE"

    class Pools(dict):
        def __missing__(self, k):
            return Pool(k)
    cats = {k: Catalog(v) for k, v in ctxd.get("catalogs", {}).items()}
    recs_items = list(next(iter(ctxd.get("catalogs", {}).values()), {}).values())
    env = jinja2.sandbox.SandboxedEnvironment(undefined=Rec)  # the template comes from a client's export

    def from_timestamp(ts, fmt=None):
        dt = datetime.datetime.fromtimestamp(float(ts), datetime.timezone.utc)
        return dt.strftime(fmt) if fmt else dt
    env.filters["from_timestamp"] = from_timestamp

    def recommendations(engine, size=None, fill_with_random=False, **_):
        """Items from the first catalog in ctx.json. Like the real function, fill_with_random tops the list up to size."""
        n = int(size or 4)
        if not recs_items:
            undefined.append("recommendations (add a catalog with a few items to ctx.json)")
            return [{"title": "", "image": "", "url": "", "price": 0}] * n
        items = recs_items[:n]
        while fill_with_random and recs_items and len(items) < n:
            items.append(recs_items[len(items) % len(recs_items)])
        return items
    try:
        with open(args.html, encoding="utf-8") as fh:
            html = fh.read()
    except OSError as e:
        stop(f"{args.html}: can't read it ({e})")
    now = time.time()

    def render(customer, event, aggregates):
        return env.from_string(html).render(customer=customer, event=event, catalogs=cats,
                                            aggregates=aggregates, vouchers=Pools(),
                                            project_variables=ctxd.get("project_variables", {}),
                                            consent={"page": "https://consent.example/page"},
                                            email={"view": "https://view.example", "unsubscribe": "https://unsub.example"},
                                            recommendations=recommendations,
                                            sent_timestamp=now,
                                            brand_name=ctxd.get("project_variables", {}).get("company_name", ""))
    try:
        out = render(ctxd.get("customer", {}), ctxd.get("event", {}), ctxd.get("aggregates", {}))
    except jinja2.TemplateError as e:  # includes SecurityError
        stop(f"{type(e).__name__}: {e}")

    def stand_in(o):
        """The same data with every letter and digit changed (lengths, punctuation and types kept)."""
        if isinstance(o, dict):
            return {k: stand_in(v) for k, v in o.items()}
        if isinstance(o, list):
            return [stand_in(v) for v in o]
        if isinstance(o, bool) or o is None:
            return o
        if isinstance(o, int):
            return o + 7919
        if isinstance(o, float):
            return o + 79.19
        if isinstance(o, str):
            return re.sub(r"\d", lambda m: str((int(m.group(0)) + 3) % 10),
                          re.sub(r"[A-Za-z]", lambda m: "q" if m.group(0) != "q" else "z", o))
        return o
    try:
        other = render(stand_in(ctxd.get("customer", {})), stand_in(ctxd.get("event", {})), stand_in(ctxd.get("aggregates", {})))
    except Exception:
        other = None  # a template that only works with the real values: the value-based masking below still applies
    if args.out:
        write_text(args.out, out)
    text = BeautifulSoup(out, "html.parser").get_text(" ", strip=True)
    if other is not None:
        # Whatever changes when the customer's, the event's and the aggregates' values change came from them, however
        # the template transformed them (arithmetic, a slice, reverse, join): mask those words.
        import difflib
        # words written in the template itself (the copy of an {% if %} branch that showed) stay readable
        literal = set(re.sub(r"\{[{%#].*?[}%#]\}", " ", BeautifulSoup(html, "html.parser").get_text(" ")).split())
        mine = text.split(" ")
        theirs = BeautifulSoup(other, "html.parser").get_text(" ", strip=True).split(" ")
        for tag, i1, i2, _, _ in difflib.SequenceMatcher(None, mine, theirs, autojunk=False).get_opcodes():
            if tag != "equal":
                for i in range(i1, i2):
                    if mine[i] in literal:
                        continue
                    mine[i] = re.sub(r"[^\W_]+(?:[@._+-][^\W_]+)*", "***", mine[i])  # no first letter: it may be all there is
        text = " ".join(mine)
    # The preview is shown to the user: mask every value from the customer, the event and the aggregates (numbers
    # too), nested values and list items included, whatever their case (a filter such as upper changes it), each word
    # of a multi-word value on its own, and each part of an email address.
    vals = set(design_strings([ctxd.get("customer"), ctxd.get("event"), ctxd.get("aggregates")]))

    def nums(o):
        if isinstance(o, dict):
            for x in o.values():
                yield from nums(x)
        elif isinstance(o, list):
            for x in o:
                yield from nums(x)
        elif isinstance(o, (int, float)) and not isinstance(o, bool):
            yield str(o)
    vals |= set(nums([ctxd.get("customer"), ctxd.get("event"), ctxd.get("aggregates")]))
    # each word of a value, and each part of an address or handle (a template can print email.split('@')[0])
    vals |= {w for v in list(vals) for w in re.split(r"[\s,;/|@]+", v)}
    vals |= {w for v in list(vals) if "@" in v or "." in v for w in re.split(r"[@._+-]+", v) if len(w) >= 3}
    for v in sorted((v for v in vals if len(v) > 1), key=len, reverse=True):
        text = re.sub(re.escape(v), lambda mo: mask(mo.group(0)), text, flags=re.I)
    say(json.dumps({"ok": True, "undefined_references": sorted(set(undefined)),
                      "visible_text_preview": text[:600],
                      "leftover_tags": re.findall(r"\{[{%].*?[}%]\}", out)[:10]}, indent=1, ensure_ascii=False))


# ----------------------------------------------------------------------------------------------
# shared command-line options
# ----------------------------------------------------------------------------------------------
def add_shared_commands(sub):
    """setup, build, render-check and verify parsers. Returns (build, render_check, verify) parsers."""
    s = sub.add_parser("setup", help="create a venv in your working folder and print the pip command")
    s.add_argument("--venv", required=True, help="path of the venv to create (in your working folder)")
    b = sub.add_parser("build", help="translate the model and write bee.json, email.html, payload.json and plan.json")
    b.add_argument("--model", required=True, help="model.json written by analyze")
    b.add_argument("--mapping", required=True, help="mapping.json confirmed with the user")
    b.add_argument("--meta", required=True, help="meta.json: scenario and node names, subject, sender, consent, trigger, audience")
    b.add_argument("--out-dir", required=True, help="folder for the outputs (in your working folder)")
    b.add_argument("--project-id", required=True, help="the target project's ID, recorded in plan.json")
    b.add_argument("--project-name", required=True, help="the target project's name, recorded in plan.json")
    b.add_argument("--rehost-all", action="store_true", help="plan an upload for every image, not only the old ESP's hosting")
    r = sub.add_parser("render-check", help="render email.html with real project data (sandboxed)")
    r.add_argument("--html", required=True, help="email.html written by build")
    r.add_argument("--context", required=True, help="ctx.json: customer, event, catalogs, aggregates, project_variables")
    r.add_argument("--out", help="where to write the rendered HTML (in your working folder)")
    v = sub.add_parser("verify", help="check saved read-backs against plan.json")
    v.add_argument("--plan", required=True, help="plan.json written by build")
    v.add_argument("--readback", action="append", required=True, metavar="N=FILE",
                   help="change number and its saved read-back: the import_media_file result, or the search_scenarios "
                        "scenario_id detail with include_node_designs=true")
    v.add_argument("--out", help="where to write the result (in your working folder)")
    for p in (b, r, v):
        p.add_argument("--venv", help="venv created by setup; the script re-runs itself with its Python")
    return b, r, v
