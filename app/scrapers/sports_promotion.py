"""Sports-Promotion (Switzerland) — https://www.sports-promotion.ch/calendrier/

Swiss organiser (Boudry) of track days with your own car on circuits in
France, Germany, Austria and Spain, usually two days in a row, in two groups
(GT / racing cars / prototypes, and single-seaters), plus an afternoon on the
ice circuit at Flaine with your own road car. Anyone books by the form on the
event page (driving licence or racing licence number).

The calendar page is a grid of posts:

  <article class="w-grid-item … post-5583" data-id="5583">
    <div class="… date_event"><span class="w-post-elm-value">27</span></div>  -
    <div class="… date_event_end"><span class="w-post-elm-value">28 février 2027</span></div>
    <h2 class="… post_title">Paul Ricard Le Castellet (F)</h2>
    <div class="… location">Le Castellet</div>
    <div class="… post_content"><p>GT/Racing/protos et Formules</p></div>
    <a class="w-btn" href="https://www.sports-promotion.ch/paul-ricard-le-castellet-f-2/">Voir</a>

The first day is a bare day number (empty for a one-day event), the last day
a full date. Each kept event's own page is then read for the price ("Par
voiture €1690.- 1 jour", with "Dès le 01.02.2027 €1800.-" when a dearer price
is announced), the noise limit and, for half days, the hours.

Kept: posts whose category line starts with "GT" (your own car).
Dropped: "SimRacing" evenings and "Stage" posts (single-seater courses in
supplied cars). "COMPLET" in the title marks the event sold out. Prices on
the site are in euros. One row per day; the price given is for one day.

Requests: the calendar plus one page per kept event (8 in December 2026,
never more than 12), half a second apart.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import asyncio
import re
from datetime import date, timedelta
from ._base import RawEvent, get_html
from ._months import find_date

SOURCE_SLUG = "sports_promotion"
ORGANISER = "Sports Promotion"
CALENDAR_URL = "https://www.sports-promotion.ch/calendrier/"
MAX_DETAIL_PAGES = 12

CIRCUITS = [
    ("flaine", "Flaine"), ("ricard", "Paul Ricard"), ("castellet", "Paul Ricard"),
    ("barcelon", "Barcelona-Catalunya"), ("red bull", "Red Bull Ring"),
    ("hockenheim", "Hockenheim"), ("dijon", "Dijon-Prenois"), ("magny", "Magny-Cours"),
    ("salzburg", "Salzburgring"), ("mugello", "Mugello"), ("monza", "Monza"),
    ("imola", "Imola"), ("spa", "Spa-Francorchamps"), ("nürburgring", "Nürburgring (Grand Prix)"),
    ("nurburgring", "Nürburgring (Grand Prix)"), ("bresse", "Bresse"), ("lédenon", "Lédenon"),
    ("ledenon", "Lédenon"), ("anneau du rhin", "Anneau du Rhin"), ("portim", "Portimão"),
    ("valenc", "Valencia (Ricardo Tormo)"), ("misano", "Misano"), ("zandvoort", "Zandvoort"),
]
PRICE_RE = re.compile(r"Par voiture\s*€\s*(\d[\d'’.]*?)\.?-\s*(?:1 jour|par voiture)", re.I)
LATER_RE = re.compile(r"D[èe]s le\s*(\d{2})\.(\d{2})\.(\d{2,4})\s*€\s*(\d[\d'’.]*?)\.?-", re.I)
TWO_DAY_RE = re.compile(r"Par voiture\s*€\s*(\d[\d'’.]*?)\.?-\s*2 jours", re.I)
NOISE_RE = re.compile(r"Restriction bruit\s*(\d{2,3})\s*dB", re.I)
HOURS_RE = re.compile(r"de\s+(\d{1,2})h(\d{2})\s+à\s+(\d{1,2})h(\d{2})", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _amount(raw: str) -> int | None:
    digits = re.sub(r"\D", "", raw or "")
    return int(digits) if digits else None


def _days(first: str, last: date) -> list[date]:
    """('27', 28 Feb) -> [27 Feb, 28 Feb]; ('', d) -> [d]; ('30', 1 Jul) -> [30 Jun, 1 Jul]."""
    if not first.isdigit():
        return [last]
    n = int(first)
    start = None
    for back in range(0, 7):
        d = last - timedelta(days=back)
        if d.day == n:
            start = d
            break
    if start is None:
        return [last]
    return [start + timedelta(days=i) for i in range((last - start).days + 1)]


async def _details(url: str, today: date) -> dict:
    """Price for one day, two-day price, noise limit and hours from an event page."""
    try:
        tree = await get_html(url, timeout=40.0)
    except Exception:
        return {}
    for junk in tree.css("script, style, form"):
        junk.decompose()
    text = _text(tree.body)
    out: dict = {}
    m = PRICE_RE.search(text)
    if m:
        price = _amount(m.group(1))
        later = LATER_RE.search(text[m.end():m.end() + 60])
        if later:
            year = int(later.group(3)) + (2000 if len(later.group(3)) == 2 else 0)
            try:
                if today >= date(year, int(later.group(2)), int(later.group(1))):
                    price = _amount(later.group(4)) or price
            except ValueError:
                pass
        out["price"] = price
    two = TWO_DAY_RE.search(text)
    if two:
        out["two"] = _amount(two.group(1))
    noise = NOISE_RE.search(text)
    if noise:
        out["noise"] = f"{noise.group(1)} dB"
    hours = HOURS_RE.search(text)
    if hours:
        out["hours"] = (int(hours.group(1)), int(hours.group(3)),
                        f"{hours.group(1)}h{hours.group(2)} to {hours.group(3)}h{hours.group(4)}")
    return out


async def fetch() -> list[RawEvent]:
    tree = await get_html(CALENDAR_URL, timeout=40.0)
    posts = tree.css("article.w-grid-item")
    if not posts:
        raise RuntimeError("no calendar posts on the Sports-Promotion calendar page")

    today = date.today()
    kept: list[dict] = []
    seen: set[str] = set()
    for post in posts:
        last = find_date(_text(post.css_first(".date_event_end")))
        if not last or last < today:
            continue
        title = _text(post.css_first(".post_title"))
        kind = _text(post.css_first(".post_content"))
        if not kind.upper().startswith("GT") or "stage" in title.lower():
            continue
        place = _text(post.css_first(".location"))
        low = (title + " " + place).lower()
        circuit = next((c for key, c in CIRCUITS if key in low), None) or place
        post_id = post.attributes.get("data-id") or ""
        link = post.css_first("a.w-btn") or post.css_first("a[href]")
        href = (link.attributes.get("href") or "") if link is not None else ""
        if not circuit or not post_id or post_id in seen:
            continue
        seen.add(post_id)
        kept.append({
            "id": post_id, "circuit": circuit, "kind": kind, "url": href or CALENDAR_URL,
            "full": "complet" in title.lower(),
            "days": _days(_text(post.css_first(".date_event")), last),
            "ice": "glace" in title.lower(),
        })

    out: list[RawEvent] = []
    for n, ev in enumerate(kept):
        info: dict = {}
        if n < MAX_DETAIL_PAGES and ev["url"] != CALENDAR_URL:
            await asyncio.sleep(0.5)
            info = await _details(ev["url"], today)
        total = len(ev["days"])
        session = "day"
        hours = info.get("hours")
        if hours and total == 1:
            session = "pm" if hours[0] >= 12 else ("am" if hours[1] <= 14 else "day")
        for i, d in enumerate(ev["days"], 1):
            if d < today:
                continue
            notes = [ev["kind"]]
            if total > 1:
                notes.insert(0, f"Day {i} of {total}")
                if info.get("two") and info.get("price"):
                    notes.append(f"both days €{info['two']}")
                elif info.get("two"):
                    notes.append(f"sold as the {total} days together, €{info['two']}")
            if hours and total == 1:
                notes.append(hours[2])
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=ev["circuit"],
                event_date=d, booking_url=ev["url"],
                title="Roulage sur circuit glace" if ev["ice"] else "Journée de roulage",
                price_text=f"€{info['price']}" if info.get("price") else None, currency="EUR",
                noise_text=info.get("noise"), sold_out=ev["full"],
                notes="; ".join(notes), session=session,
                external_id=f"sportspromotion-{ev['id']}-{d.isoformat()}", region="EU",
            ))
    return out
