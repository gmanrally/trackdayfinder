"""Autodromo dell'Umbria, Magione — https://www.autodromomagione.com/shop/

The circuit's own "prove libere" (open practice) days. Each day is one
product in the circuit's WooCommerce shop, and the shop's public product list
gives them all in one request:

  /wp-json/wc/store/v1/products?per_page=100
  {"id": 30536, "name": "16/01/2027- Prove libere auto",
   "permalink": "…/prodotto/16-01-2027-prove-libere-auto/",
   "short_description": "… Turno Auto Stradali da 15 minuti cad. € 42,00 …",
   "is_in_stock": true, "is_purchasable": false}

The day is the date the product's name starts with. Road cars are welcome
(the text prices a "Turno Auto Stradali"); racing cars, formula cars and
prototypes run in their own sessions.

Kept: products named "… Prove libere … auto …" (sold by the session) or
"… open pit lane auto …", some of them run with Italian Super Battle.
Dropped: anything whose name has no "auto" in it (the bike days: every
product sits in both the "Auto" and "Moto" categories, so the name decides),
and anything that is not prove libere / open pit lane.

Price: the circuit sells sessions ("turni" of 15 or 20 minutes) or open pit
lane by the hour, never a whole day, so the price goes in the notes. Some
days cannot be bought online at all and are booked with the circuit by
e-mail or telephone; the notes say so.

One request a run. Written December 2026 when Europa Trackdays began refusing
our scraper.
"""
from __future__ import annotations
import html
import re
from datetime import date
from ._base import RawEvent, get_json

SOURCE_SLUG = "magione"
ORGANISER = "Autodromo dell'Umbria"
BASE_URL = "https://www.autodromomagione.com"
LISTING_URL = BASE_URL + "/shop/"
PRODUCTS_URL = BASE_URL + "/wp-json/wc/store/v1/products?per_page=100"
CIRCUIT = "Magione"

NAME_RE = re.compile(r"^\s*(\d{1,2})[/.](\d{1,2})[/.](20\d\d)\s*[-–]?\s*(.+)$")
KIND_RE = re.compile(r"prove\s+libere|open\s+pit", re.I)
CAR_RE = re.compile(r"\bauto\b", re.I)
TAG_RE = re.compile(r"<[^>]+>")
# "Turno Auto Stradali da 15 minuti cad. € 42,00" / "OPL da 1 ora € 120,00"
SESSION_PRICE_RE = re.compile(
    r"((?:Turno\s+Auto|OPL|Open\s+Pit\s+Lane)[^€\n]{0,45}?)\s*(?:cad\.?)?\s*€\s*(\d+)(?:[,.]\d\d)?", re.I)


def _plain(markup: str) -> str:
    return " ".join(html.unescape(TAG_RE.sub(" ", markup or "")).split())


async def fetch() -> list[RawEvent]:
    data, _ = await get_json(PRODUCTS_URL, timeout=40.0)
    if not isinstance(data, list):
        raise RuntimeError("the Magione shop did not return a product list")

    today = date.today()
    out: list[RawEvent] = []
    for p in data:
        if not isinstance(p, dict):
            continue
        name = " ".join(html.unescape(p.get("name") or "").split())
        m = NAME_RE.match(name)
        if not m or not KIND_RE.search(m.group(4)) or not CAR_RE.search(m.group(4)):
            continue
        try:
            d = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            continue
        if d < today:
            continue
        text = _plain(p.get("short_description")) + " " + _plain(p.get("description"))
        prices = [f"{' '.join(label.split())} €{amount}"
                  for label, amount in SESSION_PRICE_RE.findall(text)][:3]
        notes = []
        if prices:
            notes.append("Sold by the session: " + "; ".join(prices))
        if not p.get("is_purchasable"):
            notes.append("Booked with the circuit by e-mail or telephone")
        title = m.group(4).strip(" -–")
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT, event_date=d,
            booking_url=p.get("permalink") or LISTING_URL,
            title=title[:1].upper() + title[1:], currency="EUR",
            sold_out=p.get("is_in_stock") is False,
            notes="; ".join(notes) or None, session="day",
            external_id=f"magione-{p.get('id')}", region="EU",
        ))
    out.sort(key=lambda e: e.event_date)
    return out
