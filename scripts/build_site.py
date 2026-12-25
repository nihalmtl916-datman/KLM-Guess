"""Build the static site from data/results/ into site/.

    python scripts/build_site.py

The CSS is compiled with Tailwind (static/css/tailwind.css -> static/css/site.css),
which needs Node; `npm ci` is run first if node_modules/ is missing.

English at the root and Malayalam under /ml/. Text lives in i18n/<lang>.toml and settings in site.toml,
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

LANGS = ("en", "ml")  # English at the root, Malayalam under /ml/

# The only keys i18n/ml.toml may set: supporting text. Menu labels, titles,
# descriptions, headings, lottery and prize names always come from en.toml (keyword rule).
ML_KEYS = frozenset("""
footer_note_before footer_note_link footer_note_after disclaimer_title disclaimer
official_source next_draw place tickets_ending draws show_all_tickets
search_intro search_date search_ticket search_button search_noscript
check_label check_bad_input check_won check_not_won check_ending_won
check_ending_not_won check_full_match check_full_match_many check_type_more
check_contains check_more check_close check_need_full check_verify check_load_error
guess_disclaimer guess_to_today guess_to_tomorrow about_body contact_intro contact_claims
""".split())


def load_text(lang: str) -> dict:
    """English text, with i18n/ml.toml's supporting text on top for Malayalam."""
    text = tomllib.loads((ROOT / "i18n" / "en.toml").read_text())
    if lang == "en":
        return text
    extra = tomllib.loads((ROOT / "i18n" / f"{lang}.toml").read_text())
    bad = sorted(set(extra) - ML_KEYS)
    if bad:
        sys.exit(f"i18n/{lang}.toml may not set {', '.join(bad)} (keyword text stays English)")
    return dict(text, **extra)


def lang_prefix(lang: str) -> str:
    return "" if lang == "en" else f"/{lang}"


class Site:
    def __init__(self, settings: dict, text: dict, out: Path, lang: str = "en"):
        self.settings = settings
        self.out = out
        self.lang = lang
        self.lp = lang_prefix(lang)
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
            accent=settings["predictions"].get("accent") or None,
            search_text=dict(
                {k: v for k, v in text.items() if k.startswith(("search_", "check_", "strip_", "guess_"))},
                cons=text["cons"],
            ),
            t=text, lang=lang, lp=self.lp, twins=True, base=self.base, tier_label=self.tier_label,
        )
        self.text = text

    def tier_label(self, tier: str) -> str:
        return self.text["cons"] if tier == "Cons" else tier

    def render(self, template: str, path: str, lastmod: str = None, sitemap=True, **ctx):
        """path is the URL path without the language prefix, e.g. '/result/2026-12-12/'."""
        html = self.env.get_template(template).render(
            path=path, canonical=self.base + self.lp + path, **ctx
        )
        target = self.out / (self.lp + path).lstrip("/")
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


# --- Guessing pages: /guessing/today/ and /guessing/tomorrow/ ---------------------

GUESS_PAGES = ("today", "tomorrow")


def hhmm(value: str) -> int:
    h, m = value.split(":")
    return int(h) * 60 + int(m)


def guess_state(page: str, today: str, now_min: int, guesses: list, results: list,
                release: str, late: str) -> dict:
    """Same rules as guessState() in static/js/guessday.js (tests check they agree).
    state: numbers / over (today's result is saved) / coming (before the release
    time) / shortly (release time to `late`) / none (no guess for the draw)."""
    day = date.fromisoformat(today)
    target = (day if page == "today" else day + timedelta(days=1)).isoformat()
    guess = next((g for g in guesses if g["date"] == target), None)
    if page == "today":
        if target in results:
            return {"state": "over", "date": target, "guess": None}
        return {"state": "numbers" if guess else "none", "date": target, "guess": guess}
    if guess:
        return {"state": "numbers", "date": target, "guess": guess}
    if now_min < hhmm(release):
        return {"state": "coming", "date": target, "guess": None}
    if now_min < hhmm(late):
        return {"state": "shortly", "date": target, "guess": None}
    return {"state": "none", "date": target, "guess": None}


