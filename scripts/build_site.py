"""Build the static site from data/results/ into site/.

    python scripts/build_site.py

The CSS is compiled with Tailwind (static/css/tailwind.css -> static/css/site.css),
which needs Node; `npm ci` is run first if node_modules/ is missing.

English only for now. Text lives in i18n/<lang>.toml and settings in site.toml,
so Malayalam (Phase 3, under /ml/) slots in later. "Predictions" are shown to
users as "Guessing" (/guessing/); the data stays in data/predictions/.
"""

import json
import re
import shutil
import subprocess
import sys
import tomllib
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import predict  # noqa: E402  (same folder)
from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT / "data" / "results"
PREDICTIONS_DIR = ROOT / "data" / "predictions"
NO_DRAW_DIR = ROOT / "data" / "no_draw"
# Short names for the "last 3 draws" cards, by lottery slug (site.toml [short_names])
SHORT_NAMES = tomllib.loads((ROOT / "site.toml").read_text()).get("short_names", {})
PREDICTIONS_DAYS = 30  # the site shows the last 30 days; the repo keeps everything
IST = ZoneInfo("Asia/Kolkata")
OUT = ROOT / "site"

TIER_ORDER = ["1st", "Cons", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th", "9th",
              "10th", "11th", "12th"]


# --- Data -----------------------------------------------------------------------

def lottery_display(name: str) -> str:
    """'THIRUVONAM BUMPER LOTTERY' -> 'Thiruvonam Bumper'."""
    words = [w for w in name.split() if w.upper() != "LOTTERY"]
    return " ".join(w.capitalize() for w in words)


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def rupees(amount) -> str:
    """Indian digit grouping: 10000000 -> '₹1,00,00,000'."""
    if amount is None:
        return ""
    s = str(int(amount))
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return "₹" + ",".join(groups + [tail]) if groups else "₹" + tail


def long_date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {d:%B %Y} ({d:%A})"


def day_month(iso: str) -> str:
    """'2026-12-16' -> '16 December' (no year)."""
    d = date.fromisoformat(iso)
    return f"{d.day} {d:%B}"


def day_mon(iso: str) -> str:
    """'2026-12-18' -> '18 Dec' (lists and cards: no year)."""
    d = date.fromisoformat(iso)
    return f"{d.day} {d:%b}"


def day_long(iso: str) -> str:
    """'2026-12-20' -> 'Sunday, 20 December' (on-page text: the year is only in
    month headings and in titles and descriptions for search engines)."""
    d = date.fromisoformat(iso)
    return f"{d:%A}, {d.day} {d:%B}"


def same_number(tickets: list) -> bool:
    """True when every ticket has the same number, only the series differs
    (the usual consolation prize: MO 608673, MP 608673, ...)."""
    return len({t.split()[-1] for t in tickets}) == 1 and all(len(t.split()) == 2 for t in tickets)


def day_long_year(iso: str) -> str:
    """'2026-12-20' -> 'Sunday, 20 December 2026' (draw date line, guess headings)."""
    d = date.fromisoformat(iso)
    return f"{d:%A}, {d.day} {d:%B %Y}"


def short_date(iso: str) -> str:
    return date.fromisoformat(iso).strftime("%d-%m-%Y")


def lottery_image(slug: str, name: str, images: dict):
    """The lottery's own image if it has been added, else None (placeholder box)."""
    folder = images["lottery_dir"]
    if not (ROOT / folder / f"{slug}-1200.webp").exists():
        return None
    return {
        "src": f"/{folder}/{slug}",
        "share": f"{folder}/{slug}-share.jpg",
        "alt": f"{name} lottery ticket design with the name in Malayalam (sample, dummy numbers)",
    }


