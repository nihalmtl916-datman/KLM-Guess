"""Daily job: save each draw once, politely, and flag an alert when one is missing.

Normal run (every 15 min, ~4:15 PM to 8 PM IST):
  - Today's result already saved      -> stop, no network request.
  - List page not showing today's draw -> stop, try again next run (1 request).
  - Today's draw on the list           -> download PDF, check it, save it.
  - At/after the cutoff, still nothing -> ask the workflow to send an alert.

Catch-up run (--catchup, ~9 AM IST next morning):
  - Fetch every unsaved draw from the last 7 days (10 s pause between PDFs).
  - Alert if yesterday's draw or any draw on the list from that week is still missing.

Writes saved / alert / message to $GITHUB_OUTPUT when run in Actions.
Exit code 1 only when something actually went wrong (not for "not yet").
"""

import os
import sys
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import fetch_result as fr

IST = ZoneInfo("Asia/Kolkata")
CUTOFF = (19, 55)  # 7:55 PM IST: the 8 PM run is the last one
CATCHUP_DAYS = 7
PAUSE_SECONDS = 10


def saved_for(date_iso: str) -> list:
    return sorted(fr.OUT_DIR.glob(f"{date_iso}-*.json"))


def fetch_and_save(row: dict):
    result = fr.build_result(row)
    fr.check_result(row, result)
    out = fr.save(result)
    fr.print_summary(result)
    return out


def run(today: str) -> tuple:
    """Normal run. Returns (saved_path_or_None, status message)."""
    if saved_for(today):
        return None, f"Already saved: {saved_for(today)[0].name}"

    row = fr.latest_row(fr.get(fr.LIST_URL).text)
    print(f"Latest on list page: {row['list_label']} on {row['draw_date']}")
    if row["draw_date"] != today:
        return None, f"Today's result ({today}) not published yet"
    if fr.result_path(row).exists():
        return None, f"Already saved: {fr.result_path(row).name}"

    out = fetch_and_save(row)
    return out, f"Saved {out.name}"


def catchup(today: datetime) -> tuple:
    """Catch-up run. Returns (number saved, list of error lines)."""
    since = (today - timedelta(days=CATCHUP_DAYS)).isoformat()
    rows = fr.all_rows(fr.get(fr.LIST_URL).text)
    missing = [
        r for r in rows
        if since <= r["draw_date"] < today.isoformat()
        and not saved_for(r["draw_date"]) and not fr.result_path(r).exists()
    ]
    print(f"Unsaved draws in the last {CATCHUP_DAYS} days: {len(missing)}")
    saved, errors = 0, []
    for i, row in enumerate(missing):
        if i:
            time.sleep(PAUSE_SECONDS)
        try:
            out = fetch_and_save(row)
            print(f"Saved {out.name}")
            saved += 1
        except Exception as exc:
            errors.append(f"{row['draw_date']} {row['draw_code']}: {exc}")
            print(f"Failed {row['draw_date']} {row['draw_code']}: {exc}")
    return saved, errors


def write_outputs(saved: bool, alert: bool, message: str) -> None:
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a") as f:
            f.write(f"saved={'true' if saved else 'false'}\n")
            f.write(f"alert={'true' if alert else 'false'}\n")
            f.write(f"message={message.replace(chr(10), ' ')}\n")


def main() -> int:
    now = datetime.now(IST)
    today = now.date()
    error = None

    if "--catchup" in sys.argv:
        yesterday = (today - timedelta(days=1)).isoformat()
        try:
            saved, errors = catchup(today)
        except Exception as exc:
            saved, errors, error = 0, [f"Error: {exc}"], exc
        alert = bool(errors) or not saved_for(yesterday)
        message = f"Catch-up: {saved} saved."
        if not saved_for(yesterday):
            message += f" Yesterday's result ({yesterday}) is still missing."
        if errors:
            message += " Still missing: " + "; ".join(errors)
        print(message)
        write_outputs(saved > 0, alert, message)
        return 1 if error or errors else 0

    try:
        out, status = run(today.isoformat())
    except Exception as exc:  # report, never crash silently
        out, status, error = None, f"Error: {exc}", exc
    print(status)
    alert = (now.hour, now.minute) >= CUTOFF and not saved_for(today.isoformat())
    write_outputs(
        bool(out), alert,
        f"No result saved for {today} by {now:%H:%M} IST. Last status: {status}",
    )
    return 1 if error else 0


if __name__ == "__main__":
    sys.exit(main())
