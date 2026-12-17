#!/usr/bin/env python3
"""Any ESP's HTML email export -> Bloomreach Engagement (BEE template + jinja_html + scenario payload + write plan).

Works on any table- or div-based HTML email. Detects which ESP the export came from (Mailchimp, Salesforce
Marketing Cloud, HubSpot, Braze, Iterable, ActiveCampaign, Klaviyo, other Jinja/Liquid, or plain HTML), lists every
merge tag and template block it holds, and translates the common ones (name, email, unsubscribe, view in browser,
company name and address, year) by itself. Everything else is translated through mapping.json, so a token the
script doesn't know is never guessed. To support another ESP, add it to ESP_SIGNALS, token_re() and Translator.

Subcommands
  setup    --venv DIR
      Create a virtual environment at DIR (standard library only, no network) and print the pip command that
      installs beautifulsoup4 and jinja2 into it.
  analyze  <export.html> --out-dir DIR [--esp NAME]
      Parse the export into DIR/model.json and print a migration report (JSON): the ESP it looks like, every
      distinct template token (with the automatic translation, if any), images and their hosts, click tracking,
      recipient data left by a sent copy, dead links, placeholder copy, hard-coded discount codes.
  build    --model DIR/model.json --mapping mapping.json --meta meta.json --out-dir DIR --project-id ID --project-name NAME
      Translate every token to Bloomreach Jinja (mapping.tokens first, then the built-in rules), then write
      DIR/bee.json, DIR/email.html, DIR/payload.json (create_scenario payload) and DIR/plan.json (the write plan),
      and print a change log + lint result. Exit code 1 if lint finds blocking errors.
  render-check --html DIR/email.html --context ctx.json [--out FILE]
      Render jinja_html locally (sandboxed) against real project data; customer values are masked in the preview.
  verify   --plan DIR/plan.json --readback N=FILE [...] [--out FILE]
      Compare saved read-backs (import_media_file results, search_scenarios detail) with the plan.

Every subcommand except setup takes --venv DIR and re-runs itself with that environment's Python, so
beautifulsoup4 and jinja2 never need installing into the system Python. The shared back end is bee_emit.py.
"""
import argparse
import html as htmllib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # bee_emit.py sits next to this script
import bee_emit  # noqa: E402  (shared with convert-klaviyo-email-to-bloomreach; keep the copies identical)
from bee_emit import JINJA_RE, add_px, css_px, padding_of, parse_style, style_str  # noqa: E402

if __name__ == "__main__":
    bee_emit.bootstrap_venv(sys.argv, __file__)

try:
    from bs4 import BeautifulSoup, NavigableString, Comment
except ImportError:
    if "-h" in sys.argv or "--help" in sys.argv or __name__ != "__main__":  # help (and importing for tests) needs no packages
        BeautifulSoup = NavigableString = Comment = None
    else:
        sys.exit(json.dumps({"ok": False, "error": "beautifulsoup4 isn't installed: run setup --venv <work>/.venv, install with its pip, then pass --venv"}))


# ----------------------------------------------------------------------------------------------
# ESP detection and template tokens
# ----------------------------------------------------------------------------------------------
ESPS = ("mailchimp", "sfmc", "hubspot", "braze", "iterable", "activecampaign", "klaviyo")

ESP_SIGNALS = {
    "mailchimp": [r"\*\|[A-Z0-9_]+(?::[^|]*)?\|\*", r"\bmc:(?:edit|repeatable|hideable)\b", r"\bmcn[A-Z]\w+",
                  r"list-manage\.com", r"mcusercontent\.com", r"gallery\.mailchimp\.com"],
    "sfmc": [r"%%\[", r"%%=", r"%%[A-Za-z_][\w-]*%%", r"exacttarget\.com|exct\.net|sfmc-content\.com"],
    "hubspot": [r"\{\{\s*contact\.", r"\bunsubscribe_link(?:_all)?\b", r"\bsite_settings\.",
                r"hubspotusercontent|hubspot\.net|hs-sites\.com", r"\{%\s*(?:module|dnd_area|dnd_section|widget_block)\b"],
    "braze": [r"\$\{[A-Za-z_][\w]*\}", r"custom_attribute\.\$\{", r"braze-images\.com|appboy-images\.com|braze\.com",
              r"\{%\s*(?:connected_content|abort_message|catalog_items)\b"],
    "iterable": [r"\{\{[#/](?:if|each|unless|with)\b", r"\bdefaultIfEmpty\b",
                 r"\{\{\s*(?:unsubscribeUrl|unsubscribeMessageTypeUrl|hostedUnsubscribeUrl|viewInBrowserUrl)\s*\}\}",
                 r"iterable\.com"],
    "activecampaign": [r"%(?:FIRSTNAME|LASTNAME|FULLNAME|EMAIL|PHONE|UNSUBSCRIBELINK|UPDATELINK|WEBCOPY|SENDER-INFO[\w-]*)%",
                       r"activehosted\.com|activecampaign\.com"],
    "klaviyo": [r"\bkl-(?:row|column|text|image|button)\b", r"\{%\s*(?:unsubscribe|web_view|coupon_code|catalog)\b",
                r"\{\{\s*person\.", r"klaviyo\.com|d3k81ch9hvuctc\.cloudfront\.net"],
}

# Image hosts that belong to an ESP and usually stop serving once the account closes. Matched against the
# hostname only, so a client's own URL that merely mentions an ESP isn't flagged.
ESP_CDN = re.compile(r"(?:^|\.)(?:mcusercontent\.com|mailchimp\.com|list-manage\.com|sfmc-content\.com|exacttarget\.com|"
                     r"exct\.net|hubspotusercontent[\w-]*\.(?:com|net)|hubspot\.net|hs-sites\.com|braze-images\.com|"
                     r"appboy-images\.com|iterable\.com|activehosted\.com|klaviyo\.com|d3k81ch9hvuctc\.cloudfront\.net)$", re.I)

def token_re(esp):
    parts = [r"%%\[.*?\]%%", r"%%=.*?=%%", r"%%[A-Za-z_][\w-]*%%",          # SFMC AMPscript / personalization strings
             r"\*\|[^|*]{1,120}\|\*",                                       # Mailchimp merge tags
             r"\{\{\{.*?\}\}\}",                                             # Handlebars triple-stache
             r"\{\{[^{}]*\$\{[^{}]*\}[^{}]*\}\}",                            # Braze {{${first_name}}}
             r"\{\{.*?\}\}", r"\{%.*?%\}", r"\{#.*?#\}",                     # Jinja / Liquid / HubL / Handlebars
             r"\[\[.*?\]\]"]                                                  # Iterable data feeds [[field]]
    if esp == "activecampaign":
        parts.append(r"%[A-Z][A-Z0-9_-]{2,40}%")                             # ActiveCampaign %FIRSTNAME%
    return re.compile("|".join(parts), re.S)

# A placeholder that survives HTML parsing unchanged; it stands for model["tokens"][n].
PH = "⟦T%d⟧"
PH_RE = re.compile("⟦T(\\d+)⟧")

def detect_esp(raw):
    signals = {e: sum(len(re.findall(p, raw, re.I)) for p in pats)
               for e, pats in ESP_SIGNALS.items()}
    signals = {e: n for e, n in signals.items() if n}
    if signals:
        return max(signals, key=signals.get), signals
    if re.search(r"\{\{|\{%", raw):
        return "jinja-like", signals
    return "plain", signals

def tokenize(text, esp, tokens, index):
    """Swap every template token for a placeholder; tokens/index collect the distinct sources."""
    def sub(mo):
        src = mo.group(0)
        if src not in index:
            index[src] = len(tokens); tokens.append(src)
        return PH % index[src]
    return token_re(esp).sub(sub, text)

def restore(text, tokens):
    return PH_RE.sub(lambda mo: tokens[int(mo.group(1))], text or "")

CONTROL_SRC = re.compile(r"^(?:\{%\s*(?:if|elif|elsif|else|endif|for|endfor|unless|endunless|case|when|endcase)\b|"
                         r"\{\{[#/^]|\{\{\s*else\s*\}\}|\*\|(?:IF|IFNOT|ELSEIF|ELSE|END):|%%\[)", re.I)

# ----------------------------------------------------------------------------------------------
# ANALYZE: HTML export -> block model
# ----------------------------------------------------------------------------------------------
SKIP_TAGS = {"style", "script", "head", "title", "meta", "link", "xml", "o:officedocumentsettings"}
INLINE = {"a", "span", "strong", "b", "em", "i", "u", "br", "font", "sup", "sub", "small", "s", "strike", "abbr",
          "code", "mark", "big", "wbr", "label"}
SECTION_TAGS = {"table", "tbody", "tr", "td", "th", "div", "section", "center", "article", "header", "footer"}
TEXT_BLOCK = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "blockquote", "pre"}
TYPO_INH = ("font-family", "font-size", "font-weight", "font-style", "color", "letter-spacing", "text-transform",
            "line-height", "text-align")

