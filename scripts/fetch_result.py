"""Fetch the latest Kerala lottery result and save it as JSON.

Steps:
  1. Read the official results list page.
  2. Take the newest row: lottery name, draw code, draw date, PDF id.
  3. Download that result PDF.
  4. Extract the header and every prize tier from the PDF text.
  5. Write data/results/<YYYY-MM-DD>-<draw-code>.json

Polite by design: one list request and one PDF request per run.
TLS certificate checks stay on (requests default).
"""

import html
import io
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pdfplumber
import requests

BASE = "https://www.lotteryagent.kerala.gov.in"
LIST_URL = f"{BASE}/result/public/"
PDF_URL = f"{BASE}/results/{{uuid}}"
HEADERS = {"User-Agent": "KLM-Guess results fetcher (daily, 1 request/day)"}
TIMEOUT = 60
OUT_DIR = Path(__file__).resolve().parent.parent / "data" / "results"
REJECTED_DIR = OUT_DIR.parent / "rejected"

# One table row: <td>NAME (CODE)</td> <td>DD-MM-YYYY</td> ... data-item-id="UUID"
ROW_RE = re.compile(
    r"<td>\s*(?P<label>[^<]*?\((?P<code>[A-Z]{1,3}-\d+)\))\s*</td>\s*"
    r"<td>\s*(?P<date>\d{2}-\d{2}-\d{4})\s*</td>.*?"
    r'data-item-id="(?P<uuid>[0-9a-f-]{36})"',
    re.S,
)
PRIZE_HEAD_RE = re.compile(
    r"^\s*(?P<tier>\d+(?:st|nd|rd|th)|Cons(?:olation)?)\.?\s*Prize\b(?P<rest>.*)$",
    re.I,
)
# Case-sensitive "Rs" plus a colon, so a ticket series like "RS 685763" is never
# mistaken for an amount (that dropped the 1st prize of SK-68 and SK-70).
AMOUNT_RE = re.compile(r"Rs\.?\s*:\s*([\d,]+)\s*/?-?")
FULL_TICKET_RE = re.compile(r"(?<![A-Z])([A-Z]{2})\s?(\d{6})(?!\d)")
LOCATION_RE = re.compile(r"\(([A-Z][A-Z .]+)\)")
FOUR_DIGIT_RE = re.compile(r"(?<![\d,])\b(\d{4})\b(?![\d,/])")
HEADER_RE = re.compile(
    r"(?P<code>[A-Z]{1,3}-\d+)\s*(?:st|nd|rd|th)?\s*DRAW\s+held\s+on[\s:\-]*"
    r"(?P<date>\d{2}/\d{2}/\d{4})",
    re.I,
)
FOOTER_RE = re.compile(r"Page\s+\d+\s*$|Modernization", re.I)
# "Next KARUNYA PLUS Draw will be held on 24/12/2026 at ..." -- but in some PDFs
# (Suvarna Keralam) the date drops to the next line after the office address.
NEXT_DRAW_RE = re.compile(
    r"Next\s+.*?Draw\s+will\s+be\s+held\s+on\b.{0,120}?(\d{2}/\d{2}/\d{4})", re.I | re.S)


def get(url: str) -> requests.Response:
    r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    return r


def _row(m: re.Match) -> dict:
    label = html.unescape(m["label"]).strip()
    return {
        "lottery": label.split("-")[0].strip(),
        "list_label": label,
        "draw_code": m["code"],
        "draw_date": datetime.strptime(m["date"], "%d-%m-%Y").date().isoformat(),
        "uuid": m["uuid"],
    }


def all_rows(page_html: str) -> list:
    """Every draw on the list page, newest first."""
    rows = [_row(m) for m in ROW_RE.finditer(page_html)]
    if not rows:
        raise RuntimeError("No result row found on the list page (layout changed?)")
    return rows


def latest_row(page_html: str) -> dict:
    return all_rows(page_html)[0]


def pdf_text(data: bytes) -> str:
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


def parse_prizes(text: str) -> list:
    """Split the text into prize tiers. Tiers are read from the PDF, not hard-coded."""
    tiers, current = [], None
    for line in text.splitlines():
        if FOOTER_RE.search(line):
            continue
        head = PRIZE_HEAD_RE.match(line)
        if head:
            amount = AMOUNT_RE.search(head["rest"])
            current = {
                "tier": head["tier"],
                "amount": int(amount[1].replace(",", "")) if amount else None,
                "tickets": [],
                "endings": [],
            }
            tiers.append(current)
            body = AMOUNT_RE.sub(" ", head["rest"])
        elif current is None:
            continue
        else:
            body = line
        if re.search(r"next\s+.*draw|gazette|disclaimer", body, re.I):
            current = None
            continue
        for series, num in FULL_TICKET_RE.findall(body):
            current["tickets"].append(f"{series} {num}")
        locs = LOCATION_RE.findall(body)
        if locs and current["tickets"]:
            current.setdefault("locations", []).extend(l.strip() for l in locs)
        if not FULL_TICKET_RE.search(body):
            current["endings"].extend(FOUR_DIGIT_RE.findall(body))
    return [t for t in tiers if t["tickets"] or t["endings"]]


