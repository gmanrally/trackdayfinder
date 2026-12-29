"""RSR Iberia — https://www.rsriberia.com/

The Iberian event of RSR Nürburg / RSR Spa (the same firm as the source
`rsr_nurburg`): once a year, open-pit-lane "premium trackdays" at Monteblanco
and Portimão for people's own cars (cars can also be hired, which is not
what is listed here). It has its own one-page site with the dates:

  <h2 class="wp-block-heading …">Upcoming events 2027</h2>
  <ul class="wp-block-list">
    <li><strong>Circuit Monteblanco:</strong> Saturday, April 17th 2027</li>
    <li><strong>Circuit Portimao Day 1:</strong> Monday, April 19th 2027</li>
    <li><strong>Circuit Portimao Day 2:</strong> Tuesday April 20th 2027</li>
  … Entry price for full event with your own car:
    2995€ (3 days on track)   2100€ (2 days Portimao only)

Kept: each dated line of that list at a circuit we know, one row per day.
The days are not sold singly: entry is for the whole event or for the
Portimão pair, so the prices go in the notes, not the price.

Booking is on rsrbooking.com. Our robots check refused that site's event
feed in December 2026, so it is not read here and every row links to this
page, which carries the booking button.

One request a run. Written December 2026 when Europa Trackdays began refusing
our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import make_date

SOURCE_SLUG = "rsr_iberia"
ORGANISER = "RSR Iberia"
LISTING_URL = "https://www.rsriberia.com/"

CIRCUITS = [("monteblanco", "Monteblanco"), ("portim", "Portimão"), ("algarve", "Portimão"),
            ("jerez", "Jerez"), ("estoril", "Estoril"), ("navarra", "Circuito de Navarra"),
            ("jarama", "Jarama"), ("valencia", "Valencia (Ricardo Tormo)"),
            ("barcelona", "Barcelona-Catalunya"), ("aragon", "Aragon Motorland")]

HEADING_RE = re.compile(r"upcoming\s+events", re.I)
# "Saturday, April 17th 2027" / "Tuesday April 20th 2027"
DATE_RE = re.compile(r"([A-Za-z]{3,9})\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d\d)")
PRICE_RE = re.compile(r"(\d{3,5})\s*€\s*\(([^)]{3,60})\)")


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    heading = next((h for h in tree.css("h2, h3") if HEADING_RE.search(_text(h))), None)
    listing = heading.next if heading is not None else None
    while listing is not None and listing.tag != "ul":
        listing = listing.next
    if heading is None:
        raise RuntimeError("no 'Upcoming events' section on the RSR Iberia page")
    if listing is None:
        return []

    whole = _text(tree.body)
    start = whole.find("Entry price")
    prices = [f"€{amount} ({what.strip()})"
              for amount, what in PRICE_RE.findall(whole[start:start + 400] if start >= 0 else "")]
    notes = ("Sold as one event, own car: " + "; ".join(prices)) if prices \
        else "Sold as one event, not by the day"

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for li in listing.css("li"):
        label = _text(li.css_first("strong")).strip(" :")
        low = label.lower()
        key, circuit = next(((k, name) for k, name in CIRCUITS if k in low), (None, None))
        m = DATE_RE.search(_text(li))
        d = make_date(m.group(2), m.group(1), m.group(3)) if m else None
        if not circuit or not d or d < today:
            continue
        ext = f"rsriberia-{d.isoformat()}-{key}"
        if ext in seen:
            continue
        seen.add(ext)
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit, event_date=d,
            booking_url=LISTING_URL, title=f"RSR Iberia Premium Trackday, {label}",
            currency="EUR", notes=notes, session="day", external_id=ext, region="EU",
        ))
    out.sort(key=lambda e: e.event_date)
    return out
