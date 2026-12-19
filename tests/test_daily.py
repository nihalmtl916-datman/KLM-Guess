"""Daily-job flow when a PDF fails a safety check (no network: the site is faked)."""

import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import daily  # noqa: E402
import fetch_result as fr  # noqa: E402

PDF = (ROOT / "tests" / "fixtures" / "SK-68.pdf").read_bytes()
LIST_HTML = """
<td>SUVARNA KERALAM-1/1/2025 (SK-68)</td>
<td>04-09-2026</td>
<td><a data-item-id="14153b62-4a0f-dbcf-7728-cfd0352dbcc8">Download</a></td>
"""


class FakeResponse:
    def __init__(self, url):
        self.text = LIST_HTML
        self.content = PDF if "/results/" in url else b""
        self.headers = {}


@pytest.fixture
def site(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(fr, "OUT_DIR", tmp_path / "results")
    monkeypatch.setattr(fr, "REJECTED_DIR", tmp_path / "rejected")
    monkeypatch.setattr(fr, "get", lambda url: (calls.append(url), FakeResponse(url))[1])
    monkeypatch.setattr(daily.time, "sleep", lambda s: None)
    return calls


def run_at(monkeypatch, tmp_path, when, *args):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return when.replace(tzinfo=tz)

    out = tmp_path / f"out-{when:%H%M}-{len(args)}"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setattr(daily, "datetime", Clock)
    monkeypatch.setattr(sys, "argv", ["daily.py", *args])
    rc = daily.main()
    return rc, dict(line.split("=", 1) for line in out.read_text().splitlines())


def break_consolation(monkeypatch):
    real = fr.parse_prizes

    def broken(text):
        prizes = real(text)
        prizes[1]["tickets"][0] = "RN 000000"  # consolation number no longer matches
        return prizes

    monkeypatch.setattr(fr, "parse_prizes", broken)


def test_good_pdf_is_saved(site, monkeypatch, tmp_path):
    rc, out = run_at(monkeypatch, tmp_path, datetime(2026, 9, 4, 16, 45))
    assert rc == 0 and out["saved"] == "true" and out["alert"] == "false"
    assert (fr.OUT_DIR / "2026-09-04-SK-68.json").exists()


def test_failed_check_alerts_once_and_stops_retrying(site, monkeypatch, tmp_path):
    break_consolation(monkeypatch)

    rc, out = run_at(monkeypatch, tmp_path, datetime(2026, 9, 4, 16, 45))
    assert rc == 1 and out["alert"] == "true" and out["saved"] == "true"  # note committed
    assert "failed a safety check" in out["message"]
    note = fr.REJECTED_DIR / "2026-09-04-SK-68.txt"
    assert note.exists() and "not ending" in note.read_text()
    assert not (fr.OUT_DIR / "2026-09-04-SK-68.json").exists()

    site.clear()  # next run: no download, no alert
    rc, out = run_at(monkeypatch, tmp_path, datetime(2026, 9, 4, 17, 0))
    assert rc == 0 and site == [] and out["alert"] == "false"

    rc, out = run_at(monkeypatch, tmp_path, datetime(2026, 9, 4, 20, 0))  # cutoff
    assert site == [] and out["alert"] == "false"

    rc, out = run_at(monkeypatch, tmp_path, datetime(2026, 9, 5, 9, 0), "--catchup")
    assert [u for u in site if "/results/" in u] == [] and out["alert"] == "false"


def test_catchup_failed_check_alerts_and_notes(site, monkeypatch, tmp_path):
    break_consolation(monkeypatch)
    rc, out = run_at(monkeypatch, tmp_path, datetime(2026, 9, 5, 9, 0), "--catchup")
    assert rc == 1 and out["alert"] == "true" and out["saved"] == "true"
    assert (fr.REJECTED_DIR / "2026-09-04-SK-68.txt").exists()


def ticking(times):
    """A clock that moves to the next time on every call (the last one repeats)."""
    times = list(times)
    return lambda: times.pop(0) if len(times) > 1 else times[0]


def test_watch_waits_until_published(site, monkeypatch, tmp_path):
    ist = daily.IST
    # The list shows 4 Sep; the watch starts "yesterday" so it isn't published yet,
    # then the clock moves to 4 Sep, when it is.
    times = [datetime(2026, 9, 3, 19, 40, tzinfo=ist), datetime(2026, 9, 4, 15, 30, tzinfo=ist)]
    naps = []
    out, status = daily.watch(clock=ticking(times), sleep=naps.append)
    assert out.name == "2026-09-04-SK-68.json" and naps == [daily.WATCH_SECONDS]


def test_watch_stops_at_cutoff(site, monkeypatch, tmp_path):
    ist = daily.IST
    times = [datetime(2026, 9, 5, h, m, tzinfo=ist) for h, m in [(14, 45), (14, 50), (19, 55)]]
    naps = []
    out, status = daily.watch(clock=ticking(times), sleep=naps.append)
    assert out is None and "not published yet" in status and len(naps) == 2
    assert len(site) == 3  # one list-page request per round, nothing else


def test_watch_retries_network_errors(site, monkeypatch, tmp_path):
    ist = daily.IST
    real, fails = fr.get, ["down"]

    def flaky(url):
        if fails:
            raise OSError(fails.pop())
        return real(url)

    monkeypatch.setattr(fr, "get", flaky)
    times = [datetime(2026, 9, 4, 15, 0, tzinfo=ist), datetime(2026, 9, 4, 15, 5, tzinfo=ist)]
    out, status = daily.watch(clock=ticking(times), sleep=lambda s: None)
    assert out.name == "2026-09-04-SK-68.json"


def test_watch_run_alerts_at_cutoff(site, monkeypatch, tmp_path):
    monkeypatch.setattr(daily, "watch", lambda: (None, "Today's result (2026-09-05) not published yet"))
    rc, out = run_at(monkeypatch, tmp_path, datetime(2026, 9, 5, 19, 55), "--watch")
    assert rc == 0 and out["alert"] == "true" and out["saved"] == "false"
