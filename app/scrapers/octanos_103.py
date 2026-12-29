"""103 Octanos — https://103octanos.com/trackdays-2027/

Andalusian motor club that runs "tandas" (track days) for cars at the
Andalucía and Almería circuits in Tabernas, and at Cartagena, Sevilla and
the Los Milanos circuit at Fuente Álamo. Its news pages announce a few
days at a time; the full list is the WooCommerce shop, where each day is a
product and each way of taking part is a variation:

  "Trackday Andalucía Circuit V2 – 20 Noviembre 2027"
      3 HORAS DE TARDE €160 · 4 HORAS DE MAÑANA €190 ·
      7 HORAS, MAÑANA Y TARDE €250 · BOX COMPLETO · MEDIO BOX · FOTOS HD

Two calls to the shop's public product list (/wp-json/wc/store/v1/products):
the products whose name holds "trackday", then all their variations at once
for the prices and what is still in stock.

Kept: products named "Trackday …" with a date in the name. Dropped: the
endurance championship rounds ("Campeonato de Resistencias"), the off-road
and dirt events, slaloms, karting, the Nürburgring trip, gift cards and
membership.

The price listed is the longest session of the day; the cheapest
part-day session goes in the notes. Garage and photo variations are
ignored.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import asyncio
import html
import re
import unicodedata
from datetime import date
from ._base import RawEvent, get_json

SOURCE_SLUG = "octanos_103"
ORGANISER = "103 Octanos"
LISTING_URL = "https://103octanos.com/trackdays-2027/"
API_URL = "https://103octanos.com/wp-json/wc/store/v1/products"

MESES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
         "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
         "noviembre": 11, "diciembre": 12}
WORD_DATE_RE = re.compile(r"\b(\d{1,2})\s+(?:de\s+)?(" + "|".join(MESES) + r")\s+(?:de\s+)?(20\d\d)\b")
DOT_DATE_RE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(20\d\d)\b")
SKIP_RE = re.compile(r"resistencia|campeonato|off-?road|4x4|4×4|slalom|karting|viaje|regalo|socio|"
                     r"curso|\bmotos?\b|cancelad|aplazad", re.I)
HOURS_RE = re.compile(r"(\d{1,2})(?::(\d\d))?\s*(?:h\b|horas)", re.I)     # "7 HORAS", "6:30 HORAS"
# site's name for the circuit (accents stripped, lower case) -> our name
CIRCUITS = [("andalucia circuit", "Andalucia Circuit"), ("almeria", "Almeria (Iberia Circuit)"),
            ("milanos", "Fuente Álamo"), ("fuente alamo", "Fuente Álamo"),
            ("cartagena", "Cartagena"), ("sevilla", "Sevilla"), ("monteblanco", "Monteblanco"),
            ("jerez", "Jerez"), ("guadix", "Guadix (Granada)")]


def _plain(text: str) -> str:
    s = unicodedata.normalize("NFKD", html.unescape(text or ""))
    return "".join(ch for ch in s if not unicodedata.combining(ch)).lower()


def _date(name: str) -> date | None:
    low = _plain(name)
    try:
        m = WORD_DATE_RE.search(low)
        if m:
            return date(int(m.group(3)), MESES[m.group(2)], int(m.group(1)))
        m = DOT_DATE_RE.search(low)
        if m:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        pass
    return None


def _euros(product: dict) -> int | None:
    prices = product.get("prices") or {}
    raw = str(prices.get("price") or "")
    if not raw.isdigit() or prices.get("currency_code") != "EUR":
        return None
    return int(raw) // 10 ** int(prices.get("currency_minor_unit") or 2) or None


async def fetch() -> list[RawEvent]:
    data, _ = await get_json(API_URL + "?search=trackday&per_page=100", timeout=40.0)
    if not isinstance(data, list):
        raise RuntimeError("the 103 Octanos shop did not return a product list")

    today = date.today()
    days: list[tuple[date, str, dict]] = []
    for p in data:
        name = " ".join(html.unescape(p.get("name") or "").split())
        if not _plain(name).startswith("trackday") or SKIP_RE.search(_plain(name)):
            continue
        d = _date(name)
        circuit = next((c for key, c in CIRCUITS if key in _plain(name)), None)
        if d and d >= today and circuit and p.get("id"):
            days.append((d, circuit, p))
    if not days:
        return []

    # every variation of those products in one call: session lengths, prices, stock
    sessions: dict[int, list[tuple[int, int | None, bool]]] = {}
    await asyncio.sleep(0.5)
    try:
        parents = ",".join(str(p["id"]) for _, _, p in days[:30])
        variations, _ = await get_json(f"{API_URL}?type=variation&parent={parents}&per_page=100",
                                       timeout=40.0)
    except Exception:
        variations = []     # the days are still worth listing without prices
    for v in variations if isinstance(variations, list) else []:
        hours = HOURS_RE.search(_plain(v.get("variation") or ""))
        if hours:       # a track session; garages and photos have no hours
            sessions.setdefault(v.get("parent"), []).append(
                (int(hours.group(1)) * 60 + int(hours.group(2) or 0), _euros(v),
                 v.get("is_in_stock") is not False))

    out: list[RawEvent] = []
    seen: set[str] = set()
    for d, circuit, p in sorted(days, key=lambda x: (x[0], x[2]["id"])):
        ext = f"103oct-{p['id']}"
        if ext in seen:
            continue
        seen.add(ext)
        mine = sorted(sessions.get(p["id"], []))
        price = notes = None
        sold_out = p.get("is_in_stock") is False
        if mine:
            longest, price, _ = mine[-1]        # minutes on track
            sold_out = sold_out or not any(open_ for _, _, open_ in mine)
            part = [cost for mins, cost, _ in mine if mins < longest and cost]
            notes = f"{longest // 60} h{f' {longest % 60:02d}' if longest % 60 else ''} of track time"
            if part:
                notes += f"; part-day sessions from €{min(part)}"
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit, event_date=d,
            booking_url=p.get("permalink") or LISTING_URL,
            title=" ".join(html.unescape(p.get("name") or "").split()),
            price_text=f"€{price}" if price else None, currency="EUR",
            sold_out=sold_out, notes=notes, session="day",
            external_id=ext, region="EU",
        ))
    return out