def inline_css(soup):
    """Copy <head> CSS rules onto the elements they match, because the Visual Builder drops <head> CSS. The rules
    that apply on a desktop screen are cascaded like a browser does (bee_emit.cascade): specificity, then source
    order, the inline style over normal rules, and !important rule declarations over the inline style. So
    .x{display:none!important} hides an element with an inline display:block, as it does in a mail client."""
    n = 0
    for el, st in bee_emit.cascade(soup, SKIP_TAGS).values():
        el["style"] = style_str(st)
        n += 1
    return n

def head_rules(soup):
    """Simple element rules (h1-h6, p, a) from <style> blocks, ignoring media queries."""
    css = " ".join(s.get_text() for s in soup.find_all("style"))
    css = re.sub(r"@media[^{]*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}", "", css)
    rules = {}
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        for s in sel.split(","):
            s = s.strip()
            if re.fullmatch(r"h[1-6]|p", s):
                rules.setdefault(s, {}).update(parse_style(body.replace("!important", "")))
            if s in ("a", "a:link", "a:not([name])"):
                rules.setdefault("a", {}).update(parse_style(body.replace("!important", "")))
    return rules

is_hidden = bee_emit.is_hidden  # shared with the Klaviyo converter

def kids(el):
    out = []
    for c in el.children:
        if isinstance(c, Comment):
            continue
        if isinstance(c, NavigableString):
            if c.strip():
                out.append(c)
            continue
        if c.name in SKIP_TAGS or ":" in (c.name or ""):
            continue
        out.append(c)
    return out

def bg_of(el):
    if isinstance(el, NavigableString):
        return None
    st = parse_style(el.get("style"))
    v = el.get("bgcolor") or st.get("background-color") or st.get("background")
    if not v:
        return None
    mo = re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)|\b(?:white|black|transparent)\b", v)
    return mo.group(0) if mo else None

def num(v):
    mo = re.match(r"\s*(\d+(?:\.\d+)?)", str(v or ""))
    return float(mo.group(1)) if mo else None

def is_pixel(img):
    w, h = num(img.get("width")), num(img.get("height"))
    st = parse_style(img.get("style"))
    w = w if w is not None else num(st.get("width"))
    h = h if h is not None else num(st.get("height"))
    return (w is not None and w <= 3) or (h is not None and h <= 3)

def real_imgs(el):
    if getattr(el, "name", None) == "img":
        return [] if is_pixel(el) else [el]
    return [i for i in el.find_all("img") if not is_pixel(i) and not any(is_hidden(a) for a in [i] + list(i.parents)[:6])]

def text_of(el):
    return (el if isinstance(el, NavigableString) else el.get_text(" ", strip=True)).strip()

def has_content(el):
    if isinstance(el, NavigableString):
        return bool(el.strip())
    if is_hidden(el):
        return False
    return bool(text_of(el) or real_imgs(el) or el.find("hr") or el.name == "hr")

def inherited(el):
    """Typography an element inherits from itself and its ancestors (nearest wins)."""
    out, crossed = {}, False
    for a in [el] + list(el.parents):
        if getattr(a, "name", None) in (None, "[document]"):
            break
        st = parse_style(a.get("style"))
        for k in TYPO_INH:
            if k in st and k not in out:
                out[k] = st[k].replace("!important", "").strip()
        # align="..." and <center> position the table below them, not the text inside a nested table
        if not crossed and "text-align" not in out and a.get("align") and a.name in ("td", "th", "div", "p"):
            out["text-align"] = a.get("align").lower()
        if not crossed and a.name == "center" and "text-align" not in out:
            out["text-align"] = "center"
        if a.name == "table":
            crossed = True
    return out

def cell_pad(el):
    """An element's padding: its style, else the table's cellpadding for a cell."""
    st = parse_style(el.get("style"))
    if el.name in ("td", "th") and not any(k.startswith("padding") for k in st):
        t = el.find_parent("table")
        if t is not None and num(t.get("cellpadding")):
            cp = f"{int(num(t.get('cellpadding')))}px"
            return {"top": cp, "right": cp, "bottom": cp, "left": cp}
    return padding_of(st)

def inner_pad(inner, el):
    """Padding of the cells strictly between an inner element (img, button cell) and el."""
    pad = dict(ZERO)
    for t in inner.parents:
        if t is el or t is None or t.name == "[document]":
            break
        if t.name in ("td", "th", "div"):
            pad = add_pad(pad, cell_pad(t))
    return pad

def chain_style(el, stop):
    """Padding and background of an element plus the ancestors it is the only content of, up to but not
    including stop (the caller adds stop's own padding with apply_pad)."""
    if el is stop:
        return dict(ZERO), None
    pad = cell_pad(el)
    bg = bg_of(el)
    cur = el
    while cur.parent is not None and cur is not stop and cur.parent is not stop:
        par = cur.parent
        if len([k for k in kids(par) if has_content(k)]) != 1 or par.name in ("body", "[document]"):
            break
        if par.name in ("td", "th", "div"):
            pp = cell_pad(par)
            pad = {k: add_px(pad[k], pp[k]) for k in pad}
        bg = bg or bg_of(par)
        cur = par
    return pad, bg

def align_of(el, cross=0):
    """Horizontal alignment of an image or button: from its own cell, not from cells above a nested table.
    cross = how many fitted (not full-width) tables to look through, e.g. a button's own table."""
    for a in [el] + list(el.parents)[:8]:
        if getattr(a, "name", None) is None:
            break
        if a.get("align") and a.name in ("td", "th", "div", "p"):
            return a.get("align").lower()
        st = parse_style(a.get("style"))
        if st.get("text-align"):
            return st["text-align"].lower()
        if (st.get("margin-left") == "auto" and st.get("margin-right") == "auto") or a.name == "center":
            return "center"
        if a.name == "table":
            if a.get("align") in ("center", "right"):
                return a.get("align")
            wide = str(a.get("width", "")).strip() == "100%" or "width:100%" in (a.get("style") or "").replace(" ", "")
            if cross and not wide:
                cross -= 1
                continue
            break
    return "left"

def img_width(img, col_px):
    w = img.get("width")
    st = parse_style(img.get("style"))
    if w and "%" not in str(w) and num(w):
        return f"{int(num(w))}px"
    for k in ("width", "max-width"):
        if st.get(k) and "%" not in st[k] and num(st[k]):
            return f"{int(num(st[k]))}px"
    return f"{int(col_px)}px"

SOCIAL = ("facebook", "instagram", "twitter", "x.com", "linkedin", "youtube", "tiktok", "pinterest", "snapchat", "threads")

def social_name(img, href):
    alt = (img.get("alt") or img.get("title") or "").strip()
    if alt:
        return alt.title()
    for s in SOCIAL:
        if s in (href or "").lower() or s in (img.get("src") or "").lower():
            return "X" if s == "x.com" else s.title()
    return "Link"

def is_button(el):
    """A short single link styled as a button (background on the link or its cell). Returns (a, bg_holder) or None."""
    if real_imgs(el):
        return None
    links = [el] if el.name == "a" else el.find_all("a")
    if len(links) != 1:
        return None
    a = links[0]
    label = text_of(a)
    if not label or len(label) > 50 or text_of(el) != label:
        return None
    if el.name != "a" and len(el.find_all(["td", "th"])) > 4:
        return None
    ast = parse_style(a.get("style"))
    if ast.get("background-color") or ast.get("background"):
        return a, a
    for depth, t in enumerate([a] + list(a.parents)):  # a background close around the link, inside el
        if depth > 4:
            break
        wide = str(t.get("width", "")).strip() == "100%" or re.search(r"(?<![-\w])width:\s*100%", t.get("style") or "")
        if bg_of(t) and not wide:
            return a, t
        if t is el:
            break
    if ast.get("border") and ast.get("padding"):
        return a, a
    return None

def button_align(a, el):
    """A button's position: set by the cell around its innermost table (or around the link if it has none)."""
    t = a.find_parent("table")
    if t is not None and (t is el or el in t.parents):
        if t.get("align") in ("center", "right", "left"):
            return t.get("align")
        return align_of(t.parent) if t.parent is not None else "left"
    return align_of(a.parent)

def button_block(el, a, holder):
    ast, hst = parse_style(a.get("style")), parse_style(holder.get("style"))
    return {"type": "button", "label": text_of(a),
            "href": a.get("href", ""), "align": button_align(a, el),
            "bg": bg_of(holder) or "#000000",
            "color": ast.get("color") or hst.get("color") or "#ffffff",
            "font_family": ast.get("font-family") or hst.get("font-family") or inherited(a).get("font-family") or "Arial, sans-serif",
            "font_size": ast.get("font-size") or hst.get("font-size") or "16px",
            "font_weight": ast.get("font-weight") or hst.get("font-weight") or "400",
            "radius": ast.get("border-radius") or hst.get("border-radius") or "0px",
            "inner_padding": padding_of(ast) if any(k.startswith("padding") for k in ast)
            else (padding_of(hst) if any(k.startswith("padding") for k in hst) else {"top": "12px", "right": "24px", "bottom": "12px", "left": "24px"}),
            "letter_spacing": ast.get("letter-spacing", "0px"),
            "border_bottom": ast.get("border-bottom") or hst.get("border-bottom")}

ZERO = {"top": "0px", "right": "0px", "bottom": "0px", "left": "0px"}

def add_pad(a, b):
    return {k: add_px(a[k], b[k]) for k in ZERO}

