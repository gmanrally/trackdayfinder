"""Driver One (Dr1ver) — https://www.dr1ver.fr/evenements/

French outfit based at Magny-Cours. The dates page lists three products and
carries every dated one as a schema.org Event in its JSON-LD block:

  {"@type": "Event", "name": "Track Day Driver One x W-Autosport à Magny-Cours",
   "startDate": "2027-04-29T09:00:00+02:00",
   "location": {"name": "Circuit de Nevers Magny-Cours", …},
   "offers": {"url": "https://www.dr1ver.fr/evenements/2027-04-29-track-day-…/",
              "lowPrice": 129, "availability": "https://schema.org/InStock"}}

Kept: "Track Day …" only. That is the open pit lane day in your own car
(495 € the day when this was written). The lowPrice in the feed is the
cheapest add-on (a passenger ride), so the day price is read from the event's
own page: one extra request per track day, a handful a year.

Dropped: "Track Experience …", a drive in one of their race cars or GTs with
an instructor (supplied car).

Kept since the owner's ruling of 29 December 2026 that courses in your own
car are listed (KEEP_TRAINING): "Training Experience", a car control course in
your own car (emergency braking, avoidance, slides) on a watered private
airfield near Reims. It is a course of exercises, not lapping, and the site
does not name the airfield; Europa Trackdays listed these days under
Juvincourt, and so do we.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import asyncio
import json
import re
from datetime import date
import httpx
from ._base import RawEvent, UA

SOURCE_SLUG = "dr1ver"
ORGANISER = "Dr1ver"
BASE_URL = "https://www.dr1ver.fr"
LISTING_URL = BASE_URL + "/evenements/"

KEEP_TRAINING = True        # see the docstring: a course in your own car
MAX_DETAIL_PAGES = 8

LD_RE = re.compile(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', re.S | re.I)
DAY_PRICE_RE = re.compile(r"(\d[\d\s\u00a0\u202f]*)\s*€\s*la\s+journée", re.I)
# (key looked for in the place name or the event address, circuit name)
CIRCUITS = [
    ("magny", "Magny-Cours"), ("bugatti", "Le Mans (Bugatti)"), ("le mans", "Le Mans (Bugatti)"),
    ("ricard", "Paul Ricard"), ("castellet", "Paul Ricard"), ("folembray", "Folembray"),
    ("reims", "Juvincourt"),
]


def _events(node, found: list[dict]) -> None:
    if isinstance(node, dict):
        kind = node.get("@type")
        if kind == "Event" or (isinstance(kind, list) and "Event" in kind):
            found.append(node)
        for value in node.values():
            _events(value, found)
    elif isinstance(node, list):
        for value in node:
            _events(value, found)


def _circuit(event: dict) -> str | None:
    place = event.get("location") or {}
    if not isinstance(place, dict):
        return None
    label = f"{place.get('name') or ''} {event.get('@id') or ''}".lower()
    return next((name for key, name in CIRCUITS if key in label), None)


async def fetch() -> list[RawEvent]:
    today = date.today()
    async with httpx.AsyncClient(headers={"User-Agent": UA}, timeout=40.0,
                                 follow_redirects=True) as client:
        resp = await client.get(LISTING_URL)
        resp.raise_for_status()
        found: list[dict] = []
        for block in LD_RE.findall(resp.text):
            try:
                _events(json.loads(block), found)
            except ValueError:
                continue
        if not found:
            raise RuntimeError("no schema.org events on the Driver One dates page")

        out: list[RawEvent] = []
        seen: set[str] = set()
        details = 0
        for ev in found:
            name = " ".join(str(ev.get("name") or "").split())
            low = name.lower()
            is_track_day = low.startswith("track day") or low.startswith("trackday")
            is_training = KEEP_TRAINING and low.startswith("training experience")
            if not (is_track_day or is_training):
                continue
            if "cancel" in str(ev.get("eventStatus") or "").lower():
                continue
            try:
                d = date.fromisoformat(str(ev.get("startDate") or "")[:10])
            except ValueError:
                continue
            circuit = _circuit(ev)
            offers = ev.get("offers") if isinstance(ev.get("offers"), dict) else {}
            url = str(offers.get("url") or ev.get("url") or str(ev.get("@id") or "").split("#")[0])
            slug = url.rstrip("/").rsplit("/", 1)[-1]
            if d < today or not circuit or not slug or slug in seen:
                continue
            seen.add(slug)

            price = None
            if is_training and offers.get("lowPrice"):
                # the cheapest formula is always an own-car one
                price = f"€{int(float(offers['lowPrice']))}"
            elif is_track_day and details < MAX_DETAIL_PAGES:
                if details:
                    await asyncio.sleep(0.5)
                details += 1
                try:
                    page = await client.get(url)
                    page.raise_for_status()
                    pm = DAY_PRICE_RE.search(page.text)
                    if pm:
                        price = "€" + re.sub(r"\D", "", pm.group(1))
                except httpx.HTTPError:
                    price = None

            title = re.sub(r"\s+(?:à|au|aux|près de)\s+[^×x]*$", "", name) or name
            if is_training:
                title += " (car control course)"
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
                event_date=d, booking_url=url or LISTING_URL, title=title,
                price_text=price, currency="EUR",
                sold_out="soldout" in str(offers.get("availability") or "").lower(),
                notes=("Open pit lane, own car" if is_track_day
                       else "Course, own car: car control exercises on a watered airfield near Reims"),
                session="day", external_id=f"dr1ver-{slug}", region="EU",
            ))
    return out
