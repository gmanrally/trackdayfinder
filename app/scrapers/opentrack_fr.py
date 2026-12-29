"""OpenTrack (France) — https://www.opentrack.fr/

French organiser of own-car "roulage libre" on the Circuit Jean-Pierre
Beltoise at Trappes, near Paris. Not the UK firm opentrack.co.uk, which has
its own scraper (opentrack.py).

The season is one hand-made page, /dates-roulage/. Each date is a card: a
heading "Lundi de Pâques / 29 mars / 2027" beside two short texts ("Journée
roulage – Track Day" or "Soirée roulage") and a list giving the hours
("Matin ou Après-midi", "De 17h30 à 21h (soirée)") and the place. The evening
dates are shown a second time under "Dates roulage en soirée", so cards are
joined on the date.

Kept: every dated card (all are own-car sessions at Trappes). The coaching in
the organiser's Porsche, the "baptême" and the private hire on the offers
page have no dates and are not read.

Price: the track is sold by the half day ("Location de piste", on the offers
page /roulage-particulier/), so the price goes in the notes, not as a price
for the day. Booking is by the contact form; no stock is shown. A card whose
title says "complet" marks the date full only when every card for that date
says so (in December 2026 the two cards for one evening disagreed).

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import find_date

SOURCE_SLUG = "opentrack_fr"
ORGANISER = "OpenTrack"
CIRCUIT = "Trappes"
DATES_URL = "https://www.opentrack.fr/dates-roulage/"
OFFERS_URL = "https://www.opentrack.fr/roulage-particulier/"

PRICE_RE = re.compile(r"(\d{2,4})\s*€")


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _section(node):
    while node is not None and node.tag != "section":
        node = node.parent
    return node


async def _half_day_price() -> str | None:
    """'€195' from the "Location de piste" line of the offers page, or None."""
    try:
        tree = await get_html(OFFERS_URL, timeout=40.0)
    except Exception:
        return None
    for item in tree.css("li.elementor-price-list-item"):
        if "location de piste" not in _text(item.css_first(".elementor-price-list-title")).lower():
            continue
        price = item.css_first(".elementor-price-list-price")
        if price is None:
            continue
        for old in price.css("del"):
            old.decompose()
        m = PRICE_RE.search(_text(price))
        if m:
            return f"€{m.group(1)}"
    return None


async def fetch() -> list[RawEvent]:
    tree = await get_html(DATES_URL, timeout=40.0)
    today = date.today()
    cards: dict[date, list[tuple[str, str]]] = {}
    for heading in tree.css("h3.elementor-heading-title"):
        d = find_date(_text(heading))
        section = _section(heading)
        if not d or section is None:
            continue
        texts = [_text(n) for n in section.css("div.elementor-widget-text-editor")]
        hours = [_text(n) for n in section.css(".elementor-icon-list-text")]
        title = texts[0] if texts else ""
        when = next((h for h in hours if "circuit" not in h.lower()), "")
        cards.setdefault(d, []).append((title, when))

    if not cards:
        raise RuntimeError("no dated cards on the OpenTrack dates page")

    future = sorted(d for d in cards if d >= today)
    price = await _half_day_price() if future else None

    out: list[RawEvent] = []
    for d in future:
        title, when = cards[d][0]
        low = (title + " " + when).lower()
        full = all("complet" in t.lower() for t, _ in cards[d])
        if "soir" in low:
            session = "evening"
        elif "matin ou" in low:
            session = "am_pm"
        else:
            session = "day"
        notes = [when] if when else []
        if price:
            notes.append(f"{price} per half-day session")
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
            event_date=d, booking_url=DATES_URL,
            title="Soirée roulage" if title.lower().startswith("soir") else "Journée roulage, Track Day",
            currency="EUR", session=session, sold_out=full,
            notes="; ".join(notes) or None,
            external_id=f"opentrackfr-{d.isoformat()}", region="EU",
        ))
    return out
