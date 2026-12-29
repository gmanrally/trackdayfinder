"""schnelleschwaben — https://schnelleschwaben.de/events

Organiser from Upper Swabia running own-car track days since 2007:
Nürburgring Nordschleife, Anneau du Rhin, Red Bull Ring. (German organisers
word these as driver training for insurance reasons; the site's own event
type is "Trackday" and you drive your own road-registered car.)

The events page is filled in by script from the site's own JSON endpoint,
which is what this scraper reads, in one request:

  GET https://schnelleschwaben.de/api/v1/events?lang=en
  {"items": [{"id": "01a241ad-…", "sku": "NOS180527", "title": "Nordschleife May",
     "trackName": "Nürburgring Nordschleife", "eventTypeName": "Trackday",
     "startDate": "2027-05-18", "endDate": "2027-05-18", "priceGrossCents": 99900,
     "soldOut": true, "waitlistOpen": true, "trackNoiseLimitDb": 130, …}], "total": 5}

An event's own page is /events/<sku in lower case>. Kept: every event at a
circuit we can name. Dropped: anything whose type or title says race taxi or
voucher (those have their own lists on the site and should not turn up here).

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date, timedelta
from ._base import RawEvent, get_json

SOURCE_SLUG = "schnelleschwaben"
ORGANISER = "Schnelleschwaben"
BASE_URL = "https://schnelleschwaben.de"
API_URL = BASE_URL + "/api/v1/events?lang=en"

CIRCUITS = [
    ("nordschleife", "Nürburgring (Nordschleife)"),
    ("nürburgring", "Nürburgring (Grand Prix)"), ("nuerburgring", "Nürburgring (Grand Prix)"),
    ("anneau", "Anneau du Rhin"), ("anneu", "Anneau du Rhin"),
    ("red bull", "Red Bull Ring"), ("redbull", "Red Bull Ring"), ("spielberg", "Red Bull Ring"),
    ("hockenheim", "Hockenheim"), ("salzburgring", "Salzburgring"), ("spa", "Spa-Francorchamps"),
    ("bilster", "Bilster Berg"), ("dijon", "Dijon-Prenois"), ("mugello", "Mugello"),
    ("monza", "Monza"), ("imola", "Imola"), ("misano", "Misano"),
]
DROP_RE = re.compile(r"taxi|gutschein|voucher", re.I)


def _day(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


async def fetch() -> list[RawEvent]:
    data, _ = await get_json(API_URL, timeout=40.0)
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise RuntimeError("no items list in the schnelleschwaben events answer")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for ev in data["items"]:
        title = (ev.get("title") or "").strip()
        kind = ev.get("eventTypeName") or ""
        if DROP_RE.search(kind) or DROP_RE.search(title):
            continue
        low = ((ev.get("trackName") or "") + " " + title).lower()
        circuit = next((name for key, name in CIRCUITS if key in low), None)
        start = _day(ev.get("startDate"))
        end = _day(ev.get("endDate")) or start
        sku = (ev.get("sku") or ev.get("id") or "").strip()
        if not circuit or not start or not sku or end < start or (end - start).days > 4:
            continue
        cents = ev.get("priceGrossCents")
        price = f"€{cents // 100}" if isinstance(cents, int) and cents > 0 else None
        notes = []
        if ev.get("soldOut") and ev.get("waitlistOpen"):
            notes.append("waiting list open")
        if isinstance(ev.get("trackNoiseLimitDb"), int):
            notes.append(f"noise limit {ev['trackNoiseLimitDb']} dB")
        total = (end - start).days + 1
        if total > 1 and price:
            notes.append("price for the whole event")
        for n in range(total):
            d = start + timedelta(days=n)
            ext = f"ss-{sku.lower()}" if total == 1 else f"ss-{sku.lower()}-{d.isoformat()}"
            if d < today or ext in seen:
                continue
            seen.add(ext)
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
                event_date=d, booking_url=f"{BASE_URL}/events/{sku.lower()}",
                title=kind or "Trackday", price_text=price, currency="EUR",
                sold_out=bool(ev.get("soldOut")),
                notes="; ".join(([f"Day {n + 1} of {total}"] if total > 1 else []) + notes) or None,
                session="day", external_id=ext, region="EU",
            ))
    return out
