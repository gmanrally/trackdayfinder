"""Circuit du Laquais — https://boutique.circuitdulaquais.com/fr/6-piste-auto

The circuit at Champier (Isère) has two ways to drive your own car, and
neither is an open track day:

  * the Laquais Drivers Club: members only (application, the track director's
    approval, a paid pack), and its calendar of club days is shown to members
    only. Not read, and not readable.
  * "Coaching Pilotage Personnel (1/2 Journée)": a half-day course in your own
    car that anyone can book (track walks, exercises, then lap series with an
    instructor's corrections; 16 cars). Its dates are the choices of the shop
    product:

      <li class="input-container" title="Lundi 22 Février 2027 à 8h30">
        <input class="input-radio" type="radio" name="group[61]" value="3283">
        <span class="radio-label">Lundi 22 Février 2027 à 8h30</span></li>

    ("Bon cadeau valable 1an" is a voucher and is skipped.)

These coaching half days are what Europa Trackdays listed for Le Laquais. They
are own-car driving on the circuit, taught. Courses in your own car have been
listed since the owner's ruling of 29 December 2026, so KEEP_COACHING is on;
with it off this returns nothing and makes no request. Everything else in the
shop is courses and rides in the circuit's cars, karting and vouchers.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import find_date

SOURCE_SLUG = "circuit_laquais"
ORGANISER = "Circuit du Laquais"
CIRCUIT = "Le Laquais"
PRODUCT_URL = "https://boutique.circuitdulaquais.com/fr/piste-auto/269-coaching-pilotage-lyon.html"

KEEP_COACHING = True        # see the docstring: a course in your own car

HOUR_RE = re.compile(r"à\s*(\d{1,2})\s*h\s*(\d{2})?", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    if not KEEP_COACHING:
        return []
    tree = await get_html(PRODUCT_URL, timeout=40.0)
    choices = tree.css("li.input-container")
    if not choices:
        raise RuntimeError("no date choices on the Circuit du Laquais coaching product page")

    price_node = tree.css_first('meta[property="product:price:amount"]')
    amount = (price_node.attributes.get("content") or "").strip() if price_node else ""
    price = f"€{amount}" if re.fullmatch(r"\d+(?:\.\d+)?", amount) else None

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for li in choices:
        label = _text(li.css_first(".radio-label")) or (li.attributes.get("title") or "")
        radio = li.css_first("input[type=radio]")
        value = (radio.attributes.get("value") or "") if radio else ""
        d = find_date(label)
        if not d or d < today or not value or value in seen:
            continue
        seen.add(value)
        hm = HOUR_RE.search(label)
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
            event_date=d, booking_url=PRODUCT_URL,
            title="Coaching pilotage (own car, half day)",
            price_text=price, currency="EUR",
            notes="Course, own car: half-day coaching with an instructor, 16 cars"
                  + (f", starts {hm.group(1)}h{hm.group(2) or ''}" if hm else ""),
            session="pm" if hm and int(hm.group(1)) >= 12 else "am",
            external_id=f"laquais-269-{value}", region="EU",
        ))
    return out
