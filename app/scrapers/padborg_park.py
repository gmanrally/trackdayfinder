"""Padborg Park — https://padborgpark.dk/produkter/trackday-kurser/

Danish circuit just north of the German border. It sells its own car track
days in its WooCommerce shop as two products, and each date is a variation
of the product:

  "Trackday heldags 8-16"                  full day, 08:00 to 16:00
  "After work trackday 16-20 …"            evening, 16:00 to 20:00

The shop's public product list answers with every variation in one call
(/wp-json/wc/store/v1/products?type=variation&search=trackday):

  {"id": 9317017102, "parent": 8521, "name": "Trackday heldags 8-16",
   "variation": "PP Trackdag: 12. april 2027 Trackday biler Padborg Park",
   "prices": {"price": "140000", "currency_code": "DKK", …},
   "is_in_stock": true, "stock_availability": {"text": "25 på lager"}, …}

Kept: variations whose label carries a date. Dropped: gift cards
("Gavekort"), the extra driver / passenger tickets ("ekstra chauffør"),
and anything for motorcycles. The same evening can be on sale under two
products (the "lights on the track" evening); it is listed once.

Prices are Danish kroner, so they go in the notes.

One request a run. Written December 2026 when Europa Trackdays began
refusing our scraper.
"""
from __future__ import annotations
import html
import re
from datetime import date
from ._base import RawEvent, get_json

SOURCE_SLUG = "padborg_park"
ORGANISER = "Padborg Park"
CIRCUIT = "Padborg Park"
LISTING_URL = "https://padborgpark.dk/produkter/trackday-kurser/"
API_URL = ("https://padborgpark.dk/wp-json/wc/store/v1/products"
           "?type=variation&search=trackday&per_page=100")

MONTHS = {"januar": 1, "februar": 2, "marts": 3, "april": 4, "maj": 5, "juni": 6, "juli": 7,
          "august": 8, "september": 9, "oktober": 10, "november": 11, "december": 12}
DATE_RE = re.compile(r"(\d{1,2})\.?\s*([a-zæøå]+)\s+(20\d\d)", re.I)
SKIP_RE = re.compile(r"gavekort|ekstra|passager|motorcyk|\bmc\b|aflyst", re.I)
EVENING_RE = re.compile(r"after\s*work|16\s*-\s*20", re.I)
STOCK_RE = re.compile(r"(\d+)\s+på lager", re.I)


def _kroner(prices: dict) -> str | None:
    raw = str((prices or {}).get("price") or "")
    if not raw.isdigit() or (prices or {}).get("currency_code") != "DKK":
        return None
    amount = int(raw) // 10 ** int(prices.get("currency_minor_unit") or 2)
    return f"DKK {amount:,}" if amount else None


async def fetch() -> list[RawEvent]:
    data, _ = await get_json(API_URL, timeout=40.0)
    if not isinstance(data, list) or not any(isinstance(v, dict) and v.get("variation") for v in data):
        raise RuntimeError("no trackday variations in the Padborg Park shop")

    today = date.today()
    found: dict[tuple[date, str], RawEvent] = {}
    for v in data:
        name = html.unescape(v.get("name") or "")
        label = html.unescape(v.get("variation") or "")
        if SKIP_RE.search(label) or SKIP_RE.search(name):
            continue
        m = DATE_RE.search(label)
        month = MONTHS.get(m.group(2).lower()) if m else None
        if not month:
            continue
        try:
            d = date(int(m.group(3)), month, int(m.group(1)))
        except ValueError:
            continue
        if d < today:
            continue
        evening = bool(EVENING_RE.search(name) or EVENING_RE.search(label))
        session = "evening" if evening else "day"
        hours = "16:00 to 20:00" if evening else "08:00 to 16:00"
        stock = STOCK_RE.search((v.get("stock_availability") or {}).get("text") or "")
        sold_out = v.get("is_in_stock") is False
        key = (d, session)
        if key in found and not (found[key].sold_out and not sold_out):
            continue
        found[key] = RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT, event_date=d,
            booking_url=v.get("permalink") or LISTING_URL,
            title="After work trackday (cars)" if evening else "Trackday (cars, full day)",
            currency="EUR", sold_out=sold_out,
            spaces_left=int(stock.group(1)) if stock and not sold_out else None,
            notes="; ".join(x for x in (_kroner(v.get("prices") or {}), hours) if x),
            session=session,
            external_id=f"padborg-{d.isoformat()}-{session}", region="EU",
        )
    return [found[k] for k in sorted(found)]
