"""Circuit Pau-Arnos — https://circuit-pau-arnos.fr/roulage-auto/

The circuit (Arnos, near Pau) runs its own "ROULAGE AUTO" days for your own
car on most free weekdays and week-ends, and publishes them in its calendar,
which is The Events Calendar and so has a feed:

  /wp-json/tribe/events/v1/events?categories=auto&per_page=50&start_date=…&end_date=…

Each event is one day (09:00 to 17:00) with a title that names the vehicles
admitted,

  ROULAGE AUTO – BERLINES & GT
  ROULAGE AUTO – BERLINES, GT, PROTO & MONOPLACES
  ROULAGE AUTO – BERLINES & GT – COMPLET

and a description that carries the terms: driving by series (at least six
20 minute series a day per vehicle class), "Journée : 150€ par voiture",
"Demi-journée … : 100€ par voiture", a 10 € yearly fee to the circuit's club
per driver, and the noise limit. Booking is an online form on the event page,
payment on the day.

Kept: events in the category "Auto" whose title starts with "Roulage auto".
Dropped: karting, "Open moto", closed or reserved days, and the driving
school ("Ecole de pilotage", courses in supplied cars). "COMPLET" in the
title marks the day sold out.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import html
import re
from datetime import date, timedelta
from ._base import RawEvent, get_json

SOURCE_SLUG = "pau_arnos"
ORGANISER = "Circuit de Pau Arnos"
CIRCUIT = "Pau-Arnos"
FEED_URL = ("https://circuit-pau-arnos.fr/wp-json/tribe/events/v1/events"
            "?categories=auto&per_page=50&start_date={start}&end_date={end}&page={page}")
LISTING_URL = "https://circuit-pau-arnos.fr/roulage-auto/"
MAX_PAGES = 8

TAG_RE = re.compile(r"<[^>]+>")
DAY_PRICE_RE = re.compile(r"Journ[ée]e\s*:\s*(\d{2,4})\s*€", re.I)
HALF_PRICE_RE = re.compile(r"Demi-journ[ée]e[^:]{0,40}:\s*(\d{2,4})\s*€", re.I)
CLUB_FEE_RE = re.compile(r"Cotisation annuelle[^:]{0,40}:\s*(\d{1,3})\s*€", re.I)
NOISE_RE = re.compile(r"maximum\s*(\d{2,3})\s*db", re.I)


def _plain(markup: str) -> str:
    return " ".join(html.unescape(TAG_RE.sub(" ", markup or "")).split())


async def fetch() -> list[RawEvent]:
    today = date.today()
    start, end = today.isoformat(), (today + timedelta(days=400)).isoformat()
    out: list[RawEvent] = []
    seen: set[int] = set()
    for page in range(1, MAX_PAGES + 1):
        data, _ = await get_json(FEED_URL.format(start=start, end=end, page=page), timeout=40.0)
        if page == 1 and (not isinstance(data, dict) or "events" not in data):
            raise RuntimeError("Pau-Arnos events feed returned no event list")
        events = data.get("events") or []
        for ev in events:
            cats = [(c.get("slug") or "").lower() for c in ev.get("categories") or []]
            title = " ".join(html.unescape(ev.get("title") or "").split())
            if "auto" not in cats or not title.lower().startswith("roulage auto"):
                continue
            if ev.get("id") in seen:
                continue
            try:
                d = date.fromisoformat((ev.get("start_date") or "")[:10])
                last = date.fromisoformat((ev.get("end_date") or ev.get("start_date") or "")[:10])
            except ValueError:
                continue
            if d < today or last != d:
                continue
            seen.add(ev.get("id"))
            text = _plain(ev.get("description"))
            day_price = DAY_PRICE_RE.search(text)
            half = HALF_PRICE_RE.search(text)
            fee = CLUB_FEE_RE.search(text)
            noise = NOISE_RE.search(text)
            # "ROULAGE AUTO – BERLINES & GT – COMPLET" -> "Berlines & GT"
            parts = [p.strip() for p in re.split(r"\s[–-]\s", title)[1:]]
            classes = next((p for p in parts if "complet" not in p.lower()), "")
            classes = re.sub(r"\bgt\b", "GT", classes.lower())
            notes = ["Driving by series"]
            if half:
                notes.append(f"half day €{half.group(1)}")
            if fee:
                notes.append(f"plus €{fee.group(1)} yearly club fee per driver")
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
                event_date=d, booking_url=ev.get("url") or LISTING_URL,
                title="Roulage auto" + (f", {classes}" if classes else ""),
                price_text=f"€{day_price.group(1)}" if day_price else None, currency="EUR",
                noise_text=f"{noise.group(1)} dB static" if noise else None,
                sold_out="complet" in title.lower(),
                notes="; ".join(notes), session="day",
                external_id=f"pauarnos-{ev.get('id')}", region="EU",
            ))
        if page >= int(data.get("total_pages") or 1) or not events:
            break
    return out
