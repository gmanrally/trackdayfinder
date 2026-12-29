"""Circuits LFG, La Ferté Gaucher — https://www.circuitslfg.fr/planning/

The planning page is a set of columns. Each is a heading that links to the
product, followed by a paragraph with one date per line:

  <h3><a href="…/produit/roulage-auto-avec-vehicule-personnel/">Trackdays auto</a></h3>
  <p>Samedi 13 Février 2027 <br>Dimanche 21 mars 2027 <br>…</p>

Two columns are days in the driver's own car:

  Trackdays auto   open car track day
  Coaching auto    coached day in your own car

The others (bike days, driving courses in the circuit's cars, passenger
laps, drift courses) are left out.

The page lists dates only. Prices vary by day and sit behind the booking
form on the product page, so none are read.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
from datetime import date
from ._base import RawEvent, get_html
from ._months import find_date

SOURCE_SLUG = "circuits_lfg"
ORGANISER = "Circuits LFG"
CIRCUIT = "La Ferté Gaucher"
LISTING_URL = "https://www.circuitslfg.fr/planning/"

# heading text (lower case) -> (title, key for the id)
COLUMNS = {
    "trackdays auto": ("Trackday auto (own car)", "trackday"),
    "coaching auto": ("Coaching auto (coached day, own car)", "coaching"),
}


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    headings = tree.css("h3.wp-block-heading")
    if not headings:
        raise RuntimeError("no planning columns on the Circuits LFG planning page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[tuple[str, date]] = set()
    matched = 0
    for h in headings:
        name = " ".join((h.text() or "").split()).lower()
        if name not in COLUMNS:
            continue
        matched += 1
        title, key = COLUMNS[name]
        link = h.css_first("a[href]")
        url = (link.attributes.get("href") if link else None) or LISTING_URL
        para = h.next
        while para is not None and para.tag != "p":
            para = para.next
        if para is None:
            continue
        for line in (para.text(separator="\n") or "").split("\n"):
            d = find_date(line)
            if not d or d < today or (key, d) in seen:
                continue
            seen.add((key, d))
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
                event_date=d, booking_url=url, title=title, currency="EUR",
                session="day", external_id=f"{key}-{d.isoformat()}", region="EU",
            ))
    if not matched:
        raise RuntimeError("the Circuits LFG planning page no longer has a 'Trackdays auto' column")
    return out
