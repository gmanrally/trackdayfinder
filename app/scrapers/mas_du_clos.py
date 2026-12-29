"""Circuit du Mas du Clos — https://www.masduclos.com/track-day

The circuit near Aubusson runs its own car days ("roulage auto"). The page is
a Wix page with one card per day under "Nos prochains roulages auto": a line
such as "DIMANCHE 21 MARS", "SAISON 2027" and an S'INSCRIRE link to that day's
product in the circuit's shop:

  https://www.masduclos.com/boutique/Dimanche-21-mars-2027-p882588962

The visible line has no year, so the day is read from the link, which carries
the weekday, the full date and the shop's product number. A link whose weekday
does not fall on its date is skipped rather than trusted.

Kept: every day that links to a dated shop product. Dropped: the cards that
link elsewhere, which are themed events and not open days (the "French
Trackdays" weekend, for French cars only, sold through billetweb). Bike days
are on a separate page, /roulagemoto, which is not read.

The shop itself is drawn by script, so there are no prices here.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from urllib.parse import unquote
from ._base import RawEvent, get_html
from ._months import make_date

SOURCE_SLUG = "mas_du_clos"
ORGANISER = "Circuit du Mas-du-Clos"
CIRCUIT = "Mas du Clos"
LISTING_URL = "https://www.masduclos.com/track-day"

# /boutique/Dimanche-21-mars-2027-p882588962
PRODUCT_RE = re.compile(r"/boutique/([^\W\d_]+)-(\d{1,2})(?:er)?-([^\W\d_]+)-(20\d\d)-p(\d+)", re.I)
WEEKDAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    links = [unquote(a.attributes.get("href") or "") for a in tree.css("a[href]")]
    if not any("/boutique/" in href for href in links):
        text = tree.body.text(separator=" ").lower() if tree.body else ""
        if "roulage" not in text:
            raise RuntimeError("no car day list on the Mas du Clos track day page")
        return []

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for href in links:
        m = PRODUCT_RE.search(href)
        if not m or m.group(5) in seen:
            continue
        d = make_date(m.group(2), m.group(3), m.group(4))
        if not d or d < today or WEEKDAYS[d.weekday()] != m.group(1).lower():
            continue
        seen.add(m.group(5))
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
            event_date=d, booking_url=href, title="Roulage auto",
            currency="EUR", session="day",
            external_id=f"masduclos-{m.group(5)}", region="EU",
        ))
    return out