def apply_pad(blocks, pad):
    """Add a container's padding to its blocks: sides to all, top to the first, bottom to the last.
    Spacers take no side padding."""
    if not blocks or all(css_px(v) == 0 for v in pad.values()):
        return blocks
    for i, b in enumerate(blocks):
        p = dict(b["padding"])
        p["left"], p["right"] = add_px(p["left"], pad["left"]), add_px(p["right"], pad["right"])
        if i == 0: p["top"] = add_px(p["top"], pad["top"])
        if i == len(blocks) - 1: p["bottom"] = add_px(p["bottom"], pad["bottom"])
        if b["type"] == "spacer":
            b["height"] = add_px(b["height"], add_px(p["top"], p["bottom"]) if len(blocks) == 1 else "0px")
            p = dict(ZERO)
        b["padding"] = p
    return blocks

class Parser:
    def __init__(self, width, warnings):
        self.W, self.warnings = width, warnings
        self.section = 0

    def block(self, el, stop, col_px, **kw):
        pad, bg = chain_style(el, stop) if not isinstance(el, NavigableString) else ({"top": "0px", "right": "0px", "bottom": "0px", "left": "0px"}, None)
        return {"visibility": "all", "padding": pad, "background": bg, **kw}

    def classify(self, el, stop, col_px):
        """List of blocks for el, or None to look inside it."""
        if isinstance(el, NavigableString):
            return [self.block(el, stop, col_px, type="text", wrapper_style=inherited(el.parent), html=str(el).strip())]
        if is_hidden(el):
            return []
        imgs = real_imgs(el)
        txt = text_of(el)
        if el.name == "hr" or (not txt and not imgs and re.search(r"border-(?:top|bottom)\s*:\s*\d", el.get("style") or "")
                               and not el.find("table")):
            st = parse_style(el.get("style"))
            border = st.get("border-top") or st.get("border-bottom") or "1px solid #BBBBBB"
            if el.name == "hr" and not (st.get("border-top") or st.get("border-bottom")):
                border = f"1px solid {st.get('border-color') or st.get('color') or el.get('color') or '#BBBBBB'}"
            return [self.block(el, stop, col_px, type="divider", border=border, width=st.get("width", "100%"))]
        if not txt and not imgs and el.find("hr"):
            hr = el.find("hr")
            st = parse_style(hr.get("style"))
            border = st.get("border-top") or st.get("border-bottom") or f"1px solid {st.get('border-color') or hr.get('color') or '#BBBBBB'}"
            b = self.block(el, stop, col_px, type="divider", border=border, width=st.get("width", "100%"))
            b["padding"] = add_pad(b["padding"], inner_pad(hr, el))
            return [b]
        if not txt and not imgs:
            h = num(el.get("height")) or num(parse_style(el.get("style")).get("height")) or num(parse_style(el.get("style")).get("line-height"))
            if h and h >= 4 and el.name in ("td", "th", "div", "p", "tr", "table"):
                return [{"visibility": "all", "padding": {"top": "0px", "right": "0px", "bottom": "0px", "left": "0px"},
                         "background": bg_of(el), "type": "spacer", "height": f"{int(h)}px"}]
            return []
        btn = is_button(el)
        if btn:
            b = self.block(el, stop, col_px, **button_block(el, *btn))
            if btn[1] is not el:
                b["padding"] = add_pad(b["padding"], inner_pad(btn[1], el))
            return [b]
        if len(imgs) >= 2 and len(txt) <= 40:
            small = [i for i in imgs if (num(i.get("width")) or num(parse_style(i.get("style")).get("width")) or 99) <= 64]
            if len(small) == len(imgs) and all(i.find_parent("a") for i in imgs) and not el.find(["h1", "h2", "h3"]):
                icons = []
                for i in imgs:
                    href = i.find_parent("a").get("href", "")
                    name = social_name(i, href)
                    if not href:
                        self.warnings.append(f"Social icon '{name}' has no link in the source")
                    icons.append({"name": name, "href": href, "src": i.get("src", ""), "width": img_width(i, 32)})
                b = self.block(el, stop, col_px, type="social", icons=icons)
                b["padding"] = add_pad(b["padding"], inner_pad(imgs[0].find_parent("a"), el))
                return [b]
        if len(imgs) == 1 and not txt:
            img = imgs[0]
            a = img.find_parent("a")
            src = img.get("src", "")
            if not src:
                self.warnings.append("Image with no source in the export (unfinished template)")
            b = self.block(el, stop, col_px, type="image", src=src, alt=(img.get("alt") or "").strip(),
                           href=a.get("href", "") if a is not None else "", width=img_width(img, col_px),
                           align=align_of(img.parent if img.parent is not None else img))
            if img is not el:
                b["padding"] = add_pad(b["padding"], inner_pad(img, el))
            return [b]
        if el.name in ("div", "td", "th", "center", "section"):
            only = [k for k in kids(el) if has_content(k)]
            if len(only) == 1 and not isinstance(only[0], NavigableString) and only[0].name in ("div", "td", "th", "table", "center", "section"):
                return None  # a wrapper: look inside, so its padding is counted and the text keeps no wrapper divs
        if not imgs and not el.find(["table", "img"]):
            if el.name in TEXT_BLOCK or el.name in INLINE:
                html = str(el)
                wst = inherited(el.parent) if el.parent is not None else {}
            else:
                html = el.decode_contents()
                wst = inherited(el)
            if el.name not in TEXT_BLOCK and el.name not in INLINE and el.name not in ("td", "th", "div", "center", "span", "font"):
                return None
            return [self.block(el, stop, col_px, type="text", wrapper_style=wst, html=html.strip())]
        return None

    def flat(self, el, stop, col_px):
        """All blocks inside a column, in reading order (nested layout is stacked)."""
        got = self.classify(el, stop, col_px)
        if got is not None:
            return got
        out, buf = [], []
        link = el if el.name == "a" and el.get("href") else None
        def flush():
            if buf and any(text_of(b) for b in buf):
                html = "".join(str(b) for b in buf).strip()
                if link is not None:  # text inside the same <a> as an image (a product card): keep its link
                    html = f'<a href="{attr_escape(link.get("href"))}" style="{attr_escape(link.get("style"))}">{html}</a>'
                out.append({"visibility": "all", "padding": {"top": "0px", "right": "0px", "bottom": "0px", "left": "0px"},
                            "background": None, "type": "text", "wrapper_style": inherited(el), "html": f"<p>{html}</p>"})
            buf.clear()
        for ch in kids(el):
            if isinstance(ch, NavigableString) or (ch.name in INLINE and not real_imgs(ch) and not is_button(ch)):
                buf.append(ch); continue
            flush()
            out += self.flat(ch, stop, col_px)
        flush()
        if el is not stop and el.name in ("td", "th", "div") and len(out) >= 2:
            out = apply_pad(out, cell_pad(el))  # a padded cell around several blocks (single children are counted by chain_style)
        multi = [tr for tr in el.find_all("tr") if len([c for c in kids(tr) if getattr(c, "name", None) in ("td", "th") and has_content(c)]) >= 2]
        if multi and stop is not None and stop.name in ("td", "th") and el is stop:
            self.warnings.append("A column holds its own side-by-side layout; it was stacked vertically: " + text_of(el)[:60])
        return out

    def col_pct(self, cells, parent_w):
        raw = []
        for c in cells:
            w = c.get("width") or parse_style(c.get("style")).get("width") or parse_style(c.get("style")).get("max-width")
            if w and "%" in str(w):
                raw.append(num(w))
            elif num(w):
                raw.append(num(w) / parent_w * 100)
            else:
                raw.append(None)
        known = [r for r in raw if r]
        rest = max(0.0, 100 - sum(known))
        missing = raw.count(None)
        raw = [r if r else (rest / missing if missing else 0) for r in raw]
        tot = sum(raw) or 1
        return [r * 100 / tot for r in raw]

    def is_container(self, el):
        st = parse_style(el.get("style"))
        return el.name in ("table", "div", "td") and any(num(v) == self.W and "%" not in str(v)
                                                        for v in (el.get("width"), st.get("width"), st.get("max-width")) if v)

    def content_cells(self, el):
        """For a table/tr: the content cells of its single row that has 2+ of them, else None."""
        trs = [el] if el.name == "tr" else [t for t in el.find_all("tr") if t.find_parent("table") is el]
        rows = [[c for c in kids(tr) if getattr(c, "name", None) in ("td", "th") and has_content(c)] for tr in trs]
        if el.name == "tr" and len(rows[0]) >= 2:
            return rows[0]
        if el.name == "table" and len(rows) == 1 and len(rows[0]) >= 2:
            return rows[0]
        return None

    def rows(self, el, bg, pad=None, st=None):
        """Rows for el. pad is the padding of the single-child containers above el, passed down so it isn't lost.
        st tracks the source's sections: the structural children (tables, rows, divs) of the content-width container
        are its sections, and every row parsed from one section gets that section's number ("section"), so the
        export's sections become the Visual Builder's rows. Without such a container, the first level with two or
        more structural children is used."""
        pad = pad or ZERO
        st = st or {"open": True, "cont": False, "split_cont": False}
        if not isinstance(el, NavigableString) and self.is_container(el):
            st = {**st, "cont": True}
            if not st["split_cont"]:
                st["open"] = True  # a wrapper split above the container doesn't count: split at the container
        if not isinstance(el, NavigableString) and self.is_container(el) and any(css_px(v) for v in pad.values()):
            # padding outside the content-width container is page margin: keep its height as spacer rows
            spacer = lambda h: {"background": "transparent", "columns": [{"pct": 100.0, "blocks": [
                {"visibility": "all", "padding": dict(ZERO), "background": None, "type": "spacer", "height": h}]}]}
            top, bottom = pad["top"], pad["bottom"]
            inner = self.rows(el, bg, None, st)
            return ([spacer(top)] if css_px(top) else []) + inner + ([spacer(bottom)] if css_px(bottom) else [])
        if isinstance(el, NavigableString):
            return [{"background": bg, "columns": [{"pct": 100.0, "blocks": apply_pad(self.flat(el, None, self.W), pad)}]}]
        if is_hidden(el):
            return []
        bg = bg_of(el) or bg
        btn = is_button(el)
        if btn or (len(real_imgs(el)) == 1 and not text_of(el)):
            inner = btn[1] if btn else real_imgs(el)[0]
            for t in inner.parents:  # a section background between el and the image/button is the row's
                if t is el or t is None:
                    break
                if btn and text_of(t) == text_of(btn[0]) and len(t.find_all(["td", "th"])) <= 3:
                    continue  # part of the button itself
                bg = bg_of(t) or bg if t.name in ("td", "th", "div", "table", "tr") else bg
            return [{"background": bg, "columns": [{"pct": 100.0, "blocks": apply_pad(self.flat(el, el, self.W), add_pad(pad, cell_pad(el)))}]}]
        cells = self.content_cells(el) if el.name in ("tr", "table") else None
        if cells is None and el.name in ("div", "section", "td", "th") and len([k for k in kids(el) if has_content(k)]) >= 2:
            inl = [k for k in kids(el) if not isinstance(k, NavigableString) and "inline-block" in (k.get("style") or "")]
            if len(inl) >= 2 and all(has_content(k) for k in inl):
                cells = inl  # hybrid/fluid columns: inline-block divs side by side
        if cells:
            pcts = self.col_pct(cells, self.W)
            cols = [{"pct": p, "blocks": apply_pad(self.flat(c, c, self.W * p / 100), cell_pad(c)), "background": bg_of(c)}
                    for c, p in zip(cells, pcts)]
            if len(cols) > 4:
                self.warnings.append(f"A row with {len(cols)} columns was kept as one column of stacked blocks")
                cols = [{"pct": 100.0, "blocks": [b for c in cols for b in c["blocks"]]}]
            return [{"background": bg, "columns": cols}]
        sections = [d for d in el.find_all(["div", "section"]) if bg_of(d) and has_content(d)]
        if el.name in TEXT_BLOCK or (el.name not in ("table", "tbody", "thead", "tfoot", "tr") and not el.find("table") and not sections):
            blocks = self.flat(el, el, self.W)
            if el.name in ("td", "th", "div"):
                blocks = apply_pad(blocks, cell_pad(el))
            return [{"background": bg, "columns": [{"pct": 100.0, "blocks": apply_pad(blocks, pad)}]}] if blocks else []
        content = [k for k in kids(el) if has_content(k) or (not isinstance(k, NavigableString) and k.name in ("td", "tr", "tbody", "table"))]
        own = cell_pad(el) if el.name in ("td", "th", "div") else ZERO
        inner = add_pad(pad, own)
        if self.is_container(el):
            inner = dict(ZERO)  # padding outside the content-width container is page margin, not block spacing
        structural = [k for k in content if not isinstance(k, NavigableString) and k.name in SECTION_TAGS]
        split = st["open"] and len(structural) >= 2
        child_st = {"open": False, "cont": st["cont"], "split_cont": st["cont"]} if split else st
        out = []
        for i, ch in enumerate(content):
            p = dict(inner)
            if i > 0: p["top"] = "0px"
            if i < len(content) - 1: p["bottom"] = "0px"
            got = self.rows(ch, bg, p, child_st)
            if split:
                self.section += 1
                for r in got:
                    r.setdefault("section", self.section)
            out += got
        return out

