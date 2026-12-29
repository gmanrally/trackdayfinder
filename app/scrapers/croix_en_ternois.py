"""Circuit de Croix-en-Ternois — https://www.circuitdecroix.com/

The season is drawn as pictures on the public pages, but the site runs The
Events Calendar and publishes the same days through its events feed:

  /wp-json/tribe/events/v1/events?start_date=…&end_date=…&per_page=50

Each event has a start time, a title, a cost ("140€") and categories. The car
days are the ones whose category contains "Essais libres auto":

  "Essais libres auto"               open car day
  "Essais libres auto|Le Club VIP"   GT and single-seater day

"…|Journée privée" is a private hire that happens to be filed with the car
days, so it is left out, as are the bike days, the courses and the races.

The feed only holds the months the circuit has entered so far (to the end of
June when this was written); later dates appear as the circuit adds them.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import html
import re
from datetime import date, timedelta
from ._base import RawEvent, get_json

SOURCE_SLUG = "croix_en_ternois"
ORGANISER = "Circuit de Croix-en-Ternois"
CIRCUIT = "Croix-en-Ternois"
FEED_URL = ("https://www.circuitdecroix.com/wp-json/tribe/events/v1/events"
            "?per_page=50&start_date={start}&end_date={end}&page={page}")
MAX_PAGES = 8
COST_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*€|€\s*(\d+(?:[.,]\d+)?)")


def _is_car_day(event: dict) -> bool:
    names = [(c.get("name") or "").lower() for c in event.get("categories") or []]
    return (any("essais libres auto" in n for n in names)
            and not any("priv" in n or "compétition" in n or "competition" in n for n in names))


async def fetch() -> list[RawEvent]:
    today = date.today()
    start, end = today.isoformat(), (today + timedelta(days=400)).isoformat()
    out: list[RawEvent] = []
    seen: set[int] = set()
    for page in range(1, MAX_PAGES + 1):
        data, _ = await get_json(FEED_URL.format(start=start, end=end, page=page), timeout=40.0)
        events = data.get("events") or []
        if page == 1 and "events" not in data:
            raise RuntimeError("Croix-en-Ternois events feed returned no event list")
        for ev in events:
            if not _is_car_day(ev) or ev.get("id") in seen:
                continue
            try:
                d = date.fromisoformat((ev.get("start_date") or "")[:10])
            except ValueError:
                continue
            if d < today:
                continue
            seen.add(ev.get("id"))
            title = " ".join(html.unescape(ev.get("title") or "").split()).title()
            cm = COST_RE.search(html.unescape(ev.get("cost") or ""))
            amount = (cm.group(1) or cm.group(2)) if cm else None
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
                event_date=d, booking_url=ev.get("url") or "https://www.circuitdecroix.com/nos-roulages-auto/",
                title=title or "Essais libres auto",
                price_text=f"€{amount}" if amount else None, currency="EUR",
                session="day", external_id=f"croix-{ev.get('id')}", region="EU",
            ))
        if page >= int(data.get("total_pages") or 1) or not events:
            break
    return out