def clock_label(value: str) -> str:
    """'10:00' -> '10 AM', '13:30' -> '1:30 PM'."""
    t = datetime.strptime(value, "%H:%M")
    return t.strftime("%-I %p") if t.minute == 0 else t.strftime("%-I:%M %p")


def guess_text(page: str, st: dict, text: dict, release: str, lp: str = "") -> dict:
    """Title, description, heading and button for one page state (site.js builds the
    same from the same strings in the browser)."""
    when = text[f"guess_{page}"]
    g = st["guess"]
    out = {"kicker": text["guess_kicker"].replace("{when}", when)}
    if g:
        out.update(
            title=text["guess_title"].replace("{when}", when).replace("{lottery}", g["lottery"])
            .replace("{short}", g["short"]),
            description=text["guess_description"].replace("{when}", when.lower())
            .replace("{count}", str(len(g["numbers"]))).replace("{lottery}", g["lottery"])
            .replace("{long}", g["long"]),
            name=f'{g["lottery"]}, {g["weekday"]}', button=None)
        return out
    message = {"over": text["guess_over"], "shortly": text["guess_shortly"],
               "coming": text["guess_coming_at"].replace("{time}", clock_label(release)),
               "none": text["guess_none_for_draw"]}[st["state"]]
    other = "tomorrow" if page == "today" else "today"
    out.update(
        title=text["guess_title_plain"].replace("{when}", when),
        description=text["guess_description_plain"].replace("{when}", when.lower()),
        name=message, button={"href": f"{lp}/guessing/{other}/", "label": text[f"guess_to_{other}"]})
    return out


def guessing_pages(site, settings: dict, text: dict, draws: list, now: datetime) -> list:
    """Render /guessing/today/ and /guessing/tomorrow/, and _redirects for the old
    addresses. The saved guess files (and the scoring code) are kept, unused here."""
    cfg = settings["predictions"]
    today = now.date().isoformat()
    since = (now.date() - timedelta(days=1)).isoformat()  # covers a rebuild a day late
    guesses = []
    for f in sorted(PREDICTIONS_DIR.glob("*.json")):
        p = json.loads(f.read_text())
        if p["draw_date"] < since:
            continue
        d = date.fromisoformat(p["draw_date"])
        guesses.append({
            "date": p["draw_date"], "lottery": lottery_display(p["lottery"]),
            "weekday": f"{d:%A}", "short": f"{d:%a}, {d.day} {d:%b}",
            "long": f"{d:%A}, {d.day} {d:%B %Y}", "numbers": sorted(p["numbers"]),
        })
    dates = {g["date"] for g in guesses} | {today, (now.date() + timedelta(days=1)).isoformat()}
    results = sorted(d["date"] for d in draws if d["date"] in dates)
    data = {"guesses": guesses, "results": results, "release": cfg["release_ist"],
            "late": cfg["late_until_ist"], "site": settings["site"]["name"], "lp": site.lp}
    for page in GUESS_PAGES:
        st = guess_state(page, today, now.hour * 60 + now.minute, guesses, results,
                         cfg["release_ist"], cfg["late_until_ist"])
        site.render("guess-day.html", f"/guessing/{page}/", lastmod=today, page=page, st=st,
                    words=guess_text(page, st, text, cfg["release_ist"], site.lp),
                    guess_data=dict(data, page=page))
    return guesses


def write_redirects(out: Path) -> None:
    """Cloudflare _redirects: /guessing/ and every old per-date guess address go to
    /guessing/today/ (and /ml/guessing/ to /ml/guessing/today/). Only exact dates of saved guesses are listed (no wildcard), so
    /guessing/today/ and /guessing/tomorrow/ can never be redirected (no loop)."""
    lines = ["/guessing /guessing/today/ 301", "/guessing/ /guessing/today/ 301",
             "/ml/guessing /ml/guessing/today/ 301", "/ml/guessing/ /ml/guessing/today/ 301"]
    for day in sorted({f.name[:10] for f in PREDICTIONS_DIR.glob("*.json")}):
        lines += [f"/guessing/{day} /guessing/today/ 301", f"/guessing/{day}/ /guessing/today/ 301"]
    (out / "_redirects").write_text("\n".join(lines) + "\n")


