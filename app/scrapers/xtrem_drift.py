"""Xtrem Drift — https://www.xtrem-drift.com/

French drift school and event organiser. Besides its courses in supplied cars
it sells "Training avec votre voiture": own-car drift days, open track with no
sessions, on the Roussillon kart circuit (Rivesaltes, dry), the Circuit du
Bourbonnais (watered track) and the Veynes autocross circuit (wet dirt track).

The site is a WooCommerce shop and publishes its catalogue through the store
feed. Two requests:

  /wp-json/wc/store/v1/products?category=rouler-avec-sa-voiture-en-drift
      one variable product per circuit ("Training avec votre voiture –
      Roussillon"), with a "Lieu" attribute naming the circuit
  /wp-json/wc/store/v1/products?type=variation&parent=<ids>
      one variation per date, e.g. "Date: 2027/03/20 – Samedi 20 Mars 2027",
      with its own price, stock flag and link

Each weekend is sold three ways: the Saturday, the Sunday, and a two-day pass
("Sam 20 & Dim 21 Mars 2027"). The single days become the rows; the pass is
not a day of its own, its price goes in the notes of both days. The date is
read from the words of the label, not from its leading "2027/03/22" sort key
(the pass carries an invented one, "2027/10/32" among them).

Kept: products of the category "ROULAGE DRIFT" (rouler-avec-sa-voiture-en-
drift) whose name or "Lieu" names a circuit. Dropped: the gift voucher in the
same category ("BON CADEAU"), the "HAPPY NEW YEAR" touring pack (multi-day
packs over Miranda de Ebro, Samper and Roussillon, sold by the pack and not by
the day; its Roussillon day is also a normal Roussillon date), and the other
categories: "Stage Drift" (tuition in a supplied car), "Baptême Drift"
(passenger rides), the shop.

The price is per car and covers two drivers.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import html
import re
from datetime import date
from ._base import RawEvent, get_json
from ._months import make_date

SOURCE_SLUG = "xtrem_drift"
ORGANISER = "Xtrem Drift"
API = "https://www.xtrem-drift.com/wp-json/wc/store/v1/products"
CATEGORY = "rouler-avec-sa-voiture-en-drift"
PRODUCTS_URL = f"{API}?category={CATEGORY}&per_page=100"
VARIATIONS_URL = API + "?type=variation&parent={ids}&per_page=100&page={page}"
LISTING_URL = f"https://www.xtrem-drift.com/acheter/{CATEGORY}/"
MAX_PAGES = 3

# key in the product's "Lieu" or name -> (circuit name, note)
CIRCUITS = [
    ("roussillon", "Roussillon (Rivesaltes)", "dry track"),
    ("rivesaltes", "Roussillon (Rivesaltes)", "dry track"),
    ("bourbonnais", "Bourbonnais", "watered track"),
    ("veynes", "Veynes", "wet dirt track (autocross circuit)"),
]

# "Samedi 20 Mars 2027", "Dimanche 03 Octobre 2027"
SINGLE_DAY_RE = re.compile(
    r"\b(?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)\s+(\d{1,2})(?:er)?\s+([^\W\d_]{3,10})\s+(20\d\d)\s*$",
    re.I)
# "Sam 20 & Dim 21 Mars 2027", "Sam13 & Dim 14 Mars 2027"
PASS_RE = re.compile(r"(\d{1,2})\s*&\s*[^\W\d_]*\.?\s*(\d{1,2})\s+([^\W\d_]{3,10})\s+(20\d\d)\s*$")


def _clean(text: str) -> str:
    return " ".join(html.unescape(text or "").split())


def _price(prices: dict) -> str | None:
    """'22500' with two minor units -> '€225'."""
    if not isinstance(prices, dict) or prices.get("currency_code") != "EUR":
        return None
    try:
        amount = int(prices.get("price")) / 10 ** int(prices.get("currency_minor_unit") or 0)
    except (TypeError, ValueError):
        return None
    if amount <= 0:
        return None
    return f"€{amount:.0f}" if amount == int(amount) else f"€{amount:.2f}"


def _circuit(product: dict) -> tuple[str, str] | None:
    words = [_clean(product.get("name"))]
    for attr in product.get("attributes") or []:
        if (attr.get("taxonomy") or "") == "pa_lieu":
            words += [_clean(t.get("name")) for t in attr.get("terms") or []]
    low = " ".join(words).lower()
    return next(((c, note) for key, c, note in CIRCUITS if key in low), None)


async def fetch() -> list[RawEvent]:
    today = date.today()
    products, _ = await get_json(PRODUCTS_URL, timeout=40.0)
    if not isinstance(products, list) or not products:
        raise RuntimeError("Xtrem Drift store feed returned no products for the own-car drift category")

    parents: dict[int, tuple[str, str, str]] = {}      # id -> (circuit, note, product page)
    for p in products:
        if not isinstance(p, dict) or p.get("type") != "variable":
            continue
        if any((c.get("slug") or "") == "bon-cadeau" for c in p.get("categories") or []):
            continue
        found = _circuit(p)
        if found and isinstance(p.get("id"), int):
            parents[p["id"]] = (found[0], found[1], p.get("permalink") or LISTING_URL)
    if not parents:
        return []

    variations: list[dict] = []
    ids = ",".join(str(i) for i in sorted(parents))
    for page in range(1, MAX_PAGES + 1):
        chunk, _ = await get_json(VARIATIONS_URL.format(ids=ids, page=page), timeout=40.0)
        if not isinstance(chunk, list):
            raise RuntimeError("Xtrem Drift store feed returned no variation list")
        variations += [v for v in chunk if isinstance(v, dict)]
        if len(chunk) < 100:
            break

    passes: dict[tuple[int, date], str] = {}            # (parent, day) -> two-day pass price
    days: list[tuple[dict, date]] = []
    for v in variations:
        if v.get("parent") not in parents:
            continue
        label = _clean(v.get("variation")).split(":", 1)[-1].strip()
        m = PASS_RE.search(label)
        if m:
            price = _price(v.get("prices"))
            for day in (m.group(1), m.group(2)):
                d = make_date(day, m.group(3), m.group(4))
                if d and price:
                    passes[(v["parent"], d)] = price
            continue
        if "&" in label or re.search(r"\bet\b|\bjours\b|\bau\b", label, re.I):
            continue                                    # some other multi-day pack
        m = SINGLE_DAY_RE.search(label)
        d = make_date(m.group(1), m.group(2), m.group(3)) if m else None
        if d:
            days.append((v, d))

    out: list[RawEvent] = []
    seen: set[tuple[str, date]] = set()
    for v, d in sorted(days, key=lambda x: x[1]):
        circuit, note, page_url = parents[v["parent"]]
        if d < today or (circuit, d) in seen:
            continue
        seen.add((circuit, d))
        notes = [f"Own-car drift day, open track, {note}", "price per car, two drivers included"]
        both = passes.get((v["parent"], d))
        if both:
            notes.append(f"two-day weekend pass {both}")
        left = v.get("low_stock_remaining")
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
            event_date=d, booking_url=v.get("permalink") or page_url,
            title="Drift training with your own car",
            price_text=_price(v.get("prices")), currency="EUR",
            sold_out=v.get("is_in_stock") is False,
            spaces_left=left if isinstance(left, int) and left > 0 else None,
            notes="; ".join(notes), session="day",
            external_id=f"xtremdrift-{v['parent']}-{d.isoformat()}", region="EU",
        ))
    return out
