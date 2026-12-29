"""Circuit de Lédenon — https://www.ledenon.com/fr/informations/calendrier.awp

The season calendar is a hand-kept list of <article class="ldn-day"> blocks,
each carrying its own data: data-type, data-start and data-end as
YYYY-MM-DD, and data-title. Two types are days a driver can book or turn up
for in their own car:

  jae    Journée Autos Exclusive: cars only, booked ahead
  libre  Entraînement libre autos-motos: cars and bikes alternate, sign on
         at the circuit; the page marks these dates as provisional

Races ("compet") and the GT driving courses ("stage") are left out. A block
that spans several days gives one event per day.

The calendar shows no prices, so none are read.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
from datetime import date, timedelta
from ._base import RawEvent, get_html

SOURCE_SLUG = "ledenon"
ORGANISER = "Circuit de Lédenon"
CIRCUIT = "Lédenon"
LISTING_URL = "https://www.ledenon.com/fr/informations/calendrier.awp"

TYPES = {
    "jae": ("Journée Autos Exclusive",
            "Cars only: single-seaters and saloons/GT run in turn, 20 cars at most. Booking required.",
            "https://www.ledenon.com/fr/informations/journees-autos-exclusives.awp"),
    "libre": ("Entraînement libre (cars and bikes)",
              "Cars and bikes alternate in 20-minute sessions. No booking: sign on at the circuit. "
              "Provisional date, check with the circuit.",
              "https://www.ledenon.com/fr/informations/el.awp"),
}
MAX_SPAN_DAYS = 6      # a block longer than this is a typing slip, not an event


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    blocks = tree.css("article.ldn-day")
    if not blocks:
        raise RuntimeError("no calendar entries on the Lédenon calendrier page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[tuple[str, date]] = set()
    for art in blocks:
        kind = (art.attributes.get("data-type") or "").strip().lower()
        if kind not in TYPES:
            continue
        try:
            start = date.fromisoformat((art.attributes.get("data-start") or "").strip())
            end = date.fromisoformat((art.attributes.get("data-end") or "").strip() or start.isoformat())
        except ValueError:
            continue
        if end < start or (end - start).days > MAX_SPAN_DAYS:
            end = start
        title, notes, url = TYPES[kind]
        d = start
        while d <= end:
            if d >= today and (kind, d) not in seen:
                seen.add((kind, d))
                out.append(RawEvent(
                    source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
                    event_date=d, booking_url=url, title=title, currency="EUR",
                    notes=notes, session="day",
                    external_id=f"{kind}-{d.isoformat()}", region="EU",
                ))
            d += timedelta(days=1)
    return out
