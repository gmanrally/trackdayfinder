"""RSZ Autosport — https://www.rsz.nl/kalender/

Rensportschool Zandvoort. One calendar page lists every dated product as a
card (`a.rsz-ec`): a category label, a title that ends in the date
("Vrij Rijden 06-03-2027"), the country and circuit, and a few lines of detail.

Kept: the days a driver can turn up and drive.
  Vrij Rijden      free driving, sold by the session
  Open Pitlane     open pit lane day
  Trainingsdagen   test day for licence holders in race cars
  Driften          free drifting
Left out: the racing courses, the licence upgrade days and the ice-driving
trip to Sweden, which are tuition and travel, not track days.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html

SOURCE_SLUG = "rsz"
ORGANISER = "RSZ Autosport"
LISTING_URL = "https://www.rsz.nl/kalender/"

# category label (lower case) -> title shown to the visitor
KEEP = {
    "vrij rijden": "Vrij Rijden (free driving, by the session)",
    "open pitlane": "Open Pitlane",
    "trainingsdagen": "Trainingsdag (licence holders, race cars only)",
    "driften": "Vrij Driften (free drifting)",
}
CIRCUITS = {
    "zandvoort": "Zandvoort",
    "assen": "TT Circuit Assen",
    "meppen": "Meppen Racepark",
    "lelystad": "RDW Lelystad",
}
TITLE_DATE_RE = re.compile(r"(\d{2})-(\d{2})-(20\d\d)")
SESSION_PRICE_RE = re.compile(r"Vanaf\s*€\s*([\d.,]+)\s*per sessie", re.I)
HOURS_RE = re.compile(r"(\d{2}:\d{2})\s*-\s*(\d{2}:\d{2})")


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    cards = tree.css("a.rsz-ec")
    if not cards:
        raise RuntimeError("no calendar cards on the RSZ kalender page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for a in cards:
        category = _text(a.css_first(".rsz-ec-cat")).lower()
        if category not in KEEP:
            continue
        href = (a.attributes.get("href") or "").split("?")[0]
        title = _text(a.css_first(".rsz-ec-title"))
        m = TITLE_DATE_RE.search(title) or TITLE_DATE_RE.search(href)
        if not m or not href or href in seen:
            continue
        try:
            d = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            continue
        if d < today:
            continue
        place = _text(a.css_first(".rsz-ec-loc")).lower()
        circuit = next((name for key, name in CIRCUITS.items() if key in place or key in href), None)
        if not circuit:
            continue        # a venue we cannot name is not worth a guess
        seen.add(href)

        body = _text(a.css_first(".rsz-ec-body"))
        notes = []
        hm = HOURS_RE.search(body)
        if hm:
            notes.append(f"{hm.group(1)} to {hm.group(2)}")
        pm = SESSION_PRICE_RE.search(body)
        if pm:
            # Sold by the session, so it goes in the notes: as a day price it
            # would rank a €27 session beside whole days costing ten times that.
            notes.append(f"from €{pm.group(1)} per session")
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
            event_date=d, booking_url=href, title=KEEP[category],
            currency="EUR", notes="; ".join(notes) or None, session="day",
            external_id=href.rstrip("/").rsplit("/", 1)[-1], region="EU",
        ))
    return out
