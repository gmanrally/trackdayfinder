"""Géoparc (Saint-Dié-des-Vosges) — https://www.geoparc.com/

Circuit in the Vosges run with the Expertpilot driving school. Beside its
courses it holds "Journée OPEN" days: free driving with your own car, by the
half day (3h) or the day (6h), booking required.

The home page carries the year's calendar as twelve tabs, one per month:

  <button role="tab" aria-controls="e-n-tab-content-…3">MARS 2027</button>
  <div role="tabpanel" id="e-n-tab-content-…3">
    <ul><li>13/03 : Stage <strong>GT</strong></li>
        <li>22/03 : Journée <strong>OPEN</strong></li></ul>

The tab gives the year, the line gives day/month and what the day is.

Kept: lines that read "Journée OPEN". Dropped: every "Stage …" line (GT,
Formule 4, Mx5, drift and ice courses in the school's cars, motorbike and
mini-moto courses, licence-points courses).

The price comes from the shop's public feed for the "Journée open" product
(/wp-json/wc/store/v1/products): the "Journée (6h)" variation is the day
price, the half day is named in the notes. If the feed cannot be read the
days are still listed, without a price.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import html
import re
from datetime import date
from ._base import RawEvent, get_html, get_json

SOURCE_SLUG = "geoparc"
ORGANISER = "Géoparc / Expertpilot"
CIRCUIT = "Géoparc St-Dié"
HOME_URL = "https://www.geoparc.com/"
PRODUCT_URL = "https://www.geoparc.com/produit/trackdays-journee-open-coaching/"
API = "https://www.geoparc.com/wp-json/wc/store/v1/products"
PRODUCT_FEED = API + "?slug=trackdays-journee-open-coaching"
VARIATION_FEED = API + "?type=variation&per_page=20&parent={id}"

YEAR_RE = re.compile(r"(20\d\d)")
# "22/03 : Journée OPEN", "01 & 02/04 : Stage de récupération de points"
LINE_RE = re.compile(r"^\s*(\d{1,2})(?:\s*(?:&|et|/|-)\s*(\d{1,2}))?\s*/\s*(\d{1,2})\s*:\s*(.+)$")
OPEN_RE = re.compile(r"journ[ée]e\s+open", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def _prices() -> tuple[int | None, int | None]:
    """(day price, half-day price) in euros, or (None, None)."""
    try:
        products, _ = await get_json(PRODUCT_FEED, timeout=30.0)
        product = products[0] if isinstance(products, list) and products else None
        if not product:
            return None, None
        labels = {}
        for var in product.get("variations") or []:
            labels[var.get("id")] = " ".join(html.unescape(a.get("value") or "")
                                             for a in var.get("attributes") or []).lower()
        rows, _ = await get_json(VARIATION_FEED.format(id=product.get("id")), timeout=30.0)
        day = half = None
        for row in rows if isinstance(rows, list) else []:
            prices = row.get("prices") or {}
            if prices.get("currency_code") != "EUR" or not (prices.get("price") or "").isdigit():
                continue
            amount = int(prices["price"]) // 10 ** int(prices.get("currency_minor_unit") or 0)
            label = labels.get(row.get("id"), "")
            if "demi" in label:
                half = amount
            elif "journ" in label:
                day = amount
        return day, half
    except Exception:
        return None, None


async def fetch() -> list[RawEvent]:
    tree = await get_html(HOME_URL, timeout=40.0)
    tabs = [t for t in tree.css("[role=tab][aria-controls]") if YEAR_RE.search(_text(t))]
    if not tabs:
        raise RuntimeError("no month tabs in the Géoparc home page calendar")

    today = date.today()
    days: list[date] = []
    for tab in tabs:
        year = int(YEAR_RE.search(_text(tab)).group(1))
        panel = tree.css_first(f'[id="{tab.attributes.get("aria-controls")}"]')
        if panel is None:
            continue
        for li in panel.css("li"):
            m = LINE_RE.match(_text(li))
            if not m or not OPEN_RE.search(m.group(4)):
                continue
            for day_no in (m.group(1), m.group(2)):
                if not day_no:
                    continue
                try:
                    d = date(year, int(m.group(3)), int(day_no))
                except ValueError:
                    continue
                if d >= today and d not in days:
                    days.append(d)
    if not days:
        return []

    day_price, half_price = await _prices()
    notes = "Own car, booking required"
    if half_price:
        notes += f"; half day (3h) €{half_price}"
    return [RawEvent(
        source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
        event_date=d, booking_url=PRODUCT_URL, title="Journée Open",
        price_text=f"€{day_price}" if day_price else None, currency="EUR",
        notes=notes, session="day",
        external_id=f"geoparc-open-{d.isoformat()}", region="EU",
    ) for d in sorted(days)]
