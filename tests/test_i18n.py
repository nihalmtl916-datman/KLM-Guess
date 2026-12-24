"""Malayalam pages under /ml/: the keyword rule, twins, hreflang, the language
switch, the sitemap, the font and the guessing pages."""
import json
import re
import sys
import tomllib
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import build_site  # noqa: E402
from test_guessday import run_js  # noqa: E402

BASE = "https://klm-guess.nihalmtl916.workers.dev"
EN = tomllib.loads((ROOT / "i18n" / "en.toml").read_text())
ML = tomllib.loads((ROOT / "i18n" / "ml.toml").read_text())


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    out = tmp_path_factory.mktemp("i18n")
    build_site.build(out=out, show_ads=False, noindex=False,
                     now=datetime(2026, 12, 24, 17, 0, tzinfo=ZoneInfo("Asia/Kolkata")))
    return out


def url_path(site, f):
    rel = "/" + str(f.relative_to(site).parent).replace(".", "")
    return (rel.rstrip("/") + "/").replace("//", "/")


def en_pages(site):
    return sorted(f for f in site.rglob("index.html") if f.relative_to(site).parts[0] != "ml")


def twin(site, f):
    return site / "ml" / f.relative_to(site)


def head(html, tag):
    m = re.search(tag, html)
    return m[1] if m else None


# --- Keyword rule ------------------------------------------------------------------

KEYWORD_KEYS = ["nav_latest", "nav_archive", "nav_search", "nav_guessing", "latest_heading",
                "archive_heading", "search_heading", "first", "cons", "prize", "strip_today",
                "strip_yesterday", "guess_today", "guess_tomorrow", "guess_title",
                "guess_kicker", "guess_over", "guess_coming_at", "all_draws_of"]


def test_ml_file_sets_only_supporting_text():
    assert set(ML) <= build_site.ML_KEYS
    assert not set(KEYWORD_KEYS) & build_site.ML_KEYS
    assert set(build_site.ML_KEYS) <= set(EN)          # every Malayalam key has an English one
    for key, value in ML.items():                       # really Malayalam, same placeholders
        text = " ".join(value) if isinstance(value, list) else value
        assert re.search("[\u0d00-\u0d7f]", text) or key in ("check_full_match",), key
        en = " ".join(EN[key]) if isinstance(EN[key], list) else EN[key]
        assert set(re.findall(r"\{\w+\}", text)) <= set(re.findall(r"\{\w+\}", en)), key


def test_build_refuses_a_keyword_key_in_ml(tmp_path, monkeypatch):
    (tmp_path / "i18n").mkdir()
    (tmp_path / "i18n" / "en.toml").write_text('nav_latest = "Latest result"\n')
    (tmp_path / "i18n" / "ml.toml").write_text('nav_latest = "പുതിയ ഫലം"\n')
    monkeypatch.setattr(build_site, "ROOT", tmp_path)
    with pytest.raises(SystemExit, match="nav_latest"):
        build_site.load_text("ml")


def test_titles_descriptions_headings_and_menu_stay_english(site):
    for f in en_pages(site):
        en, ml = f.read_text(), twin(site, f).read_text()
        for tag in (r"<title>(.*?)</title>", r'<meta name="description" content="([^"]*)"',
                    r"<h1[^>]*>(.*?)</h1>", r'<nav aria-label="Main">(.*?)</nav>'):
            a, b = head(en, re.compile(tag, re.S)), head(ml, re.compile(tag, re.S))
            assert a == b.replace('href="/ml/', 'href="/'), (f, tag)
        assert not re.search("[\u0d00-\u0d7f]", head(ml, r"<title>(.*?)</title>")), f


def test_result_page_supporting_text_is_malayalam(site):
    ml = (site / "ml" / "result" / "2026-12-20" / "index.html").read_text()
    assert "1st Prize" in ml and "Consolation Prize" in ml          # prize names: English
    assert "MN 608673" in ml and "₹1,00,00,000" in ml               # numbers unchanged
    assert ML["footer_note_before"] in ml and "Information only." not in ml
    assert "എല്ലാ 11 ടിക്കറ്റുകളും കാണുക" in ml


