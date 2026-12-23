"""Guessing pages: /guessing/today/ and /guessing/tomorrow/.

The rules for which guess a page shows live twice: guess_state() in build_site.py
(the page as built) and guessState() in static/js/guessday.js (the browser, from the
India clock). Every case below is checked against both.
"""
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_site  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
CFG = {"release": "10:00", "late": "14:00"}
NUMS = [f"{i:04d}" for i in range(9029, 8999, -1)]  # 30 numbers, stored largest first


def g(day):
    return {"date": day}


# (page, IST date, IST time, guess dates, result dates) -> (state, draw date)
CASES = [
    # morning, before 10 AM: today's numbers; tomorrow's not made yet
    ("today", "2026-12-23", "09:00", ["2026-12-23"], [], ("numbers", "2026-12-23")),
    ("tomorrow", "2026-12-23", "09:00", ["2026-12-23"], [], ("coming", "2026-12-24")),
    # 10 AM to 2 PM, the 10 AM run is late: "Coming shortly"; after 2 PM: no guess
    ("tomorrow", "2026-12-23", "10:30", ["2026-12-23"], [], ("shortly", "2026-12-24")),
    ("tomorrow", "2026-12-23", "15:00", ["2026-12-23"], [], ("none", "2026-12-24")),
    # once made, tomorrow's numbers show at any time
    ("tomorrow", "2026-12-23", "10:05", ["2026-12-23", "2026-12-24"], [], ("numbers", "2026-12-24")),
    ("tomorrow", "2026-12-23", "07:00", ["2026-12-23", "2026-12-24"], [], ("numbers", "2026-12-24")),
    # after today's result is saved: today's draw is over; tomorrow's stays
    ("today", "2026-12-23", "16:45", ["2026-12-23", "2026-12-24"], ["2026-12-23"], ("over", "2026-12-23")),
    ("tomorrow", "2026-12-23", "16:45", ["2026-12-23", "2026-12-24"], ["2026-12-23"], ("numbers", "2026-12-24")),
    ("today", "2026-12-23", "16:45", [], ["2026-12-23"], ("over", "2026-12-23")),
    # midnight rollover (same data as above, a day later): tomorrow's guess is today's
    ("today", "2026-12-24", "00:05", ["2026-12-23", "2026-12-24"], ["2026-12-23"], ("numbers", "2026-12-24")),
    ("tomorrow", "2026-12-24", "00:05", ["2026-12-23", "2026-12-24"], ["2026-12-23"], ("coming", "2026-12-25")),
    # no guess for today's draw (lottery couldn't be worked out, or the job failed)
    ("today", "2026-12-23", "12:00", ["2026-12-24"], [], ("none", "2026-12-23")),
]


@pytest.mark.parametrize("page,today,clock,dates,results,expected", CASES)
def test_python_rules(page, today, clock, dates, results, expected):
    st = build_site.guess_state(page, today, build_site.hhmm(clock), [g(d) for d in dates],
                                results, CFG["release"], CFG["late"])
    assert (st["state"], st["date"]) == expected
    assert (st["guess"] is not None) == (expected[0] == "numbers")


def run_js(cases):
    """Run guessState() from static/js/guessday.js in Node for every case."""
    script = """
const { guessState } = require(process.argv[1]);
const cases = JSON.parse(require("fs").readFileSync(0, "utf8"));
console.log(JSON.stringify(cases.map(c => {
  const st = guessState(c.page, c.today, c.now, c.guesses, c.results, c.cfg);
  return [st.state, st.date, st.guess ? st.guess.date : null];
})));
"""
    out = subprocess.run(["node", "-e", script, str(ROOT / "static" / "js" / "guessday.js")],
                         input=json.dumps(cases), capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_browser_rules_match_python():
    cases = [{"page": p, "today": t, "now": build_site.hhmm(c), "guesses": [g(d) for d in ds],
              "results": rs, "cfg": CFG} for p, t, c, ds, rs, _ in CASES]
    got = run_js(cases)
    for (page, today, clock, dates, results, expected), js in zip(CASES, got):
        assert (js[0], js[1]) == expected, (page, today, clock)
        assert (js[2] is not None) == (expected[0] == "numbers")


# --- The built pages ---------------------------------------------------------------

def make_guess(d, day, lottery):
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{day}-{lottery.lower()}.json").write_text(json.dumps({
        "draw_date": day, "lottery": lottery, "count": 30, "numbers": NUMS,
        "generated_at_utc": "2026-12-18T04:30:00+00:00",
        "generated_at_ist": "2026-12-18T10:00:00+05:30",
        "run_url": "https://github.com/o/r/actions/runs/1"}))


