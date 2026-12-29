"""Circuit de Bresse — https://circuitdebresse.com/

The circuit sells its own track time. The home page carries one grid of every
dated session of the season: each tile links to the product it belongs to and
shows the day and "Fév, 2027". Three of those products are car days:

  /produit/roulage-auto-journee/       full day
  /produit/roulage-auto-soiree         evening session
  /produit/roulage-monoplace-journee/  single-seaters and prototypes, full day

The rest (bikes, karts, road-safety courses, races) is left out.

The product pages hold a booking calendar that fills from a script call, so
the dates are read from the home page grid, which is plain HTML; each product
page is fetched once only for its price.

Written December 2026 when Europa Trackdays, which had been supplying these
days, began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import make_date

SOURCE_SLUG = "circuit_bresse"
ORGANISER = "Circuit de Bresse"
CIRCUIT = "Bresse"
BASE_URL = "https://circuitdebresse.com"

# product path fragment -> (title, session)
PRODUCTS = {
    "roulage-auto-journee": ("Roulage auto, full day", "day"),
    "roulage-auto-soiree": ("Roulage auto, evening", "evening"),
    "roulage-monoplace-journee": ("Single-seaters and prototypes, full day", "day"),
}
TILE_DATE_RE = re.compile(r"(\d{1,2})\s+([^\W\d_]+)\.?,?\s+(20\d\d)")


async def _price(path: str) -> str | None:
    """'€220' from the product page's price meta tag; None if it is not there."""
    try:
        tree = await get_html(f"{BASE_URL}/produit/{path}/")
    except Exception:
        return None
    node = tree.css_first('meta[property="product:price:amount"]')
    amount = (node.attributes.get("content") or "").strip() if node else ""
    return f"€{amount}" if re.fullmatch(r"\d+(?:\.\d+)?", amount) and float(amount) > 0 else None


async def fetch() -> list[RawEvent]:
    tree = await get_html(BASE_URL + "/", timeout=40.0)
    tiles = tree.css("li.eventer-event-grid-item")
    if not tiles:
        raise RuntimeError("no session grid on the Circuit de Bresse home page")

    today = date.today()
    found: list[tuple[str, date]] = []
    seen: set[tuple[str, date]] = set()
    for li in tiles:
        link = li.css_first("a[href]")
        when = li.css_first(".eventer-featured-date")
        if link is None or when is None:
            continue
        href = link.attributes.get("href") or ""
        product = next((p for p in PRODUCTS if p in href), None)
        if not product:
            continue
        m = TILE_DATE_RE.search(" ".join(when.text(separator=" ").split()))
        d = make_date(m.group(1), m.group(2), m.group(3)) if m else None
        if not d or d < today or (product, d) in seen:
            continue
        seen.add((product, d))
        found.append((product, d))

    prices = {p: await _price(p) for p in {p for p, _ in found}}
    out: list[RawEvent] = []
    for product, d in found:
        title, session = PRODUCTS[product]
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
            event_date=d, booking_url=f"{BASE_URL}/produit/{product}/",
            title=title, price_text=prices.get(product), currency="EUR",
            session=session, external_id=f"{product}-{d.isoformat()}", region="EU",
        ))
    return out
