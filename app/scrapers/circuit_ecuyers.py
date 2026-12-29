"""Circuit des Écuyers — https://www.circuitdesecuyers.com/produit/1/journees-open-auto

The circuit at Beuvardes sells its open car days ("Journées Open Auto") as
one shop product with a date picker, and the page carries the price table the
picker uses:

  <select id="choiceDate"> <option value="2027-01-10 00:00:00">10/01/2027</option> …
  var prices = {"2027-01-10 00:00:00": [{"price": "145", "pricePromo": "0",
                 "typeJournee": "1", "pilote": "1", …}, …], …};

typeJournee 1 is the full day and 2 the half day; pilote 1 is one car with
its first two drivers. The full day price for one car is the price shown, the
half day price goes in the notes.

The "Journées Open" menu on the same page also lists one-off themed car days
as products of their own ("Japan Auto : Dimanche 18 Avril 2027", Japanese
cars only). Those are followed too, when the product name has "auto" in it
and its page has the same date picker and asks for your vehicle.

Kept: open car days and themed open car days. Dropped: the karting, bike and
supermotard open days, the courses ("stages") and gift vouchers. The circuit
only opens bookings a month or two ahead, so the list is short and refills.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import asyncio
import json
import re
from datetime import date
import httpx
from selectolax.parser import HTMLParser
from ._base import RawEvent, UA

SOURCE_SLUG = "circuit_ecuyers"
ORGANISER = "Circuit des Ecuyers"
CIRCUIT = "Circuit des Ecuyers"
BASE_URL = "https://www.circuitdesecuyers.com"
OPEN_URL = BASE_URL + "/produit/1/journees-open-auto"
MAX_THEMED_PAGES = 4

PRICES_RE = re.compile(r"var\s+prices\s*=\s*(\{.*?\})\s*;", re.S)
PRODUCT_RE = re.compile(r"/produit/(\d+)/([a-z0-9-]+)")
NOT_A_CAR_DAY = ("moto", "kart", "supermotard", "stage", "bapteme", "cheque", "cadeau")


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _amount(row: dict) -> str | None:
    for key in ("pricePromo", "price"):
        try:
            value = float(str(row.get(key) or "0").replace(",", "."))
        except ValueError:
            continue
        if value > 0:
            return f"{value:g}"
    return None


def _days(html: str, product: str, url: str, title: str, today: date) -> list[RawEvent] | None:
    """The dated days of one product page, or None when it has no date picker."""
    tree = HTMLParser(html)
    select = tree.css_first("select#choiceDate")
    if select is None or tree.css_first("#containerVehicule") is None:
        return None
    pm = PRICES_RE.search(html)
    try:
        prices = json.loads(pm.group(1)) if pm else {}
    except ValueError:
        prices = {}
    out: list[RawEvent] = []
    for option in select.css("option"):
        value = option.attributes.get("value") or ""
        try:
            d = date.fromisoformat(value[:10])
        except ValueError:
            continue
        if d < today:
            continue
        full = half = None
        rows = prices.get(value) if isinstance(prices, dict) else None
        for row in rows if isinstance(rows, list) else []:
            if str(row.get("active", "1")) != "1" or str(row.get("pilote")) != "1":
                continue
            if str(row.get("typeJournee")) == "1":
                full = full or _amount(row)
            elif str(row.get("typeJournee")) == "2":
                half = half or _amount(row)
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
            event_date=d, booking_url=url, title=title,
            price_text=f"€{full}" if full else None, currency="EUR",
            notes=f"Half day €{half}" if half else None, session="day",
            external_id=f"ecuyers-{product}-{d.isoformat()}", region="EU",
        ))
    return out


async def fetch() -> list[RawEvent]:
    today = date.today()
    async with httpx.AsyncClient(headers={"User-Agent": UA}, timeout=40.0,
                                 follow_redirects=True) as client:
        resp = await client.get(OPEN_URL)
        resp.raise_for_status()
        out = _days(resp.text, "1", OPEN_URL, "Journée Open Auto", today)
        if out is None:
            raise RuntimeError("no date picker on the Circuit des Écuyers open car day page")

        # themed car days listed beside it in the "Journées Open" menu
        themed: dict[str, tuple[str, str]] = {}
        for a in HTMLParser(resp.text).css("a[href]"):
            m = PRODUCT_RE.search(a.attributes.get("href") or "")
            if not m or m.group(1) == "1" or m.group(1) in themed:
                continue
            words = m.group(2).split("-")
            if "auto" not in words or any(bad in m.group(2) for bad in NOT_A_CAR_DAY):
                continue
            label = _text(a).split(" : ")[0].strip() or m.group(2).replace("-", " ").title()
            themed[m.group(1)] = (f"{BASE_URL}/produit/{m.group(1)}/{m.group(2)}", label)
        for product, (url, label) in list(themed.items())[:MAX_THEMED_PAGES]:
            await asyncio.sleep(0.5)
            try:
                page = await client.get(url)
                page.raise_for_status()
            except httpx.HTTPError:
                continue
            if "roulage" not in page.text.lower():
                continue
            out.extend(_days(page.text, product, url, label, today) or [])
    return out
