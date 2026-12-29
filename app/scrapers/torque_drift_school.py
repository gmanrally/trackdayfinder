"""Torque Drift School — https://www.torqueschool.com/reservation-trackdays/

Drift school at Rochetoirin (38) that also sells own-car drift track days
("Roulage Drift avec votre voiture", open pit lane, mostly on a wet track) at
Vaison Piste, La Ferté-Gaucher, the Bourbonnais, Les Ecuyers and Lurcy-Lévis,
plus own-car days held beside the rounds of its Shiftech Drift Series.

The shop is WooCommerce and the page is built from its public store feed:

  /wp-json/wc/store/v1/products?category=68,431
      the products filed under "Trackdays" (68) and "Shiftech Drift Series"
      (431): one product per circuit, with a "Date" attribute
  /wp-json/wc/store/v1/products?type=variation&parent=<ids>
      one variation per date and option, with its own price and stock; what
      each variation stands for ("Date: Samedi 13 Février 2027", "Pilote
      Supplémentaire: Sans pilote supplémentaire") is listed on its product

Kept: variations for ONE day without the extra-driver option; their price is
the day price and their stock is the number of places left.
Dropped: the week-end and three-day bundles ("Samedi 13 et Dimanche 14 …",
the same days sold together), the "+1 Pilote Supplémentaire" options, dates
shown as "En attente de date", gift cards, and everything else the school
sells (drift courses and passenger rides in its own cars).

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import html
import re
from datetime import date
from ._base import RawEvent, get_json
from ._months import find_date

SOURCE_SLUG = "torque_drift_school"
ORGANISER = "Torque Drift School"
API = "https://www.torqueschool.com/wp-json/wc/store/v1/products"
PRODUCTS_URL = API + "?per_page=100&category=68,431"
VARIATIONS_URL = API + "?per_page=100&type=variation&parent={ids}&page={page}"
LISTING_URL = "https://www.torqueschool.com/reservation-trackdays/"
MAX_PAGES = 4

CIRCUITS = [
    ("vaison", "Vaison Piste"), ("ferté", "La Ferté Gaucher"), ("ferte", "La Ferté Gaucher"),
    ("lfg", "La Ferté Gaucher"), ("bourbonnais", "Bourbonnais"),
    ("ecuyers", "Circuit des Ecuyers"), ("écuyers", "Circuit des Ecuyers"),
    ("lurcy", "Lurcy-Levis"), ("fontenay", "Circuits de Vendée"), ("vendée", "Circuits de Vendée"),
    ("vendee", "Circuits de Vendée"),
]
OWN_CAR_RE = re.compile(r"trackday|roulage", re.I)
NOT_A_DAY_RE = re.compile(r"carte\s+cadeau|bapt[eê]me|stage", re.I)
STOCK_RE = re.compile(r"(\d+)\s+en\s+stock", re.I)
REMARK_RE = re.compile(r"\(([^)]+)\)")


def _attr(attributes: list, name: str) -> str:
    for a in attributes or []:
        if (a.get("name") or "").strip().lower() == name:
            return html.unescape(a.get("value") or "").strip()
    return ""


def _one_day(value: str) -> date | None:
    """'Samedi 13 Février 2027' is a day; 'Samedi 13 et Dimanche 14 Février
    2027' and 'Vendredi 12, Samedi 13 et Dimanche 14 …' are bundles."""
    plain = REMARK_RE.sub("", value)
    if "," in plain or re.search(r"\bet\b", plain, re.I):
        return None
    return find_date(plain)


async def fetch() -> list[RawEvent]:
    products, _ = await get_json(PRODUCTS_URL, timeout=40.0)
    if not isinstance(products, list):
        raise RuntimeError("Torque Drift School store feed returned no product list")
    parents: dict[int, dict] = {}
    options: dict[int, list] = {}       # variation id -> its Date / extra-driver choice
    for p in products:
        name = html.unescape(p.get("name") or "")
        has_date = any((a.get("name") or "").strip().lower() == "date" for a in p.get("attributes") or [])
        if has_date and OWN_CAR_RE.search(name) and not NOT_A_DAY_RE.search(name):
            parents[p.get("id")] = p
            for var in p.get("variations") or []:
                options[var.get("id")] = var.get("attributes") or []
    if not parents:
        raise RuntimeError("no dated track day products in the Torque Drift School store feed")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[int] = set()
    ids = ",".join(str(i) for i in sorted(parents))
    for page in range(1, MAX_PAGES + 1):
        rows, _ = await get_json(VARIATIONS_URL.format(ids=ids, page=page), timeout=40.0)
        if not isinstance(rows, list) or not rows:
            break
        for v in rows:
            parent = parents.get(v.get("parent"))
            chosen = options.get(v.get("id"))
            if parent is None or chosen is None or v.get("id") in seen:
                continue
            extra = _attr(chosen, "pilote supplémentaire").lower()
            if extra and not extra.startswith("sans"):
                continue
            when = _attr(chosen, "date")
            d = _one_day(when)
            name = html.unescape(parent.get("name") or "")
            circuit = next((c for key, c in CIRCUITS if key in name.lower()), None)
            if not d or d < today or not circuit:
                continue
            seen.add(v.get("id"))
            prices = v.get("prices") or {}
            amount = None
            if (prices.get("price") or "").isdigit() and prices.get("currency_code") == "EUR":
                amount = int(prices["price"]) // 10 ** int(prices.get("currency_minor_unit") or 0)
            stock = STOCK_RE.search((v.get("stock_availability") or {}).get("text") or "")
            series = "shiftech" in name.lower()
            notes = ["Own-car drift day, open pit lane"]
            if series:
                notes.append("held beside the Shiftech Drift Series round")
            remark = REMARK_RE.search(when)
            if remark:
                notes.append(remark.group(1))
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
                event_date=d, booking_url=parent.get("permalink") or LISTING_URL,
                title="Trackday Drift (Shiftech Drift Series)" if series else "Trackday Drift",
                price_text=f"€{amount}" if amount else None, currency="EUR",
                sold_out=not v.get("is_in_stock", True),
                spaces_left=int(stock.group(1)) if stock else None,
                notes="; ".join(notes),
                session="day", external_id=f"tds-{v.get('id')}", region="EU",
            ))
        if len(rows) < 100:
            break
    return out