def attr_escape(v):
    return htmllib.escape(str(v or ""), quote=True)


def read_export(path, warnings):
    """The export's text: UTF-8 if it decodes, else the <meta charset> it declares, else Windows-1252 (with a warning,
    so é and £ in an older export aren't silently replaced)."""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as e:
        sys.exit(json.dumps({"ok": False, "error": f"{path}: can't read it ({e})"}))
    if data[:2] in (b"\xff\xfe", b"\xfe\xff") or (len(data) > 1 and data[1:2] == b"\x00" or data[:1] == b"\x00"):
        # UTF-16 (a BOM, or every other byte NUL)
        try:
            return data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else
                               ("utf-16-le" if data[1:2] == b"\x00" else "utf-16-be"))
        except UnicodeDecodeError:
            pass
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    mo = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", data[:4096], re.I)
    for enc in ([mo.group(1).decode("ascii", "ignore")] if mo else []) + ["cp1252", "latin-1"]:
        try:
            text = data.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
        warnings.append(f"The export isn't UTF-8; it was read as {enc}. Check accented letters and symbols in the render")
        return text
    return data.decode("utf-8", errors="replace")


def unquote_safe(v):
    from urllib.parse import unquote
    try:
        return unquote(v)
    except Exception:
        return v


def hide_decoded_tokens(soup, esp, tokens, index):
    """Template syntax that only appears once the HTML parser decodes entities (&#123;&#123;…&#125;&#125;), in
    percent-encoded attributes, or once hidden content between its characters is removed ({<span hidden>x</span>{ x }})
    was invisible to the first tokenize. Tokenize the decoded text and attributes too. Every such occurrence gets a
    token of its own, even when the same tag is also in the export as plain text, so it is never translated
    automatically: it needs a reviewed entry ("encoded:<source>") in mapping.tokens. Returns those token indices."""
    found = []

    def sub(mo):
        key = "\x00encoded\x00" + mo.group(0)
        if key not in index:
            index[key] = len(tokens)
            tokens.append(mo.group(0))
        found.append(index[key])
        return PH % index[key]
    rx = token_re(esp)
    soup.smooth()  # join text split by removed elements, so a tag formed that way is seen whole
    for t in list(soup.find_all(string=True)):
        if isinstance(t, Comment) or (t.parent is not None and t.parent.name in ("style", "script")):
            continue
        new = rx.sub(sub, str(t))
        if new != str(t):
            t.replace_with(new)
    for el in soup.find_all(True):
        for k, v in list(el.attrs.items()):
            if isinstance(v, str):
                for val in (v, unquote_safe(v)):
                    new = rx.sub(sub, val)
                    if new != val:
                        el[k] = new
                        break
    return sorted(set(found))


