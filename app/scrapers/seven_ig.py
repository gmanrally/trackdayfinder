"""Seven-I.G. — https://www.seven-ig.de/events/

German owners' group for Lotus Seven type cars (Caterham, Donkervoort,
Westfield and the like), make-independent. It hires circuits for a few
"Freies Fahren" days a year. The booking forms (one PDF per day, linked from
each event page) give one fee per car for members and a higher one for
non-members, so anyone may book; the forms ask for the car's make and type.

The calendar runs on The Events Calendar, whose REST API gives the season:

  GET /wp-json/tribe/events/v1/events?per_page=50&start_date=<today>
  {"events": [{"id": 2176, "title": "Freies Fahren Bilster Berg 2027",
               "start_date": "2027-05-10 00:00:00", "end_date": "2027-05-10 23:59:59",
               "url": "https://www.seven-ig.de/event/…/", "website": "…/BilsterBerg27.pdf",
               "venue": {"venue": "Bilster Berg Drive Resort", …}}, …]}

Kept: events titled "Freies Fahren …" or "Trackday …" at a circuit we can
name. Dropped: everything else (Jahrestreffen, Harztreffen, club meetings at
historic race weekends), which are tours and gatherings, not track time.
The fee is only on the PDF form, so no price is given here.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import html
import re
from datetime import date, timedelta
from ._base import RawEvent, get_json

SOURCE_SLUG = "seven_ig"
ORGANISER = "Seven IG Germany"
API_URL = "https://www.seven-ig.de/wp-json/tribe/events/v1/events?per_page=50&start_date={start}"
CALENDAR_URL = "https://www.seven-ig.de/events/"

# first match wins, so the Nordschleife sits above the bare "nürburgring"
CIRCUITS = [
    ("nordschleife", "Nürburgring (Nordschleife)"),
    ("nürburgring", "Nürburgring (Grand Prix)"), ("nuerburgring", "Nürburgring (Grand Prix)"),
    ("bilster", "Bilster Berg"), ("anneau", "Anneau du Rhin"),
    ("spa-franc", "Spa-Francorchamps"), ("francorchamps", "Spa-Francorchamps"),
    ("hockenheim", "Hockenheim"), ("oschersleben", "Oschersleben"),
    ("zolder", "Zolder"), ("zandvoort", "Zandvoort"), ("assen", "TT Circuit Assen"),
    ("mettet", "Mettet"), ("dijon", "Dijon-Prenois"), ("chambley", "Chambley"),
    ("lausitz", "Lausitzring"), ("sachsenring", "Sachsenring"),
]
KEEP_RE = re.compile(r"freies\s+fahren|track\s*day", re.I)
CANCELLED_RE = re.compile(r"abgesagt|entfällt|cancel", re.I)


async def fetch() -> list[RawEvent]:
    today = date.today()
    data, _ = await get_json(API_URL.format(start=today.isoformat()), timeout=40.0)
    if not isinstance(data, dict) or "events" not in data:
        raise RuntimeError("no events list in the Seven-IG calendar API answer")

    out: list[RawEvent] = []
    for ev in data["events"]:
        title = html.unescape(ev.get("title") or "").strip()
        if not KEEP_RE.search(title) or CANCELLED_RE.search(title):
            continue
        venue = ev.get("venue") or {}
        venue_name = venue.get("venue", "") if isinstance(venue, dict) else ""
        low = (title + " " + html.unescape(venue_name) + " " + (ev.get("slug") or "")).lower()
        circuit = next((name for key, name in CIRCUITS if key in low), None)
        try:
            start = date.fromisoformat((ev.get("start_date") or "")[:10])
            end = date.fromisoformat((ev.get("end_date") or "")[:10])
        except ValueError:
            continue
        if not circuit or end < start or (end - start).days > 4:
            continue
        total = (end - start).days + 1
        for n in range(total):
            d = start + timedelta(days=n)
            if d < today:
                continue
            notes = ["Seven-IG day; non-members may book at a higher fee", "fee per car, on the booking form (PDF)"]
            if total > 1:
                notes.insert(0, f"Day {n + 1} of {total}")
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
                event_date=d, booking_url=ev.get("url") or CALENDAR_URL,
                title=re.sub(r"\s*20\d\d\s*$", "", title),
                currency="EUR", notes="; ".join(notes), session="day",
                external_id=f"sevenig-{ev.get('id')}-{d.isoformat()}", region="EU",
            ))
    return out