def render_language(site, settings, draws, latest, lotteries, by_lottery, by_month, strip, now):
    """Render every page in one language (site.lang). Returns the guesses shown."""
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

    # Ticket search (its data files are shared by both languages)
    site.render("search.html", "/search/", lastmod=latest["date"], draws=draws)

    # Guessing (internally "predictions"): two pages, today and tomorrow. Which
    # guess each shows is worked out again in the browser (static/js/guessday.js),
    # so they stay right at midnight and when a rebuild is late.
    guesses = []
    if settings["predictions"]["enabled"]:
        guesses = guessing_pages(site, settings, site.text, draws, now)

    # Info pages
    for page in ("about", "contact", "privacy", "terms"):
        site.render(f"{page}.html", f"/{page}/")
    if site.lang == "en":  # one 404 page for the whole site
        site.render("404.html", "/404.html", sitemap=False, twins=False)

    return guesses


def build(out: Path = OUT, show_ads: bool = None, noindex: bool = None,
          today: str = None, now: datetime = None) -> int:
    # now: the India time the guessing pages are built for (tests pass it in)
    if now is None:
        now = (datetime.combine(date.fromisoformat(today), datetime.min.time().replace(hour=12),
                                IST) if today else datetime.now(IST))
    today = today or now.date().isoformat()
    settings = tomllib.loads((ROOT / "site.toml").read_text())
    if show_ads is not None:  # used by the tests
        settings["ads"]["show"] = show_ads
    if noindex is not None:  # used by the tests
        settings["seo"]["noindex"] = noindex
    draws = load_draws()
    if not draws:
        sys.exit("No results in data/results/")

    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(ROOT / "static", out / "static")
    build_css(out)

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

    images = settings["images"]
    for d in draws:
        d["image"] = lottery_image(d["slug"], d["lottery"], images)
    strip = draws[:3]  # "Today / Yesterday / 16 December" links (labels set in the browser)

    # Ticket search + its data
    data_dir = out / "data" / "draws"
    data_dir.mkdir(parents=True)
    for d in draws:
        (data_dir / f"{d['date']}.json").write_text(
            json.dumps(search_data(d), separators=(",", ":"), ensure_ascii=False))
    (out / "data" / "index.json").write_text(json.dumps(
        [{"date": d["date"], "code": d["code"], "lottery": d["lottery"]} for d in draws],
        separators=(",", ":"), ensure_ascii=False))
    sites = [Site(settings, load_text(lang), out, lang) for lang in LANGS]
    for site in sites:
        guesses = render_language(site, settings, draws, latest, lotteries, by_lottery, by_month, strip, now)
    write_redirects(out)

    # sitemap.xml and robots.txt (no sitemap while the site is set to noindex)
    if settings["seo"]["noindex"]:
        (out / "robots.txt").write_text("User-agent: *\nDisallow: /\n")
    else:
        (out / "sitemap.xml").write_text(
            sites[0].env.get_template("sitemap.xml").render(pages=sites[0].pages,
                                                            prefixes=[lang_prefix(l) for l in LANGS]))
        (out / "robots.txt").write_text(
            f"User-agent: *\nAllow: /\n\nSitemap: {sites[0].base}/sitemap.xml\n")

    print(f"Built {sum(len(x.pages) for x in sites)} pages in {len(LANGS)} languages "
          f"({len(draws)} draws, {len(lotteries)} lotteries, "
          f"{len(guesses)} guesses on the guessing pages) "
          f"into {out}/")
    return 0


if __name__ == "__main__":
    sys.exit(build())