def analyze(path, out_dir, esp_arg=None):
    warnings = []
    raw = read_export(path, warnings)
    # HTML comments (Outlook conditionals included: ghost tables and VML buttons) and <title> aren't carried over;
    # drop them first so their tokens aren't listed for mapping. Content between <!--[if !mso]><!--> and
    # <!--<![endif]--> is ordinary HTML and stays.
    raw = re.sub(r"<!--.*?-->", "", raw, flags=re.S)
    raw = re.sub(r"<title>.*?</title>", "", raw, flags=re.S | re.I)
    esp, signals = detect_esp(raw)
    if esp_arg:
        esp = esp_arg
    tokens, index = [], {}
    work = tokenize(raw, esp, tokens, index)
    soup = BeautifulSoup(work, "html.parser")
    encoded = hide_decoded_tokens(soup, esp, tokens, index)
    css_rules = inline_css(soup)
    rules = head_rules(soup)
    if not any(k.startswith("margin") for k in rules.get("p", {})):
        # the export relies on the browser's default paragraph spacing; the Visual Builder's default is none
        rules.setdefault("p", {}).update({"margin-top": "1em", "margin-bottom": "1em"})
    body = soup.body or soup
    bst = parse_style(body.get("style") if body is not soup else "")

    # content width = most common table width / max-width between 320 and 900 px
    widths = [int(w) for w in re.findall(r'<table[^>]*\swidth="(\d{3})"', work)]
    widths += [int(w) for w in re.findall(r'style="[^"]*?(?<![-\w])(?:max-)?width:\s*(\d{3})px', work)]
    widths = [w for w in widths if 320 <= w <= 900]
    width = max(set(widths), key=widths.count) if widths else 600

    body_bg = (body.get("bgcolor") if body is not soup else None) or bst.get("background-color") or bst.get("background")
    if not body_bg:
        outer = soup.find(lambda t: t.name in ("table", "td", "div", "center") and bg_of(t)
                          and (t.get("width") in ("100%",) or "100%" in (t.get("style") or "")))
        body_bg = bg_of(outer) if outer is not None else "#ffffff"
    body_bg = bg_of(soup.new_tag("x", attrs={"style": f"background-color:{body_bg}"})) or "#ffffff"

    # preheader: the first hidden element with text. Its filler characters (combining grapheme joiner, zero-width
    # non-joiner, no-break and figure spaces, zero-width space, zero-width no-break space) collapse to spaces.
    preheader, pre_raw = "", ""
    for el in body.find_all(True):
        if is_hidden(el) and text_of(el):
            pre_raw = text_of(el)
            preheader = restore(re.sub("[\u034f\u200c\u00a0\u2007\u200b\ufeff\\s]+", " ", pre_raw).strip(), tokens)
            break
    # Everything else that's hidden goes, nested inside visible blocks too: it would show in the Visual Builder.
    colour_hidden = []
    hidden_dropped = bee_emit.drop_hidden(body, page_bg=body_bg, removed_text=colour_hidden)
    # removing hidden content can join a tag split around it: scan again
    encoded = sorted(set(encoded) | set(hide_decoded_tokens(body, esp, tokens, index)))
    if encoded:
        warnings.append(f"{len(encoded)} template tag(s) were hidden in the export (HTML or URL encoding, or split around "
                        "hidden content); each needs a reviewed entry \"encoded:<source>\" in mapping.tokens")
    personal = bee_emit.personal_data(restore(str(body), tokens) + " " + preheader)

    rows = Parser(width, warnings).rows(body, None)
    # drop empty rows; a row background equal to the page background is transparent
    clean = []
    for r in rows:
        r["columns"] = [c for c in r["columns"] if c["blocks"]] or []
        if not r["columns"]:
            continue
        if not r["background"] or r["background"].lower() == body_bg.lower():
            r["background"] = "transparent"
        tot = sum(c["pct"] for c in r["columns"]) or 100
        for c in r["columns"]:
            c["pct"] = round(c["pct"] * 100 / tot, 2)
        # One source section is one row: merge into the previous row when both come from the same section of the
        # export and are single-column with the same background. (A parse that found no sections merges by background.)
        if (clean and len(r["columns"]) == 1 and len(clean[-1]["columns"]) == 1 and clean[-1]["background"] == r["background"]
                and clean[-1].get("section") == r.get("section")):
            clean[-1]["columns"][0]["blocks"] += r["columns"][0]["blocks"]
        else:
            clean.append(r)
    rows = clean

    fonts_all = re.findall(r"font-family:\s*([^;\"]+)", work)
    default_font = rules.get("p", {}).get("font-family") or (max(set(fonts_all), key=fonts_all.count).strip() if fonts_all else "Arial, sans-serif")
    # The page-wide link colour. A colour that matches the email background is a footer or button link on its own
    # background (white links in a dark footer); as the page default it would hide plain links in the body.
    link_colors = [c.strip().lower() for a in soup.find_all("a") for c in [parse_style(a.get("style")).get("color")]
                   if c and not bee_emit.same_colour(c) & bee_emit.same_colour(body_bg)]
    link_color = rules.get("a", {}).get("color") or (max(set(link_colors), key=link_colors.count) if link_colors else "#0000EE")

    model_json = json.dumps(rows, ensure_ascii=False)
    model = {"source": os.path.basename(path), "esp": esp, "width": width, "body_background": body_bg, "link_color": link_color,
             "head_rules": rules, "rows": rows, "default_font": default_font, "tokens": tokens, "encoded_tokens": encoded,
             "colour_hidden_text": [restore(t, tokens) for t in colour_hidden],
             "preheader_in_source": preheader}
    os.makedirs(out_dir, exist_ok=True)
    bee_emit.write_text(os.path.join(out_dir, "model.json"), json.dumps(model, indent=1, ensure_ascii=False))

    # ---------------- report
    tr = Translator({}, tokens, esp, dry_run=True, encoded=encoded)
    tok_report, spans, outside = [], [], []
    for i, src in enumerate(tokens):
        tr.unconfirmed = False
        auto = None if i in encoded else tr.describe(src)
        placed = (PH % i) in model_json or (PH % i) in pre_raw
        shown = ("encoded:" + src) if i in encoded else src
        tok_report.append({"token": shown if len(shown) <= 300 else shown[:300] + "…", "count": max(1, raw.count(src)),
                           "control_flow": bool(CONTROL_SRC.search(src.strip())), "auto": auto,
                           "needs_mapping": auto is None, "encoded_in_source": i in encoded,
                           "field_to_confirm": auto is not None and tr.unconfirmed})
        if not placed:
            outside.append(src[:80])
    for ri, r in enumerate(rows):
        for ci, c in enumerate(r["columns"]):
            for b in c["blocks"]:
                srcs = [tokens[int(n)] for n in PH_RE.findall(json.dumps(b, ensure_ascii=False))]
                opens = sum(1 for s in srcs if re.match(r"\{%\s*(?:if|for|unless|case)\b|\{\{#|\*\|IF(?:NOT)?:|%%\[\s*(?:IF|FOR)\b", s, re.I)
                            and not re.search(r"\b(?:ENDIF|NEXT)\s*\]%%$", s, re.I))
                closes = sum(1 for s in srcs if re.match(r"\{%\s*end\w+|\{\{/|\*\|END:|%%\[\s*(?:ENDIF|NEXT)\b", s, re.I))
                if opens != closes:
                    spans.append(f"row {ri} col {ci}: a {b['type']} block opens {opens} and closes {closes} conditions/loops")
    imgs = sorted({restore(i.get("src", ""), tokens) for i in real_imgs(soup)} |
                  {restore(u, tokens) for u in re.findall(r"background(?:-image)?\s*[:=]\s*[\"']?(?:url\()?['\"]?(https?://[^\"')\s]+)", work)})
    imgs = [u for u in imgs if u.startswith("http")]
    hosts = {}
    for u in imgs:
        h = re.sub(r"^https?://([^/]+).*", r"\1", u)
        hosts[h] = hosts.get(h, 0) + 1
    links = [a.get("href", "") for a in soup.find_all("a")]
    dead = sum(1 for h in links if not h.strip() or h.strip() == "#")
    plain = restore(soup.get_text(" ", strip=True), tokens)
    codes = sorted(set(re.findall(r"\b(?:code|coupon|promo)\b[^A-Za-z0-9]{0,20}([A-Z0-9][A-Z0-9_-]{3,})", plain, re.I)))
    if any(b.get("background") for r in rows for c in r["columns"] for b in c["blocks"]) or re.search(r"background-image|background=\"http", work):
        if re.search(r"background-image|background=\"http", work):
            warnings.append("The export uses background images; the Visual Builder can't show those in rows built this way. "
                            "They are dropped; re-add them in the Visual Builder if needed")
    report = {
        "esp_guess": esp,
        "esp_signals": signals,
        "recommended_skill": "convert-klaviyo-email-to-bloomreach" if esp == "klaviyo" else None,
        "rows": len(rows),
        "blocks": sum(len(c["blocks"]) for r in rows for c in r["columns"]),
        "block_types": {t: n for t, n in sorted(
            {b["type"]: sum(1 for r2 in rows for c2 in r2["columns"] for b2 in c2["blocks"] if b2["type"] == b["type"])
             for r in rows for c in r["columns"] for b in c["blocks"]}.items())},
        "custom_html_blocks": sum(1 for r in rows for c in r["columns"] for b in c["blocks"] if b["type"] == "html"),
        "width_px": width,
        "tokens": tok_report,
        "tokens_needing_mapping": sum(1 for t in tok_report if t["needs_mapping"]),
        "tokens_lost_in_layout": outside,
        "control_flow_split_across_blocks": spans,
        "uses_event_data": any(re.search(r"\bevent\b|\$\{?event_properties|\bevent_properties\b", t, re.I) for t in tokens),
        "preheader_in_source": preheader,
        "images_total": len(imgs),
        "image_hosts": hosts,
        "images_on_esp_cdn": [u for u in imgs if ESP_CDN.search(bee_emit.host_of(u))],
        "click_tracking_hosts": sorted({bee_emit.host_of(h) for h in links if bee_emit.TRACKING_HOST.search(bee_emit.host_of(h))}),
        "personal_data_from_sent_copy": personal,
        "empty_or_hash_links": dead,
        "head_css_rules_inlined": css_rules,
        "hidden_elements_dropped": hidden_dropped,
        "fonts_used": sorted(set(f.split(",")[0].strip(" '\"") for f in fonts_all)),
        "hardcoded_codes": codes,
        "personalisation_candidates": [{**g, "slots_preview": [{k: restore(v, tokens) for k, v in x.items()} for x in g["slots_preview"]]}
                                       for g in bee_emit.find_sections(rows)],
        "placeholder_copy": bool(re.search(r"lorem ipsum|\bHEADLINE\b|ADD YOUR CTA|Product Title|Your text here", plain, re.I)),
        "warnings": sorted(set(warnings + (["This looks like a sent copy: it holds recipient data (see personal_data_from_sent_copy). "
                                            "It can't be pushed until those values are replaced with template tokens"] if personal else []))),
    }
    bee_emit.say(json.dumps(report, indent=1, ensure_ascii=False))

# ----------------------------------------------------------------------------------------------
# TRANSLATE: source template tokens -> Bloomreach Jinja
# ----------------------------------------------------------------------------------------------
# Fallbacks for customer properties printed without a default (Bloomreach prints None for an empty one).
# mapping.fallbacks overrides these per property; anything else falls back to ''.
DEFAULT_FALLBACKS = {"first_name": "there"}

