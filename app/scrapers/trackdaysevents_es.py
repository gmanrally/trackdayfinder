"""Trackdaysevents — https://trackdaysevents.com/calendario/

Catalan organiser of open-pit-lane days for cars at Calafat, Alcarràs and
Parcmotor Castellolí (which Europa Trackdays, and so our circuit list, calls
Kini Motorpark). Not to be mixed up with the UK source `trackdays_events`.

The season is one plain table on the calendar page, under a heading that
carries the year:

  <h2>🏁 Fechas confirmadas 2027</h2>
  <table> <tr><th>FECHA</th><th>CIRCUITO</th></tr>
          <tr><td>17 de enero</td><td>Calafat</td></tr> …

Booking opens a few weeks before each day, as a WooCommerce "bundle" product
("TrackDay Calafat 17 Enero 2027 – Rodada para coches"). The shop's own
public product list (/wp-json/wc/store/v1/products) gives those, with the
price, the link and the places left. A day that has no product yet is listed
from the table alone and links to the calendar.

The price the shop shows is "Desde" (from) and is for a half-day session
with the driver's insurance, so it goes in the notes, not the price.

Kept: every row of the table, and any dated "Rodada para coches" bundle
that the table lacks. Dropped: the season pass, gift cards, insurance,
photo packs, garage hire and club-closed days (a product without "Rodada
para coches" in its name).

Two requests a run. Written December 2026 when Europa Trackdays began
refusing our scraper.
"""
from __future__ import annotations
import re
import unicodedata
from datetime import date
from ._base import RawEvent, get_html, get_json

SOURCE_SLUG = "trackdaysevents_es"
ORGANISER = "Trackdaysevents"
BASE_URL = "https://trackdaysevents.com"
LISTING_URL = BASE_URL + "/calendario/"
PRODUCTS_URL = BASE_URL + "/wp-json/wc/store/v1/products?per_page=100"

MESES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
         "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
         "noviembre": 11, "diciembre": 12}
# site's name for the circuit (accents stripped, lower case) -> our name
CIRCUITS = [("castelloli", "Kini Motorpark"), ("parcmotor", "Kini Motorpark"),
            ("kini", "Kini Motorpark"), ("calafat", "Calafat"), ("alcarras", "Alcarràs")]

YEAR_RE = re.compile(r"(?:fechas confirmadas|calendario oficial|calendario trackdays)\s+(20\d\d)", re.I)
ROW_DATE_RE = re.compile(r"(\d{1,2})\s+(?:de\s+)?([a-z]+)")
NAME_DATE_RE = re.compile(r"(\d{1,2})\s+(?:de\s+)?([a-z]+)\s+(?:de\s+)?(20\d\d)")
OWN_CAR_RE = re.compile(r"rodada para coche", re.I)


def _plain(text: str) -> str:
    s = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in s if not unicodedata.combining(ch)).lower()


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _circuit(text: str) -> str | None:
    low = _plain(text)
    return next((name for key, name in CIRCUITS if key in low), None)


def _date(day: str, month_word: str, year) -> date | None:
    month = MESES.get(month_word)
    if not month:
        return None
    try:
        return date(int(year), month, int(day))
    except ValueError:
        return None


def _products(data) -> dict[date, dict]:
    """The dated own-car bundles in the shop, by day."""
    found: dict[date, dict] = {}
    for p in data if isinstance(data, list) else []:
        name = p.get("name") or ""
        if p.get("type") != "bundle" or not OWN_CAR_RE.search(name):
            continue
        m = NAME_DATE_RE.search(_plain(name))
        d = _date(m.group(1), m.group(2), m.group(3)) if m else None
        if d and _circuit(name):
            found.setdefault(d, p)
    return found


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    table = next((t for t in tree.css("table")
                  if "fecha" in _plain(_text(t.css_first("tr")))
                  and "circuito" in _plain(_text(t.css_first("tr")))), None)
    year_m = YEAR_RE.search(_text(tree.body))
    if table is None or not year_m:
        raise RuntimeError("no dated calendar table on the Trackdaysevents calendar page")
    year = int(year_m.group(1))

    days: dict[date, str] = {}
    for tr in table.css("tr"):
        cells = [_text(td) for td in tr.css("td")]
        if len(cells) < 2:
            continue
        m = ROW_DATE_RE.search(_plain(cells[0]))
        d = _date(m.group(1), m.group(2), year) if m else None
        circuit = _circuit(cells[1])
        if d and circuit:
            days[d] = circuit

    try:
        data, _ = await get_json(PRODUCTS_URL, timeout=40.0)
        products = _products(data)
    except Exception:
        products = {}       # the shop being down must not lose the calendar
    for d, p in products.items():
        days.setdefault(d, _circuit(p.get("name") or ""))

    today = date.today()
    out: list[RawEvent] = []
    for d in sorted(days):
        if d < today:
            continue
        circuit = days[d]
        p = products.get(d)
        notes, url, sold_out, spaces = "Booking not open yet", LISTING_URL, False, None
        title = "Trackday (open pit lane, cars)"
        if p:
            title = " ".join((p.get("name") or title).split())
            url = p.get("permalink") or LISTING_URL
            sold_out = p.get("is_in_stock") is False
            bundle = (p.get("extensions") or {}).get("bundles") or {}
            if isinstance(bundle, dict):
                qty = bundle.get("bundle_stock_quantity")
                spaces = qty if isinstance(qty, int) and qty > 0 else None
                cents = (((bundle.get("bundle_price") or {}).get("price") or {})
                         .get("min") or {}).get("incl_tax")
                notes = (f"Half day from €{int(cents) // 100} with driver insurance; full day also sold"
                         if str(cents or "").isdigit() and int(cents) > 0 else None)
            else:
                notes = None
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit, event_date=d,
            booking_url=url, title=title, currency="EUR", notes=notes, sold_out=sold_out,
            spaces_left=spaces, session="day",
            external_id=f"tdees-{d.isoformat()}", region="EU",
        ))
    return out