def load_draws() -> list:
    draws = []
    for f in sorted(RESULTS_DIR.glob("*.json")):
        d = json.loads(f.read_text())
        name = lottery_display(d["lottery"])
        tiers = sorted(
            d["prizes"],
            key=lambda t: TIER_ORDER.index(t["tier"]) if t["tier"] in TIER_ORDER else 99,
        )
        draws.append({
            "date": d["draw_date"],
            "code": d["draw_code"],
            "lottery": name,
            "short_name": SHORT_NAMES.get(slugify(name), name),
            "slug": slugify(name),
            "is_bumper": "BUMPER" in d["lottery"].upper(),
            "next_draw_date": d.get("next_draw_date"),
            "pdf_url": d.get("pdf_url"),
            "tiers": tiers,
            "first_prize": tiers[0]["tickets"][0] if tiers and tiers[0]["tickets"] else "",
            "first_amount": tiers[0]["amount"] if tiers else None,
        })
    draws.sort(key=lambda d: d["date"], reverse=True)
    dates = [d["date"] for d in draws]
    if len(dates) != len(set(dates)):
        sys.exit("Two draws share a date; one page per date is not possible.")
    return draws


# --- Predictions -----------------------------------------------------------------

def winning_fours(tiers: list) -> dict:
    """Last four digits -> prize tiers they win in, in prize order.

    The counting rule: the last four digits of every full ticket in any tier,
    plus every "ending with" number. A number is counted once, whatever its tiers.
    """
    fours = defaultdict(list)
    for t in tiers:
        for four in [x[-4:] for x in t["tickets"]] + list(t["endings"]):
            if t["tier"] not in fours[four]:
                fours[four].append(t["tier"])
    return fours


def score(numbers: list, tiers: list) -> dict:
    fours = winning_fours(tiers)
    matched = {n: fours[n] for n in numbers if n in fours}
    return {"matched": matched, "count": len(matched)}


def next_draws(latest_guess, today: str, text: dict) -> dict:
    """The lottery of each of the next 8 days (only where saved results make it
    certain, by the same rule the guess job uses), and the countdown card's
    "Next: Bhagyathara, Monday" line as built. site.js re-picks the day in the
    browser, since the page can be older than the clock."""
    results = predict.load_results(RESULTS_DIR)
    start = date.fromisoformat(max(latest_guess or today, today))
    days = {}
    for i in range(0, 9):
        day = date.fromisoformat(today) + timedelta(days=i)
        try:
            days[day.isoformat()] = lottery_display(predict.tomorrows_lottery(day, results))
        except predict.CantTell:
            pass
    target = start + timedelta(days=1)
    name = days.get(target.isoformat())
    label = (text["guess_next"].replace("{lottery}", name) if name
             else text["guess_next_day"]).replace("{weekday}", f"{target:%A}")
    return {"days": days, "label": label}


def load_predictions(draws: list, today: str) -> list:
    """Predictions from the last PREDICTIONS_DAYS days (and upcoming), newest first,
    each with its state: scored / pending / no_draw / not_available / other_draw."""
    by_date = {d["date"]: d for d in draws}
    since = (date.fromisoformat(today) - timedelta(days=PREDICTIONS_DAYS)).isoformat()
    out = []
    for f in sorted(PREDICTIONS_DIR.glob("*.json"), reverse=True):
        p = json.loads(f.read_text())
        if p["draw_date"] < since:
            continue
        p["lottery_name"] = lottery_display(p["lottery"])
        p["sorted"] = sorted(p["numbers"])
        p["generated_ist"] = datetime.fromisoformat(p["generated_at_ist"])
        draw = by_date.get(p["draw_date"])
        p["draw"] = draw
        p["score"] = None
        if draw and draw["slug"] == slugify(p["lottery_name"]):
            p["state"] = "scored"
            p["score"] = score(p["numbers"], draw["tiers"])
        elif draw:
            p["state"] = "other_draw"  # a different lottery was drawn that day: not scored
        elif (NO_DRAW_DIR / f"{p['draw_date']}.json").exists():
            p["state"] = "no_draw"
        elif p["draw_date"] >= today:
            p["state"] = "pending"
        else:
            p["state"] = "not_available"
        out.append(p)
    return out


# --- Build ----------------------------------------------------------------------

