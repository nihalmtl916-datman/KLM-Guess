"""Make the evening's predictions (shown on the site as "Guessing"): N random
four-digit numbers for tomorrow's draw.

    python scripts/predict.py                         # scheduled run, ~5:30 PM IST
    python scripts/predict.py --lottery "SAMRUDHI"    # manual run: you name the lottery
    python scripts/predict.py --lottery "..." --date 2026-12-20

These are random numbers, not real predictions. Each number is drawn uniformly
at random from 0000-9999 with Python's `secrets` module, all different. No
patterns, no tuning, no re-rolling: the first draw is the one that is kept.

Rules:
  - One file per draw: data/predictions/<date>-<lottery-slug>.json.
  - Never overwrite: if the file exists, do nothing (no alert).
  - Never for a draw whose result is already saved.
  - Which lottery is tomorrow? Only when both agree:
      1. the weekday pattern of the saved regular draws (recent weeks, no bumpers), and
      2. that lottery's last result PDF says its next draw is tomorrow.
    Otherwise skip and alert. The manual run (--lottery) is for those days.

Writes saved / alert / message to $GITHUB_OUTPUT when run in Actions.
"""

import argparse
import json
import os
import re
import secrets
import sys
import tomllib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT / "data" / "results"
PREDICTIONS_DIR = ROOT / "data" / "predictions"
IST = ZoneInfo("Asia/Kolkata")
PATTERN_WEEKS = 4  # the last 4 regular draws on that weekday must all be the same lottery


class CantTell(Exception):
    """Tomorrow's lottery is not certain: skip and alert."""


def slugify(name: str) -> str:
    name = re.sub(r"\bLOTTERY\b", "", name.upper())
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def per_draw() -> int:
    return tomllib.loads((ROOT / "site.toml").read_text())["predictions"]["per_draw"]


def load_results(results_dir: Path = None) -> list:
    results_dir = results_dir or RESULTS_DIR
    return sorted((json.loads(p.read_text()) for p in results_dir.glob("*.json")),
                  key=lambda r: r["draw_date"])


def tomorrows_lottery(day: date, results: list) -> str:
    """The lottery drawn on `day`, or CantTell with the reason."""
    weekday = day.weekday()
    regular = [r for r in results if "BUMPER" not in r["lottery"].upper()
               and date.fromisoformat(r["draw_date"]).weekday() == weekday]
    recent = [r["lottery"] for r in regular[-PATTERN_WEEKS:]]
    if len(recent) < PATTERN_WEEKS or len(set(recent)) != 1:
        raise CantTell(f"No steady weekday pattern for {day:%A}s (last draws: {recent or 'none'}).")
    lottery = recent[0]

    latest = [r for r in results if r["lottery"] == lottery][-1]
    next_date = latest.get("next_draw_date")
    if next_date != day.isoformat():
        raise CantTell(
            f"{day:%A}s are usually {lottery}, but its last result ({latest['draw_code']}, "
            f"{latest['draw_date']}) says the next draw is {next_date or 'not given'}, "
            f"not {day.isoformat()}.")
    return lottery


def prediction_path(day: date, lottery: str, out_dir: Path = None) -> Path:
    return (out_dir or PREDICTIONS_DIR) / f"{day.isoformat()}-{slugify(lottery)}.json"


def make_numbers(count: int) -> list:
    """`count` different numbers, uniform over 0000-9999, in the order drawn."""
    return [f"{n:04d}" for n in secrets.SystemRandom().sample(range(10000), count)]


def generate(day: date, lottery: str, count: int, now: datetime, out_dir: Path = None):
    """Write the file and return its path, or None if any file for that day exists."""
    out_dir = out_dir or PREDICTIONS_DIR
    existing = sorted(out_dir.glob(f"{day.isoformat()}-*.json"))
    if existing:
        return None, f"Already made: {existing[0].name}"
    run_url = None
    if os.environ.get("GITHUB_RUN_ID"):
        run_url = (f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/"
                   f"{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}")
    record = {
        "draw_date": day.isoformat(),
        "lottery": lottery,
        "count": count,
        "numbers": make_numbers(count),
        "method": f"secrets.SystemRandom().sample(range(10000), {count})",
        "generated_at_utc": now.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "generated_at_ist": now.astimezone(IST).isoformat(timespec="seconds"),
        "run_url": run_url,
    }
    path = prediction_path(day, lottery, out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(path, "x") as f:  # "x": fails rather than overwrite
        json.dump(record, f, indent=2)
        f.write("\n")
    return path, f"Saved {path.name}"


def write_outputs(saved: bool, alert: bool, message: str) -> None:
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a") as f:
            f.write(f"saved={'true' if saved else 'false'}\n")
            f.write(f"alert={'true' if alert else 'false'}\n")
            f.write(f"message={message.replace(chr(10), ' ')}\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lottery", help="manual run: the lottery's name, e.g. SAMRUDHI")
    ap.add_argument("--date", help="manual run: draw date YYYY-MM-DD (default: tomorrow, IST)")
    args = ap.parse_args(argv)

    now = datetime.now(IST)
    day = date.fromisoformat(args.date) if args.date else now.date() + timedelta(days=1)
    if day <= now.date():
        message = f"Not making guesses for {day}: the draw is today or already past."
        print(message)
        write_outputs(False, True, message)
        return 1

    existing = sorted(PREDICTIONS_DIR.glob(f"{day.isoformat()}-*.json"))
    if existing:  # backup runs: nothing to do, no alert
        message = f"Already made: {existing[0].name}"
        print(message)
        write_outputs(False, False, message)
        return 0

    if any(RESULTS_DIR.glob(f"{day.isoformat()}-*.json")):
        message = f"Not making guesses for {day}: its result is already saved."
        print(message)
        write_outputs(False, True, message)
        return 1

    try:
        lottery = args.lottery.strip().upper() if args.lottery else tomorrows_lottery(day, load_results())
    except CantTell as exc:
        message = f"Guesses for {day} skipped: can't tell which lottery is drawn. {exc} " \
                  "Run 'Predictions' in GitHub Actions by hand with the lottery name if there is a draw."
        print(message)
        write_outputs(False, True, message)
        return 0
    if not lottery:
        write_outputs(False, True, "Manual predictions run: the lottery name was empty.")
        return 1

    path, message = generate(day, lottery, per_draw(), now)
    print(message)
    write_outputs(bool(path), False, message)
    return 0


if __name__ == "__main__":
    sys.exit(main())
