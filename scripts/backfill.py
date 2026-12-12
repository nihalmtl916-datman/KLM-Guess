"""One-time backfill: save every draw on the official list page (latest ~100).

  - Skips draws already saved (no request for those).
  - Pauses 10 s between PDF downloads.
  - Same safety checks as the daily job; a draw that fails is skipped, not saved.
  - Reports saved / skipped / failed, and saved draws whose prize tiers differ
    from the usual 1st, Cons, 2nd ... 9th layout (e.g. bumper draws).

Writes the report to the log and, in GitHub Actions, to the run summary.
"""

import json
import os
import sys
import time

import fetch_result as fr
from daily import PAUSE_SECONDS, fetch_and_save, saved_for

USUAL_TIERS = ["1st", "Cons", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th", "9th"]


def main() -> int:
    rows = fr.all_rows(fr.get(fr.LIST_URL).text)
    print(f"Draws on the list page: {len(rows)}")

    saved, skipped, failed, odd = [], [], [], []
    downloads = 0
    for row in rows:
        name = f"{row['draw_date']} {row['draw_code']} ({row['lottery']})"
        if fr.result_path(row).exists() or saved_for(row["draw_date"]):
            skipped.append(name)
            continue
        if downloads:
            time.sleep(PAUSE_SECONDS)
        downloads += 1
        try:
            out = fetch_and_save(row)
        except Exception as exc:
            failed.append(f"{name}: {exc}")
            print(f"FAILED {name}: {exc}")
            continue
        saved.append(name)
        print(f"Saved {out.name}")
        tiers = [t["tier"] for t in json.loads(out.read_text())["prizes"]]
        if tiers != USUAL_TIERS:
            odd.append(f"{name}: tiers {', '.join(tiers)}")

    lines = [
        "## Backfill report",
        f"- Draws on list page: {len(rows)}",
        f"- Saved: {len(saved)}",
        f"- Already saved (skipped): {len(skipped)}",
        f"- Failed checks (not saved): {len(failed)}",
        f"- Saved with a different prize-tier layout: {len(odd)}",
    ]
    if failed:
        lines += ["", "### Failed"] + [f"- {f}" for f in failed]
    if odd:
        lines += ["", "### Different tier layout (please review)"] + [f"- {o}" for o in odd]
    report = "\n".join(lines) + "\n"
    print("\n" + report)

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as f:
            f.write(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
