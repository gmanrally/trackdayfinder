"""Racepool99 — https://www.racepool99.de/termine/

Dresden firm that hires circuits for supercar drives and Renntaxi rides,
and lets people drive their own car on the same days ("Freies Fahren mit dem
eigenen PKW": a briefing, one led session, then open pit lane). The dates
page has one box per circuit:

  <div class="box-text-inner">
    <h2>Lausitzring 2027</h2>
    <p>01.|02. Mai 2027 Sa/So</p> <p>17.|18. Juli 2027 Sa/So</p> …
    <strong>Zusätzlich ist Freies Fahren mit dem eigenen PKW ab 549 € möglich.
            Termine und Preise siehe „Freies Fahren“ (ab Paket 3)</strong>

Kept: the dates of a circuit box that carries the own-car sentence, one row
per day ("01.|02. Mai" is two days). The price is the "ab … €" figure of
that sentence; which package it starts at is in the notes.

Left out: the Sachsenring box (its sentence says own-car driving is booked
only through the Sachsenring itself, so those are not Racepool99's to sell),
and the boxes further down the page for the Young Driver Experience, the
Mini touring car academy and the superbike taxi, which are supplied cars and
passenger rides.

The own-car product itself (/rennstrecke-fahren/freies-fahren/) carries no
dates, only the four packages, so it is used as the booking link.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import make_date

SOURCE_SLUG = "racepool99"
ORGANISER = "Racepool99"
LISTING_URL = "https://www.racepool99.de/termine/"
BOOKING_URL = "https://www.racepool99.de/rennstrecke-fahren/freies-fahren/"

CIRCUITS = [
    ("lausitz", "Lausitzring", "lausitzring"),
    ("spreewald", "Spreewaldring", "spreewaldring"),
    ("dölln", "Groß Dölln", "gross-doelln"),
    ("doelln", "Groß Dölln", "gross-doelln"),
    ("oschersleben", "Oschersleben", "oschersleben"),
    ("bilster", "Bilster Berg", "bilster-berg"),
    ("sachsenring", "Sachsenring", "sachsenring"),
]
HEADING_RE = re.compile(r"^(.+?)\s+20\d\d$")
# "01.|02. Mai 2027 Sa/So", "03. April 2027 Sa"
DATE_RE = re.compile(r"(\d{1,2})\.\s*(?:\|\s*(\d{1,2})\.)?\s*([^\W\d_]{3,10})\.?\s+(20\d\d)")
OWN_CAR_RE = re.compile(r"freies fahren mit dem eigenen pkw", re.I)
ELSEWHERE_RE = re.compile(r"nur über|nur ueber|direkt", re.I)
PRICE_RE = re.compile(r"ab\s*(\d[\d.]*)\s*€")
PACKAGE_RE = re.compile(r"ab Paket\s*(\d)", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    boxes = 0
    for box in tree.css("div.box-text-inner"):
        hm = HEADING_RE.match(_text(box.css_first("h2")))
        if not hm:
            continue
        boxes += 1
        place = hm.group(1).lower()
        found = next(((name, slug) for key, name, slug in CIRCUITS if key in place), None)
        if not found:
            continue        # the supplied-car products, or a venue we cannot name
        circuit, slug = found
        own_car = next((t for t in (_text(n) for n in box.css("p, strong"))
                        if OWN_CAR_RE.search(t)), None)
        if not own_car or ELSEWHERE_RE.search(own_car):
            continue
        pm, km = PRICE_RE.search(own_car), PACKAGE_RE.search(own_car)
        price = pm.group(1).replace(".", "") if pm else None
        for p in box.css("p"):
            m = DATE_RE.search(_text(p))
            if not m:
                continue
            days = [make_date(day, m.group(3), m.group(4)) for day in (m.group(1), m.group(2)) if day]
            days = [d for d in days if d]
            for n, d in enumerate(days, start=1):
                ext = f"rp99-{slug}-{d.isoformat()}"
                if d < today or ext in seen:
                    continue
                seen.add(ext)
                notes = ["own road car, briefing and one led session, then open pit lane"]
                if price:
                    notes.append("from price" + (f", package {km.group(1)} upward" if km else ""))
                if len(days) > 1:
                    notes.append(f"Day {n} of {len(days)}")
                out.append(RawEvent(
                    source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
                    event_date=d, booking_url=BOOKING_URL,
                    title="Freies Fahren (own car)",
                    price_text=f"€{price}" if price else None, currency="EUR",
                    notes="; ".join(notes), session="day",
                    external_id=ext, region="EU",
                ))
    if not boxes:
        raise RuntimeError("no circuit boxes with dates on the Racepool99 Termine page")
    return out
