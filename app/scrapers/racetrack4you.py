"""RaceTrack4You — https://www.racetrack4you.de/en/events

German club (it calls its days "club events") that hires circuits in Germany,
Belgium and eastern France for track days with your own road-legal car. The
"Who can participate?" page sets no membership condition: a driving licence
and a registered car ("as a rule, you drive your own vehicle").

The events page lists the open events as cards, then the past years:

  <div class="club-event-card clickable-card">
    <img src="…/tracks/Anneau.svg" alt="Anneau du Rhin">
    <h4>Anneau du Rhin Track Day</h4>
    <div class="event-date"> 09. July 2027 </div>
    <span class="price-badge">590,00 €</span>
    <a href="https://www.racetrack4you.de/en/events/91" class="event-booking-button">

Kept: cards whose title says "Track Day" and whose date is a single day.
Dropped: the club meeting at the Oldtimer Grand Prix (a parking and
hospitality ticket, a date range), anything titled "Fahrertraining" (driver
training), and the past events, which have no price and say "Already over".
A card that says sold out ("Sold out" / "Ausgebucht" / "Fully booked") is
marked so.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import find_date

SOURCE_SLUG = "racetrack4you"
ORGANISER = "Racetrack 4 You"
EVENTS_URL = "https://www.racetrack4you.de/en/events"

CIRCUITS = [
    ("anneau", "Anneau du Rhin"), ("bilster", "Bilster Berg"), ("mettet", "Mettet"),
    ("chenevi", "Chenevières"), ("dijon", "Dijon-Prenois"), ("hockenheim", "Hockenheim"),
    ("oschersleben", "Oschersleben"), ("sachsenring", "Sachsenring"),
    ("spa", "Spa-Francorchamps"), ("zolder", "Zolder"), ("grobnik", "Grobnik"),
    ("rijeka", "Grobnik"), ("nordschleife", "Nürburgring (Nordschleife)"),
    ("nürburgring", "Nürburgring (Grand Prix)"), ("nuerburgring", "Nürburgring (Grand Prix)"),
]
ID_RE = re.compile(r"/events/(\d+)")
PRICE_RE = re.compile(r"(\d{1,2}\.)?(\d{2,3})(?:,\d{2})?\s*€")
FULL_RE = re.compile(r"sold\s*out|ausgebucht|fully\s+booked|complet\b", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    tree = await get_html(EVENTS_URL, timeout=40.0)
    cards = tree.css("div.club-event-card")
    if not cards:
        raise RuntimeError("no event cards on the RaceTrack4You events page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for card in cards:
        title = _text(card.css_first("h4"))
        low = title.lower()
        if "track day" not in low and "trackday" not in low:
            continue
        when = _text(card.css_first(".event-date"))
        if " - " in when:                       # a date range: not a single track day
            continue
        d = find_date(when)
        if not d or d < today:
            continue
        link = card.css_first("a[href*='/events/']")
        href = (link.attributes.get("href") or "") if link is not None else ""
        m = ID_RE.search(href) or ID_RE.search(card.attributes.get("onclick") or "")
        if not m:
            continue
        ext = f"rt4y-{m.group(1)}"
        if ext in seen:
            continue
        seen.add(ext)
        img = card.css_first("img")
        track = (img.attributes.get("alt") or "") if img is not None else ""
        name = (track + " " + title).lower()
        circuit = next((c for key, c in CIRCUITS if key in name), None) or track
        if not circuit:
            continue
        pm = PRICE_RE.search(_text(card.css_first(".price-badge")))
        price = f"€{(pm.group(1) or '').rstrip('.')}{pm.group(2)}" if pm else None
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
            event_date=d, booking_url=href or EVENTS_URL, title="Track Day",
            price_text=price, currency="EUR",
            sold_out=bool(FULL_RE.search(_text(card))),
            session="day", external_id=ext, region="EU",
        ))
    return out
