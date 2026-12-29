"""Circuit Zolder — https://www.circuit-zolder.be/kalender/

The circuit's calendar has a row for every day of the year: a link whose
title attribute is the activity ("TBA" on a day with nothing entered), with
the day, month and year in the left column.

The circuit's own car days are the "Internationale trainingen (wagens)"
rows: international test days, some of them shared with a Petrolhead
Thursday. Those are read. Everything else is left out: police and driving
school hire, cycling and running, shows, and the Skylimit days, which
arrive through Skylimit's own source.

Days still marked TBA become events as the circuit fills them in.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import make_date

SOURCE_SLUG = "circuit_zolder"
ORGANISER = "Circuit Zolder"
CIRCUIT = "Zolder"
LISTING_URL = "https://www.circuit-zolder.be/kalender/"

WANTED_RE = re.compile(r"internationale\s+trainingen\s*\(wagens\)", re.I)
ROW_DATE_RE = re.compile(r"(\d{1,2})\s+([^\W\d_]+)\s+(20\d\d)")
HOURS_RE = re.compile(r"(\d{2}:\d{2})\s*-\s*(\d{2}:\d{2})")


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    rows = [a for a in tree.css("a[title][href]") if a.css_first("div.col-span-3") is not None]
    if not rows:
        raise RuntimeError("no calendar rows on the Circuit Zolder kalender page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[date] = set()
    for a in rows:
        name = " ".join((a.attributes.get("title") or "").split())
        if not WANTED_RE.search(name):
            continue
        m = ROW_DATE_RE.search(" ".join(a.css_first("div.col-span-3").text(separator=" ").split()))
        d = make_date(m.group(1), m.group(2), m.group(3)) if m else None
        if not d or d < today or d in seen:
            continue
        seen.add(d)
        href = a.attributes.get("href") or LISTING_URL
        body = a.css_first("div.col-span-9")
        hm = HOURS_RE.search(body.text(separator=" ") if body is not None else "")
        title = "International test day (cars)"
        if "petrolhead" in name.lower():
            title += " with Petrolhead Thursday"
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
            event_date=d, booking_url=href, title=title, currency="EUR",
            notes=f"{hm.group(1)} to {hm.group(2)}" if hm else None, session="day",
            external_id=f"zolder-{d.isoformat()}", region="EU",
        ))
    return out
