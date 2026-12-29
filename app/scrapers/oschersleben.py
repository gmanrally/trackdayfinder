"""Motorsport Arena Oschersleben — Touristenfahrten

https://www.motorsportarena.com/Automobil/Selbst-erleben/Touristenfahrten/Touristenfahrten.html

The circuit's own open sessions for road cars, sold by the 15-minute turn.
The page is plain text: a heading "Termine 2027:" followed by one date per
line as DD.MM.YYYY, then the fee ("Fahrer 39,00 € pro Turn").

Only the dates between that heading and the next section are read, so a date
elsewhere on the page (a news item, a timetable link) is not mistaken for a
session.

Not read here: the Arena Track Days and the Oschersleben test days for
licence holders. Their pages carry no dates; the track days are booked
through motopark.com, which had not posted a 2027 list when this was written.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html

SOURCE_SLUG = "oschersleben"
ORGANISER = "Motorsport Arena Oschersleben"
CIRCUIT = "Oschersleben"
LISTING_URL = ("https://www.motorsportarena.com/Automobil/Selbst-erleben/"
               "Touristenfahrten/Touristenfahrten.html")

HEADING_RE = re.compile(r"^Termine\s+20\d\d\s*:?$", re.I)
DATE_LINE_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(20\d\d)\b")
TURN_FEE_RE = re.compile(r"Fahrer\s+(\d+(?:,\d+)?)\s*€\s*pro\s+Turn", re.I)
MAX_GAP = 3     # lines without a date that end the list


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    for junk in tree.css("script,style,noscript"):
        junk.decompose()
    lines = [" ".join(x.split()) for x in (tree.body.text(separator="\n") if tree.body else "").split("\n")]
    lines = [x for x in lines if x]
    starts = [i for i, x in enumerate(lines) if HEADING_RE.match(x)]
    if not starts:
        raise RuntimeError("no 'Termine' list on the Oschersleben Touristenfahrten page")

    fee = TURN_FEE_RE.search(" ".join(lines))
    notes = "Sold by the 15-minute turn"
    if fee:
        notes += f": €{fee.group(1).replace(',', '.')} per turn"
    today = date.today()
    out: list[RawEvent] = []
    seen: set[date] = set()
    for start in starts:
        gap = 0
        for line in lines[start + 1:]:
            m = DATE_LINE_RE.match(line)
            if not m:
                gap += 1
                if gap >= MAX_GAP:
                    break
                continue
            gap = 0
            try:
                d = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            except ValueError:
                continue
            if d < today or d in seen:
                continue
            seen.add(d)
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
                event_date=d, booking_url=LISTING_URL,
                title="Touristenfahrten (open sessions for road cars)",
                currency="EUR", notes=notes, session="day",
                external_id=f"touristenfahrten-{d.isoformat()}", region="EU",
            ))
    return out
