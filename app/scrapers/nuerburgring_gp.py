"""Nürburgring, After Work Classics — https://nuerburgring.de/driving/more/after-work-classics

The circuit's own evenings on the Grand Prix track for classic cars: tourist
laps in your own classic, paid from the circuit's tourist-drive credit. The
page carries one hand-made table of the season:

  <div class="site-layout__content wysiwyg"> … DATES 2027
    <table><tr><td>Monday, 26.04.2027</td><td>18.00-20.00 h</td>
               <td>Grand Prix Track</td></tr> …

Kept: every dated row of that table.

Left out, on purpose: the ordinary "Tourist Drives Grand Prix Track"
evenings shown on /open-hours. The circuit's tourist-drive page describes
them as for motorbikes ("in a car on the Nordschleife or on a motorbike on
the Grand Prix Track") and the opening-hours data does not say which
vehicles an evening is for, so they are not listed as car days. The
Nordschleife tourist drives are not read here either.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html

SOURCE_SLUG = "nuerburgring_gp"
ORGANISER = "Nürburgring"
CIRCUIT = "Nürburgring (Grand Prix)"
PAGE_URL = "https://nuerburgring.de/driving/more/after-work-classics"
LISTING_URL = PAGE_URL + "?locale=en"

DATE_RE = re.compile(r"(\d{1,2})\.(\d{1,2})\.(20\d\d)")
HOURS_RE = re.compile(r"(\d{1,2})[.:](\d{2})\s*[-–]\s*(\d{1,2})[.:](\d{2})")
CANCELLED_RE = re.compile(r"cancel|abgesagt|entfällt", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    content = tree.css_first("div.site-layout__content")
    if content is None or "after work classics" not in _text(content).lower():
        raise RuntimeError("no After Work Classics text on the Nürburgring page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for row in content.css("table tr"):
        cells = [_text(td) for td in row.css("td")]
        line = " | ".join(cells)
        m = DATE_RE.search(cells[0]) if cells else None
        if not m or CANCELLED_RE.search(line):
            continue
        try:
            d = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            continue
        ext = f"nbr-awc-{d.isoformat()}"
        if d < today or ext in seen:
            continue
        seen.add(ext)
        notes = ["classic cars only; tourist laps paid from tourist-drive credit"]
        hm = HOURS_RE.search(line)
        if hm:
            notes.insert(0, f"{int(hm.group(1)):02d}:{hm.group(2)} to {int(hm.group(3)):02d}:{hm.group(4)}")
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
            event_date=d, booking_url=PAGE_URL,
            title="After Work Classics" + (" (Community Day)" if "community" in line.lower() else ""),
            currency="EUR", notes="; ".join(notes), session="evening",
            external_id=ext, region="EU",
        ))
    return out
