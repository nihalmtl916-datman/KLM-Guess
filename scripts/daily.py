"""Daily job: save each draw once, politely, and flag an alert when one is missing.

Watch run (--watch, starts ~2:45 PM IST): repeats the normal run every
5 minutes until the draw is saved, fails a check, or the 7:55 PM cutoff.
GitHub often starts scheduled runs late, so one long run beats many short ones.

Normal run (backup runs later in the evening, and manual runs):
  - Today's result already saved      -> stop, no network request.
  - List page not showing today's draw -> stop, try again next run (1 request).
  - Today's draw on the list           -> download PDF, check it, save it.
  - At/after the cutoff, still nothing -> ask the workflow to send an alert.

Catch-up run (--catchup, ~9 AM IST next morning):
  - Fetch every unsaved draw from the last 7 days (10 s pause between PDFs).
  - Alert if yesterday's draw or any draw on the list from that week is still missing.

The catch-up also writes data/no_draw/<date>.json for a day that has predictions
but no draw: only when the official list shows a later draw and none on that date.

A draw whose PDF fails a safety check gets a note in data/rejected/ and an
alert straight away. Both runs then skip it (no more downloads). To retry:
fix the parser, delete the note, then run the catch-up.

Writes saved / alert / message to $GITHUB_OUTPUT when run in Actions.
Exit code 1 only when something actually went wrong (not for "not yet").
"""

import json
import os
import sys
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import fetch_result as fr

ROOT = fr.OUT_DIR.parent.parent
PREDICTIONS_DIR = ROOT / "data" / "predictions"
NO_DRAW_DIR = ROOT / "data" / "no_draw"

IST = ZoneInfo("Asia/Kolkata")
CUTOFF = (19, 55)  # 7:55 PM IST: the 8 PM run is the last one
WATCH_SECONDS = 300  # 5 minutes between checks: one list-page request each
CATCHUP_DAYS = 7
PAUSE_SECONDS = 10


def saved_for(date_iso: str) -> list:
    return sorted(fr.OUT_DIR.glob(f"{date_iso}-*.json"))


def rejected_for(date_iso: str) -> list:
    return sorted(fr.REJECTED_DIR.glob(f"{date_iso}-*.txt"))


def fetch_and_save(row: dict):
    result = fr.build_result(row)
    try:
        fr.check_result(row, result)
    except fr.CheckFailed as exc:
        note = fr.rejected_path(row)
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(
            f"{row['draw_date']} {row['draw_code']} failed a safety check and was not saved.\n"
            f"Reason: {exc}\n"
            f"PDF: {result['pdf_url']}\n"
            "To retry: fix the parser, delete this file, then run the catch-up.\n"
        )
        raise
    out = fr.save(result)
    fr.print_summary(result)
    return out


def run(today: str) -> tuple:
    """Normal run. Returns (saved_path_or_None, status message)."""
    if saved_for(today):
        return None, f"Already saved: {saved_for(today)[0].name}"
    if rejected_for(today):
        return None, f"Failed a safety check earlier, not retrying: {rejected_for(today)[0].name}"

    row = fr.latest_row(fr.get(fr.LIST_URL).text)
    print(f"Latest on list page: {row['list_label']} on {row['draw_date']}")
    if row["draw_date"] != today:
        return None, f"Today's result ({today}) not published yet"
    if fr.result_path(row).exists():
        return None, f"Already saved: {fr.result_path(row).name}"

    out = fetch_and_save(row)
    return out, f"Saved {out.name}"


def watch(clock=lambda: datetime.now(IST), sleep=time.sleep) -> tuple:
    """Repeat run() every WATCH_SECONDS until done or the cutoff.

    Network errors are retried on the next round; a failed safety check stops at once.
    """
    while True:
        now = clock()
        today = now.date().isoformat()
        try:
            out, status = run(today)
            error = None
        except fr.CheckFailed:
            raise
        except Exception as exc:
            out, status, error = None, f"Error: {exc}", exc
        print(f"{now:%H:%M} IST: {status}", flush=True)
        done = out or saved_for(today) or rejected_for(today)
        if done or (now.hour, now.minute) >= CUTOFF:
            if error and not done:
                raise error
            return out, status
        sleep(WATCH_SECONDS)


