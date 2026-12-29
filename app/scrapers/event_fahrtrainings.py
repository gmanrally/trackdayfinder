"""Event-Fahrtrainings — https://www.event-fahrtrainings.de/termine/

Driver-training company from Saxony. Most of what it sells is tuition
(Fahrsicherheitstraining "FST", Sportfahrertraining "SFT", drift and
motorbike courses), but it also runs a handful of own-car track days a year:
briefing, one led 30-minute turn, then five free 30-minute turns, for road
cars and race cars alike (no single-seaters, 95 dB).

The dates page carries the whole calendar as a JavaScript list in the page
source, one object per date:

  events: eftKalenderTermine = [
    {sku:'T-EV59-182949',frei:'63',kapazitaet:'70',belegung:'',eventtype:'214',
     strecke:'262', startDate: '2027-05-01T08:00:00.000Z', endDate: '…',
     summary:'Trackday Lausitzring', cssclass:'',product_id:'170010', …},

Kept: entries whose summary starts with "Trackday". Dropped: everything else
(FST, SFT, Drifttraining, Motorradtraining, Wohnmobil courses), all tuition.
`frei` is the number of places left; 0 means sold out. Prices only appear in
the Regiondo booking widget, so none is given here.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
import httpx
from ._base import RawEvent, UA

SOURCE_SLUG = "event_fahrtrainings"
ORGANISER = "Event Fahrtrainings"
LISTING_URL = "https://www.event-fahrtrainings.de/termine/"
TRACKDAYS_URL = "https://www.event-fahrtrainings.de/trackdays/"

# summary keyword -> (circuit name, the track day's own page)
CIRCUITS = [
    ("lausitz", "Lausitzring", TRACKDAYS_URL + "lausitzring/"),
    ("bilster", "Bilster Berg", TRACKDAYS_URL + "bilster-berg/"),
    ("oschersleben", "Oschersleben", TRACKDAYS_URL + "trackday-oschersleben/"),
    ("most", "Most", TRACKDAYS_URL + "trackday-most/"),
    ("dölln", "Groß Dölln", TRACKDAYS_URL),
    ("doelln", "Groß Dölln", TRACKDAYS_URL),
    ("sachsenring", "Sachsenring", TRACKDAYS_URL),
]
ENTRY_RE = re.compile(r"\{sku:'[^{}]*?\}")
FIELD_RE = re.compile(r"(\w+):\s*'([^']*)'")


async def fetch() -> list[RawEvent]:
    async with httpx.AsyncClient(headers={"User-Agent": UA}, follow_redirects=True, timeout=40.0) as c:
        r = await c.get(LISTING_URL)
        r.raise_for_status()
    if "eftKalenderTermine" not in r.text:
        raise RuntimeError("no calendar list (eftKalenderTermine) on the Event-Fahrtrainings dates page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for raw in ENTRY_RE.findall(r.text):
        ev = dict(FIELD_RE.findall(raw))
        summary = ev.get("summary", "")
        if not summary.lower().startswith("trackday"):
            continue        # tuition courses
        try:
            d = date.fromisoformat(ev.get("startDate", "")[:10])
        except ValueError:
            continue
        low = summary.lower()
        hit = next(((name, url) for key, name, url in CIRCUITS if key in low), None)
        if d < today or not hit:
            continue
        circuit, url = hit
        ext = f"eft-{ev.get('sku') or ev.get('product_id')}-{d.isoformat()}"
        if ext in seen:
            continue
        seen.add(ext)
        frei = ev.get("frei", "")
        left = int(frei) if frei.isdigit() else None
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
            event_date=d, booking_url=url, title="Trackday",
            sold_out=(left == 0), spaces_left=left if left else None,
            notes="briefing, one led turn, then five free 30-minute turns",
            session="day", external_id=ext, currency="EUR", region="EU",
        ))
    return out
