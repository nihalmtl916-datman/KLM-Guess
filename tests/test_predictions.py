"""Predictions: generation rules, scoring and pages (no network)."""

import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_site  # noqa: E402
import daily  # noqa: E402
import predict  # noqa: E402

IST = predict.IST
NOW = datetime(2026, 12, 19, 21, 0, tzinfo=IST)


# --- Generation -------------------------------------------------------------------

def test_numbers_count_range_and_uniqueness():
    for _ in range(200):
        nums = predict.make_numbers(30)
        assert len(nums) == 30 and len(set(nums)) == 30
        assert all(re.fullmatch(r"\d{4}", n) for n in nums)


def test_numbers_cover_the_whole_range():
    seen = {n for _ in range(400) for n in predict.make_numbers(30)}
    assert "0000" <= min(seen) < "0300" and max(seen) > "9700"  # leading zeros kept


def test_per_draw_setting_is_30():
    assert predict.per_draw() == 30


def test_file_contents(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    path, _ = predict.generate(date(2026, 12, 20), "SAMRUDHI", 30, NOW, tmp_path)
    assert path.name == "2026-12-20-samrudhi.json"
    p = json.loads(path.read_text())
    assert p["draw_date"] == "2026-12-20" and p["lottery"] == "SAMRUDHI" and p["count"] == 30
    assert len(p["numbers"]) == 30
    assert p["generated_at_utc"] == "2026-12-19T15:30:00+00:00"
    assert p["generated_at_ist"] == "2026-12-19T21:00:00+05:30"
    assert p["run_url"] == "https://github.com/o/r/actions/runs/123"


def test_never_overwrites(tmp_path):
    first, _ = predict.generate(date(2026, 12, 20), "SAMRUDHI", 30, NOW, tmp_path)
    before = first.read_text()
    again, msg = predict.generate(date(2026, 12, 20), "SAMRUDHI", 30, NOW, tmp_path)
    assert again is None and "Already made" in msg and first.read_text() == before
    other, _ = predict.generate(date(2026, 12, 20), "KARUNYA", 30, NOW, tmp_path)  # same day
    assert other is None and len(list(tmp_path.glob("*.json"))) == 1


def r(day, lottery, nxt, code="X-1"):
    return {"draw_date": day, "lottery": lottery, "next_draw_date": nxt, "draw_code": code}


SUNDAYS = [r(f"2026-11-{d}", "SAMRUDHI", f"2026-11-{d + 7}") for d in (15, 22)] + [
    r("2026-11-29", "SAMRUDHI", "2026-12-06"), r("2026-12-06", "SAMRUDHI", "2026-12-13"),
    r("2026-12-13", "SAMRUDHI", "2026-12-20")]


def test_tomorrow_needs_pattern_and_next_date():
    assert predict.tomorrows_lottery(date(2026, 12, 20), SUNDAYS) == "SAMRUDHI"


def test_cant_tell_when_next_date_disagrees():
    moved = SUNDAYS[:-1] + [r("2026-12-13", "SAMRUDHI", "2026-12-27")]
    with pytest.raises(predict.CantTell, match="2026-12-27"):
        predict.tomorrows_lottery(date(2026, 12, 20), moved)


def test_cant_tell_without_pattern():
    mixed = SUNDAYS[:-1] + [r("2026-12-13", "KARUNYA", "2026-12-20")]
    with pytest.raises(predict.CantTell, match="pattern"):
        predict.tomorrows_lottery(date(2026, 12, 20), mixed)


def test_cant_tell_skips_and_alerts(tmp_path, monkeypatch):
    monkeypatch.setattr(predict, "PREDICTIONS_DIR", tmp_path / "p")
    monkeypatch.setattr(predict, "load_results", lambda: [])
    out = tmp_path / "gh"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    assert predict.main([]) == 0
    o = dict(line.split("=", 1) for line in out.read_text().splitlines())
    assert o["alert"] == "true" and o["saved"] == "false" and "skipped" in o["message"]
    assert not (tmp_path / "p").exists()


def test_never_for_a_draw_already_drawn(tmp_path, monkeypatch):
    monkeypatch.setattr(predict, "PREDICTIONS_DIR", tmp_path)
    assert predict.main(["--lottery", "KARUNYA", "--date", "2026-12-19"]) == 1  # result saved (and past)
    results = tmp_path / "results"
    results.mkdir()
    (results / "2099-01-02-XX-1.json").write_text("{}")
    monkeypatch.setattr(predict, "RESULTS_DIR", results)
    assert predict.main(["--lottery", "KARUNYA", "--date", "2099-01-02"]) == 1
    assert not list(tmp_path.glob("*.json"))


def test_backup_run_is_quiet_when_already_made(tmp_path, monkeypatch):
    monkeypatch.setattr(predict, "PREDICTIONS_DIR", tmp_path)
    write_pred(tmp_path, "2099-01-01", "SAMRUDHI", ["0001"])
    monkeypatch.setattr(predict, "load_results", lambda: [])  # would be "can't tell"
    out = tmp_path / "gh"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    assert predict.main(["--date", "2099-01-01"]) == 0
    o = dict(line.split("=", 1) for line in out.read_text().splitlines())
    assert o["alert"] == "false" and o["saved"] == "false"


def test_manual_run_with_lottery(tmp_path, monkeypatch):
    monkeypatch.setattr(predict, "PREDICTIONS_DIR", tmp_path)
    monkeypatch.setattr(predict, "load_results", lambda: [])  # pattern not needed
    assert predict.main(["--lottery", "christmas new year bumper", "--date", "2099-01-01"]) == 0
    p = json.loads((tmp_path / "2099-01-01-christmas-new-year-bumper.json").read_text())
    assert p["lottery"] == "CHRISTMAS NEW YEAR BUMPER" and len(p["numbers"]) == 30


def test_real_data_knows_the_coming_week():
    results = predict.load_results()
    assert predict.tomorrows_lottery(date(2026, 12, 25), results) == "SUVARNA KERALAM"


# --- Scoring ----------------------------------------------------------------------

TIERS = [
    {"tier": "1st", "tickets": ["DN 814011"], "endings": []},
    {"tier": "Cons", "tickets": ["DO 814011", "DP 814011"], "endings": []},
    {"tier": "2nd", "tickets": ["DY 894978"], "endings": []},
    {"tier": "4th", "tickets": [], "endings": ["1234", "4978"]},
    {"tier": "9th", "tickets": [], "endings": ["0042", "1234"]},
]


def test_score_all_tiers_and_once_per_number():
    s = build_site.score(["4011", "4978", "1234", "0042", "9999"], TIERS)
    assert s["count"] == 4
    assert s["matched"]["4011"] == ["1st", "Cons"]   # one number, two tiers, counted once
    assert s["matched"]["4978"] == ["2nd", "4th"]
    assert s["matched"]["1234"] == ["4th", "9th"]
    assert s["matched"]["0042"] == ["9th"] and "9999" not in s["matched"]


# --- Pages ------------------------------------------------------------------------

def write_pred(d, day, lottery, numbers):
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{day}-{predict.slugify(lottery)}.json").write_text(json.dumps({
        "draw_date": day, "lottery": lottery, "count": len(numbers), "numbers": numbers,
        "generated_at_utc": "2026-12-01T15:30:00+00:00",
        "generated_at_ist": "2026-12-01T21:00:00+05:30",
        "run_url": "https://github.com/o/r/actions/runs/1"}))