# Standard fields every ESP has, under the names each ESP uses. Values are mapping.customer_properties keys.
STANDARD = {"first_name": "first_name", "firstname": "first_name", "fname": "first_name", "first name": "first_name",
            "last_name": "last_name", "lastname": "last_name", "lname": "last_name", "last name": "last_name",
            "email": "email", "email_address": "email", "emailaddress": "email", "emailaddr": "email",
            "phone": "phone", "phone_number": "phone", "phonenumber": "phone", "mobile": "phone"}

# Mailchimp conditions on Mailchimp's own features: no Bloomreach equivalent (the IF branch never shows).
MC_SYSTEM = {"REWARDS", "MC_PREVIEW_TEXT", "ARCHIVE_PAGE", "ARCHIVE", "MC_LANGUAGE", "IS_FB_PAGE", "LIST:COMPANY"}
# System tags that look like fields but aren't customer data: never mapped to a customer property automatically.
MC_DENY = {"FORWARD", "UNIQID", "CAMPAIGN_UID", "MC_LOCATION", "MC_LANGUAGE", "GOOGLE_ANALYTICS", "RSSFEED", "RSSITEMS",
           "POLL", "SURVEY", "REWARDS_LINK", "ARCHIVE_PAGE", "LIST_NAME", "LIST:NAME", "SUBJECT", "TRANSLATE"}
SFMC_DENY = ("ftaf_url", "ftaf", "double_opt_in_url", "subscriberkey", "subscriberid", "jobid", "listid", "batchid",
             "emailname_", "emailid", "messagecontext", "xt", "_", "member_")
ITERABLE_DENY = {"this", "campaignId", "templateId", "messageId", "workflowId", "emailListIds", "userId", "itemId",
                 "messageTypeId", "channelId", "else"}
# Filters a translated expression may use (Bloomreach Jinja); anything else needs a person to translate it.
JINJA_FILTERS = {"default", "d", "upper", "lower", "trim", "title", "capitalize", "truncate", "replace", "round", "int",
                 "float", "string", "length", "count", "first", "last", "join", "from_timestamp", "escape", "e",
                 "urlencode", "striptags", "select", "list", "safe", "abs", "format"}
# Bloomreach Jinja roots a meta.subject or preheader may already use.
# Recommendations and vouchers aren't in it: a voucher tag hands out a real code (assign_available(cached=false) a new
# one on every render) and a recommendation picks an engine, so those only come from the user's mapping.
BR_EXPR = re.compile(r"^\{\{\s*(?:customer|event|catalogs|aggregates|project_variables|"
                     r"consent|email|sent_timestamp)\b[^{}]*\}\}$")
# ...and the conditions it may use around them
BR_STMT = re.compile(r"^\{%-?\s*(?:(?:if|elif)\s+(?:not\s+)?\(?\s*(?:customer|event|aggregates|catalogs|project_variables)\b"
                     r"[^{}%]*|else|endif)\s*-?%\}$")
# PHP date letters (Mailchimp *|DATE:x|*) -> strftime
PHP_DATE = {"Y": "%Y", "y": "%y", "m": "%m", "n": "%-m", "d": "%d", "j": "%-d", "F": "%B", "M": "%b", "D": "%a",
            "l": "%A", "H": "%H", "G": "%-H", "i": "%M", "A": "%p"}
YEAR = "{{ sent_timestamp | from_timestamp('%Y') }}"


def outside_quotes(text):
    """text with quoted strings blanked, for checks that must ignore string contents."""
    return re.sub(r"'[^']*'|\"[^\"]*\"", "''", text)


