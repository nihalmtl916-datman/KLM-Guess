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
        assert '<html lang="en">' in html, p
        assert re.search(r"<title>[^<]{10,}</title>", html), p
        assert re.search(r'<meta name="description" content="[^"]{30,}">', html), p
        assert '<link rel="canonical" href="https://klm-guess.pages.dev/' in html, p
        assert "not affiliated with the Government of Kerala" in html, p
        assert 'loading="lazy"' in html and 'alt="' in html, p
        assert "ad-slot" not in html, p  # ads off by default
        assert 'name="robots"' not in html, p


def test_canonical_matches_path(site):
    page = (site / "result" / DRAWS[0] / "index.html").read_text()
    assert f'href="https://klm-guess.pages.dev/result/{DRAWS[0]}/"' in page


def test_bumper_tiers_render(site):
    page = (site / "result" / "2026-09-26" / "index.html").read_text()
    assert "Thiruvonam Bumper BR-111" in page
    assert page.count('class="tier"') == 10
    assert "₹30,00,00,000" in page


def test_sitemap_and_robots(site):
    sitemap = (site / "sitemap.xml").read_text()
    for d in DRAWS:
        assert f"/result/{d}/</loc>" in sitemap
    assert "404" not in sitemap
    assert "Sitemap: https://klm-guess.pages.dev/sitemap.xml" in (site / "robots.txt").read_text()


def test_search_data(site):
    for d in DRAWS:
        data = json.loads((site / "data" / "draws" / f"{d}.json").read_text())
        assert data["tiers"][0]["tier"] == "1st"
        assert "raw_text" not in data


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
