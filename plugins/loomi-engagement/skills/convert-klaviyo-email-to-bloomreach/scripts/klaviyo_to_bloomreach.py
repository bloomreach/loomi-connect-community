#!/usr/bin/env python3
"""Klaviyo HTML export -> Bloomreach Engagement (BEE template + jinja_html + scenario payload + write plan).

Subcommands
  setup    --venv DIR
      Create a virtual environment at DIR (standard library only, no network) and print the
      pip command that installs beautifulsoup4 and jinja2 into it.
  analyze  <export.html> --out-dir DIR
      Parse the export into DIR/model.json and print a migration report (JSON):
      tokens found, images to rehost, flow/event usage, dead links, placeholder copy,
      desktop/mobile differences, hardcoded discount codes.
  build    --model DIR/model.json --mapping mapping.json --meta meta.json --out-dir DIR --project-id ID --project-name NAME
      Translate Klaviyo template tags to Bloomreach Jinja using mapping.json, then write DIR/bee.json,
      DIR/email.html, DIR/payload.json (create_scenario payload) and DIR/plan.json (the write plan), and print a
      change log + lint result. Exit code 1 if lint finds blocking errors.
  render-check --html DIR/email.html --context ctx.json [--out FILE]
      Render jinja_html locally (sandboxed) against real project data (customer properties, catalog items,
      trigger event) to catch template errors before pushing; customer values are masked in the preview.
  verify   --plan DIR/plan.json --readback N=FILE [...] [--out FILE]
      Compare saved read-backs (import_media_file results, search_scenarios detail) with the plan.

Every subcommand except setup takes --venv DIR and re-runs itself with that environment's
Python, so beautifulsoup4 and jinja2 never need installing into the system Python. The Visual Builder
output, plan, lint, render check and verify live in bee_emit.py, shared with convert-html-email-to-bloomreach.
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # bee_emit.py sits next to this script
import bee_emit  # noqa: E402  (shared with convert-html-email-to-bloomreach; keep the copies identical)
from bee_emit import JINJA_RE, add_px, padding_of, parse_style, px  # noqa: E402

if __name__ == "__main__":
    bee_emit.bootstrap_venv(sys.argv, __file__)

try:
    from bs4 import BeautifulSoup
except ImportError:
    if "-h" in sys.argv or "--help" in sys.argv or __name__ != "__main__":  # help (and importing for tests) needs no packages
        BeautifulSoup = None
    else:
        sys.exit(json.dumps({"ok": False, "error": "beautifulsoup4 isn't installed: run setup --venv <work>/.venv, install with its pip, then pass --venv"}))

# Klaviyo's image hosting (matched against the hostname): images there are rehosted.
KLAVIYO_CDN = re.compile(r"(?:^|\.)(?:klaviyo\.com|d3k81ch9hvuctc\.cloudfront\.net)$", re.I)

# ----------------------------------------------------------------------------------------------
# ANALYZE: Klaviyo export -> block model
# ----------------------------------------------------------------------------------------------
def head_rules(soup):
    """Collect simple element rules (h1-h4, p, a) from <style> blocks, ignoring media queries."""
    css = " ".join(s.get_text() for s in soup.find_all("style"))
    css = re.sub(r"@media[^{]*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}", "", css)
    rules = {}
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        for s in sel.split(","):
            s = s.strip()
            if re.fullmatch(r"h[1-6]|p", s):
                rules.setdefault(s, {}).update(parse_style(body))
            if s == ".root-container-spacing":
                rules.setdefault("_outer", {}).update(parse_style(body.replace("!important", "")))
            if s in ("a:link", "a:not([name])"):
                rules.setdefault("a", {}).update(parse_style(body))
    return rules

def classes(tag):
    return tag.get("class") or []

def visibility(wrapper):
    c = classes(wrapper)
    if "desktop-only" in c: return "desktop"
    if "mobile-only" in c: return "mobile"
    return "all"

def component_cell(wrapper):
    """The <td> inside a component-wrapper that carries block padding/background."""
    tbl = wrapper.find("table")
    return tbl.find("td") if tbl else None

def parse_block(wrapper, warnings, col_px):
    cell = component_cell(wrapper)
    cst = parse_style(cell.get("style")) if cell else {}
    pad = padding_of(cst)
    bg = cst.get("background-color") or cst.get("background")
    base = {"visibility": visibility(wrapper), "padding": pad, "background": bg}

    # --- header link bar (logo + nav links)
    if "hlb-wrapper" in classes(wrapper):
        blocks = []
        logo_td = wrapper.find("td", class_=lambda c: c and "hlb-logo" in c and "table-mobile-only" not in c)
        if logo_td and logo_td.find("img"):
            img = logo_td.find("img"); a = img.find_parent("a")
            blocks.append({**base, "type": "image", "src": img.get("src", ""), "alt": img.get("alt", "Logo"),
                           "href": a.get("href", "") if a else "", "width": px(img.get("width") or "200"),
                           "align": "center", "role": "logo"})
        links = []
        for sub in wrapper.find_all("td", class_=lambda c: c and "hlb-subblk" in c):
            el = sub.find("a") or sub.find("p")
            if not el: continue
            txt = el.get_text(" ", strip=True)
            if not txt: continue
            href = el.get("href", "") if el.name == "a" else ""
            if not href:
                warnings.append(f"Nav link '{txt}' has no URL in the Klaviyo source")
            links.append({"text": txt, "href": href, "style": parse_style(el.get("style"))})
        if links:
            blocks.append({**base, "type": "nav", "links": links})
        return blocks

    # --- text
    tdt = wrapper.find("td", class_=lambda c: c and "kl-text" in c)
    if tdt:
        div = tdt.find("div")
        inner_pad = padding_of(parse_style(tdt.get("style")))
        p = {k: add_px(pad[k], inner_pad[k]) for k in pad}
        html = div.decode_contents() if div else tdt.decode_contents()
        tbg = parse_style(tdt.get("style")).get("background")
        return [{**base, "padding": p, "background": bg or tbg, "type": "text",
                 "wrapper_style": parse_style(div.get("style")) if div else {}, "html": html.strip()}]

    # --- image
    tdi = wrapper.find("td", class_=lambda c: c and "kl-image" in c)
    if tdi:
        img = tdi.find("img"); a = img.find_parent("a") if img else None
        holder = tdi.find("td", class_=lambda c: c and "kl-img" in c)
        hpad = padding_of(parse_style(holder.get("style"))) if holder else {}
        p = {k: add_px(pad[k], hpad.get(k, "0px")) for k in pad}
        src = img.get("src", "") if img else ""
        if not src:
            warnings.append("Image block with no image source in the Klaviyo export (unfinished template)")
        return [{**base, "padding": p, "type": "image", "src": src, "alt": (img.get("alt") or "").strip() if img else "",
                 "href": a.get("href", "") if a else "", "width": px(img.get("width") if img else col_px),
                 "align": tdi.get("align", "center")}]

    # --- button
    tdb = wrapper.find("td", class_=lambda c: c and "kl-button" in c)
    if tdb:
        btn_td = tdb.find("td", attrs={"bgcolor": True}) or tdb.find("td")
        bst = parse_style(btn_td.get("style")) if btn_td else {}
        el = btn_td.find("a") or btn_td.find("p") if btn_td else None
        est = parse_style(el.get("style")) if el else {}
        label = el.get_text(" ", strip=True) if el else "Button"
        href = el.get("href", "") if el is not None and el.name == "a" else ""
        if not href:
            warnings.append(f"Button '{label}' has no link in the Klaviyo source")
        return [{**base, "type": "button", "label": label, "href": href, "align": tdb.get("align", "center"),
                 "bg": btn_td.get("bgcolor") or bst.get("background") or "#000000",
                 "color": est.get("color") or bst.get("color") or "#ffffff",
                 "font_family": est.get("font-family") or bst.get("font-family") or "Arial, sans-serif",
                 "font_size": est.get("font-size") or bst.get("font-size") or "16px",
                 "font_weight": est.get("font-weight") or bst.get("font-weight") or "400",
                 "radius": est.get("border-radius") or bst.get("border-radius") or "0px",
                 "inner_padding": padding_of(est) if "padding" in est else {"top": "11px", "right": "20px", "bottom": "11px", "left": "20px"},
                 "letter_spacing": est.get("letter-spacing", "0px"),
                 "border_bottom": bst.get("border-bottom")}]

    # --- divider
    pdiv = wrapper.find("p", style=lambda s: s and "border-top" in s)
    if pdiv:
        dst = parse_style(pdiv.get("style"))
        return [{**base, "type": "divider", "border": dst.get("border-top", "1px solid #BBBBBB").replace("solid ", "solid "),
                 "width": dst.get("width", "100%")}]

    # --- social (several linked icons)
    def small(img):
        w = re.sub(r"\D", "", str(img.get("width") or parse_style(img.get("style")).get("width", "")))
        return w and int(w) <= 64
    icons = [i for i in wrapper.find_all("img") if small(i)]
    if len(icons) >= 2 and not wrapper.find("td", class_=lambda c: c and ("kl-text" in c or "kl-button" in c)):
        out = []
        for img in icons:
            a = img.find_parent("a")
            href = a.get("href", "") if a else ""
            name = (img.get("alt") or "Link").strip().title()
            if not href:
                warnings.append(f"Social icon '{name}' has no link in the Klaviyo source")
            out.append({"name": name, "href": href, "src": img.get("src", ""), "width": px(img.get("width") or "32")})
        return [{**base, "type": "social", "icons": out}]

    # --- spacer
    sp = wrapper.find("div", style=lambda s: s and "height:" in s)
    if sp and not wrapper.get_text(strip=True).replace(" ", ""):
        return [{**base, "type": "spacer", "height": parse_style(sp.get("style")).get("height", "20px")}]

    # --- single image without kl-image wrapper
    img = wrapper.find("img")
    if img:
        a = img.find_parent("a")
        return [{**base, "type": "image", "src": img.get("src", ""), "alt": img.get("alt", ""),
                 "href": a.get("href", "") if a else "", "width": px(img.get("width") or col_px), "align": "center"}]

    html = wrapper.decode_contents().strip()
    if wrapper.get_text(strip=True):
        warnings.append("Unrecognised Klaviyo block converted to a custom HTML module: " + wrapper.get_text(" ", strip=True)[:60])
        return [{**base, "type": "html", "html": html}]
    return []

def section_background(row):
    for anc in row.parents:
        if anc.name == "div":
            st = parse_style(anc.get("style"))
            bg = st.get("background-color") or st.get("background")
            if bg:
                return bg
        if anc.name == "body":
            break
    return "transparent"

def analyze(path, out_dir):
    try:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
    except (OSError, UnicodeDecodeError) as e:
        sys.exit(json.dumps({"ok": False, "error": f"{path}: can't read it ({e})"}))
    soup = BeautifulSoup(raw, "html.parser")
    warnings = []
    # Hidden elements (and font-size:0 text) would show in the Visual Builder: drop them. Then compare the tags left
    # with the export's plain text, occurrence by occurrence: a tag hidden as entities or percent-encoding, or formed
    # by removing hidden content from between its characters, wasn't visible in the export, and the build refuses it.
    # Klaviyo's <style> rules aren't inlined, so first mark what they hide (.x{display:none}, !important included)
    body = soup.body
    bst = parse_style(body.get("style") if body else "")
    root = soup.find("div", id="bodyTable")
    body_bg = bst.get("background-color") or (parse_style(root.get("style")).get("background-color") if root else None) or "#ffffff"
    bee_emit.apply_hiding_rules(soup)
    colour_hidden = []
    hidden_dropped = bee_emit.drop_hidden(soup.body or soup, page_bg=body_bg, removed_text=colour_hidden)
    soup.smooth()
    encoded = bee_emit.hidden_tags(raw, soup)
    rules = head_rules(soup)
    # content width = most common max-width on inline style attributes (not media queries)
    widths = [int(w) for w in re.findall(r'style="[^"]*?max-width:\s*(\d+)px', raw)]
    width = max(set(widths), key=widths.count) if widths else 600
    link_color = rules.get("a", {}).get("color", "#0000EE")

    rows = []
    for ri, row in enumerate(soup.select("div.kl-row")):
        cols = []
        for col in row.find_all("div", class_="kl-column", recursive=False):
            m = re.search(r"width:\s*([\d.]+)%", col.get("style", ""))
            pct = float(m.group(1)) if m else 100.0
            col_px = f"{int(width * pct / 100)}px"
            blocks = []
            for w in col.find_all("div", class_="component-wrapper", recursive=False):
                blocks += parse_block(w, warnings, col_px)
            cols.append({"pct": pct, "blocks": blocks})
        rows.append({"background": section_background(row), "columns": cols})

    # klaviyo branding / pixels are outside kl-rows and are dropped by construction
    fonts = sorted(set(re.findall(r"font-family:\s*['\"]?([A-Za-z][\w ]+?)['\"]?[,;]", raw)))
    model = {"source": path, "width": width, "body_background": body_bg, "link_color": link_color,
             "head_rules": rules, "rows": rows, "encoded_tags": encoded, "colour_hidden_text": colour_hidden,
             "plain_tags": sorted(bee_emit.plain_tags(raw)),
             "default_font": rules.get("h1", {}).get("font-family", "Arial, sans-serif")}
    os.makedirs(out_dir, exist_ok=True)
    bee_emit.write_text(os.path.join(out_dir, "model.json"), json.dumps(model, indent=1))

    # ---------------- report
    text_all = raw
    tags = sorted(set(m.strip() for m in re.findall(r"\{[{%].*?[}%]\}", text_all, re.S)))
    imgs = sorted(set(re.findall(r'src="(https?://[^"]+)"', raw)))
    imgs = [u for u in imgs if "/branding/" not in u]  # 'Powered by Klaviyo' badge is dropped
    klaviyo_imgs = [u for u in imgs if re.search(r"klaviyo|d3k81ch9hvuctc\.cloudfront\.net", u)]
    vis_diff = []
    for ri, r in enumerate(rows):
        for ci, c in enumerate(r["columns"]):
            d = [BeautifulSoup(b.get("html", b.get("label", "")), "html.parser").get_text(" ", strip=True)
                 for b in c["blocks"] if b["visibility"] == "desktop"]
            m_ = [BeautifulSoup(b.get("html", b.get("label", "")), "html.parser").get_text(" ", strip=True)
                  for b in c["blocks"] if b["visibility"] == "mobile"]
            for t in d:
                if t and t not in m_:
                    vis_diff.append(f"row {ri} col {ci}: desktop-only content not in mobile version: '{t[:70]}'")
            for t in m_:
                if t and t not in d:
                    vis_diff.append(f"row {ri} col {ci}: mobile-only content not in desktop version: '{t[:70]}'")
    plain = soup.get_text(" ", strip=True)
    codes = sorted(set(re.findall(r"\b(?:code|coupon|promo)\b[^A-Za-z0-9]{0,20}([A-Z0-9][A-Z0-9_-]{3,})", plain, re.I)))
    report = {
        "rows": len(rows),
        "blocks": sum(len(c["blocks"]) for r in rows for c in r["columns"]),
        "width_px": width,
        "klaviyo_tags": tags,
        "uses_event_data": bool(re.search(r"\{[{%][^}%]*\bevent\b", raw)),
        "uses_catalog_lookup": "{% catalog" in raw,
        "uses_coupon": "coupon_code" in raw,
        "images_total": len(imgs),
        "images_on_klaviyo_cdn": klaviyo_imgs,
        "fonts_used": fonts,
        "klaviyo_font_import": bool(re.search(r"static-forms\.klaviyo\.com", raw)),
        "hardcoded_codes": codes,
        "personalisation_candidates": bee_emit.find_sections(rows),
        "placeholder_copy": bool(re.search(r"lorem ipsum|\bHEADLINE\b|ADD YOUR CTA|Product Title", plain, re.I)),
        "desktop_mobile_differences": vis_diff,
        "template_tags_hidden_by_encoding": encoded,
        "hidden_elements_dropped": hidden_dropped,
        "personal_data_from_sent_copy": bee_emit.personal_data(str(soup.body or soup)),
        "warnings": sorted(set(warnings + ([f"{len(encoded)} template tag(s) were hidden in the export as HTML or URL "
                                            "encoding; the build refuses them until they're removed from the export"]
                                           if encoded else []))),
    }
    bee_emit.say(json.dumps(report, indent=1, ensure_ascii=False))

# ----------------------------------------------------------------------------------------------
# TRANSLATE: Klaviyo template language -> Bloomreach Jinja
# ----------------------------------------------------------------------------------------------
# Fallbacks for customer properties printed without a default (Bloomreach prints None for an empty one).
# mapping.fallbacks overrides these per property; anything else falls back to ''.
DEFAULT_FALLBACKS = {"first_name": "friend"}


class Translator:
    def __init__(self, mapping, plain=None):
        self.m = mapping
        # tags that were in the export as plain text; block text may only bring in those (None: not checked)
        self.plain = set(plain) if plain is not None else None
        self.log = {}
        self.errors = []
        self.warnings = []
        self.emitted = set()  # every template tag this Translator wrote; the build refuses any other

    def note(self, rule, n=1):
        if n:
            self.log[rule] = self.log.get(rule, 0) + n

    def prop(self, kprop):
        """Klaviyo profile property -> Bloomreach customer expression."""
        std = self.m.get("customer_properties", {})
        custom = self.m.get("custom_properties", {})
        if kprop in std:
            p = std[kprop]
        elif kprop in custom:
            p = custom[kprop]
        else:
            p = kprop
            self.warnings.append(f"Profile property '{kprop}' has no confirmed Bloomreach mapping; used '{p}' as-is")
        if p is None:
            self.warnings.append(f"Profile property '{kprop}' does not exist in the project; replaced with empty value")
            return "''"
        return f"customer.{p}" if re.fullmatch(r"[A-Za-z_]\w*", p) else f"customer['{p}']"

    def django_filters(self, s):
        s2 = re.sub(r"\|\s*default:\s*(['\"])(.*?)\1", r" | default(\1\2\1, true)", s)
        s2 = re.sub(r"\|\s*default:\s*([\w.]+)", r" | default(\1, true)", s2)
        s2 = re.sub(r"\|\s*floatformat:\s*0\b", r" | float | round(0) | int", s2)
        s2 = re.sub(r"\|\s*floatformat:\s*(\d+)", r" | float | round(\1)", s2)
        s2 = re.sub(r"\|\s*floatformat\b", r" | float | round(1)", s2)
        s2 = re.sub(r"\|\s*lookup:\s*(['\"])(.*?)\1", r"['\2']", s2)
        s2 = re.sub(r"\|\s*truncatechars:\s*(\d+)", r" | truncate(\1)", s2)
        s2 = re.sub(r"\|\s*(upper|lower|title|capitalize|length|trim)\b", r" | \1", s2)
        if s2 != s:
            self.note("Django filter syntax (|default:'x', |lookup:'k', |floatformat) -> Jinja")
        return s2

    def add_fallback(self, mo):
        expr, rest = mo.group(1), mo.group(2).strip()
        if "default(" in rest:
            return mo.group(0)
        prop = re.sub(r"^customer(?:\.|\[')|'\]$", "", expr)
        fb = self.m.get("fallbacks", {}).get(prop, DEFAULT_FALLBACKS.get(prop, ""))
        self.note(f"{{{{ customer.{prop} }}}} with no fallback -> default({fb!r}, true)")
        quoted = "'" + str(fb).replace("\\", "\\\\").replace("'", "\\'") + "'"
        return "{{ %s | default(%s, true)%s }}" % (expr, quoted, " " + rest if rest else "")

    def translate_meta(self, text):
        """Subject and preheader from meta.json: same rules as block text."""
        return self.translate(text or "", from_export=False)

    def translate(self, html, context="text", from_export=True):
        m = self.m
        h = html
        if from_export and self.plain is not None:
            for t in JINJA_RE.findall(h):
                if bee_emit.tag_key(t) not in self.plain:
                    self.errors.append(f"Template tag that isn't in the export as plain text: {t[:80]!r}. It was hidden "
                                       "(encoded, or split around hidden content); remove it from the export and analyze again")

        # profile properties
        def rp_lookup(mo):
            return self.prop(mo.group(2))
        h, n = re.subn(r"person\s*\|\s*lookup:\s*(['\"])(.*?)\1", rp_lookup, h); self.note("person|lookup:'X' -> customer property", n)
        h, n = re.subn(r"\bperson\.(\w+)", lambda mo: self.prop(mo.group(1)), h); self.note("person.<prop> -> customer property", n)
        # Klaviyo shorthand merge tags without person.
        for short in ("first_name", "last_name", "email", "phone_number"):
            h, n = re.subn(r"\{\{\s*" + short + r"\b", "{{ " + self.prop(short), h)
            self.note(f"{{{{ {short} }}}} shorthand -> customer property", n)

        # organization tags
        org = m.get("organization", {})
        for key in ("name", "full_address", "url"):
            pat = r"\{\{\s*organization\." + key + r"\s*\}\}"
            if re.search(pat, h):
                val = org.get(key)
                if val:
                    h = re.sub(pat, lambda _: val, h); self.note(f"organization.{key} -> {val}")
                else:
                    h = re.sub(pat, f"<!-- TODO: {key.replace('_', ' ')} missing in project -->", h)
                    self.errors.append(f"organization.{key} has no Bloomreach value (set a project variable or literal in mapping.organization.{key})")

        # unsubscribe / preferences / web view
        unsub = m.get("unsubscribe_token", "{{ consent.page }}")
        link_style = 'style="color:inherit;text-decoration:underline" data-mce-style="color:inherit;text-decoration:underline"'
        h, n = re.subn(r"\{%\s*unsubscribe\s+(['\"])(.*?)\1\s*%\}", lambda mo: f'<a href="{unsub}" {link_style}>{mo.group(2)}</a>', h); self.note("{% unsubscribe 'text' %} -> unsubscribe link", n)
        h, n = re.subn(r"\{%\s*unsubscribe\s*%\}", f'<a href="{unsub}" {link_style}>Unsubscribe</a>', h); self.note("{% unsubscribe %} -> unsubscribe link", n)
        h, n = re.subn(r"\{%\s*unsubscribe_url\s*%\}", unsub, h); self.note("{% unsubscribe_url %} -> unsubscribe URL", n)
        h, n = re.subn(r"\{%\s*manage_preferences\s+(['\"])(.*?)\1\s*%\}", lambda mo: f'<a href="{unsub}" {link_style}>{mo.group(2)}</a>', h); self.note("{% manage_preferences 'text' %} -> preferences link", n)
        h, n = re.subn(r"\{%\s*manage_preferences\s*%\}", f'<a href="{unsub}" {link_style}>Manage preferences</a>', h); self.note("{% manage_preferences %} -> preferences link", n)
        h, n = re.subn(r"\{%\s*web_view\s+(['\"])(.*?)\1\s*%\}", lambda mo: f'<a href="{{{{ email.view }}}}" {link_style}>{mo.group(2)}</a>', h); self.note("{% web_view 'text' %} -> email.view link", n)
        h, n = re.subn(r"\{%\s*web_view\s*%\}", f'<a href="{{{{ email.view }}}}" {link_style}>View in browser</a>', h); self.note("{% web_view %} -> email.view link", n)
        h, n = re.subn(r"\{%\s*web_view_url\s*%\}", "{{ email.view }}", h); self.note("{% web_view_url %} -> email.view", n)

        # coupons -> vouchers
        def coupon(mo):
            kname = mo.group(2)
            pool = m.get("voucher_pools", {}).get(kname)
            if not pool:
                self.errors.append(f"Klaviyo coupon '{kname}' has no Bloomreach voucher pool in mapping.voucher_pools")
                return f"<!-- TODO voucher pool for Klaviyo coupon '{kname}' -->"
            return "{{ vouchers['%s'].assign_available() }}" % pool
        h, n = re.subn(r"\{%\s*coupon_code\s+(['\"])(.*?)\1\s*%\}", coupon, h); self.note("{% coupon_code 'X' %} -> vouchers['pool'].assign_available()", n)

        # event-driven catalog loops
        cat = m.get("catalog")
        lists = m.get("event_lists", {})
        idf = m.get("event_list_id_field")
        cur = m.get("currency_symbol", "$")
        loop = re.compile(r"\{%\s*for\s+(\w+)\s+in\s+event\.([\w.]+)\s*%\}(.*?)\{%\s*endfor\s*%\}", re.S)
        def rw_loop(mo):
            var, klist, body = mo.group(1), mo.group(2), mo.group(3)
            if "{% catalog" not in body:
                if klist in lists:
                    self.warnings.append(f"Loop over event.{klist} (no catalog lookup) mapped to event.{lists[klist]}; check the item fields inside it")
                    return "{%% for %s in event.%s %%}%s{%% endfor %%}" % (var, lists[klist], body)
                self.errors.append(f"Loop over event.{klist} has no mapping in mapping.event_lists")
                return mo.group(0)
            if not cat:
                self.errors.append("Catalog loop found but mapping.catalog is not set"); return mo.group(0)
            if klist not in lists:
                self.errors.append(f"Catalog loop over event.{klist} has no mapping in mapping.event_lists"); return mo.group(0)
            body = re.sub(r"\{%\s*catalog\s+\w+[^%]*%\}", "", body)
            body = re.sub(r"\{%\s*endcatalog\s*%\}", "", body)
            # The Klaviyo loop variable (e.g. item.Quantity) is the event list entry, which is now
            # "product"; rewrite it before catalog_item -> item, or it would read the catalog item.
            var_re, nv = re.compile(r"\b%s\b(?=\s*[.|\[])" % re.escape(var)), 0
            def rw_var(mo3):
                nonlocal nv
                out, k = var_re.subn("product", mo3.group(0)); nv += k
                return out
            body = JINJA_RE.sub(rw_var, body)  # inside template tags only, never in copy
            if nv:
                self.note(f"loop variable '{var}' inside a catalog loop -> product (the event list entry)", nv)
                self.warnings.append(f"Fields read from the Klaviyo loop variable '{var}' now read 'product' (an entry of "
                                     f"event.{lists[klist]}); check those field names exist on the Bloomreach event")
            fmap = m.get("catalog_fields", {})
            def field(kpath):
                return fmap.get(kpath, kpath)
            body = re.sub(r"\{%\s*currency_format\s+catalog_item\.metadata\s*\|\s*lookup:\s*\"\$price\"\s*%\}",
                          cur + "{{ '%.2f' | format(item." + field("price") + " | float) }}", body)
            body = re.sub(r"\{%\s*currency_format\s+([^%]+?)\s*%\}", lambda mo2: cur + "{{ '%.2f' | format(" + mo2.group(1) + " | float) }}", body)
            for kp in ("featured_image.thumbnail.src", "featured_image.full.src"):
                body = body.replace("catalog_item." + kp, "item." + field("image"))
            body = re.sub(r"catalog_item\.metadata\s*\|\s*lookup:\s*\"\$(\w+)\"", lambda mo2: "item." + field(mo2.group(1)), body)
            body = re.sub(r"catalog_item\.(\w+)", lambda mo2: "item." + field(mo2.group(1)), body)
            pid = f"product.{idf}" if idf else "product"
            agg = m.get("event_list_aggregates", {}).get(klist)
            if agg:
                source = "aggregates['%s']" % agg
                self.note("cart loop reads the 'latest cart' aggregate (current cart, works in preview and after waits)")
            else:
                source = "event.%s" % lists[klist]
                self.warnings.append(
                    f"Cart loop reads the triggering event (event.{lists[klist]}), so each run shows only that event's snapshot "
                    "and previews may show a single item. Prefer an aggregate of the last cart event's list "
                    "(mapping.event_list_aggregates) — see references/klaviyo-syntax.md.")
            # An empty aggregate renders as the string 'None', which is truthy, so guard before looping.
            return ("{%% if %s and %s != 'None' %%}{%% for product in %s %%}{%% set item = catalogs.%s.item_by_id(%s) %%}"
                    "{%% if item %%}%s{%% endif %%}{%% endfor %%}{%% endif %%}"
                    % (source, source, source, cat, pid, body))
        h, n = loop.subn(rw_loop, h); self.note("event loop + {% catalog %} -> catalogs.<catalog>.item_by_id()", n)
        h, n = re.subn(r"\{%\s*currency_format\s+([^%]+?)\s*%\}", lambda mo: cur + "{{ '%.2f' | format(" + mo.group(1) + " | float) }}", h); self.note("{% currency_format x %} -> formatted number", n)

        # remaining event.* references
        for ev in sorted(set(re.findall(r"\bevent(?:\.[\w.]+|\s*\|\s*lookup:\s*['\"][^'\"]+['\"])", h))):
            if not ev.startswith("event.product_list") and not any(ev == f"event.{v}" for v in lists.values()):
                self.warnings.append(f"Trigger-event reference '{ev}' kept; confirm the property exists on the Bloomreach trigger event")

        # Django filter syntax inside Jinja delimiters only
        h = re.sub(r"\{\{.*?\}\}|\{%.*?%\}", lambda mo: self.django_filters(mo.group(0)), h, flags=re.S)

        # Klaviyo prints an empty property as nothing; Bloomreach prints None. Give every customer property
        # printed without a default one: mapping.fallbacks, else DEFAULT_FALLBACKS, else ''.
        h = re.sub(r"\{\{\s*(customer(?:\.\w+|\['[^']*'\]))\s*((?:\|[^}]*)?)\}\}", self.add_fallback, h)

        # lint for leftovers
        for bad, msg in ((r"\{%\s*(catalog|endcatalog|unsubscribe|web_view|coupon_code|currency_format|manage_preferences|include|firstof|with|endwith)\b", "Untranslated Klaviyo tag"),
                         (r"\bperson\b[.|]", "Untranslated Klaviyo person reference"),
                         (r"\borganization\.", "Untranslated organization tag"),
                         (r"\|\s*\w+:", "Django-style filter argument"),
                         (r"\{\{\s*voucher\(", "Invalid voucher syntax (use vouchers['pool'].assign_available())")):
            scope = h if msg.startswith(("Untranslated Klaviyo tag", "Invalid voucher")) else " ".join(re.findall(r"\{\{.*?\}\}|\{%.*?%\}", h, re.S))
            for hit in re.finditer(bad, scope):
                self.errors.append(f"{msg}: {scope[max(0, hit.start()-20):hit.end()+40]!r}")
        self.emitted |= set(JINJA_RE.findall(h))
        return h

# ----------------------------------------------------------------------------------------------
def build(args):
    model, mapping, meta = bee_emit.read_json(args.model), bee_emit.read_json(args.mapping), bee_emit.read_json(args.meta)
    bee_emit.build(args, model, mapping, meta, Translator(mapping, model.get("plain_tags")), esp_cdn=KLAVIYO_CDN)


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # names and copy can hold any character; Windows consoles default to cp1252
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze", help="parse a Klaviyo export into model.json and print the migration report")
    a.add_argument("export", help="the Klaviyo HTML export")
    a.add_argument("--out-dir", required=True, help="folder for model.json (in your working folder)")
    a.add_argument("--venv", help="venv created by setup; the script re-runs itself with its Python")
    bee_emit.add_shared_commands(sub)
    args = ap.parse_args()
    if args.cmd == "analyze":
        analyze(args.export, args.out_dir)
    elif args.cmd == "build":
        build(args)
    elif args.cmd == "render-check":
        bee_emit.render_check(args)
    elif args.cmd == "verify":
        bee_emit.verify(args)


if __name__ == "__main__":
    main()