def build_at(tmp, now, results_up_to):
    """Build with guesses for Sat 19 Dec (Karunya) and Sun 20 Dec (Samrudhi), with the
    real results up to `results_up_to`, at India time `now`."""
    pdir, rdir = tmp / "predictions", tmp / "results"
    if not pdir.exists():
        make_guess(pdir, "2026-12-19", "KARUNYA")
        make_guess(pdir, "2026-12-20", "SAMRUDHI")
        make_guess(pdir, "2026-12-01", "SUVARNA KERALAM")   # an old one: only redirected
    if rdir.exists():
        shutil.rmtree(rdir)
    rdir.mkdir()
    for f in build_site.RESULTS_DIR.glob("*.json"):
        if f.name[:10] <= results_up_to:
            (rdir / f.name).write_bytes(f.read_bytes())
    out = tmp / f"site-{now:%d%H%M}"
    mp = pytest.MonkeyPatch()
    mp.setattr(build_site, "PREDICTIONS_DIR", pdir)
    mp.setattr(build_site, "RESULTS_DIR", rdir)
    build_site.build(out=out, show_ads=False, noindex=False, now=now)
    mp.undo()
    return out


def page(out, name):
    html = (out / "guessing" / name / "index.html").read_text()
    return html, html.split("<main>")[1].split("</main>")[0]


@pytest.fixture(scope="module")
def noon(tmp_path_factory):   # Sat 19 Dec, 12:00 IST, before the 3 PM draw
    return build_at(tmp_path_factory.mktemp("g"), datetime(2026, 12, 19, 12, 0, tzinfo=IST),
                    "2026-12-18")


def test_today_page_before_the_result(noon):
    html, main = page(noon, "today")
    assert "<title>Kerala Lottery Guessing Today – Karunya (Sat, 19 Dec) | " in html
    assert ('<meta name="description" content="Kerala lottery guessing today: 30 random '
            'four-digit numbers for the Karunya draw on Saturday, 19 December 2026. For fun only.">') in html
    assert ('<h1 class="guess-h1"><span class="kicker">Kerala Lottery Guessing Today</span> '
            '<span class="gd-name">Karunya, Saturday</span></h1>') in main
    nums = re.findall(r"<li>(\d{4})</li>", main)
    assert nums == sorted(NUMS) and len(nums) == 30           # sorted smallest first
    assert ("Guesses are not guaranteed and cannot be relied on. "
            "Not affiliated with the Government of Kerala.") in main
    # nothing else: no countdown, no saved-at line, no scores, no matching rule
    for gone in ("countdown", "Saved at", "matched", "How matches are counted", "Past guesses"):
        assert gone not in html, gone
    # only the guessing disclaimer: no site-wide footer line, footer links kept
    visible = re.sub(r"<script.*?</script>", "", html, flags=re.S)
    assert visible.count("Not affiliated with the Government of Kerala") == 1
    assert 'class="footer-note"' not in html
    footer = html.split("<footer>")[1]
    for link in ("/about/", "/contact/", "/privacy/", "/terms/"):
        assert f'href="{link}"' in footer


def test_tomorrow_page_and_tabs(noon):
    html, main = page(noon, "tomorrow")
    assert "<title>Kerala Lottery Guessing Tomorrow – Samrudhi (Sun, 20 Dec) | " in html
    assert '<span class="gd-name">Samrudhi, Sunday</span>' in main
    assert len(re.findall(r"<li>\d{4}</li>", main)) == 30
    assert '<a href="/guessing/tomorrow/" aria-current="page">Tomorrow</a>' in main
    assert '<a href="/guessing/today/">Today</a>' in main


def test_after_the_result_today_is_over(tmp_path):
    out = build_at(tmp_path, datetime(2026, 12, 19, 16, 45, tzinfo=IST), "2026-12-19")
    html, main = page(out, "today")
    assert '<span class="gd-name">Today&#39;s draw is over</span>' in main
    assert '<a class="guess-btn" href="/guessing/tomorrow/">See tomorrow&#39;s guess</a>' in main
    assert not re.search(r"<li>\d{4}</li>", main)
    assert "<title>Kerala Lottery Guessing Today | " in html
    _, tomorrow = page(out, "tomorrow")                      # tomorrow's numbers stay
    assert '<span class="gd-name">Samrudhi, Sunday</span>' in tomorrow