class Translator:
    def __init__(self, mapping, tokens, esp, dry_run=False, encoded=()):
        self.m, self.tokens, self.esp, self.dry = mapping, tokens, esp, dry_run
        self.encoded = set(encoded)
        self.log, self.errors, self.warnings = {}, [], []
        self.cache = {}
        self.unconfirmed = False
        self.untranslated = []
        self.emitted = set()   # every Jinja tag this Translator produced (bee_emit rejects any other)

    def note(self, rule, n=1):
        if n:
            self.log[rule] = self.log.get(rule, 0) + n

    def emit(self, text):
        self.emitted.update(JINJA_RE.findall(text or ""))
        return text

    # --- building blocks ------------------------------------------------------------------
    def prop(self, name):
        """Source field name -> Bloomreach customer expression (no braces). custom_properties keys match exactly,
        then ignoring case."""
        std = self.m.get("customer_properties", {})
        custom = self.m.get("custom_properties", {})
        name = name.strip()
        key = STANDARD.get(name.lower())
        ci = next((k for k in custom if k.lower() == name.lower()), None)
        if name in custom or ci is not None:
            p = custom[name] if name in custom else custom[ci]
        elif key and key in std:
            p = std[key]
        elif key:
            p = key
        else:
            p = name
            self.unconfirmed = True
            if not self.dry:
                self.warnings.append(f"Source field '{name}' has no confirmed Bloomreach mapping; used customer['{p}'] as-is "
                                     "(add it to mapping.custom_properties)")
        if p is None:
            if not self.dry:
                self.warnings.append(f"Source field '{name}' does not exist in the project; replaced with an empty value")
            return "''"
        return f"customer.{p}" if re.fullmatch(r"[A-Za-z_]\w*", p) else f"customer['{p}']"

    def unsub(self):
        return self.m.get("unsubscribe_token", "{{ consent.page }}")

    def org(self, key):
        val = self.m.get("organization", {}).get(key)
        if val:
            return val
        if self.dry:
            return f"[company {key.replace('_', ' ')} from mapping.organization.{key}]"
        self.errors.append(f"The source uses the company {key.replace('_', ' ')}, but mapping.organization.{key} is empty "
                           "(set a project variable or a literal)")
        return f"<!-- TODO: company {key.replace('_', ' ')} -->"

    def blank_test(self, part):
        """One Liquid comparison against blank/empty/nil -> a Jinja truth test."""
        mo = re.fullmatch(r"\s*(.+?)\s*(==|!=)\s*(?:blank|empty|nil|null)\s*", part)
        if not mo:
            return part
        return mo.group(1) if mo.group(2) == "!=" else f"not {mo.group(1)}"

    def liquid_expr(self, e):
        """Liquid / HubL expression -> Jinja expression, or None if anything is left that isn't plain Bloomreach Jinja."""
        e = e.strip()
        # HubSpot personalization_token('contact.x', 'default')
        e = re.sub(r"personalization_token\(\s*['\"]contact\.(\w+)['\"]\s*(?:,\s*(['\"][^'\"]*['\"]))?\s*\)",
                   lambda mo: self.prop(mo.group(1)) + (f" | default({mo.group(2)}, true)" if mo.group(2) else ""), e)
        if re.search(r"\bcontact\.", outside_quotes(e)) is None and re.search(r"\bcontact\.", e):
            return None  # contact.x inside a string: a function this script doesn't know
        # ${x} is a customer attribute only on its own or after custom_attribute.; event_properties.${x} is the
        # trigger event; any other prefix (canvas_entry_properties, campaign, …) needs a person to translate it
        if re.search(r"(?<!custom_attribute)(?<!event_properties)\.\$\{", e):
            return None
        e = re.sub(r"event_properties\.\$\{([^}]+)\}",
                   lambda mo: f"event.{mo.group(1)}" if re.fullmatch(r"[A-Za-z_]\w*", mo.group(1))
                   else "event['" + mo.group(1).replace("'", "\\'") + "']", e)
        e = re.sub(r"custom_attribute\.\$\{([^}]+)\}", lambda mo: self.prop(mo.group(1)), e)
        e = re.sub(r"\$\{([^}]+)\}", lambda mo: self.prop(mo.group(1)), e)
        e = re.sub(r"\bcontact\.(\w+)", lambda mo: self.prop(mo.group(1)), e)
        e = re.sub(r"\|\s*default\s*:\s*(['\"])(.*?)\1", r"| default(\1\2\1, true)", e)
        e = re.sub(r"\|\s*default\(\s*((['\"]).*?\2)\s*\)", r"| default(\1, true)", e)
        e = re.sub(r"\|\s*upcase\b", "| upper", e)
        e = re.sub(r"\|\s*downcase\b", "| lower", e)
        e = re.sub(r"\|\s*strip\b", "| trim", e)
        e = re.sub(r"\|\s*truncate\s*:\s*(\d+)", r"| truncate(\1)", e)
        # Liquid evaluates "a and b or c" from the right (a and (b or c)); Jinja binds "and" tighter. With both, a
        # person decides the grouping.
        if re.search(r"\sand\s", outside_quotes(e)) and re.search(r"\sor\s", outside_quotes(e)):
            return None
        # Liquid "a contains 'x'" (substring or list membership) -> Jinja "'x' in a"
        e = re.sub(r"([\w.\[\]']+)\s+contains\s+('[^']*'|\"[^\"]*\"|[\w.]+)", r"\2 in \1", e)
        # comparisons with blank: each one on its own, so "a != blank and b == blank" -> "a and not b"
        e = "".join(p if re.fullmatch(r"\s+(?:and|or)\s+", p) else self.blank_test(p)
                    for p in re.split(r"(\s+(?:and|or)\s+)", e))
        bare = outside_quotes(e)
        if re.search(r"\$\{|\|\s*\w+\s*:|\bnil\b|\bblank\b|\bempty\b", bare):
            return None
        if any(f not in JINJA_FILTERS for f in re.findall(r"\|\s*(\w+)", bare)):
            return None
        if re.search(r"\b(?!not\b|and\b|or\b|in\b|is\b)[A-Za-z_]\w*\s*\(", re.sub(r"\|\s*\w+", "|", bare)):
            return None  # a function call this script doesn't know
        return e

    def describe(self, src):
        """The automatic translation, or None if the token needs mapping.tokens."""
        return self.known(src)

    # --- the rules --------------------------------------------------------------------------
    def known(self, src):
        s = src.strip()
        if s.startswith("{#") and s.endswith("#}"):
            return ""  # a template comment never renders
        # Mailchimp *|TAG|*
        mo = re.fullmatch(r"\*\|(.+?)\|\*", s, re.S)
        if mo:
            return self.mailchimp(mo.group(1).strip())
        # SFMC
        if s.startswith("%%[") or s.startswith("%%="):
            mo = re.fullmatch(r"%%=\s*AttributeValue\(\s*['\"]([^'\"]+)['\"]\s*\)\s*=%%", s, re.I)
            if mo:
                return "{{ %s }}" % self.prop(mo.group(1))
            mo = re.fullmatch(r"%%=\s*v\(\s*\[?([A-Za-z_][\w ]*?)\]?\s*\)\s*=%%", s, re.I)
            if mo and not mo.group(1).startswith("@"):
                return "{{ %s }}" % self.prop(mo.group(1))
            return None  # AMPscript logic and @variables need a mapping
        mo = re.fullmatch(r"%%([A-Za-z_][\w-]*)%%", s)
        if mo:
            return self.sfmc(mo.group(1))
        # ActiveCampaign
        mo = re.fullmatch(r"%([A-Z][A-Z0-9_-]+)%", s)
        if mo:
            return self.activecampaign(mo.group(1))
        if s.startswith("[["):
            return None  # Iterable data feed: a catalog, aggregate or webhook in Bloomreach
        # Handlebars triple-stache prints the same value without escaping
        if s.startswith("{{{") and s.endswith("}}}"):
            return self.curly("{{" + s[3:-3] + "}}")
        if s.startswith("{{"):
            return self.curly(s)
        if s.startswith("{%"):
            inner = s[2:-2].strip().strip("-").strip()
            if inner in ("else", "endif", "endfor"):
                return "{%% %s %%}" % inner
            if inner == "endunless":
                return "{% endif %}"
            mo = re.fullmatch(r"(if|elsif|elif|unless)\s+(.+)", inner, re.S)
            if mo and re.search(r"\$\{|\bcontact\.|custom_attribute\.", mo.group(2)):
                e = self.liquid_expr(mo.group(2))
                if e is None:
                    return None
                kw = {"elsif": "elif", "unless": "if"}.get(mo.group(1), mo.group(1))
                return "{%% %s %s %%}" % (kw, f"not ({e})" if mo.group(1) == "unless" else e)
            return None
        return None

    def mailchimp(self, t):
        T = t.upper()
        if T in ("UNSUB", "UPDATE_PROFILE", "UPDATE_PROFILE_LINK", "EMAIL_PREFERENCES"):
            return self.unsub()
        if T in ("ARCHIVE", "ARCHIVE_LINK_SHORT"):
            return "{{ email.view }}"
        if T in ("LIST:COMPANY", "COMPANY"):
            return self.org("name")
        if T in ("LIST:ADDRESS", "HTML:LIST_ADDRESS_HTML", "LIST_ADDRESS", "LIST:ADDRESSLINE", "HTML:LIST_ADDRESS"):
            return self.org("full_address")
        if T == "LIST:URL":
            return self.org("url")
        if T == "CURRENT_YEAR":
            return YEAR
        mo = re.fullmatch(r"DATE:(.+)", t)
        if mo:  # PHP date letters, case-sensitive: Y is the year, y two digits
            fmt = mo.group(1)
            if all(ch in PHP_DATE or not ch.isalpha() for ch in fmt):
                return "{{ sent_timestamp | from_timestamp('%s') }}" % "".join(PHP_DATE.get(ch, ch) for ch in fmt)
            return None
        if T in ("MC_PREVIEW_TEXT", "REWARDS", "HTML:REWARDS", "REWARDS_TEXT", "MC:TRANSLATE", "LIST:DESCRIPTION",
                 "ABOUT_LIST", "MC_LANGUAGE_LABEL", "MC:TOC", "LIST:RECIPIENTS", "LIST:SUBSCRIBERS"):
            return ""
        if T == "MC:SUBJECT":
            return getattr(self, "subject", None) or "[the subject from meta.json]"
        if T == "ELSE:":
            return "{% else %}"
        if T == "END:IF":
            return "{% endif %}"
        mo2 = re.fullmatch(r"(IF|IFNOT|ELSEIF):([A-Z0-9_]+)(?:\s*(>=|<=|!=|=|>|<)\s*(.+))?", t, re.I)
        if mo2 and mo2.group(2).upper() in MC_SYSTEM:
            kw = mo2.group(1).upper()
            return "{%% %s %s %%}" % ("elif" if kw == "ELSEIF" else "if", "true" if kw == "IFNOT" else "false")
        if mo2:
            kw, field, op, val = mo2.group(1).upper(), mo2.group(2), mo2.group(3), mo2.group(4)
            if field.upper() in MC_DENY:
                return None
            expr = self.prop(field)
            if op:
                val = val.strip()
                # Mailchimp shows "!=" content to a blank field (as IFNOT:X=v does), so != is "not (=)"
                negate, jop = op == "!=", "==" if op in ("=", "!=") else op
                if re.fullmatch(r"-?\d+(\.\d+)?", val):
                    # compare as numbers ("18" from the field equals 18); a blank or non-numeric value ("abc")
                    # never matches, because float(none) gives none for it instead of 0.0. default(none) comes first:
                    # float() on a field the customer doesn't have at all raises UndefinedError and the email won't render
                    # "<" is written as ">" with the sides swapped: a "<" in the copy could be read as an HTML tag
                    num = f"{expr} | default(none) | float(none)"
                    cmp = f"{val} {jop.replace('<', '>')} {num}" if "<" in jop else f"{num} {jop} {val}"
                    expr = f"({num} is not none and {cmp})"
                else:
                    lit = "'" + val.strip("'\"").replace("'", "\\'") + "'"
                    expr = f"{lit} {jop.replace('<', '>')} {expr}" if "<" in jop else f"{expr} {jop} {lit}"
                if negate:
                    expr = f"not ({expr})"
            if kw == "IFNOT":
                expr = f"not ({expr})" if op else f"not {expr}"
            return "{%% %s %s %%}" % ("elif" if kw == "ELSEIF" else "if", expr)
        if T in MC_DENY or T.startswith("MC_"):
            return None
        if re.fullmatch(r"[A-Z][A-Z0-9_]{0,30}", T):
            return "{{ %s }}" % self.prop(t if T not in ("FNAME", "LNAME", "EMAIL", "PHONE") else t.lower())
        return None

    def sfmc(self, name):
        n = name.lower()
        if n in ("unsub_center_url", "unsubscribe_url", "subscription_center_url", "profile_center_url", "unsub_url"):
            return self.unsub()
        if n in ("view_email_url", "viewemailurl"):
            return "{{ email.view }}"
        if n == "member_busname":
            return self.org("name")
        if n == "member_addr":
            return self.org("full_address")
        if n in ("member_city", "member_state", "member_postalcode", "member_country"):
            if not self.dry:
                self.note("SFMC address part (city/state/postcode/country) -> dropped; mapping.organization.full_address holds the whole address")
            return ""
        if n == "xtyear":
            return YEAR
        if n in ("emailaddr", "emailaddress", "email", "firstname", "first_name", "lastname", "last_name"):
            return "{{ %s }}" % self.prop(n)
        if n.startswith(SFMC_DENY):
            return None
        return "{{ %s }}" % self.prop(name)

    def activecampaign(self, n):
        if n in ("UNSUBSCRIBELINK", "UPDATELINK"):
            return self.unsub()
        if n == "WEBCOPY":
            return "{{ email.view }}"
        if n.startswith("SENDER-INFO"):
            return self.org("name") + (", " if "SINGLELINE" in n else "<br>") + self.org("full_address")
        if n == "FULLNAME":
            # only the parts that have a value, so an empty first name doesn't print a fallback before the last name
            return "{{ [%s, %s] | select | join(' ') }}" % (self.prop("first_name"), self.prop("last_name"))
        if n in ("FORWARD2FRIEND", "SOCIALSHARE", "TODAY", "CAMPAIGNID", "SUBSCRIBERID", "LISTID"):
            return None
        return "{{ %s }}" % self.prop(n)

    def curly(self, s):
        inner = s[2:-2].strip()
        if inner in ("unsubscribeUrl", "unsubscribeMessageTypeUrl", "hostedUnsubscribeUrl", "unsubscribe_link",
                     "unsubscribe_link_all", "${set_user_to_unsubscribed_url}", "${email_unsubscribe_url}"):
            return self.unsub()
        if inner in ("viewInBrowserUrl", "view_as_page_url", "web_version_url"):
            return "{{ email.view }}"
        if inner == "else":
            return "{% else %}"
        if inner in ("/if", "/unless"):
            return "{% endif %}"
        mo = re.fullmatch(r"#(if|unless)\s+([A-Za-z_][\w.]*)", inner)
        if mo:
            if mo.group(2) in ITERABLE_DENY or mo.group(2).startswith("this"):
                return None
            return "{%% if %s%s %%}" % ("not " if mo.group(1) == "unless" else "", self.prop(mo.group(2)))
        mo = re.fullmatch(r"defaultIfEmpty\s+([A-Za-z_]\w*)\s+(['\"])(.*?)\2", inner)
        if mo:
            return "{{ %s | default(%s, true) }}" % (self.prop(mo.group(1)), repr(mo.group(3)))
        if inner.startswith(("#", "/", ">", "!", "@")):
            return None  # each / with / partials / comments / loop variables
        if inner.startswith("site_settings."):
            k = inner.split(".", 1)[1]
            if k == "company_name":
                return self.org("name")
            if k == "company_street_address_1":
                return self.org("full_address")
            if k.startswith(("company_street_address_2", "company_city", "company_state", "company_zip", "company_country")):
                if not self.dry:
                    self.note("HubSpot company address part -> dropped; mapping.organization.full_address holds the whole address")
                return ""
            if k in ("company_domain", "company_url"):
                return self.org("url")
            return None
        if re.fullmatch(r"local_dt\s*\|\s*datetimeformat\(\s*['\"]%Y['\"]\s*\)|year", inner):
            return YEAR
        if self.esp == "iterable" and re.fullmatch(r"[A-Za-z_]\w*", inner):
            if inner in ITERABLE_DENY or inner in ("customer", "event", "item", "product"):
                return None
            return "{{ %s }}" % self.prop(inner)
        if re.fullmatch(r"(?:first_name|last_name|email|firstname|lastname|FNAME)", inner):
            return "{{ %s }}" % self.prop(inner)
        if re.search(r"\$\{|\bcontact\.|custom_attribute\.|personalization_token\(", inner):
            e = self.liquid_expr(inner)
            return None if e is None else "{{ %s }}" % e
        if self.esp in ("jinja-like", "plain") and BR_EXPR.match(s):
            return s  # already Bloomreach-style; kept as is
        return None

    # --- apply ------------------------------------------------------------------------------
    def token(self, i):
        if i in self.cache:
            return self.cache[i]
        src = self.tokens[i]
        mt = self.m.get("tokens", {})
        norm = re.sub(r"\s+", " ", src.strip())
        if i in self.encoded:
            # hidden in the export: only an entry written for this occurrence ("encoded:<source>") translates it,
            # never an automatic translation or the entry for the same tag in plain text
            mt = {k[len("encoded:"):]: v for k, v in mt.items() if k.startswith("encoded:")}
        hit = src if src in mt else next((k for k in mt if re.sub(r"\s+", " ", k.strip()) == norm), None)
        if hit is not None:
            out = mt[hit] if mt[hit] is not None else ""
            self.note("mapping.tokens: " + (norm[:60] + "…" if len(norm) > 60 else norm))
        elif i in self.encoded:
            self.errors.append(f"Template syntax hidden in the export (HTML or URL encoding, or split around hidden "
                               f"content): {norm[:120]!r}. Review what it does and add \"encoded:{norm[:60]}\" to "
                               "mapping.tokens with its translation (or \"\" to drop it)")
            self.untranslated.append(src)
            out = src
        else:
            out = self.known(src)
            if out is None:
                self.errors.append(f"No translation for source token {norm[:120]!r}: add it to mapping.tokens")
                self.untranslated.append(src)
                out = src
            else:
                self.note("auto: " + (norm[:50] + "…" if len(norm) > 50 else norm) + " -> " + (out[:60] or "''"))
        if src not in self.untranslated:
            self.emit(out)
        self.cache[i] = out
        return out

    def add_fallback(self, mo):
        expr, rest = mo.group(1), mo.group(2).strip()
        if "default(" in rest:
            return mo.group(0)
        prop = re.sub(r"^customer(?:\.|\[')|'\]$", "", expr)
        fb = self.m.get("fallbacks", {}).get(prop, DEFAULT_FALLBACKS.get(prop, ""))
        self.note(f"{{{{ customer.{prop} }}}} with no fallback -> default({fb!r}, true)")
        quoted = "'" + str(fb).replace("\\", "\\\\").replace("'", "\\'") + "'"
        new = "{{ %s | default(%s, true)%s }}" % (expr, quoted, " " + rest if rest else "")
        if mo.group(0) in self.emitted:
            self.emitted.add(new)
        return new

    def translate(self, html):
        h = PH_RE.sub(lambda mo: self.token(int(mo.group(1))), html or "")
        # Most ESPs print an empty field as nothing; Bloomreach prints None. Give every customer property
        # printed without a default one: mapping.fallbacks, else DEFAULT_FALLBACKS, else ''.
        return re.sub(r"\{\{\s*(customer(?:\.\w+|\['[^']*'\]))\s*((?:\|[^}]*)?)\}\}", self.add_fallback, h)

    def translate_meta(self, text):
        """Translate meta.json's subject or preheader. They may hold the source ESP's tags or Bloomreach Jinja."""
        idx = {s: i for i, s in enumerate(self.tokens)}
        work = tokenize(text or "", self.esp, self.tokens, idx)

        def one(mo):
            src = self.tokens[int(mo.group(1))]
            if (BR_EXPR.match(src.strip()) or BR_STMT.match(src.strip())) and src not in self.m.get("tokens", {}):
                return self.emit(src)  # already Bloomreach Jinja (written for the target project)
            return mo.group(0)
        return self.translate(PH_RE.sub(one, work))

    def source_text(self, text):
        return restore(text, self.tokens)

    def lint(self, email):
        """Source syntax left in the output (bee_emit adds the generic checks)."""
        whole = email["html"] + " " + email["subject"] + " " + email["preheader"]
        tags_only = " ".join(JINJA_RE.findall(whole))
        for i, (bad, msg) in enumerate(LEFTOVER):
            scope = tags_only if i >= LEFTOVER_IN_TAGS else whole
            for hit in list(re.finditer(bad, scope))[:5]:
                if any(hit.group(0) in src for src in self.untranslated):
                    continue  # already reported as "No translation"
                self.errors.append(f"{msg}: {scope[max(0, hit.start() - 20):hit.end() + 40]!r}")
        if self.esp == "activecampaign":
            for hit in re.findall(r"%[A-Z][A-Z0-9_-]{2,40}%", email["html"])[:5]:
                self.errors.append(f"Untranslated ActiveCampaign tag: {hit}")