def build_result(row: dict) -> dict:
    """Download the row's PDF and turn it into a result record."""
    pdf = get(PDF_URL.format(uuid=row["uuid"]))
    if not pdf.content.startswith(b"%PDF"):
        raise RuntimeError(f"Expected a PDF, got {pdf.headers.get('content-type')}")
    return result_from_pdf(row, pdf.content)


def result_from_pdf(row: dict, data: bytes) -> dict:
    """Turn already-downloaded PDF bytes into a result record."""
    text = pdf_text(data)

    header = HEADER_RE.search(text)
    nxt = NEXT_DRAW_RE.search(text)
    return {
        **row,
        "pdf_url": PDF_URL.format(uuid=row["uuid"]),
        "pdf_draw_code": header["code"] if header else None,
        "pdf_draw_date": (
            datetime.strptime(header["date"], "%d/%m/%Y").date().isoformat()
            if header else None
        ),
        "next_draw_date": (
            datetime.strptime(nxt[1], "%d/%m/%Y").date().isoformat() if nxt else None
        ),
        "prizes": parse_prizes(text),
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "raw_text": text,
    }


class CheckFailed(RuntimeError):
    """The PDF was downloaded but its contents fail a safety check."""


def check_consolation(prizes: list) -> None:
    """Rule seen in every saved draw, regular and bumper:
    one 1st prize ticket; each consolation ticket has the same six-digit number
    in another series (never the 1st prize's own, no repeats); every full
    ticket in the draw uses one of those series.
    """
    tiers = {t["tier"]: t for t in prizes}
    first = tiers.get("1st", {}).get("tickets", [])
    cons = tiers.get("Cons", {}).get("tickets", [])
    if len(first) != 1:
        raise CheckFailed(f"Expected one 1st prize ticket, found {len(first)}")
    if not cons:
        raise CheckFailed("No consolation tickets found")
    series, number = first[0].split()
    if len(set(cons)) != len(cons):
        raise CheckFailed("Consolation list has repeated tickets")
    wrong = [c for c in cons if c.split()[1] != number]
    if wrong:
        raise CheckFailed(f"Consolation tickets not ending {number}: {', '.join(wrong)}")
    cons_series = {c.split()[0] for c in cons}
    if series in cons_series:
        raise CheckFailed(f"Consolation list includes the 1st prize series {series}")
    known = cons_series | {series}
    stray = sorted({x for t in prizes for x in t["tickets"] if x.split()[0] not in known})
    if stray:
        raise CheckFailed(f"Tickets in series not in this draw: {', '.join(stray)}")


def check_result(row: dict, result: dict) -> None:
    """Refuse to save anything that doesn't match the list page."""
    if result["pdf_draw_code"] != row["draw_code"]:
        raise CheckFailed(
            f"PDF draw code {result['pdf_draw_code']} != list {row['draw_code']}"
        )
    if result["pdf_draw_date"] != row["draw_date"]:
        raise CheckFailed(
            f"PDF date {result['pdf_draw_date']} != list {row['draw_date']}"
        )
    if not result["prizes"] or not result["prizes"][0]["tickets"]:
        raise CheckFailed("No prizes found in the PDF (layout changed?)")
    headings = sum(1 for line in result["raw_text"].splitlines() if PRIZE_HEAD_RE.match(line))
    if headings != len(result["prizes"]):
        raise CheckFailed(
            f"{headings} prize headings in the PDF but {len(result['prizes'])} tiers have numbers"
        )
    check_consolation(result["prizes"])


def result_path(row: dict) -> Path:
    return OUT_DIR / f"{row['draw_date']}-{row['draw_code']}.json"


def rejected_path(row: dict) -> Path:
    """A note saying this draw failed a safety check; the jobs won't retry it."""
    return REJECTED_DIR / f"{row['draw_date']}-{row['draw_code']}.txt"


def save(result: dict) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = result_path(result)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return out


def print_summary(result: dict) -> None:
    for t in result["prizes"]:
        print(f"  {t['tier']:>5}: {len(t['tickets'])} tickets, {len(t['endings'])} endings")


def main() -> int:
    row = latest_row(get(LIST_URL).text)
    print(f"Latest on list page: {row['list_label']} on {row['draw_date']}")
    result = build_result(row)
    out = save(result)
    print(f"Saved {out.relative_to(OUT_DIR.parent.parent)}")
    print_summary(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
