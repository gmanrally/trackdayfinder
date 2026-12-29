"""Circuit de Spa-Francorchamps — https://www.spa-francorchamps.be/en/public-driving-experience

The circuit's own "Public Driving Experience": a few days a year on which
anyone may drive their own road car on the Grand Prix track, sold by the
25-minute run (one run, a double run, or a pack of four). One page holds the
dates, the rules and the prices:

  <h2>The dates for 2027</h2>
  <table class="table table-custom …">
    <thead><tr><th><h5>Dates</h5></th><th></th></tr></thead>
    <tbody><tr><td>Monday 29 March 2027</td><td></td></tr> …

  <div class="budget-offers__card">
    <p class="budget-offers__title">4 RUNS</p>
    <p class="budget-offers__duration">(4 × 25')</p>
    <p class="budget-offers__price">€399</p>

The second cell of a date row is empty today; if the circuit writes a status
there ("Sold out", "Complet"), the day is marked sold out.

The price is per run, not per day, so it goes in the notes and not in
price_text.

Kept: the rows of the dates table. Left out: the taxi laps (Alpine, Audi
R8), the schooling and car hire, and the race calendar, which are other
pages and are not read.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import find_date

SOURCE_SLUG = "spa_francorchamps"
ORGANISER = "Circuit de Spa Francorchamps"
LISTING_URL = "https://www.spa-francorchamps.be/en/public-driving-experience"
CIRCUIT = "Spa-Francorchamps"

NOISE_RE = re.compile(r"more than\s*(\d{2,3})\s*dB", re.I)
FULL_RE = re.compile(r"sold\s*out|\bfull\b|fully booked|complet|volzet|uitverkocht|ausgebucht", re.I)
CANCELLED_RE = re.compile(r"cancel|annul|geannuleerd|abgesagt", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    table = next((t for t in tree.css("table")
                  if "dates" in _text(t.css_first("thead")).lower()), None)
    if table is None:
        raise RuntimeError("no dates table on the Spa-Francorchamps Public Driving Experience page")

    # "1 RUN (25') €140", "4 RUNS (4 × 25') €399"
    offers = []
    for card in tree.css(".budget-offers__card"):
        name = _text(card.css_first(".budget-offers__title")).lower()
        price = _text(card.css_first(".budget-offers__price"))
        if "run" in name and price.startswith("€"):
            offers.append(f"{name} {price}")
    nm = NOISE_RE.search(_text(tree.body))
    shop = next((a.attributes.get("href") for a in tree.css('a[href*="tickets"]')
                 if "public-driving" in (a.attributes.get("href") or "")), None)

    notes = "Own road car, sold by the 25-minute run"
    if offers:
        notes += ": " + ", ".join(offers)
    notes += "; no slicks, race cars or SUVs"

    today = date.today()
    out: list[RawEvent] = []
    seen: set[date] = set()
    for row in table.css("tbody tr"):
        cells = row.css("td")
        if not cells:
            continue
        d = find_date(_text(cells[0]))
        status = " ".join(_text(c) for c in cells[1:]) + " " + _text(cells[0])
        if not d or d < today or d in seen or CANCELLED_RE.search(status):
            continue
        seen.add(d)
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
            event_date=d, booking_url=shop or LISTING_URL,
            title="Public Driving Experience", currency="EUR",
            noise_text=f"{nm.group(1)} dB" if nm else None,
            sold_out=bool(FULL_RE.search(status)),
            notes=notes, session="day",
            external_id=f"spa-pde-{d.isoformat()}", region="EU",
        ))
    return out