class Site:
    def __init__(self, settings: dict, text: dict, out: Path):
        self.settings = settings
        self.out = out
        self.base = settings["site"]["base_url"].rstrip("/")
        self.pages = []  # (path, lastmod) for the sitemap
        self.env = Environment(
            loader=FileSystemLoader(ROOT / "templates"),
            autoescape=select_autoescape(["html", "xml"]),
            trim_blocks=True,
            lstrip_blocks=True,
        )
        self.env.filters.update(rupees=rupees, long_date=long_date, short_date=short_date,
                                day_month=day_month, day_mon=day_mon, day_long=day_long,
                                day_long_year=day_long_year, tier_label=self.tier_label)
        self.env.globals.update(
            same_number=same_number,
            site=settings["site"], ads=settings["ads"], images=settings["images"],
            noindex=settings["seo"]["noindex"],
            predictions_enabled=settings["predictions"]["enabled"],
            release=settings["predictions"]["release_ist"],
            accent=settings["predictions"].get("accent") or None,
            search_text=dict(
                {k: v for k, v in text.items() if k.startswith(("search_", "check_", "strip_", "guess_"))},
                cons=text["cons"],
            ),
            t=text, lang="en", base=self.base, tier_label=self.tier_label,
        )
        self.text = text

    def tier_label(self, tier: str) -> str:
        return self.text["cons"] if tier == "Cons" else tier

    def render(self, template: str, path: str, lastmod: str = None, sitemap=True, **ctx):
        """path is the URL path, e.g. '/result/2026-12-12/'."""
        html = self.env.get_template(template).render(
            path=path, canonical=self.base + path, **ctx
        )
        target = self.out / path.lstrip("/")
        if path.endswith("/"):
            target = target / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html)
        if sitemap:
            self.pages.append((path, lastmod))


def search_data(draw: dict) -> dict:
    """Small per-draw file for the ticket search (no PDF text)."""
    return {
        "date": draw["date"], "code": draw["code"], "lottery": draw["lottery"],
        "tiers": [
            {"tier": t["tier"], "amount": t["amount"], "tickets": t["tickets"],
             "endings": t["endings"]}
            for t in draw["tiers"]
        ],
    }


def build_css(out: Path) -> None:
    """Compile static/css/tailwind.css into <out>/static/css/site.css (minified)."""
    cli = ROOT / "node_modules" / ".bin" / "tailwindcss"
    if not cli.exists():
        subprocess.run(["npm", "ci", "--no-audit", "--no-fund"], cwd=ROOT, check=True)
    src = out / "static" / "css" / "tailwind.css"
    subprocess.run([str(cli), "-i", str(ROOT / "static" / "css" / "tailwind.css"),
                    "-o", str(out / "static" / "css" / "site.css"), "--minify"],
                   cwd=ROOT, check=True, capture_output=True)
    src.unlink()  # the source isn't served


