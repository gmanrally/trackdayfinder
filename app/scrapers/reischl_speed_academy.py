"""Reischl Speed Academy (RSA) — https://www.reischl-speed-academy.de/produkt-kategorie/trackdays/

Bavarian organiser of own-car track days ("alle Straßenfahrzeuge &
Rennfahrzeuge") at Autodrom Most, the Red Bull Ring and the Salzburgring,
plus DMSB licence courses. The site is a WooCommerce shop and each track day
is one product with the date in its name; the shop's public store API lists
them, in one request:

  GET /wp-json/wc/store/v1/products?per_page=100
  [{"id": 1811, "slug": "rsa-trackday-most", "sku": "td-most07",
    "name": "Trackday Autodrom Most Donnerstag 01. Juli 2027",
    "permalink": "https://www.reischl-speed-academy.de/shop/rsa-trackday-most/",
    "prices": {"price": "56000", "currency_code": "EUR", "currency_minor_unit": 2},
    "is_in_stock": true, "categories": [{"slug": "most-cz"}, {"slug": "trackdays"}], …}]

Kept: products in the "trackdays" category whose name carries a date.
Dropped: the multi-day saver packages in the same category (no date in the
name), the A-licence courses (tuition, category "lizenzlehrgang"), and the
extras (pit garage hire, car hire, coaching, guest tickets, vouchers).
The product slug is reused from year to year, so the id carries the date.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import html
import re
from datetime import date
import httpx
from ._base import RawEvent, UA
from ._months import find_date

SOURCE_SLUG = "reischl_speed_academy"
ORGANISER = "Reischl Speed Academy"
BASE_URL = "https://www.reischl-speed-academy.de"
API_URL = BASE_URL + "/wp-json/wc/store/v1/products?per_page=100"
SHOP_URL = BASE_URL + "/produkt-kategorie/trackdays/"

CIRCUITS = [
    ("red bull", "Red Bull Ring"), ("redbull", "Red Bull Ring"), ("spielberg", "Red Bull Ring"),
    ("salzburgring", "Salzburgring"), ("most", "Most"), ("brno", "Brno"), ("brünn", "Brno"),
    ("slovakia", "Slovakia Ring"), ("pannonia", "Pannonia-Ring"), ("hockenheim", "Hockenheim"),
    ("lausitz", "Lausitzring"), ("sachsenring", "Sachsenring"),
]
TUITION_RE = re.compile(r"lehrgang|lizenz|coaching|kurs\b", re.I)
OFF_RE = re.compile(r"abgesagt|entfällt|verschoben", re.I)
NOISE_RE = re.compile(r"(\d{2,3})\s*dB", re.I)


def _plain(markup: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup or "")).split())


async def fetch() -> list[RawEvent]:
    async with httpx.AsyncClient(headers={"User-Agent": UA}, follow_redirects=True, timeout=40.0) as c:
        r = await c.get(API_URL)
        r.raise_for_status()
        products = r.json()
    if not isinstance(products, list):
        raise RuntimeError("the Reischl Speed Academy store API did not answer with a product list")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for p in products:
        cats = {c.get("slug") for c in p.get("categories") or []}
        name = html.unescape(p.get("name") or "").strip()
        if "trackdays" not in cats or TUITION_RE.search(name) or OFF_RE.search(name):
            continue
        d = find_date(name)
        circuit = next((c_name for key, c_name in CIRCUITS if key in name.lower()), None)
        if not d or d < today or not circuit:
            continue
        ext = f"rsa-{p.get('slug') or p.get('id')}-{d.isoformat()}"
        if ext in seen:
            continue
        seen.add(ext)
        prices = p.get("prices") or {}
        price_text = None
        if prices.get("currency_code") == "EUR" and str(prices.get("price") or "").isdigit():
            amount = int(prices["price"]) // 10 ** int(prices.get("currency_minor_unit") or 0)
            price_text = f"€{amount}" if amount > 0 else None
        body = _plain(p.get("description"))
        notes = []
        if re.search(r"open\s*pitlane", body, re.I):
            notes.append("open pit lane")
        nm = NOISE_RE.search(body)
        if nm:
            notes.append(f"noise limit {nm.group(1)} dB")
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
            event_date=d, booking_url=p.get("permalink") or SHOP_URL, title="RSA Trackday",
            price_text=price_text, currency="EUR", sold_out=p.get("is_in_stock") is False,
            notes="; ".join(notes) or None, session="day", external_id=ext, region="EU",
        ))
    return out
