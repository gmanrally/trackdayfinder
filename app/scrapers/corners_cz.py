"""corners.cz — https://www.corners.cz/ (tickets on https://www.lapvio.com/en/cornerscz)

Czech organiser of own-car track days, nearly all open pit lane: Autodrom
Sosnová, Most, Wachauring Melk (Austria). Its own site says tickets are now
sold through the Lapvio platform and shows them with Lapvio's embed
(<div data-lapvio-events="cornerscz" data-show="all">). That embed reads the
events as schema.org JSON from a public endpoint (Lapvio's robots.txt allows
/api/public/), which is what this scraper reads, in one request:

  GET https://www.lapvio.com/api/public/embed/events-ld?org=cornerscz&show=all&limit=50&lang=en
  {"@graph": [{"@type": "Event", "name": "Winter Playground",
     "url": "https://www.lapvio.com/en/trackdays/cornerscz/2027-02-12-autodrom-sosnova",
     "startDate": "2027-02-12T09:00:00", "endDate": "2027-02-12T17:00:00",
     "eventStatus": "https://schema.org/EventScheduled",
     "location": {"name": "Autodrom Sosnová", "address": {"addressCountry": "CZ"}},
     "offers": {"price": "5499", "priceCurrency": "CZK",
                "availability": "https://schema.org/InStock"}}, …]}

Kept: every scheduled event at a circuit we can name. Dropped: cancelled or
postponed events, and anything at "Polygon Most" (the training area beside
the circuit, not the circuit). Prices are in Czech crowns, so they go in the
notes ("from", since it is the cheapest ticket).

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date, timedelta
from ._base import RawEvent, get_json

SOURCE_SLUG = "corners_cz"
ORGANISER = "corners.cz"
API_URL = "https://www.lapvio.com/api/public/embed/events-ld?org=cornerscz&show=all&limit=50&lang=en"
PROFILE_URL = "https://www.lapvio.com/en/cornerscz"

CIRCUITS = [
    ("sosnov", "Sosnova"), ("wachau", "Wachauring"), ("most", "Most"),
    ("brno", "Brno"), ("slovakia", "Slovakia Ring"), ("pannonia", "Pannonia-Ring"),
    ("hungaroring", "Hungaroring"), ("red bull", "Red Bull Ring"),
    ("salzburgring", "Salzburgring"), ("lausitz", "Lausitzring"), ("sachsenring", "Sachsenring"),
]
OFF_RE = re.compile(r"Cancelled|Postponed", re.I)


def _day(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


async def fetch() -> list[RawEvent]:
    data, _ = await get_json(API_URL, timeout=40.0)
    if not isinstance(data, dict) or "@graph" not in data:
        raise RuntimeError("no @graph list in the Lapvio events answer for corners.cz")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for ev in data["@graph"]:
        if not isinstance(ev, dict) or ev.get("@type") != "Event":
            continue
        if OFF_RE.search(str(ev.get("eventStatus") or "")):
            continue
        place = ((ev.get("location") or {}).get("name") or "").strip()
        low = place.lower()
        circuit = next((name for key, name in CIRCUITS if key in low), None)
        start = _day(ev.get("startDate"))
        end = _day(ev.get("endDate")) or start
        if not circuit or "polygon" in low or not start or end < start or (end - start).days > 4:
            continue
        url = ev.get("url") or PROFILE_URL
        slug = url.rstrip("/").rsplit("/", 1)[-1]
        offer = ev.get("offers") or {}
        if isinstance(offer, list):
            offer = offer[0] if offer else {}
        price, cur = str(offer.get("price") or offer.get("lowPrice") or ""), offer.get("priceCurrency")
        price_text = None
        notes = []
        if re.fullmatch(r"\d+(\.\d+)?", price) and float(price) > 0:
            whole = int(float(price))
            if cur == "EUR":
                price_text = f"€{whole}"
                notes.append("price is the cheapest ticket")
            elif cur:
                notes.append(f"from {cur} {whole:,}")
        total = (end - start).days + 1
        for n in range(total):
            d = start + timedelta(days=n)
            ext = f"corners-{slug}" if total == 1 else f"corners-{slug}-{d.isoformat()}"
            if d < today or ext in seen:
                continue
            seen.add(ext)
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
                event_date=d, booking_url=url, title=(ev.get("name") or "Trackday").strip(),
                price_text=price_text, currency="EUR",
                sold_out="SoldOut" in str(offer.get("availability") or ""),
                notes="; ".join(([f"Day {n + 1} of {total}"] if total > 1 else []) + notes) or None,
                session="day", external_id=ext, region="EU",
            ))
    return out
