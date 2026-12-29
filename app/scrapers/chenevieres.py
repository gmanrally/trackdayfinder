"""Circuit de Chenevières (Lorraine) — https://www.circuit-chenevieres.fr/

The circuit's own days for your own car are sold in its shop,
https://myboutique.circuit-chenevieres.fr/produits/journee-roulage/ : one
product card per day,

  <article class="product_preview is-journee-roulage">
    <h1 class="product_preview_title">Journée de roulage 6 mars 2027</h1>
    <a href="/produits/journee-roulage/journee-de-roulage-6-mars-2027/532">
    <strong class="price">140 €</strong>

The date is in the title, the shop's product number in the link. The price is
"à partir de": one car with one driver (a second driver costs more).

Kept: every card of the "journée roulage" category. Two kinds are sold there:
  Journée de roulage                  09:00 to 17:00, seven 20 minute sessions
  Journée de roulage spéciale glisse  watered track, open pit lane (the one
                                      read in December 2026 ran 10:00 to 15:00
                                      with 14 cars at most)
Dropped (other categories of the shop, not read): GT "stages" and "baptêmes"
in the circuit's cars, the "stage de prévention" road-safety course, vintage
days, gift cards. Days that other organisers run at the circuit appear only in
the circuit's monthly news article and are not read here.

Noise limit 95 dB(A). A card that says "complet" is marked sold out.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import find_date

SOURCE_SLUG = "chenevieres"
ORGANISER = "Circuit de Chenevières"
CIRCUIT = "Chenevières"
SHOP = "https://myboutique.circuit-chenevieres.fr"
LISTING_URL = SHOP + "/produits/journee-roulage/"

ID_RE = re.compile(r"/(\d+)/?$")
PRICE_RE = re.compile(r"(\d{2,4})(?:[.,]\d{2})?\s*€")


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    cards = tree.css("article.product_preview")
    if not cards and tree.css_first("div.product_grid_item") is None \
            and "roulage" not in _text(tree.css_first("title")).lower():
        raise RuntimeError("Chenevières shop: the 'journée roulage' product page was not recognised")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for card in cards:
        title = _text(card.css_first(".product_preview_title"))
        if "roulage" not in title.lower():
            continue
        d = find_date(title)
        if not d or d < today:
            continue
        link = card.css_first("a[href]")
        href = (link.attributes.get("href") or "") if link is not None else ""
        m = ID_RE.search(href)
        ext = f"chenevieres-{m.group(1)}" if m else f"chenevieres-{d.isoformat()}"
        if ext in seen:
            continue
        seen.add(ext)
        whole = _text(card)
        pm = PRICE_RE.search(_text(card.css_first("strong.price")) or "")
        glisse = "glisse" in title.lower()
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
            event_date=d,
            booking_url=(SHOP + href) if href.startswith("/") else (href or LISTING_URL),
            title="Journée de roulage spéciale glisse" if glisse else "Journée de roulage",
            price_text=f"€{pm.group(1)}" if pm else None, currency="EUR",
            noise_text="95 dB(A)",
            sold_out=bool(re.search(r"\bcomplet", whole, re.I)),
            notes=("Watered track, open pit lane, special hours and a small field; price for one car, one driver"
                   if glisse else "Seven 20-minute sessions, 09:00 to 17:00; price for one car, one driver"),
            session="day", external_id=ext, region="EU",
        ))
    return out
