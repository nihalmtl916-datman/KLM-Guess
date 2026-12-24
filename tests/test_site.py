"""Site build tests: every page has the basics; one page per saved draw."""

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_site  # noqa: E402

DRAWS = sorted(json.loads(f.read_text())["draw_date"]
               for f in (ROOT / "data" / "results").glob("*.json"))


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    out = tmp_path_factory.mktemp("site")
    build_site.build(out=out, show_ads=False, noindex=False)
    return out


def pages(site):
    return sorted(p for p in site.rglob("*.html"))


def test_one_page_per_draw(site):
    built = sorted(p.parent.name for p in (site / "result").glob("*/index.html"))
    assert built == DRAWS


def test_every_page_has_the_basics(site):
    for p in pages(site):
        html = p.read_text()
        ml = p.relative_to(site).parts[0] == "ml"
        assert f'<html lang="{'ml' if ml else 'en'}"' in html, p
        assert re.search(r"<title>[^<]{10,}</title>", html), p
        assert re.search(r'<meta name="description" content="[^"]{30,}">', html), p
        assert '<link rel="canonical" href="https://klm-guess.nihalmtl916.workers.dev/' in html, p
        assert ("കേരള സർക്കാരുമായി ബന്ധമില്ല" if ml
                else "not affiliated with the government of kerala") in html.lower(), p
        assert "ad-slot" not in html, p  # ads off by default
        assert 'name="robots"' not in html, p


def test_canonical_matches_path(site):
    page = (site / "result" / DRAWS[0] / "index.html").read_text()
    assert f'href="https://klm-guess.nihalmtl916.workers.dev/result/{DRAWS[0]}/"' in page


def test_bumper_tiers_render(site):
    page = (site / "result" / "2026-09-26" / "index.html").read_text()
    assert "Thiruvonam Bumper BR-111" in page
    assert len(re.findall(r'class="tier( tier-first| tier-cons)?"', page)) == 10
    assert "₹30,00,00,000" in page


def test_sitemap_and_robots(site):
    sitemap = (site / "sitemap.xml").read_text()
    for d in DRAWS:
        assert f"/result/{d}/</loc>" in sitemap
    assert "404" not in sitemap
    assert "Sitemap: https://klm-guess.nihalmtl916.workers.dev/sitemap.xml" in (site / "robots.txt").read_text()


def test_search_data(site):
    for d in DRAWS:
        data = json.loads((site / "data" / "draws" / f"{d}.json").read_text())
        assert data["tiers"][0]["tier"] == "1st"
        assert "raw_text" not in data


def test_menu(site):
    html = (site / "index.html").read_text()
    nav = re.search(r'<nav aria-label="Main">(.*?)</nav>', html, re.S)[1]
    assert re.findall(r">([^<]+)</a>", nav) == ["Latest result", "Archive", "Search", "Guessing"]


def test_css_colours_are_black_white_and_card_grey(site):
    css = (site / "static" / "css" / "site.css").read_text()
    css = css.replace("rgb(from red r g b)", "")  # Tailwind's feature test, not a colour
    colours = set(re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)|oklch\([^)]*\)|hsla?\([^)]*\)", css))
    for c in colours:
        # black, white, the card grey, or black/white with transparency (shadows, header)
        assert c in {"#000", "#fff", "#f5f5f7"} or re.fullmatch(r"#(000000|ffffff)[0-9a-f]{2}|#000[0-9a-f]|#fff[0-9a-f]", c), c
    assert "#f5f5f7" in colours
    assert "gradient" not in css


def test_strip_and_inline_check_on_draw_pages(site):
    newest = DRAWS[-3:][::-1]
    for d in [None] + DRAWS[-5:]:
        page = site / ("index.html" if d is None else f"result/{d}/index.html")
        html = page.read_text()
        strip = re.search(r'<nav class="strip".*?</nav>', html, re.S)[0]
        assert re.findall(r'data-date="([\d-]+)"', strip) == newest, page
        current = re.findall(r'data-date="([\d-]+)" aria-current="page"', strip)
        assert current == ([newest[0]] if d is None else [d] if d in newest else []), page
        here = newest[0] if d is None else d
        assert f'<form class="ticket-check" data-draw="draw-{here}"' in html, page
        data = json.loads(re.search(rf'id="draw-{here}">(.*?)</script>', html)[1])
        assert data["date"] == here and data["tiers"][0]["tier"] == "1st"


def test_strip_labels_have_no_year(site):
    strip = re.search(r'<nav class="strip".*?</nav>', (site / "index.html").read_text(), re.S)[0]
    labels = re.findall(r'<span class="sd">([^<]+)<', strip)
    assert len(labels) == 3
    for text in labels:
        assert re.fullmatch(r"\d{1,2} [A-Z][a-z]{2}", text), text  # "18 Dec"


