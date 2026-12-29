"""Apollo Racing — https://apolloracing.eu/trackdays/

Austrian organiser of small own-car track days (two groups, street and race
cars) at Slovakia Ring, Monza, Red Bull Ring, Hungaroring, plus an ice
drifting day with your own road car at the Winterfahrcenter Muhr. The site is
a WooCommerce shop; each event is one product.

The track days page lists the upcoming events as cards:

  <article class="bde-loop-item ee-post">
    <a class="bde-container-link …" href="https://apolloracing.eu/product/monza-trackday-2027/">
      <div class="bde-text …"> 2 Groups </div>
      <div class="bde-text …"> Dienstag, 25. & Mittwoch, 26. Mai 2027 | Italien </div>
      <div class="bde-text …"> Monza Trackday </div>
      … <bdi>1.150,00 €</bdi> …

Each product page then offers the days one by one and carries the prices in
a small script:

  <input type="radio" class="pewc-radio-form-field" value="27.04.2027 [Tracknight]">
  <input type="radio" class="pewc-radio-form-field" value="28.04.2027 [Trackday]">
  window.arPriceMatrix = {"tage":{"27.04.2027 [Tracknight]":{"Street":690,"Race":890}, …},
                          "early":{…},"until":"31.01.2027","stock":{…}};

One row per day. The days and prices come from the product page (one request
per event); if a product page has no day options the dates on the card are
used instead. The price given is the street-car price in force today (the
early-bird price while it runs); the race-car price is in the notes. A day
labelled "Tracknight" is filed as an evening session. Merchandise and gift
cards on the same page have no date and are skipped.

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
from ._months import month_number

SOURCE_SLUG = "apollo_racing"
ORGANISER = "Apollo Racing"
LISTING_URL = "https://apolloracing.eu/trackdays/"

CIRCUITS = [
    ("slovakia", "Slovakia Ring"), ("monza", "Monza"), ("muhr", "Muhr"),
    ("red bull", "Red Bull Ring"), ("spielberg", "Red Bull Ring"),
    ("hungaroring", "Hungaroring"), ("pannonia", "Pannonia-Ring"),
    ("salzburgring", "Salzburgring"), ("brno", "Brno"), ("brünn", "Brno"),
    ("mugello", "Mugello"), ("imola", "Imola"), ("misano", "Misano"),
]
PRODUCT_RE = re.compile(r"/product/([a-z0-9-]+)/?")
DAY_OPTION_RE = re.compile(r'value="((\d{2})\.(\d{2})\.(20\d\d))(?:\s*\[([^\]"]+)\])?"')
MATRIX_RE = re.compile(r"window\.arPriceMatrix\s*=\s*(\{.*?\});")
MONTH_YEAR_RE = re.compile(r"([^\W\d_]{3,10})\s+(20\d\d)")
DAY_NUM_RE = re.compile(r"(\d{1,2})\.")
AUSTRIAN = {"jänner": "januar", "feber": "februar"}


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _card_dates(text: str) -> list[date]:
    """'Dienstag, 27. & Mittwoch, 28. April 2027' -> [27 Apr, 28 Apr]."""
    m = MONTH_YEAR_RE.search(text)
    if not m:
        return []
    month = month_number(AUSTRIAN.get(m.group(1).lower(), m.group(1)))
    if not month:
        return []
    days = []
    for num in DAY_NUM_RE.findall(text[:m.start()]):
        try:
            days.append(date(int(m.group(2)), month, int(num)))
        except ValueError:
            pass
    return days


def _dmy(s: str) -> date | None:
    try:
        d, m, y = s.split(".")
        return date(int(y), int(m), int(d))
    except ValueError:
        return None


def _product_days(html: str) -> tuple[list[tuple[date, str, str]], dict]:
    """([(day, label, option key)], price matrix) from a product page."""
    days, seen = [], set()
    for m in DAY_OPTION_RE.finditer(html):
        try:
            d = date(int(m.group(4)), int(m.group(3)), int(m.group(2)))
        except ValueError:
            continue
        if d not in seen:
            seen.add(d)
            key = m.group(0)[len('value="'):-1]
            days.append((d, (m.group(5) or "").strip(), key))
    matrix: dict = {}
    mm = MATRIX_RE.search(html)
    if mm:
        try:
            matrix = json.loads(mm.group(1))
        except ValueError:
            matrix = {}
    return days, matrix


def _price(matrix: dict, key: str, today: date) -> tuple[str | None, list[str]]:
    """Street price in force today for one day option, and notes about it."""
    full = (matrix.get("tage") or {}).get(key) or {}
    early = (matrix.get("early") or {}).get(key) or {}
    until = _dmy(matrix.get("until") or "")
    use_early = bool(early) and until is not None and today <= until
    now = early if use_early else full
    cat = "Street" if "Street" in now else next(iter(now), None)
    if cat is None:
        return None, []
    notes = []
    if cat == "Street" and len(now) == 1:
        notes.append("road cars only")
    for other, amount in now.items():
        if other != cat:
            notes.append(f"{'street' if cat == 'Street' else cat.lower()} car price; {other.lower()} cars €{amount}")
    if use_early and full.get(cat):
        notes.append(f"early-bird price until {matrix['until']}, then €{full[cat]}")
    return f"€{now[cat]}", notes


async def fetch() -> list[RawEvent]:
    today = date.today()
    out: list[RawEvent] = []
    async with httpx.AsyncClient(headers={"User-Agent": UA}, follow_redirects=True, timeout=40.0) as c:
        r = await c.get(LISTING_URL)
        r.raise_for_status()
        tree = HTMLParser(r.text)
        cards = tree.css("article.bde-loop-item")
        if not cards:
            raise RuntimeError("no event cards on the Apollo Racing trackdays page")

        seen: set[str] = set()
        for card in cards:
            link = card.css_first("a[href*='/product/']")
            m = PRODUCT_RE.search(link.attributes.get("href") or "") if link is not None else None
            if not m or m.group(1) in seen:
                continue
            texts = [_text(t) for t in card.css(".bde-text")]
            when = next((t for t in texts if MONTH_YEAR_RE.search(t)), None)
            if not when:
                continue        # merchandise, gift cards
            seen.add(m.group(1))
            name = next((t for t in texts[texts.index(when) + 1:] if t and t.lower() != "ab"), m.group(1))
            low = (name + " " + when).lower()
            circuit = next((c_name for key, c_name in CIRCUITS if key in low), None)
            if not circuit or re.search(r"abgesagt|cancel", _text(card), re.I):
                continue
            card_days = _card_dates(when)
            if card_days and max(card_days) < today:
                continue
            url = link.attributes.get("href")

            await asyncio.sleep(0.5)
            pr = await c.get(url)
            days, matrix = _product_days(pr.text) if pr.status_code == 200 else ([], {})
            if not days:
                days = [(d, "", "") for d in card_days]
            total = len(days)
            for n, (d, label, key) in enumerate(sorted(days), 1):
                if d < today:
                    continue
                price, notes = _price(matrix, key, today)
                stock = (matrix.get("stock") or {}).get(key)
                if total > 1:
                    notes.insert(0, f"Day {n} of {total}")
                if total > 1 and price:
                    notes.append("price per day")
                night = "night" in label.lower()
                out.append(RawEvent(
                    source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
                    event_date=d, booking_url=url, title=label or name,
                    price_text=price, currency="EUR",
                    sold_out=bool(stock) and not any(stock.values()),
                    notes="; ".join(notes) or None, session="evening" if night else "day",
                    external_id=f"apollo-{m.group(1)}-{d.isoformat()}", region="EU",
                ))
    return out
