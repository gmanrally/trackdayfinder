"""KR Driving Expérience — https://kr-driving-experience.com/trackdays/

French events agency (courses in its own race cars, and track days in yours).
The track days are WooCommerce products, one per circuit, linked from the
track days page:

  /produit/trackdays-journee-de-roulage-glisse/trackdays-glisse-ladoux-michelin/
  /produit/trackdays-journee-de-roulage-grip/trackdays-grip-magny-cours-club/
  /produit/trackdays-journee-de-roulage-grip/trackdays-grip-circuit-de-bresse/

Each product page has a "Choisissez une date" step whose choices are radio
inputs labelled with the day, and a starting price for one car and driver:

  <span class="wapf-price-replace">A partir de 340€</span>
  <input type="radio" class="wapf-input" data-wapf-label="samedi 20 mars 2027" …>
  <input … data-wapf-label="A définir, Bon valable 1 an">      (a voucher, skipped)

Kept: the dated choices of every product under a /produit/trackdays-…/
category (own car: grip days, and drift days on the watered Michelin track at
Ladoux). Dropped: everything else in the shop, which is "stages", "formules"
and "baptêmes" in the agency's cars, the club subscription and gift cards. The
year calendar on the home page is a picture and is not read.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import asyncio
import re
from datetime import date
import httpx
from selectolax.parser import HTMLParser
from ._base import RawEvent, UA
from ._months import find_date

SOURCE_SLUG = "kr_driving"
ORGANISER = "KR Driving Expérience"
BASE_URL = "https://kr-driving-experience.com"
LISTING_URL = BASE_URL + "/trackdays/"
MAX_PRODUCTS = 8

PRODUCT_RE = re.compile(r"https?://kr-driving-experience\.com/produit/(trackdays-[a-z0-9-]+)/([a-z0-9-]+)/?$")
FROM_PRICE_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*€")
# (key in the product slug, circuit name, note)
CIRCUITS = [
    ("ladoux", "Ladoux", "Michelin test track at Ladoux"),
    ("magny-cours-club", "Magny-Cours", "Club circuit"),
    ("magny", "Magny-Cours", None),
    ("bresse", "Bresse", None),
    ("dijon", "Dijon-Prenois", None),
    ("lurcy", "Lurcy-Levis", None),
]


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    today = date.today()
    out: list[RawEvent] = []
    async with httpx.AsyncClient(headers={"User-Agent": UA}, timeout=40.0,
                                 follow_redirects=True) as client:
        resp = await client.get(LISTING_URL)
        resp.raise_for_status()
        products: dict[str, tuple[str, str]] = {}       # slug -> (url, category)
        for a in HTMLParser(resp.text).css("a[href]"):
            m = PRODUCT_RE.match((a.attributes.get("href") or "").strip())
            if m and m.group(2) not in products:
                products[m.group(2)] = (m.group(0), m.group(1))
        if not products:
            raise RuntimeError("no track day products linked from the KR Driving track days page")

        for slug, (url, category) in list(products.items())[:MAX_PRODUCTS]:
            hit = next((c for c in CIRCUITS if c[0] in slug), None)
            if not hit:
                continue
            await asyncio.sleep(0.5)
            try:
                page = await client.get(url)
                page.raise_for_status()
            except httpx.HTTPError:
                continue
            tree = HTMLParser(page.text)
            drift = "glisse" in slug or "glisse" in category
            pm = FROM_PRICE_RE.search(_text(tree.css_first("p.price")))
            price = "€" + pm.group(1).replace(",", ".") if pm else None
            notes = "; ".join(x for x in ("Own car on a watered track" if drift else "Own car", hit[2]) if x)
            seen: set[date] = set()
            for choice in tree.css("input[data-wapf-label]"):
                d = find_date(choice.attributes.get("data-wapf-label") or "")
                if not d or d < today or d in seen:
                    continue
                seen.add(d)
                out.append(RawEvent(
                    source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=hit[1],
                    event_date=d, booking_url=url,
                    title="Trackday Glisse" if drift else "Trackday Grip",
                    price_text=price, currency="EUR", notes=notes, session="day",
                    external_id=f"krdriving-{slug}-{d.isoformat()}", region="EU",
                ))
    return out