def test_midnight_rollover_built_after_midnight(tmp_path):
    out = build_at(tmp_path, datetime(2026, 12, 20, 0, 5, tzinfo=IST), "2026-12-19")
    _, today = page(out, "today")
    assert '<span class="gd-name">Samrudhi, Sunday</span>' in today
    _, tomorrow = page(out, "tomorrow")
    assert '<span class="gd-name">Coming at 10 AM</span>' in tomorrow
    assert '<a class="guess-btn" href="/guessing/today/">See today&#39;s guess</a>' in tomorrow


def test_midnight_rollover_when_the_rebuild_is_late(tmp_path):
    """Built at 4:45 PM on the 19th, still served at 00:05 on the 20th: the data in
    the page lets the browser switch on its own."""
    out = build_at(tmp_path, datetime(2026, 12, 19, 16, 45, tzinfo=IST), "2026-12-19")
    cases = []
    for name in ("today", "tomorrow"):
        html, _ = page(out, name)
        data = json.loads(re.search(r'<script type="application/json" id="guess-data">(.*?)</script>',
                                    html, re.S)[1])
        assert data["page"] == name and data["release"] == "10:00" and data["late"] == "14:00"
        cases.append({"page": name, "today": "2026-12-20", "now": 5, "guesses": data["guesses"],
                      "results": data["results"], "cfg": data})
    today, tomorrow = run_js(cases)
    assert today == ["numbers", "2026-12-20", "2026-12-20"]
    assert tomorrow[:2] == ["coming", "2026-12-21"]


def test_menu_sitemap_and_result_pages(noon):
    html = (noon / "index.html").read_text()
    assert '<a href="/guessing/today/">Guessing</a>' in html
    sm = (noon / "sitemap.xml").read_text()
    assert "/guessing/today/</loc>" in sm and "/guessing/tomorrow/</loc>" in sm
    assert not re.search(r"/guessing/\d{4}-", sm) and "/guessing/</loc>" not in sm
    main = (noon / "result" / "2026-12-18" / "index.html").read_text().split("<main>")[1].split("</main>")[0]
    assert "/guessing/" not in main and "Guess numbers" not in main
    # only the two pages are built; the saved guess files stay in the repo
    assert sorted(p.name for p in (noon / "guessing").iterdir()) == ["today", "tomorrow"]
    assert list((ROOT / "data" / "predictions").glob("*.json"))


# --- Redirects -------------------------------------------------------------------------

def redirect(rules, path):
    """Cloudflare-style exact match (the file has no wildcards or placeholders)."""
    for src, dst, _ in rules:
        if src == path:
            return dst
    return None


def test_redirects_have_no_loop(noon):
    rules = [line.split() for line in (noon / "_redirects").read_text().splitlines() if line]
    assert all(len(r) == 3 and r[2] == "301" for r in rules)
    sources = [r[0] for r in rules]
    assert not any("*" in s or ":" in s for s in sources)    # exact addresses only
    for path in ("/guessing", "/guessing/", "/guessing/2026-12-01/", "/guessing/2026-12-19",
                 "/guessing/2026-12-20/"):
        assert redirect(rules, path) == "/guessing/today/", path
    for path in ("/guessing/today/", "/guessing/today", "/guessing/tomorrow/", "/guessing/tomorrow"):
        assert redirect(rules, path) is None, path           # the two pages are never redirected
    for src, dst, _ in rules:                                 # and a target is never a source
        assert redirect(rules, dst) is None


# --- Schedules -------------------------------------------------------------------------

def test_guesses_are_made_at_10_am_with_backups():
    wf = (ROOT / ".github" / "workflows" / "predictions.yml").read_text()
    assert re.findall(r'cron: "([^"]+)"', wf) == ["30 4 * * *", "30 5 * * *", "30 7 * * *"]
    assert "github.event.schedule != '30 5 * * *'" in wf      # can't-tell alert: not 3 times


def test_midnight_rebuild_workflow():
    wf = (ROOT / ".github" / "workflows" / "midnight-rebuild.yml").read_text()
    assert re.findall(r'cron: "([^"]+)"', wf) == ["35 18 * * *"]   # 00:05 IST
    assert "git commit" not in wf and "contents: read" in wf
    # no hook: no call, a note once (cache-remembered); a failed call: an alert
    assert "if: steps.hook.outputs.saved == 'true'" in wf
    assert "lookup-only: true" in wf and "key: deploy-hook-missing-noted" in wf
    assert "if: failure() || (steps.hook.outputs.saved == 'false' && steps.noted.outputs.cache-hit != 'true')" in wf
    assert "curl -sS --fail" in wf
