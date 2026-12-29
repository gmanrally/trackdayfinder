"""Speed Industries — https://www.speed-industries.ch/wordpress/shop/Trackdays-c128493767

Swiss tuner that runs grip and drift track days at the Anneau du Rhin and
evening "Afterwork Drift" sessions on the watered area of the driving
safety centre (VSZ) at Tuggen, canton Schwyz. The days are sold in an Ecwid
shop inside the WordPress site, and the "Trackdays" category page comes
with its product cards already in the HTML:

  <div class="grid-product__wrap" data-product-id="538874272">
    <a class="grid-product__image" href="…/Trackday-Anneau-du-Rhin-13-03-27-p538874272">
    <div class="label__text">Grip</div>
    <div class="grid-product__title-inner">Trackday Anneau du Rhin 13.03.27</div>
    <div class="grid-product__price-value">CHF 375.00</div>

The date is the dd.mm.yy in the product name. The Anneau du Rhin days name
their circuit; an "Afterwork Drift" does not, and is taken to be at Tuggen
(its product page says "Location: Tuggen SZ", own car allowed, a hire car
optional).

Kept: every dated product whose circuit is known. Dropped: products with
no date in the name (the Japan drift trip) and anything at a venue this
file does not know.

Prices are Swiss francs, so they go in the notes.

One request a run. Written December 2026 when Europa Trackdays began
refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html

SOURCE_SLUG = "speed_industries"
ORGANISER = "Speed Industries"
LISTING_URL = "https://www.speed-industries.ch/wordpress/shop/Trackdays-c128493767"

DATE_RE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{2}|20\d\d)\b")
PRICE_RE = re.compile(r"CHF\s*(\d[\d\s'’]*)")
SKIP_RE = re.compile(r"japan|gutschein|voucher|abgesagt|cancel", re.I)
SOLD_RE = re.compile(r"ausverkauft|sold out|ausgebucht|épuisé|nicht verfügbar", re.I)
# first match wins; the Afterwork Drift evenings are all at Tuggen
CIRCUITS = [("anneau du rhin", "Anneau du Rhin"), ("tuggen", "Tuggen"),
            ("afterwork drift", "Tuggen")]


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    cards = tree.css("div.grid-product__wrap[data-product-id]")
    if not cards:
        raise RuntimeError("no product cards on the Speed Industries trackdays page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for card in cards:
        pid = (card.attributes.get("data-product-id") or "").strip()
        name = _text(card.css_first(".grid-product__title-inner"))
        m = DATE_RE.search(name)
        if not pid or pid in seen or not m or SKIP_RE.search(name):
            continue
        year = int(m.group(3))
        try:
            d = date(year + 2000 if year < 100 else year, int(m.group(2)), int(m.group(1)))
        except ValueError:
            continue
        circuit = next((c for key, c in CIRCUITS if key in name.lower()), None)
        if d < today or not circuit:
            continue
        seen.add(pid)
        link = card.css_first("a[href]")
        href = (link.attributes.get("href") or "") if link else ""
        price_m = PRICE_RE.search(_text(card.css_first(".grid-product__price-value")))
        price = re.sub(r"\D", "", price_m.group(1)) if price_m else ""
        evening = "afterwork" in name.lower()
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit, event_date=d,
            booking_url=href if href.startswith("http") else LISTING_URL,
            title=" ".join(DATE_RE.sub(" ", name).split()),
            currency="EUR", notes=f"CHF {int(price):,}" if price else None,
            sold_out=bool(SOLD_RE.search(_text(card))),
            session="evening" if evening else "day",
            external_id=f"speedind-{pid}", region="EU",
        ))
    return out
