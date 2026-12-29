"""Promo Racing — https://www.promoracing.it/en/calendar/car

Florentine organiser of bike and car days, the car ones at Mugello. The car
calendar is one page of cards, each a link to the day's own page:

  <a href="/en/calendar/car.696/car-trackday-road---racing-gt-tur-proto#13"
     class="event__item mix event--available crc1 cdg0 mnt202703">
    <p class="event__available"> Available </p>
    <time class="event__date"><small>Sat</small> 13 <b>Mar</b></time>
    <p class="event__place">Car trackday - Road + Racing (gt/tur/proto)</p>
    <p class="event__subtitle">TO BE CONFIRMED</p>        (only on some)
    <p class="event__type">▰ Mugello Circuit</p>

The year and month are in the class "mntYYYYMM", the day in the <time>, the
site's id in the link ("car.696").

Kept: cards whose name starts "Car trackday" (road cars, or road and racing
cars in separate sessions; a driving licence is enough). Dropped:
"PROFESSIONAL TEST - FORMULA + GT/TUR/PROTO" (test days for racing cars
only), and any card still marked "TO BE CONFIRMED" (it is listed once the
organiser takes the mark off).

The calendar gives no price, and in December 2026 the day pages said only
"confirmed event, more details coming soon", so no price is read.

One request a run. Written December 2026 when Europa Trackdays began refusing
our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html

SOURCE_SLUG = "promo_racing"
ORGANISER = "Promo Racing"
BASE_URL = "https://www.promoracing.it"
LISTING_URL = BASE_URL + "/en/calendar/car"

CIRCUITS = [("mugello", "Mugello"), ("misano", "Misano"), ("imola", "Imola"),
            ("vallelunga", "Vallelunga"), ("cremona", "Cremona"), ("monza", "Monza"),
            ("portim", "Portimão"), ("jerez", "Jerez")]

MONTH_CLASS_RE = re.compile(r"\bmnt(20\d\d)(\d\d)\b")
DAY_RE = re.compile(r"\b(\d{1,2})\b")
ID_RE = re.compile(r"/calendar/car\.(\d+)/")
TRACKDAY_RE = re.compile(r"^\s*car\s+track\s*day", re.I)
UNCONFIRMED_RE = re.compile(r"to be confirmed|da confermare|tbc", re.I)
SOLD_OUT_RE = re.compile(r"sold\s*out|full|esaurit|complet", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    cards = tree.css("a.event__item")
    if not cards and tree.css_first(".event__date") is None and "calendar/car" not in (tree.html or ""):
        raise RuntimeError("no event cards on the Promo Racing car calendar")
    if not cards:
        return []

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for a in cards:
        href = a.attributes.get("href") or ""
        id_m = ID_RE.search(href)
        month_m = MONTH_CLASS_RE.search(a.attributes.get("class") or "")
        day_m = DAY_RE.search(_text(a.css_first(".event__date")))
        title = _text(a.css_first(".event__place"))
        if not (id_m and month_m and day_m) or not TRACKDAY_RE.search(title):
            continue
        if UNCONFIRMED_RE.search(_text(a.css_first(".event__subtitle"))):
            continue
        try:
            d = date(int(month_m.group(1)), int(month_m.group(2)), int(day_m.group(1)))
        except ValueError:
            continue
        place = _text(a.css_first(".event__type")).lower()
        circuit = next((name for key, name in CIRCUITS if key in place), None)
        ext = f"promoracing-{id_m.group(1)}"
        if d < today or not circuit or ext in seen:
            continue
        seen.add(ext)
        low = title.lower()
        notes = ("Road-legal cars only" if "road legal" in low
                 else "Road cars and racing cars (GT, touring, prototypes) in separate sessions"
                 if "racing" in low else None)
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit, event_date=d,
            booking_url=BASE_URL + href.split("#")[0], title=title, currency="EUR",
            sold_out=bool(SOLD_OUT_RE.search(_text(a.css_first(".event__available")))),
            notes=notes, session="day", external_id=ext, region="EU",
        ))
    return out