def build(out: Path = OUT, show_ads: bool = None, noindex: bool = None,
          today: str = None) -> int:
    today = today or datetime.now(IST).date().isoformat()
    settings = tomllib.loads((ROOT / "site.toml").read_text())
    if show_ads is not None:  # used by the tests
        settings["ads"]["show"] = show_ads
    if noindex is not None:  # used by the tests
        settings["seo"]["noindex"] = noindex
    text = tomllib.loads((ROOT / "i18n" / "en.toml").read_text())
    draws = load_draws()
    if not draws:
        sys.exit("No results in data/results/")

    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(ROOT / "static", out / "static")
    build_css(out)

    site = Site(settings, text, out)
    latest = draws[0]
    by_lottery = defaultdict(list)
    by_month = defaultdict(list)
    for d in draws:
        by_lottery[d["slug"]].append(d)
        by_month[d["date"][:7]].append(d)
    lotteries = sorted(
        ({"slug": s, "name": ds[0]["lottery"], "count": len(ds), "latest": ds[0],
          "is_bumper": ds[0]["is_bumper"]} for s, ds in by_lottery.items()),
        key=lambda x: (x["is_bumper"], x["name"]),
    )

    predictions = load_predictions(draws, today) if settings["predictions"]["enabled"] else []
    predicted = {p["draw_date"] for p in predictions}

    images = settings["images"]
    for d in draws:
        d["has_prediction"] = d["date"] in predicted
        d["image"] = lottery_image(d["slug"], d["lottery"], images)
    strip = draws[:3]  # "Today / Yesterday / 16 December" links (labels set in the browser)

    def draw_page(path, d, **ctx):
        site.render(
            "result.html", path, lastmod=d["date"], draw=d, strip=strip,
            draw_json=search_data(d),
            share_image=d["image"]["share"] if d["image"] else None, **ctx,
        )

    # Home: latest result
    draw_page("/", latest, is_home=True, recent=draws[1:8],
              prev_draw=draws[1] if len(draws) > 1 else None, next_draw=None)

    # One page per draw date
    for i, d in enumerate(draws):
        draw_page(
            f"/result/{d['date']}/", d, is_home=False, recent=[],
            prev_draw=draws[i + 1] if i + 1 < len(draws) else None,
            next_draw=draws[i - 1] if i > 0 else None,
        )

    # One page per lottery
    for lot in lotteries:
        image = lot["latest"]["image"]
        site.render("lottery.html", f"/lottery/{lot['slug']}/",
                    lastmod=lot["latest"]["date"], lottery=lot,
                    draws=by_lottery[lot["slug"]], image=image,
                    share_image=image["share"] if image else None)

    # Archive by month, plus the list of lotteries
    months = [
        {"id": k, "label": date.fromisoformat(k + "-01").strftime("%B %Y"), "draws": v}
        for k, v in sorted(by_month.items(), reverse=True)
    ]
    site.render("archive.html", "/archive/", lastmod=latest["date"], months=months,
                lotteries=lotteries)

    # Ticket search + its data
    data_dir = out / "data" / "draws"
    data_dir.mkdir(parents=True)
    for d in draws:
        (data_dir / f"{d['date']}.json").write_text(
            json.dumps(search_data(d), separators=(",", ":"), ensure_ascii=False))
    (out / "data" / "index.json").write_text(json.dumps(
        [{"date": d["date"], "code": d["code"], "lottery": d["lottery"]} for d in draws],
        separators=(",", ":"), ensure_ascii=False))
    site.render("search.html", "/search/", lastmod=latest["date"], draws=draws)

    # Guessing (internally "predictions"): the newest unscored guess on top,
    # then the last 30 days. The countdown needs the newest guess's date.
    if settings["predictions"]["enabled"]:
        site.env.globals["latest_guess"] = max(
            (f.name[:10] for f in PREDICTIONS_DIR.glob("*.json")), default=None)
        site.env.globals["next_draws"] = next_draws(
            site.env.globals["latest_guess"], today, text)
        # Always show a full set of numbers on top: the upcoming guess, or else the
        # newest one (with its matches) until the next numbers arrive.
        pending = [p for p in predictions if p["state"] == "pending"]
        featured = pending[0] if pending else (predictions[0] if predictions else None)
        site.render("guessing.html", "/guessing/", lastmod=today,
                    featured=featured, past=[p for p in predictions if p is not featured])
        for p in predictions:
            site.render("guess.html", f"/guessing/{p['draw_date']}/", lastmod=p["draw_date"], p=p)

    # Info pages
    for page in ("about", "contact", "privacy", "terms"):
        site.render(f"{page}.html", f"/{page}/")
    site.render("404.html", "/404.html", sitemap=False)

    # sitemap.xml and robots.txt (no sitemap while the site is set to noindex)
    if settings["seo"]["noindex"]:
        (out / "robots.txt").write_text("User-agent: *\nDisallow: /\n")
    else:
        (out / "sitemap.xml").write_text(
            site.env.get_template("sitemap.xml").render(pages=site.pages))
        (out / "robots.txt").write_text(
            f"User-agent: *\nAllow: /\n\nSitemap: {site.base}/sitemap.xml\n")

    print(f"Built {len(site.pages)} pages ({len(draws)} draws, {len(lotteries)} lotteries, "
          f"{len(predictions)} guesses) "
          f"into {out}/")
    return 0


if __name__ == "__main__":
    sys.exit(build())
