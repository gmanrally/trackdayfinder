"""Dérive Pilotage — https://derive-pilotage.fr/trackdays/

Driving school at the Circuit du Bourbonnais (Montbeugny, near Moulins) that
also runs track days in your own car. Each kind of track day has its own page
with a heading "Les prochains Trackdays … :" and, under it, a listing grid
with one dated item per day:

  <h3>Les prochains Trackdays VIP :</h3>
  <div class="jet-listing-grid__item" data-post-id="18-0"> …
     <div class="jet-listing-dynamic-field__content">27 février 2027</div>

or the grid's "Aucune date disponible pour le moment..." when there is none.

  /trackdays/trackdays-glisse-vip/                         drift day on the watered track, 15 cars
  /trackdays/trackday-grip/trackdays-grip-bourbonnais/     grip day, open pit lane, 15 cars
  /trackdays/trackday-grip/trackdays-grip-magny-cours-f1/  grip day at Magny-Cours GP

Kept: those three pages, all own-car days. Not read: /calendrier/, whose
booking calendar (some 320 entries) is the "stages" and "baptêmes" in the
school's cars. The "Drift Classic" page in the menu redirects to the VIP page.

The pages only give a "from" price ("A partir de 250€") without saying what
it buys, so it goes in the notes.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import asyncio
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import find_date

SOURCE_SLUG = "derive_pilotage"
ORGANISER = "Dérive Pilotage"
BASE_URL = "https://derive-pilotage.fr"
# (path, id part, title, circuit, word the page headings must contain, note)
PAGES = [
    ("/trackdays/trackdays-glisse-vip/", "drift-vip", "Trackday Drift VIP", "Bourbonnais",
     "bourbonnais", "Own car on a watered track, 15 cars, open pit lane"),
    ("/trackdays/trackday-grip/trackdays-grip-bourbonnais/", "grip-bourbonnais", "Trackday Grip VIP",
     "Bourbonnais", "bourbonnais", "Own car, 15 cars, open pit lane"),
    ("/trackdays/trackday-grip/trackdays-grip-magny-cours-f1/", "grip-magny-cours", "Trackday Grip Classic",
     "Magny-Cours", "magny-cours", "Own car, open pit lane"),
]
FROM_PRICE_RE = re.compile(r"Réservez\s+votre.{0,200}?A\s+partir\s+de\s*(\d+)\s*€", re.I | re.S)
ONLY_DATE_RE = re.compile(r"^\d{1,2}(?:er)?\s+[^\W\d_]{3,10}\.?\s+20\d\d$")


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    structure = False
    for n, (path, kind, title, circuit, key, note) in enumerate(PAGES):
        if n:
            await asyncio.sleep(0.5)
        url = BASE_URL + path
        tree = await get_html(url, timeout=40.0)
        headings = " | ".join(_text(h) for h in tree.css("h1, h2, h3")).lower()
        if "prochains trackdays" not in headings:
            continue
        structure = True
        if key not in headings:
            continue        # the page no longer names the circuit we expect
        pm = FROM_PRICE_RE.search(_text(tree.body))
        for item in tree.css(".jet-listing-grid__item .jet-listing-dynamic-field__content"):
            text = _text(item)
            d = find_date(text) if ONLY_DATE_RE.match(text) else None
            ext = f"derive-{kind}-{d.isoformat()}" if d else ""
            if not d or d < today or ext in seen:
                continue
            seen.add(ext)
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
                event_date=d, booking_url=url, title=title, currency="EUR",
                notes=note + (f"; from €{pm.group(1)}" if pm else ""),
                session="day", external_id=ext, region="EU",
            ))
    if not structure:
        raise RuntimeError("no 'prochains Trackdays' list on the Dérive Pilotage track day pages")
    return out
