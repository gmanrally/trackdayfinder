"""Circuitfun — https://www.circuitfun.be/

Belgian club (VZW RMD, Ledegem) that hires French circuits. Most of its
calendar is motorbike days; a handful are for cars:

  CARS ONLY    open pit lane with your own car (Clastres, Abbeville)
  DRIFT ONLY   own-car drift day on a watered track (Folembray, Ecuyers)

The site runs The Events Calendar and publishes the season through its feed:

  /wp-json/tribe/events/v1/events?start_date=…&end_date=…&per_page=50

Each event has a start date, a title ("CLASTRES – CARS ONLY – MAANDAG 1 MAART
2027"), a venue, categories and the list of its ticket prices.

Kept: events in the category "Car Events". Dropped: "Moto Events" (bike days
and the bike trips to Cartagena and Andalucia).

Price: an event sells several tickets (car with one driver, second driver,
passenger, cancellation cover). The car-with-driver ticket is the dearest of
them (checked on the event page: "Ticket CARS-ONLY € 225,00" where the feed
lists 18 / 31 / 60 / 225), so the highest listed price is given as the price
of the day. The feed does not say whether a day is sold out.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import html
from datetime import date, timedelta
from ._base import RawEvent, get_json

SOURCE_SLUG = "circuitfun"
ORGANISER = "Circuitfun"
FEED_URL = ("https://www.circuitfun.be/wp-json/tribe/events/v1/events"
            "?per_page=50&start_date={start}&end_date={end}&page={page}")
LISTING_URL = "https://www.circuitfun.be/events"
MAX_PAGES = 6

CIRCUITS = [
    ("folembray", "Folembray"), ("clastres", "Clastres"), ("abbeville", "Abbeville"),
    ("ecuyers", "Circuit des Ecuyers"), ("écuyers", "Circuit des Ecuyers"),
    ("croix", "Croix-en-Ternois"), ("magny", "Magny-Cours"),
    ("vienne", "Val de Vienne / Le Vigeant"), ("mettet", "Mettet"), ("chambley", "Chambley"),
]


def _is_car_day(event: dict) -> bool:
    names = [(c.get("name") or "").lower() for c in event.get("categories") or []]
    return any("car" in n for n in names) and not any("moto" in n for n in names)


async def fetch() -> list[RawEvent]:
    today = date.today()
    start, end = today.isoformat(), (today + timedelta(days=400)).isoformat()
    out: list[RawEvent] = []
    seen: set[int] = set()
    for page in range(1, MAX_PAGES + 1):
        data, _ = await get_json(FEED_URL.format(start=start, end=end, page=page), timeout=40.0)
        if page == 1 and (not isinstance(data, dict) or "events" not in data):
            raise RuntimeError("Circuitfun events feed returned no event list")
        events = data.get("events") or []
        for ev in events:
            if not _is_car_day(ev) or ev.get("id") in seen:
                continue
            try:
                d = date.fromisoformat((ev.get("start_date") or "")[:10])
                last = date.fromisoformat((ev.get("end_date") or ev.get("start_date") or "")[:10])
            except ValueError:
                continue
            if d < today or last != d:      # the car events are single days
                continue
            title = " ".join(html.unescape(ev.get("title") or "").split())
            venue = ev.get("venue") if isinstance(ev.get("venue"), dict) else {}
            place = html.unescape(venue.get("venue") or "")
            low = (place + " " + title).lower()
            circuit = next((c for key, c in CIRCUITS if key in low), None) or place
            if not circuit:
                continue
            seen.add(ev.get("id"))
            values = []
            for v in (ev.get("cost_details") or {}).get("values") or []:
                try:
                    values.append(float(str(v).replace(",", ".")))
                except ValueError:
                    pass
            amount = int(max(values)) if values else None
            drift = "drift" in title.lower()
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
                event_date=d, booking_url=ev.get("url") or LISTING_URL,
                title="Drift Only" if drift else "Cars Only, open pit lane",
                price_text=f"€{amount}" if amount else None, currency="EUR",
                notes=("Own-car drift day on a watered track" if drift else None),
                session="day", external_id=f"circuitfun-{ev.get('id')}", region="EU",
            ))
        if page >= int(data.get("total_pages") or 1) or not events:
            break
    return out
