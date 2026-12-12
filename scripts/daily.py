"""Daily job: save today's result once, politely, and flag an alert at the cutoff.

Run every 15 minutes from about 4:15 PM to 8 PM IST by GitHub Actions.

  - Today's result already saved      -> stop, no network request.
  - List page not showing today's draw -> stop, try again next run (1 request).
  - Today's draw on the list           -> download PDF, check it, save it.
  - At/after the cutoff, still nothing -> ask the workflow to send an alert.

Writes saved / alert / message to $GITHUB_OUTPUT when run in Actions.
Exit code 1 only when something actually went wrong (not for "not yet").
"""

import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import fetch_result as fr

IST = ZoneInfo("Asia/Kolkata")
CUTOFF = (19, 55)  # 7:55 PM IST: the 8 PM run is the last one


def saved_for(date_iso: str) -> list:
    return sorted(fr.OUT_DIR.glob(f"{date_iso}-*.json"))


def check_result(row: dict, result: dict) -> None:
    """Refuse to save anything that doesn't match the list page."""
    if result["pdf_draw_code"] != row["draw_code"]:
        raise RuntimeError(
            f"PDF draw code {result['pdf_draw_code']} != list {row['draw_code']}"
        )
    if result["pdf_draw_date"] != row["draw_date"]:
        raise RuntimeError(
            f"PDF date {result['pdf_draw_date']} != list {row['draw_date']}"
        )
    if not result["prizes"] or not result["prizes"][0]["tickets"]:
        raise RuntimeError("No prizes found in the PDF (layout changed?)")


def run(today: str) -> tuple:
    """Returns (saved_path_or_None, status message)."""
    if saved_for(today):
        return None, f"Already saved: {saved_for(today)[0].name}"

    row = fr.latest_row(fr.get(fr.LIST_URL).text)
    print(f"Latest on list page: {row['list_label']} on {row['draw_date']}")
    if row["draw_date"] != today:
        return None, f"Today's result ({today}) not published yet"
    if fr.result_path(row).exists():
        return None, f"Already saved: {fr.result_path(row).name}"

    result = fr.build_result(row)
    check_result(row, result)
    out = fr.save(result)
    fr.print_summary(result)
    return out, f"Saved {out.name}"


def main() -> int:
    now = datetime.now(IST)
    today = now.date().isoformat()
    error = None
    try:
        out, message = run(today)
    except Exception as exc:  # report, never crash silently
        out, message, error = None, f"Error: {exc}", exc
    print(message)

    past_cutoff = (now.hour, now.minute) >= CUTOFF
    alert = past_cutoff and not saved_for(today)

    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a") as f:
            f.write(f"saved={'true' if out else 'false'}\n")
            f.write(f"alert={'true' if alert else 'false'}\n")
            f.write(f"message=No result saved for {today} by {now:%H:%M} IST. Last status: "
                    f"{message.replace(chr(10), ' ')}\n")
    return 1 if error else 0


if __name__ == "__main__":
    sys.exit(main())