# --- Twins, lang, hreflang, the switch ------------------------------------------------

def test_every_page_has_a_malayalam_twin(site):
    en = {f.relative_to(site) for f in en_pages(site)}
    ml = {f.relative_to(site / "ml") for f in (site / "ml").rglob("index.html")}
    assert en == ml and len(en) > 100
    assert not (site / "ml" / "404.html").exists()


def test_lang_canonical_hreflang_and_switch(site):
    for f in en_pages(site):
        path = url_path(site, f)
        for lang, html in (("en", f.read_text()), ("ml", twin(site, f).read_text())):
            own = BASE + ("/ml" if lang == "ml" else "") + path
            assert f'<html lang="{lang}"' in html, f
            assert f'<link rel="canonical" href="{own}">' in html, f
            assert f'<link rel="alternate" hreflang="en" href="{BASE}{path}">' in html, f
            assert f'<link rel="alternate" hreflang="ml" href="{BASE}/ml{path}">' in html, f
            assert f'<link rel="alternate" hreflang="x-default" href="{BASE}{path}">' in html, f
            other = "ml" if lang == "en" else "en"
            href = ("/ml" + path) if other == "ml" else path
            label = "മലയാളം" if other == "ml" else "English"
            assert (f'<a class="lang-switch" href="{href}" hreflang="{other}" lang="{other}" '
                    f'data-set-lang="{other}" onclick="try{{localStorage.setItem(\'lang\',\'{other}\')}}'
                    f'catch(e){{}}">{label}</a>') in html, f


def test_saved_choice_redirects_only_the_english_home(site):
    script = 'if(localStorage.getItem("lang")==="ml")location.replace("/ml/")'
    assert script in (site / "index.html").read_text()
    for f in [*en_pages(site)[1:], *(site / "ml").rglob("*.html")]:
        if f != site / "index.html":
            assert "location.replace" not in f.read_text(), f


def test_malayalam_links_stay_in_malayalam(site):
    for f in (site / "ml").rglob("index.html"):
        html = f.read_text()
        for href in re.findall(r'href="(/[^"]*)"', html):
            if href.startswith(("/static/", "/ml/")):
                continue
            assert 'class="lang-switch" href="' + href in html, (f, href)   # only the switch


def test_sitemap_lists_both_languages(site):
    sm = (site / "sitemap.xml").read_text()
    locs = re.findall(r"<loc>([^<]+)</loc>", sm)
    en = [u for u in locs if not u.startswith(BASE + "/ml/")]
    ml = [u for u in locs if u.startswith(BASE + "/ml/")]
    assert len(en) == len(ml) == len(en_pages(site))
    assert {u.replace(BASE + "/ml", BASE) for u in ml} == set(en)
    assert sm.count('hreflang="ml"') == len(locs) == sm.count('hreflang="x-default"')
    assert f"{BASE}/ml/guessing/today/" in locs and f"{BASE}/ml/privacy/" in locs


# --- Font ------------------------------------------------------------------------------

def test_small_self_hosted_font_with_fallback(site):
    font = site / "static" / "fonts" / "noto-sans-malayalam-400.woff2"
    assert font.read_bytes()[:4] == b"wOF2" and font.stat().st_size < 30_000
    assert (site / "static" / "fonts" / "OFL.txt").exists()
    css = (site / "static" / "css" / "site.css").read_text()
    assert "font-display:swap" in css and "unicode-range:U+D00-D7F" in css.replace(" ", "")
    rule = re.search(r'html\[lang="?ml"?\] body\{font-family:([^}]*)\}', css)[1].replace('"', "")
    assert "KLM Malayalam,Noto Sans Malayalam" in rule      # web font, then the phone's own
    assert "line-height:1.75" in css and "overflow-wrap:anywhere" in css


# --- Guessing --------------------------------------------------------------------------

