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
