"""GEDLICH Racing — https://gedlich-racing.com/en/calendar-booking/

The calendar is drawn by a script, so the page has to be rendered. Until
autumn 2026 each date was a div.date-item with p.dates / p.event inside,
and this read those. The calendar was then replaced by a new plugin with
different markup, and the wait for ".date-item" simply timed out on a page
holding a whole season: the source logged clean runs with nothing found
for three months.

What the page renders now, one per date, grouped under a month heading:

  div.event
    a.event-booking[href]         -> the date's own page (booking)
      span.event-date             -> "10–11 JAN 2027", "31 JAN – 01 FEB 2027",
                                     "02 FEB 2027"
      span.event-place            -> "Portimão" (a nested "tbc" when unconfirmed)
      span.event-note             -> "GT/LMP · Open Pitlane"
      span.event-availability     -> "26 free slots ...", "fully booked"
    div.logos img[alt]            -> the product: "Race Test", "Endless
                                     Summer", "Nordschleifentraining",
                                     "Track days"

The same calendar also carries the race series GEDLICH promotes (GT Winter
Series, GT Summer Series, F4 Germany). Those are race meetings, not track
time anyone can book, and they link out to the series' own sites, so only
dates whose link stays on gedlich-racing.com are taken.

A run that finds the calendar but none of its dates fails, so the next
change of markup is an error rather than another silent season.
"""
from __future__ import annotations
import re
from datetime import date
from pathlib import Path
from typing import Optional
from selectolax.parser import Node
from ._base import RawEvent, get_html_js

SOURCE_SLUG = "gedlich"
ORGANISER = "GEDLICH Racing"
LISTING_URL = "https://gedlich-racing.com/en/calendar-booking/"
OWN_HOST = "gedlich-racing.com"
DEBUG_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "debug"

CARD_SEL = "div.event"
# "10–11 JAN 2027" | "31 JAN – 01 FEB 2027" | "02 FEB 2027"
DATE_RE = re.compile(
    r"(\d{1,2})(?:\s*([A-Za-zÄÖÜäöü]{3,9}))?"
    r"(?:\s*[–—-]\s*(\d{1,2})(?:\s*([A-Za-zÄÖÜäöü]{3,9}))?)?"
    r"\s*([A-Za-zÄÖÜäöü]{3,9})?\s+(20\d{2})")
MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "mär": 3, "mrz": 3, "apr": 4, "may": 5,
    "mai": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "okt": 10,
    "nov": 11, "dec": 12, "dez": 12,
}
SLOTS_RE = re.compile(r"(\d+)\s+free\s+slot", re.I)
SOLD_OUT_RE = re.compile(r"fully\s+booked|sold\s+out|ausgebucht", re.I)
# The year in the link, which has outlived the visible text before: Gedlich
# has refreshed a date's wording while leaving its page on the older year.
SLUG_YEAR_RE = re.compile(r"-(20\d{2})(?:-|/|$)")
# The product as its logo names it -> how the listing words it.
PRODUCT_NAMES = {"track days": "Track day"}
# Places this site files under another spelling.
PLACE_ALIASES = {"aragón": "Aragon Motorland", "aragon": "Aragon Motorland"}


def _text(node: Optional[Node]) -> str:
    return " ".join(node.text(separator=" ", strip=True).split()) if node else ""


def _month(word: Optional[str]) -> Optional[int]:
    return MONTHS.get((word or "").lower()[:3])


def _dates(text: str) -> tuple[Optional[date], Optional[date]]:
    """(first day, last day) of a calendar entry's date text."""
    m = DATE_RE.search(text)
    if not m:
        return None, None
    d1, mon1, d2, mon2, mon_tail, year_s = m.groups()
    year = int(year_s)
    # The month sits after the last day; a range across two months also
    # names the first one after the first day.
    end_month = _month(mon2) or _month(mon_tail) or _month(mon1)
    start_month = _month(mon1) or end_month
    if not start_month or not end_month:
        return None, None
    try:
        start = date(year - (1 if d2 and start_month > end_month else 0),
                     start_month, int(d1))
        end = date(year, end_month, int(d2)) if d2 else start
    except ValueError:
        return None, None
    return start, (end if end >= start else start)


async def fetch() -> list[RawEvent]:
    DEBUG_DIR.mkdir(parents=True, exist_ok=True)
    tree = await get_html_js(LISTING_URL, wait_selector="a.event-booking")
    (DEBUG_DIR / "gedlich.html").write_text(tree.html or "", encoding="utf-8", errors="ignore")
    cards = [c for c in tree.css(CARD_SEL) if c.css_first("a.event-booking")]
    out: list[RawEvent] = []
    seen: set[str] = set()
    for card in cards:
        ev = _parse(card)
        if ev and ev.external_id not in seen:
            seen.add(ev.external_id)
            out.append(ev)
    if cards and not out:
        raise RuntimeError(f"Gedlich: {len(cards)} calendar entries and none "
                           f"could be read — the markup has changed")
    if not cards and tree.css_first(".calendar, .gr-calendar") is None:
        raise RuntimeError("Gedlich: no calendar on the page — the markup "
                           "has changed or the page did not render")
    return out


def _parse(card: Node) -> Optional[RawEvent]:
    link = card.css_first("a.event-booking")
    href = (link.attributes.get("href") or "") if link else ""
    if OWN_HOST not in href:
        return None                      # a race series, booked elsewhere

    date_text = _text(card.css_first(".event-date"))
    start, end = _dates(date_text)
    if not start:
        return None
    slug_m = SLUG_YEAR_RE.search(href)
    if slug_m and int(slug_m.group(1)) != end.year:
        shift = int(slug_m.group(1)) - end.year
        try:
            start = start.replace(year=start.year + shift)
            end = end.replace(year=end.year + shift)
        except ValueError:
            return None
    if end < date.today():
        return None

    place_node = card.css_first(".event-place")
    unconfirmed = bool(place_node and place_node.css_first(".termin-tbc"))
    place = _text(place_node)
    place = re.sub(r"\s*tbc$", "", place, flags=re.I).strip()
    if not place:
        return None
    circuit_raw = PLACE_ALIASES.get(place.lower(), place)

    logo = card.css_first("div.logos img")
    product = (logo.attributes.get("alt") or "").strip() if logo else ""
    product = PRODUCT_NAMES.get(product.lower(), product)
    # "Nordschleifentraining" already says where it is.
    title = product if product and place.lower().split()[-1] in product.lower() \
        else " ".join(p for p in (product, place) if p)

    avail = _text(card.css_first(".event-availability"))
    sold_out = bool(SOLD_OUT_RE.search(avail))
    sm = SLOTS_RE.search(avail)
    spaces_left = int(sm.group(1)) if sm else None

    parts = [_text(card.css_first(".event-note"))]
    if end > start:
        parts.append(f"{(end - start).days + 1} days: {date_text}")
    if unconfirmed:
        parts.append("circuit to be confirmed")
    notes = " / ".join(p for p in parts if p) or None

    sku = href.rstrip("/").rsplit("/", 1)[-1]
    return RawEvent(
        source=SOURCE_SLUG, organiser=ORGANISER,
        circuit_raw=circuit_raw, event_date=start, booking_url=href,
        title=title or place, currency="EUR", region="EU",
        sold_out=sold_out, spaces_left=0 if sold_out else spaces_left,
        stock_status="Sold Out" if sold_out else None,
        notes=notes,
        session="day", external_id=sku,
        end_date=end if end > start else None,
    )
