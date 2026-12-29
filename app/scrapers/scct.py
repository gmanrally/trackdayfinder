"""SCCT, Seventies Classic Club Trophy — https://blog.scct.fr/

French association that hires circuits for "roulage libre" between classic
cars: any petrol saloon, GT or sports-racer whose base model went into
production before 1 January 1984. No licence and no membership is needed
("il n'est pas obligatoire d'adhérer pour participer"); a photo of the car is
asked for at booking and non-period cars are refused.

Entries are sold in the site's WooCommerce shop, category "Inscriptions
Journées circuit", read through the shop's own feed:

  /wp-json/wc/store/v1/products?per_page=50

Each product is one outing with the date in its name ("Journée 3 avril 2027
Mornay", "Inscription Journée circuit GT Legends 22-23 mai 2027"), a price
and a stock flag. The circuit is named in the product name or its short
text; the GT Legends festival weekend (the SCCT runs the track sessions of
that festival) is held at Chenevières and its product does not say so, hence
the last line of CIRCUITS.

Kept: products of the category "inscription-journee-circuit". Dropped: meals,
badges, clothing, donations (other categories). The single-seater grid of the
GT Legends weekend is booked through another club and is not listed.

An outing can have two products (an old hidden one and the current one); they
are joined on date and circuit. Sold out: a product out of stock whose text
offers the waiting list ("liste d'attente") or says "complet". Out of stock
without those words means booking has not opened yet, and the notes say so.
A weekend becomes one row per day; its price is the one-day price.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import html
import re
import unicodedata
from datetime import date
from ._base import RawEvent, get_json
from ._months import find_date, make_date

SOURCE_SLUG = "scct"
ORGANISER = "SCCT"
FEED_URL = "https://blog.scct.fr/wp-json/wc/store/v1/products?per_page=50"
LISTING_URL = "https://blog.scct.fr/categorie-produit/inscription-journee-circuit/"
CATEGORY = "inscription-journee-circuit"

CIRCUITS = [
    ("mornay", "Mornay"), ("mas du clos", "Mas du Clos"),
    ("chenevi", "Chenevières"), ("bresse", "Bresse"), ("charade", "Charade"),
    ("dijon", "Dijon-Prenois"), ("magny", "Magny-Cours"),
    ("gt legends", "Chenevières"),
]
# "22-23 mai 2027", "22 et 23 mai 2027"
RANGE_RE = re.compile(r"(\d{1,2})\s*(?:-|–|et|&|au)\s*(\d{1,2})\s+([^\W\d_]{3,10})\.?\s+(20\d\d)")
TAG_RE = re.compile(r"<[^>]+>")
FULL_RE = re.compile(r"liste\s+d.attente|\bcomplet", re.I)
CARS_NOTE = "Classic cars only (base model from before 1984); see the organiser's rules"


def _slug(name: str) -> str:
    """'Chenevières' -> 'chenevieres', 'Mas du Clos' -> 'mas-du-clos'."""
    flat = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return "-".join(flat.lower().split())


def _plain(markup: str) -> str:
    return " ".join(html.unescape(TAG_RE.sub(" ", markup or "")).split())


def _days(name: str) -> list[date]:
    m = RANGE_RE.search(name)
    if m:
        first, last = int(m.group(1)), int(m.group(2))
        if first < last <= first + 3:
            days = [make_date(n, m.group(3), m.group(4)) for n in range(first, last + 1)]
            return [d for d in days if d]
    d = find_date(name)
    return [d] if d else []


def _price(product: dict) -> str | None:
    prices = product.get("prices") or {}
    if (prices.get("currency_code") or "EUR") != "EUR":
        return None
    try:
        amount = int(prices.get("price")) / (10 ** int(prices.get("currency_minor_unit", 2)))
    except (TypeError, ValueError):
        return None
    return f"€{amount:g}" if amount > 0 else None


async def fetch() -> list[RawEvent]:
    data, _ = await get_json(FEED_URL, timeout=40.0)
    if not isinstance(data, list):
        raise RuntimeError("SCCT shop feed did not return a product list")

    today = date.today()
    # (day, circuit) -> facts of the outing, joined over its products
    found: dict[tuple[date, str], dict] = {}
    for product in sorted(data, key=lambda p: p.get("id") or 0, reverse=True):
        if not isinstance(product, dict):
            continue
        if CATEGORY not in [(c.get("slug") or "") for c in product.get("categories") or []]:
            continue
        name = _plain(product.get("name"))
        text = _plain(product.get("short_description"))
        low = (name + " " + text).lower()
        circuit = next((c for key, c in CIRCUITS if key in name.lower()), None) \
            or next((c for key, c in CIRCUITS if key in low), None)
        days = _days(name)
        if not circuit or not days:
            continue
        in_stock = bool(product.get("is_in_stock"))
        full = (not in_stock) and bool(FULL_RE.search(text))
        for n, d in enumerate(days, 1):
            slot = found.setdefault((d, circuit), {
                "url": product.get("permalink") or LISTING_URL, "price": _price(product),
                "full": False, "open": False, "part": (n, len(days)),
                "festival": "gt legends" in low,
            })
            slot["full"] = slot["full"] or full
            slot["open"] = slot["open"] or in_stock

    out: list[RawEvent] = []
    for (d, circuit), slot in sorted(found.items()):
        if d < today:
            continue
        notes = [CARS_NOTE]
        n, total = slot["part"]
        if total > 1:
            notes.insert(0, f"Day {n} of {total}; price for one day")
        if slot["festival"]:
            notes.append("track sessions of the GT Legends festival")
        if not slot["open"] and not slot["full"]:
            notes.append("booking not open when read")
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
            event_date=d, booking_url=slot["url"],
            title="GT Legends, roulage voitures anciennes" if slot["festival"]
            else "Journée de roulage voitures anciennes",
            price_text=slot["price"], currency="EUR",
            sold_out=slot["full"], notes="; ".join(notes), session="day",
            external_id=f"scct-{_slug(circuit)}-{d.isoformat()}",
            region="EU",
        ))
    return out