def test_placeholder_when_no_lottery_image(site):
    html = (site / "result" / "2026-12-12" / "index.html").read_text()
    assert '<div class="lottery-image placeholder" role="img" aria-label="Karunya lottery">Karunya</div>' in html
    assert "og:image\" content=\"https://klm-guess.nihalmtl916.workers.dev/static/img/share.jpg" in html


def test_lottery_image_used_when_present(tmp_path, monkeypatch):
    real = build_site.lottery_image
    monkeypatch.setattr(build_site, "lottery_image", lambda slug, name, images: (
        {"src": "/static/img/lottery/karunya", "share": "static/img/lottery/karunya-share.jpg",
         "alt": "Karunya lottery ticket"} if slug == "karunya" else real(slug, name, images)))
    build_site.build(out=tmp_path, show_ads=False, noindex=False)
    html = (tmp_path / "result" / "2026-12-12" / "index.html").read_text()
    assert 'srcset="/static/img/lottery/karunya-600.webp 600w' in html
    assert 'fetchpriority="high"' in html and 'loading="lazy"' not in html
    assert 'alt="Karunya lottery ticket"' in html
    assert "https://klm-guess.nihalmtl916.workers.dev/static/img/lottery/karunya-share.jpg" in html
    lottery = (tmp_path / "lottery" / "karunya" / "index.html").read_text()
    assert "karunya-1200.webp" in lottery


def test_css_compiled_by_tailwind(site):
    css = (site / "static" / "css" / "site.css").read_text()
    assert css.startswith("/*! tailwindcss") and css.count("\n") <= 2  # Tailwind output, minified
    for cls in [".tier-first", ".strip", ".ticket-check", ".check-close", ".match mark"]:
        assert cls in css, cls
    assert not (site / "static" / "css" / "tailwind.css").exists()  # source isn't served


def test_noindex_switch(tmp_path):
    build_site.build(out=tmp_path, noindex=True)
    for p in pages(tmp_path):
        assert '<meta name="robots" content="noindex">' in p.read_text(), p
    assert (tmp_path / "robots.txt").read_text() == "User-agent: *\nDisallow: /\n"
    assert not (tmp_path / "sitemap.xml").exists()


def test_noindex_is_on_by_default():
    import tomllib
    assert tomllib.loads((ROOT / "site.toml").read_text())["seo"]["noindex"] is True


def test_ad_switch_shows_three_slots(tmp_path):
    build_site.build(out=tmp_path, show_ads=True)
    page = (tmp_path / "result" / DRAWS[-1] / "index.html").read_text()
    assert re.findall(r'data-ad-slot="(\w+)"', page) == ["top", "mid", "end"]


def test_draw_date_line_has_year_and_time_kept_together(site):
    html = (site / "result" / DRAWS[-1] / "index.html").read_text()
    assert re.search(r'</time> <span class="nw">· 3:00 PM</span>', html)
    assert re.search(r'<time datetime="[\d-]+">[A-Z][a-z]+day, \d{1,2} [A-Z][a-z]+ 20\d\d</time>', html)


def test_strip_uses_short_names(site):
    html = (site / "index.html").read_text()
    strip = re.search(r'<nav class="strip".*?</nav>', html, re.S)[0]
    names = re.findall(r'<span class="sl">([^<]+)<', strip)
    assert len(names) == 3 and "Suvarna Keralam" not in names
    assert build_site.SHORT_NAMES["suvarna-keralam"] == "Suvarna"


def test_consolation_number_shown_once_with_all_tickets_in_text(site):
    for d in DRAWS[-5:]:
        html = (site / "result" / d / "index.html").read_text()
        data = json.loads(re.search(rf'id="draw-{d}">(.*?)</script>', html)[1])
        cons = next((t for t in data["tiers"] if t["tier"] == "Cons"), None)
        if not cons or len(cons.get("tickets", [])) < 2:
            continue
        group = re.search(r'<div class="cons-group">(.*?)</div>', html, re.S)[1]
        number = cons["tickets"][0].split()[-1]
        assert group.count(f'<span class="ticket">{number}<') == 1   # the number once, large
        # every full ticket in a standard collapsed section, not hidden with CSS
        details = re.search(r'<details class="all-tickets"><summary>Show all (\d+) tickets</summary>(.*?)</details>', group, re.S)
        assert details and int(details[1]) == len(cons["tickets"])
        assert re.findall(r"<li>([A-Z]{2} \d{6})</li>", details[2]) == cons["tickets"]
        assert "sr-only" not in html
        break
    else:
        raise AssertionError("no consolation tier found")