def test_malayalam_guessing_pages(site):
    for name in ("today", "tomorrow"):
        html = (site / "ml" / "guessing" / name / "index.html").read_text()
        data = json.loads(re.search(r'id="guess-data">(.*?)</script>', html, re.S)[1])
        assert data["lp"] == "/ml" and data["page"] == name
        assert ('<a href="/ml/guessing/today/"' in html and '<a href="/ml/guessing/tomorrow/"' in html)
        assert ML["guess_disclaimer"] in html
        assert "<title>Kerala Lottery Guessing " + name.title() in html
    today = (site / "ml" / "guessing" / "today" / "index.html").read_text()
    # 24 Dec, 5 PM: the result is saved, so a button to tomorrow (Malayalam label)
    assert f'<a class="guess-btn" href="/ml/guessing/tomorrow/">{ML["guess_to_tomorrow"]}</a>' in today
    data = json.loads(re.search(r'id="guess-data">(.*?)</script>', today, re.S)[1])
    # the same switching rules run in the browser for /ml/ (midnight rollover)
    got = run_js([{"page": "today", "today": "2026-12-25", "now": 5, "guesses": data["guesses"],
                   "results": data["results"], "cfg": data}])
    assert got[0][:2] == ["numbers" if any(g["date"] == "2026-12-25" for g in data["guesses"])
                          else "none", "2026-12-25"]


def test_malayalam_guessing_redirects(site):
    rules = [line.split() for line in (site / "_redirects").read_text().splitlines()]
    assert ["/ml/guessing/", "/ml/guessing/today/", "301"] in rules
    assert ["/ml/guessing", "/ml/guessing/today/", "301"] in rules
    sources = {r[0] for r in rules}
    for page in ("/ml/guessing/today/", "/ml/guessing/tomorrow/", "/ml/guessing/today"):
        assert page not in sources


# --- Every Malayalam character and combination is in the font -------------------------

FONT = ROOT / "static" / "fonts" / "noto-sans-malayalam-400.woff2"
MALAYALAM_RUN = re.compile("[\u0d00-\u0d7f\u200c\u200d]+")


def ml_strings():
    """All Malayalam text the site can show: every ml.toml value, plus the switch label."""
    out = ["മലയാളം"]
    for value in ML.values():
        out += value if isinstance(value, list) else [value]
    return out


def shape(text):
    """Glyph ids HarfBuzz picks for text with the site's font (0 = missing glyph)."""
    import io
    import uharfbuzz as hb
    from fontTools.ttLib import TTFont
    font = TTFont(FONT)
    font.flavor = None  # HarfBuzz here reads plain OpenType
    raw = io.BytesIO()
    font.save(raw)
    hbfont = hb.Font(hb.Face(raw.getvalue()))
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(hbfont, buf, {})
    return [g.codepoint for g in buf.glyph_infos]


def test_font_has_every_malayalam_character_used():
    from fontTools.ttLib import TTFont
    cmap = TTFont(FONT).getBestCmap()
    used = {ch for s in ml_strings() for run in MALAYALAM_RUN.findall(s) for ch in run}
    missing = sorted(f"U+{ord(c):04X} {c}" for c in used if ord(c) not in cmap)
    assert not missing, f"the font lacks: {missing}"


def test_font_shapes_every_malayalam_word():
    """HarfBuzz (the shaper Chrome and Android use) must give no missing glyph (.notdef)
    and no dotted circle (a broken vowel sign or virama) for any word: so every chillu,
    conjunct and vowel-sign combination used is covered by the font."""
    words = sorted({w for s in ml_strings() for w in MALAYALAM_RUN.findall(s)})
    text = " ".join(words)
    from fontTools.ttLib import TTFont
    tt = TTFont(FONT)
    dotted = tt.getGlyphID(tt.getBestCmap()[0x25CC])  # the dotted circle HarfBuzz inserts
    for word in words:
        glyphs = shape(word)
        assert 0 not in glyphs, f"missing glyph in {word}"
        assert dotted not in glyphs, f"broken combination in {word}"


def test_built_malayalam_pages_use_only_ml_toml_text(site):
    """No Malayalam on the pages that the font tests above did not check."""
    known = {w for s in ml_strings() for w in MALAYALAM_RUN.findall(s)}
    for f in site.rglob("*.html"):
        for w in MALAYALAM_RUN.findall(f.read_text()):
            assert w in known, (f, w)
