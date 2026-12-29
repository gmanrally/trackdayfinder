"""Autodromo di Varano de' Melegari — https://www.autodromovarano.it/calendario/

The calendar page is a frame, /autodromo-core/calendar.php, drawn by
FullCalendar. The frame page carries a hidden token; the calendar then asks
the same address for its events with a POST of start, end and that token and
gets a JSON list back:

  {"id": 6726, "title": "P.L. AUTO   Turismo e Formule",
   "start": "2027-01-22T09:00:00", "end": "2027-01-22T16:30:00",
   "category_name": "Prove Libere Auto Competizione", …}

This does what the page does: one GET for the token, one POST for the list,
in the same session.

Kept, by category: the car free practice days ("Prove Libere Auto
Competizione", "PL Auto Racing e Stradali"), the open pit lane days, the
drift days and the Varano Rally Krono days. Private hire, closures, courses
and hired-supercar experiences are left out, and so are bike days.

The circuit enters its calendar a few months ahead, so the list grows
through the year.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date, timedelta
import httpx
from ._base import RawEvent, UA

SOURCE_SLUG = "varano"
ORGANISER = "Autodromo di Varano"
CIRCUIT = "Varano"
FRAME_URL = "https://www.autodromovarano.it/autodromo-core/calendar.php"
DETAIL_URL = "https://www.autodromovarano.it/event-detail/?event_id={id}"

TOKEN_RE = re.compile(r'id="token"[^>]*value="([^"]*)"|value="([^"]*)"[^>]*id="token"')
# (pattern on category or title, title shown, session)
KINDS = [
    (re.compile(r"prove libere auto|p\.?\s*l\.?\s*auto", re.I), "Prove libere auto (touring cars and formula)"),
    (re.compile(r"auto racing e stradali", re.I), "Track day (race and road cars)"),
    (re.compile(r"open pit ?lane", re.I), "Open pit lane"),
    (re.compile(r"drift", re.I), "Varano Drift Matsuri"),
    (re.compile(r"rally krono", re.I), "Varano Rally Krono"),
]
SKIP_RE = re.compile(r"moto(?!r)|privat|chiuso|corso|experience|noleggi", re.I)


def _kind(event: dict) -> str | None:
    label = f"{event.get('category_name') or ''} | {event.get('title') or ''}"
    if SKIP_RE.search(label):
        return None
    # "PL Auto Racing e Stradali" also matches the first pattern, so the
    # narrower names are tried before it.
    for pattern, title in KINDS[1:] + KINDS[:1]:
        if pattern.search(label):
            return title
    return None


async def fetch() -> list[RawEvent]:
    today = date.today()
    async with httpx.AsyncClient(headers={"User-Agent": UA}, timeout=40.0,
                                 follow_redirects=True) as client:
        frame = await client.get(FRAME_URL)
        frame.raise_for_status()
        tm = TOKEN_RE.search(frame.text)
        if not tm:
            raise RuntimeError("no token on the Varano calendar frame")
        resp = await client.post(
            FRAME_URL,
            data={"start": today.isoformat(), "end": (today + timedelta(days=400)).isoformat(),
                  "_token": tm.group(1) or tm.group(2) or ""},
            headers={"X-Requested-With": "XMLHttpRequest"})
        resp.raise_for_status()
        events = resp.json()
    if not isinstance(events, list):
        raise RuntimeError("the Varano calendar did not return a list of events")

    out: list[RawEvent] = []
    seen: set[tuple[str, date]] = set()
    for ev in events:
        title = _kind(ev)
        if not title:
            continue
        try:
            start = date.fromisoformat((ev.get("start") or "")[:10])
            end = date.fromisoformat((ev.get("end") or ev.get("start") or "")[:10])
        except ValueError:
            continue
        if end < start or (end - start).days > 6:
            end = start
        hours = None
        if start == end and "T" in (ev.get("start") or "") and "T" in (ev.get("end") or ""):
            hours = f"{ev['start'][11:16]} to {ev['end'][11:16]}"
        d = start
        while d <= end:
            if d >= today and (title, d) not in seen:
                seen.add((title, d))
                out.append(RawEvent(
                    source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
                    event_date=d, booking_url=DETAIL_URL.format(id=ev.get("id")),
                    title=title, currency="EUR", notes=hours, session="day",
                    external_id=f"varano-{ev.get('id')}-{d.isoformat()}", region="EU",
                ))
            d += timedelta(days=1)
    return out