LEFTOVER = [(r"\*\|[^|*]{1,120}\|\*", "Untranslated Mailchimp merge tag"), (r"%%[\[=]?[^%]{1,200}?[\]=]?%%", "Untranslated SFMC syntax"),
            (r"\$\{(?!\{)[^}]*\}", "Untranslated Braze/Liquid attribute"), (r"\{\{[#/^>]|\{\{\{", "Untranslated Handlebars block"),
            (r"\{\{\s*contact\.|\{\{\s*person\.|\bsite_settings\.", "Untranslated HubSpot/Klaviyo reference"),
            (r"\[\[[^\]]{1,200}\]\]", "Untranslated Iterable data feed tag"),
            # checked inside template tags only:
            (r"\|\s*\w+\s*:\s*['\"\w]", "Liquid/Django-style filter argument (use filter(arg))"),
            (r"\{\{\s*voucher\(", "Invalid voucher syntax (use vouchers['pool'].assign_available())")]
LEFTOVER_IN_TAGS = 6


# ----------------------------------------------------------------------------------------------
def build(args):
    model, mapping, meta = bee_emit.read_json(args.model), bee_emit.read_json(args.mapping), bee_emit.read_json(args.meta)
    tr = Translator(mapping, model["tokens"], model.get("esp", "plain"), encoded=model.get("encoded_tokens", []))
    tr.subject = tr.translate_meta(meta["subject"])  # *|MC:SUBJECT|* in the body prints the subject
    bee_emit.build(args, model, mapping, meta, tr, esp_cdn=ESP_CDN)


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # names and copy can hold any character; Windows consoles default to cp1252
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze", help="parse an export into model.json and print the migration report")
    a.add_argument("export", help="the HTML export (template source, not a sent copy)")
    a.add_argument("--out-dir", required=True, help="folder for model.json (in your working folder)")
    a.add_argument("--esp", choices=ESPS + ("jinja-like", "plain"), help="override the detected ESP")
    a.add_argument("--venv", help="venv created by setup; the script re-runs itself with its Python")
    bee_emit.add_shared_commands(sub)
    args = ap.parse_args()
    if args.cmd == "analyze":
        analyze(args.export, args.out_dir, args.esp)
    elif args.cmd == "build":
        build(args)
    elif args.cmd == "render-check":
        bee_emit.render_check(args)
    elif args.cmd == "verify":
        bee_emit.verify(args)


if __name__ == "__main__":
    main()
