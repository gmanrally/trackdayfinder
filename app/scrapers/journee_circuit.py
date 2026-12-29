"""Journée Circuit — https://www.journeecircuit.fr/calendrier.php

French track day organiser: open days ("roulage libre", your own car) at
Clastres, the Bugatti circuit at Le Mans, Dijon-Prenois, Magny-Cours GP and
Paul Ricard, sold by the day, the morning or the afternoon.

The calendar page is drawn by script, but the same page carries one
schema.org Event block per day, whatever language the visitor is shown:

  <script type="application/ld+json">{"@type":"Event",
     "name":"Roulage libre Clastres – 23 janvier 2027",
     "startDate":"2027-01-23T09:00:00+01:00",
     "eventStatus":"https://schema.org/EventScheduled",
     "location":{"name":"Clastres", …},
     "url":"https://www.journeecircuit.fr/journee-circuit-clastres-23-janvier-2027",
     "offers":[{"name":"Journée complète","price":"150.00","availability":"…/InStock"},
               {"name":"Matin","price":"89.00", …},{"name":"Après-midi","price":"99.00", …}]}

Kept: events named "Roulage libre …". The "Journée complète" offer is the
day price; morning and afternoon prices go in the notes.
Kept since the owner's ruling of 29 December 2026 that courses in your own car
are listed: "Stage de perfectionnement niveau N …", a one-day course "avec
votre voiture" (classroom, workshops on track, an instructor on board, sold
per trainee).
Dropped: anything else, and anything cancelled or postponed.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import json
import re
from datetime import date
from ._base import RawEvent, get_html

SOURCE_SLUG = "journee_circuit"
ORGANISER = "Journée Circuit.fr"
LISTING_URL = "https://www.journeecircuit.fr/calendrier.php"

CIRCUITS = [
    ("clastres", "Clastres"), ("bugatti", "Le Mans (Bugatti)"), ("le mans", "Le Mans (Bugatti)"),
    ("dijon", "Dijon-Prenois"), ("magny", "Magny-Cours"), ("ricard", "Paul Ricard"),
    ("castellet", "Paul Ricard"), ("spa", "Spa-Francorchamps"), ("zolder", "Zolder"),
    ("mettet", "Mettet"), ("folembray", "Folembray"), ("croix", "Croix-en-Ternois"),
    ("vigeant", "Val de Vienne / Le Vigeant"), ("val de vienne", "Val de Vienne / Le Vigeant"),
    ("ledenon", "Lédenon"), ("lédenon", "Lédenon"), ("nogaro", "Nogaro"), ("albi", "Albi"),
    ("charade", "Charade"), ("chambley", "Chambley"), ("abbeville", "Abbeville"),
]
GONE = ("SoldOut", "OutOfStock", "Discontinued")
COURSE_LEVEL_RE = re.compile(r"niveau\s+(\d)", re.I)


def _euros(value) -> int | None:
    try:
        return int(float(str(value).replace(",", ".")))
    except (TypeError, ValueError):
        return None


def _events(tree) -> list[dict]:
    out = []
    for script in tree.css('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.text())
        except ValueError:
            continue
        for item in data if isinstance(data, list) else [data]:
            if isinstance(item, dict) and item.get("@type") == "Event":
                out.append(item)
    return out


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    events = _events(tree)
    if not events:
        raise RuntimeError("no event blocks in the Journée Circuit calendar page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for ev in events:
        name = " ".join((ev.get("name") or "").split())
        status = (ev.get("eventStatus") or "").rsplit("/", 1)[-1]
        low = name.lower()
        is_course = low.startswith("stage de perfectionnement")
        if not (low.startswith("roulage libre") or is_course) or status not in ("", "EventScheduled", "EventRescheduled"):
            continue
        try:
            d = date.fromisoformat((ev.get("startDate") or "")[:10])
        except ValueError:
            continue
        url = ev.get("url") or LISTING_URL
        slug = url.rstrip("/").rsplit("/", 1)[-1]
        place = ((ev.get("location") or {}).get("name") or "") if isinstance(ev.get("location"), dict) else ""
        circuit = next((c for key, c in CIRCUITS if key in place.lower()), None) or place
        if d < today or not circuit or not slug or slug in seen:
            continue
        seen.add(slug)

        offers = ev.get("offers") or []
        if isinstance(offers, dict):
            offers = [offers]
        day = morning = afternoon = None
        open_offers = 0
        for offer in offers:
            if (offer.get("priceCurrency") or "EUR") != "EUR":
                continue
            label = (offer.get("name") or "").lower()
            amount = _euros(offer.get("price"))
            if (offer.get("availability") or "").rsplit("/", 1)[-1] not in GONE:
                open_offers += 1
            if "journ" in label:
                day = amount
            elif "matin" in label:
                morning = amount
            elif "midi" in label:
                afternoon = amount
        parts = []
        if morning:
            parts.append(f"morning €{morning}")
        if afternoon:
            parts.append(f"afternoon €{afternoon}")
        notes = ("Also sold by the half day: " + ", ".join(parts)) if parts else None
        title = "Roulage libre"
        if is_course:
            level = COURSE_LEVEL_RE.search(name)
            title = "Stage de perfectionnement" + (f" niveau {level.group(1)}" if level else "") + " (driving course)"
            notes = "Course, own car: classroom, exercises on track, instructor on board"
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
            event_date=d, booking_url=url, title=title,
            price_text=f"€{day}" if day else None, currency="EUR",
            sold_out=bool(offers) and open_offers == 0,
            notes=notes, session="day",
            external_id=f"jc-{slug}", region="EU",
        ))
    return out
