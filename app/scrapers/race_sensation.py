"""Race Sensation — https://race-sensation.nl/race-agenda/

Dutch events company. Most of its agenda is driving a supplied race BMW,
drift lessons and motorbike cornering courses, but it also runs the "Dutch
Drift League Funday" days at Lelystad (Midland Circuit) and Meppen, where
drivers bring their own car (the booking form asks for the driver's "Type
auto"; cars and prices are per car).

The agenda is one page of tiles under month headings:

  <div class="… wwr-product-tile">
    <h3 class="wwr-act--h6">Dutch Drift League Funday Lelystad</h3>
    <div class="wwr-product-tile__tags"><span class="wwr-product-tile__tag …">10 jan</span></div>
    … <span class="wwr-product-tile__meta-lbl">Circuit</span>
      <span class="wwr-product-tile__meta-value">Lelystad</span>
    … <span class="woocommerce-Price-amount amount">€ 190,00</span>
    <span class="wwr-act--caption …">08:30 - 17:00</span>
    <a class="wwr-btn wwr-add-to-cart" href="…/product/dutch-drift-league-funday-lelystad/"
       data-product="6241" data-location="45" data-date="2027-01-10">Boeken</a>

The full date is the data-date on the booking button.

Kept: tiles titled "Dutch Drift League Funday …".
Dropped: "Racen in een BMW" and the Mustang rides (supplied cars), "Leren
Driften" (lessons), "Motorbochtentraining" (motorbikes), and the "Funday
Ladies Only" day (open to women only, left out as not a general public day).

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html

SOURCE_SLUG = "race_sensation"
ORGANISER = "Race Sensation"
LISTING_URL = "https://race-sensation.nl/race-agenda/"

CIRCUITS = [
    ("lelystad", "Midland Circuit"), ("midland", "Midland Circuit"), ("meppen", "Meppen Racepark"),
    ("assen", "TT Circuit Assen"), ("zandvoort", "Zandvoort"), ("zolder", "Zolder"),
    ("spa", "Spa-Francorchamps"),
]
KEEP_RE = re.compile(r"drift\s+league\s+funday", re.I)
DROP_RE = re.compile(r"ladies|dames|leren|training|racen in|meerijden", re.I)
PRICE_RE = re.compile(r"(\d+)(?:[.,]\d+)?")
TIME_RE = re.compile(r"(\d{1,2}):(\d\d)\s*-\s*(\d{1,2}):(\d\d)")
FULL_RE = re.compile(r"uitverkocht|volgeboekt|vol\b|sold\s*out", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    tiles = tree.css(".wwr-product-tile")
    if not tiles and tree.css_first("#wwrJourneyResults") is None:
        raise RuntimeError("no agenda on the Race Sensation agenda page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for tile in tiles:
        title = _text(tile.css_first("h3"))
        if not KEEP_RE.search(title) or DROP_RE.search(title):
            continue
        button = tile.css_first("a.wwr-add-to-cart[data-date]") or tile.css_first("a[data-date]")
        if button is None:
            continue
        try:
            d = date.fromisoformat(button.attributes.get("data-date") or "")
        except ValueError:
            continue
        place = ""
        price_text = None
        for meta in tile.css(".wwr-product-tile__meta"):
            label = _text(meta.css_first(".wwr-product-tile__meta-lbl")).lower()
            value = _text(meta.css_first(".wwr-product-tile__meta-value"))
            if label == "circuit":
                place = value
            elif label == "prijs" and "€" in value:
                m = PRICE_RE.search(value.replace("€", ""))
                price_text = f"€{m.group(1)}" if m else None
        circuit = next((c for key, c in CIRCUITS if key in place.lower()), None)
        key = (f"rs-{button.attributes.get('data-product')}-"
               f"{button.attributes.get('data-location')}-{d.isoformat()}")
        if d < today or not circuit or key in seen:
            continue
        seen.add(key)
        hours = TIME_RE.search(_text(tile.css_first(".wwr-product-tile__cta")))
        session = "day"
        if hours:
            session = "pm" if int(hours.group(1)) >= 12 else "am" if int(hours.group(3)) <= 13 else "day"
        tags = " ".join(_text(t) for t in tile.css(".wwr-product-tile__tag"))
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
            event_date=d, booking_url=button.attributes.get("href") or LISTING_URL,
            title=title, price_text=price_text, currency="EUR",
            sold_out=bool(FULL_RE.search(tags)),
            notes="Own-car drift day" + (f", {hours.group(0)}" if hours else ""),
            session=session, external_id=key, region="EU",
        ))
    return out
