"""RéGlisse Days — https://reglissedays.fr/dates/

Small French association (it grew out of the MX-5 club) that hires a circuit
a few times a year for a friendly open pit lane day with your own car, meant
for beginners as much as regulars. Anyone can enter: the dates page gives an
"Extérieur" (non-member) price; members pay less.

The dates page holds one <article> per outing:

  <article class="article" id="mdc-20270322">
    <h2 class="icon-calendar">Mas du Clos - lundi 22 mars 2027</h2>
    <li>Format : Open Pitlane</li>
    <li>Nombre maximum de voitures en piste : 20</li>
    <h3>Tarifs</h3> <li>Extérieur : 220 €</li>

The circuit is the part of the heading before the dash, the date the rest.
Booking is by a PDF form linked from the article, so the booking link is the
article itself. An outing whose price list is still empty is listed without a
price.

Kept: every dated article in the main column. Nothing else is on the page
(the side column is a beginners' FAQ).

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import find_date

SOURCE_SLUG = "reglisse_days"
ORGANISER = "RéGlisse Days"
DATES_URL = "https://reglissedays.fr/dates/"

CIRCUITS = [
    ("mas du clos", "Mas du Clos"), ("pouilly", "Auxois-Sud"), ("auxois", "Auxois-Sud"),
    ("clastres", "Clastres"), ("beuvardes", "Circuit des Ecuyers"), ("ecuyers", "Circuit des Ecuyers"),
    ("écuyers", "Circuit des Ecuyers"), ("folembray", "Folembray"), ("bresse", "Bresse"),
    ("dijon", "Dijon-Prenois"), ("magny", "Magny-Cours"), ("lurcy", "Lurcy-Levis"),
    ("chenevi", "Chenevières"), ("croix", "Croix-en-Ternois"), ("abbeville", "Abbeville"),
]
EXTERNAL_PRICE_RE = re.compile(r"ext[ée]rieurs?\s*:\s*(\d{2,4})\s*(?:€|euros?)", re.I)
MAX_CARS_RE = re.compile(r"voitures en piste\s*:\s*(\d{1,3})", re.I)
FULL_RE = re.compile(r"\bcomplet\b", re.I)      # not "journée complète"


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    tree = await get_html(DATES_URL, timeout=40.0)
    articles = tree.css("div.mainCol article.article")
    if not articles and tree.css_first("div.mainCol") is None:
        raise RuntimeError("RéGlisse Days dates page: main column not found")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for art in articles:
        heading = _text(art.css_first("h2"))
        d = find_date(heading)
        if not d or d < today:
            continue
        place = heading.split(" - ")[0].strip() if " - " in heading else heading
        circuit = next((c for key, c in CIRCUITS if key in place.lower()), None) or place
        if not circuit or find_date(circuit):
            continue
        anchor = (art.attributes.get("id") or "").strip()
        ext = f"reglisse-{anchor}" if anchor else f"reglisse-{d.isoformat()}"
        if ext in seen:
            continue
        seen.add(ext)
        body = _text(art)
        price = EXTERNAL_PRICE_RE.search(body)
        cars = MAX_CARS_RE.search(body)
        notes = []
        if "open pit" in body.lower():
            notes.append("Open pit lane")
        if cars:
            notes.append(f"{cars.group(1)} cars on track at most")
        if price:
            notes.append("non-member price")
        sold_out = bool(FULL_RE.search(body))
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
            event_date=d,
            booking_url=f"{DATES_URL}#{anchor}" if anchor else DATES_URL,
            title="Journée circuit RéGlisse Days",
            price_text=f"€{price.group(1)}" if price else None, currency="EUR",
            sold_out=sold_out, notes="; ".join(notes) or None, session="day",
            external_id=ext, region="EU",
        ))
    return out