def mark_no_draws(rows: list, today: str, now: datetime) -> list:
    """Note predicted days with no draw. Only when the official list shows a
    later draw and none on that date (and the list reaches back that far)."""
    listed = {r["draw_date"] for r in rows}
    if not listed:
        return []
    marked = []
    for p in sorted(PREDICTIONS_DIR.glob("*.json")):
        day = p.name[:10]
        note = NO_DRAW_DIR / f"{day}.json"
        if (day >= today or day in listed or note.exists() or saved_for(day)
                or not (min(listed) < day < max(listed))):
            continue
        NO_DRAW_DIR.mkdir(parents=True, exist_ok=True)
        later = min(d for d in listed if d > day)
        note.write_text(json.dumps({
            "date": day,
            "reason": f"The official result list has no draw on {day}; the next draw on it is {later}.",
            "checked_at_ist": now.isoformat(timespec="seconds"),
        }, indent=2) + "\n")
        print(f"No draw held on {day}: noted in data/no_draw/{note.name}")
        marked.append(day)
    return marked


def catchup(today: datetime) -> tuple:
    """Catch-up run. Returns (number saved, list of error lines, rejected now)."""
    since = (today - timedelta(days=CATCHUP_DAYS)).isoformat()
    rows = fr.all_rows(fr.get(fr.LIST_URL).text)
    marked = mark_no_draws(rows, today.isoformat(), datetime.now(IST))
    missing = [
        r for r in rows
        if since <= r["draw_date"] < today.isoformat()
        and not saved_for(r["draw_date"]) and not fr.result_path(r).exists()
        and not rejected_for(r["draw_date"]) and not fr.rejected_path(r).exists()
    ]
    print(f"Unsaved draws in the last {CATCHUP_DAYS} days: {len(missing)}")
    saved, errors, rejected = 0, [], 0
    for i, row in enumerate(missing):
        if i:
            time.sleep(PAUSE_SECONDS)
        try:
            out = fetch_and_save(row)
            print(f"Saved {out.name}")
            saved += 1
        except Exception as exc:
            rejected += isinstance(exc, fr.CheckFailed)
            errors.append(f"{row['draw_date']} {row['draw_code']}: {exc}")
            print(f"Failed {row['draw_date']} {row['draw_code']}: {exc}")
    return saved + len(marked), errors, rejected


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
            saved, errors, rejected = catchup(today)
        except Exception as exc:
            saved, errors, rejected, error = 0, [f"Error: {exc}"], 0, exc
        # A draw rejected earlier was already alerted; don't alert for it again.
        yesterday_missing = not saved_for(yesterday) and not rejected_for(yesterday)
        alert = bool(errors) or yesterday_missing
        message = f"Catch-up: {saved} saved."
        if yesterday_missing:
            message += f" Yesterday's result ({yesterday}) is still missing."
        if errors:
            message += " Still missing: " + "; ".join(errors)
        if rejected:
            message += " Failed checks are noted in data/rejected/ and won't be retried."
        print(message)
        write_outputs(saved > 0 or rejected > 0, alert, message)
        return 1 if error or errors else 0

    rejected = False
    try:
        out, status = watch() if "--watch" in sys.argv else run(today.isoformat())
    except fr.CheckFailed as exc:  # alert now; later runs skip this draw
        out, status, error, rejected = None, f"Failed a safety check: {exc}", exc, True
    except Exception as exc:  # report, never crash silently
        out, status, error = None, f"Error: {exc}", exc
    print(status)
    now = datetime.now(IST)  # a watch run ends hours after it started
    if rejected:
        alert = True
        message = (
            f"Today's draw ({today}) failed a safety check and was not saved: {error}. "
            "Later runs will skip it. To retry: fix the parser, delete the note in "
            "data/rejected/, then run the catch-up."
        )
    else:
        alert = (
            (now.hour, now.minute) >= CUTOFF
            and not saved_for(today.isoformat())
            and not rejected_for(today.isoformat())  # already alerted
        )
        message = f"No result saved for {today} by {now:%H:%M} IST. Last status: {status}"
    write_outputs(bool(out) or rejected, alert, message)
    return 1 if error else 0


if __name__ == "__main__":
    sys.exit(main())