@pytest.fixture(scope="module")
def pred_site(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("pred")
    pdir, ndir = tmp / "predictions", tmp / "no_draw"
    nums = ["4011"] + [f"{i:04d}" for i in range(9000, 9029)]
    write_pred(pdir, "2026-12-16", "DHANALEKSHMI", nums)           # scored
    write_pred(pdir, "2026-12-15", "KARUNYA", nums)                # other draw held (Sthree)
    write_pred(pdir, "2026-12-11", "SUVARNA KERALAM", nums)        # scored
    write_pred(pdir, "2026-12-20", "SAMRUDHI", nums)               # upcoming
    write_pred(pdir, "2026-10-02", "SUVARNA KERALAM", nums)        # older than 30 days
    ndir.mkdir()
    rdir = tmp / "results"                  # results up to 19 Dec only, so 20 Dec stays upcoming
    rdir.mkdir()
    for f in build_site.RESULTS_DIR.glob("*.json"):
        if f.name[:10] <= "2026-12-19":
            (rdir / f.name).write_bytes(f.read_bytes())
    mp = pytest.MonkeyPatch()
    mp.setattr(build_site, "RESULTS_DIR", rdir)
    mp.setattr(build_site, "PREDICTIONS_DIR", pdir)
    mp.setattr(build_site, "NO_DRAW_DIR", ndir)
    out = tmp / "site"
    build_site.build(out=out, show_ads=False, noindex=False, today="2026-12-19")
    mp.undo()
    return out


def test_guessing_page(pred_site):
    html = (pred_site / "guessing" / "index.html").read_text()
    main = html.split("<main>")[1].split("</main>")[0]
    assert "Random numbers for fun. Not predictions, and no guarantee of winning. " \
           "Not affiliated with the Government of Kerala." in main
    assert 'class="countdown" data-latest="2026-12-20" data-release="17:30"' in main
    upcoming = main.split("Past guesses")[0]
    assert "Samrudhi" in upcoming and "Saved at 9:00 PM IST, before the draw" in upcoming
    assert re.search(r'<span class="gp-date">16 Dec</span><span class="gp-lot">Dhanalekshmi</span>'
                     r'<span class="gp-score hit">\s*1 of 30 matched', main)
    assert "Not scored: Sthree" in main
    assert "<details" in main and "How matches are counted" in main
    assert "/guessing/2026-10-02/" not in main                # last 30 days only
    # less wording: no intro, no long site disclaimer, no "prediction" in what users read
    assert 'class="disclaimer"' not in html
    assert "predict" not in re.sub(r"<[^>]+>", " ", main).lower().replace("not predictions", "")


def test_guess_page_highlights_matches(pred_site):
    html = (pred_site / "guessing" / "2026-12-16" / "index.html").read_text()
    hit = re.search(r'<li class="hit"><span>4011</span><small>([^<]+)</small>', html)
    assert hit and hit[1].startswith("1st, Consolation")
    nums = re.findall(r"<span>(\d{4})</span>", html)
    assert nums == sorted(nums) and len(nums) == 30        # shown smallest first
    assert 'href="https://github.com/o/r/actions/runs/1"' in html
    assert "1 of 30 matched" in html and 'class="countdown"' in html
    assert not (pred_site / "guessing" / "2026-10-02").exists()
    assert not (pred_site / "predictions").exists()          # old address gone


def test_result_page_links_to_guess(pred_site):
    assert 'href="/guessing/2026-12-16/"' in (pred_site / "result" / "2026-12-16" / "index.html").read_text()
    main = (pred_site / "result" / "2026-12-17" / "index.html").read_text().split("<main>")[1].split("</main>")[0]
    assert "/guessing/" not in main


def test_guessing_in_sitemap(pred_site):
    sm = (pred_site / "sitemap.xml").read_text()
    assert "/guessing/</loc>" in sm and "/guessing/2026-12-16/</loc>" in sm
    assert "/predictions/" not in sm


def test_not_available_and_no_draw(tmp_path, monkeypatch):
    pdir, ndir = tmp_path / "p", tmp_path / "n"
    nums = [f"{i:04d}" for i in range(30)]
    write_pred(pdir, "2026-10-02", "SUVARNA KERALAM", nums)  # the real no-draw day
    write_pred(pdir, "2026-09-01", "STHREE", nums)           # no result, no marker
    ndir.mkdir()
    (ndir / "2026-10-02.json").write_text("{}")
    monkeypatch.setattr(build_site, "PREDICTIONS_DIR", pdir)
    monkeypatch.setattr(build_site, "NO_DRAW_DIR", ndir)
    preds = {p["draw_date"]: p for p in build_site.load_predictions(build_site.load_draws(), "2026-09-25")}
    assert preds["2026-10-02"]["state"] == "no_draw" and preds["2026-10-02"]["score"] is None
    assert preds["2026-09-01"]["state"] == "not_available"


# --- No-draw marker (morning catch-up) --------------------------------------------

def test_no_draw_marker_only_when_list_shows_a_later_draw(tmp_path, monkeypatch):
    monkeypatch.setattr(daily, "PREDICTIONS_DIR", tmp_path / "p")
    monkeypatch.setattr(daily, "NO_DRAW_DIR", tmp_path / "n")
    monkeypatch.setattr(daily.fr, "OUT_DIR", tmp_path / "results")
    for day in ("2026-10-02", "2026-10-09"):
        write_pred(tmp_path / "p", day, "SUVARNA KERALAM", ["0001"])
    rows = [{"draw_date": d} for d in ("2026-10-01", "2026-10-03", "2026-10-09")]
    now = datetime(2026, 10, 10, 9, 0, tzinfo=IST)
    assert daily.mark_no_draws(rows, "2026-10-10", now) == ["2026-10-02"]
    assert json.loads((tmp_path / "n" / "2026-10-02.json").read_text())["date"] == "2026-10-02"
    # 9 Oct is on the list (and the last one): no marker
    assert not (tmp_path / "n" / "2026-10-09.json").exists()
    rows_no_later = [{"draw_date": "2026-10-01"}]
    (tmp_path / "n" / "2026-10-02.json").unlink()
    assert daily.mark_no_draws(rows_no_later, "2026-10-10", now) == []


def test_countdown_names_the_next_draw(pred_site):
    html = (pred_site / "guessing" / "index.html").read_text()
    # newest guess is for Sun 20 Dec, so the next numbers are for Monday 21 Dec
    assert '<p class="cd-next">Next: Bhagyathara, Monday</p>' in html
    days = json.loads(re.search(r'data-next="([^"]*)"', html)[1].replace("&#34;", '"'))
    assert days["2026-12-21"] == "Bhagyathara"


def test_last_guess_stays_on_top_until_new_numbers(tmp_path):
    pdir, ndir = tmp_path / "predictions", tmp_path / "no_draw"
    nums = ["4011"] + [f"{i:04d}" for i in range(9000, 9029)]
    write_pred(pdir, "2026-12-16", "DHANALEKSHMI", nums)   # scored, nothing upcoming
    write_pred(pdir, "2026-12-11", "SUVARNA KERALAM", nums)
    ndir.mkdir()
    mp = pytest.MonkeyPatch()
    mp.setattr(build_site, "PREDICTIONS_DIR", pdir)
    mp.setattr(build_site, "NO_DRAW_DIR", ndir)
    build_site.build(out=tmp_path / "site", show_ads=False, noindex=False, today="2026-12-17")
    mp.undo()
    main = (tmp_path / "site" / "guessing" / "index.html").read_text().split("<main>")[1]
    card = main.split('<section class="guess-card">')[1].split("</section>")[0]
    assert "Dhanalekshmi" in card and '<li class="hit"><span>4011</span>' in card
    assert len(re.findall(r"<li[^>]*><span>\d{4}</span>", card)) == 30
    past = main.split("Past guesses")[1]
    assert "/guessing/2026-12-11/" in past and "/guessing/2026-12-16/" not in past


def test_footer_note_replaces_long_disclaimer(pred_site):
    for page in ["index.html", "archive/index.html", "guessing/index.html"]:
        html = (pred_site / page).read_text()
        assert "Information only. Not affiliated with the Government of Kerala. " \
               "Verify results with the" in html
        assert "Department of Kerala State Lotteries" not in html.split("<main>")[1].split("</footer>")[0]
    for page in ["about/index.html", "terms/index.html"]:
        assert 'class="disclaimer-full"' in (pred_site / page).read_text()


def test_list_dates_have_no_year(pred_site):
    main = (pred_site / "archive" / "index.html").read_text().split("<main>")[1]
    assert re.findall(r'<span class="d">([^<]+)<', main)[0] in {"19 Dec", "20 Dec"}
    assert not re.search(r'<span class="d">[^<]*20\d\d<', main)
