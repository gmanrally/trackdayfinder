"""Formelfeeling — https://www.formel-fahren.at/trackday/

Austrian outfit based at the Pannonia-Ring. Most of the site sells formula
car experiences in its own Formula Renaults; those are not read. The
"Trackday" page is different: exclusive track days "mit dem eigenen Auto"
(road-legal sports cars, GT, touring and historic race cars, a separate
group for formula cars), free driving in small groups, no noise limit.
The dates are a plain list under a heading:

  <div class="avia_textblock">
    <h2><strong>Trackday Termine 2027</strong></h2>
    <ul><li>Pannoniaring: 13. Mai</li>
        <li>Pannoniaring: 16. / 17. Juni</li> …

The year comes from the heading. "16. / 17. Juni" is two days and becomes
two events. The page gives no price (booking is by enquiry) and no
availability.

Kept: the dates in that list. Left out: everything else on the site
(Formel Erlebnisse, Sportwagen Erlebnis, Rennfahrerkurse: supplied cars and
courses, sold as vouchers without dates).

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import make_date, month_number

SOURCE_SLUG = "formelfeeling"
ORGANISER = "Formelfeeling"
LISTING_URL = "https://www.formel-fahren.at/trackday/"

CIRCUITS = [
    ("pannonia", "Pannonia-Ring"), ("slovakia", "Slovakia Ring"), ("hungaroring", "Hungaroring"),
    ("red bull", "Red Bull Ring"), ("salzburgring", "Salzburgring"),
]
HEADING_RE = re.compile(r"Trackday\s+Termine\s+(20\d\d)", re.I)
DAY_RE = re.compile(r"(\d{1,2})\.\s*([^\W\d_]{3,10})?")
CANCELLED_RE = re.compile(r"abgesagt|entf[aä]llt|storniert", re.I)
FULL_RE = re.compile(r"ausgebucht|ausverkauft", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _days(spec: str, year: int) -> list[date]:
    """'16. / 17. Juni' -> [16 June, 17 June]; a day without a month takes
    the month of the next day that names one."""
    found = DAY_RE.findall(spec)
    out: list[date] = []
    month = None
    for day, word in reversed(found):
        month = word if month_number(word) else month
        d = make_date(day, month or "", year)
        if d:
            out.append(d)
    return sorted(set(out))


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    block, year = None, None
    for h in tree.css("h1, h2, h3"):
        m = HEADING_RE.search(_text(h))
        if m:
            block, year = h.parent, int(m.group(1))
            break
    if block is None:
        raise RuntimeError("no 'Trackday Termine' list on the Formelfeeling trackday page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for li in block.css("li"):
        line = _text(li)
        place, sep, spec = line.partition(":")
        if not sep or CANCELLED_RE.search(line):
            continue
        circuit = next((name for key, name in CIRCUITS if key in place.lower()), None)
        if not circuit:
            continue                    # a venue we cannot name is not worth a guess
        days = _days(spec, year)
        for n, d in enumerate(days, 1):
            if d < today:
                continue
            eid = f"ff-{re.sub(r'[^a-z0-9]+', '-', circuit.lower()).strip('-')}-{d.isoformat()}"
            if eid in seen:
                continue
            seen.add(eid)
            notes = ["Own car, small groups", "no noise limit", "booking by enquiry"]
            if len(days) > 1:
                notes.insert(0, f"Day {n} of {len(days)}")
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
                event_date=d, booking_url=LISTING_URL,
                title="Exklusiver Trackday (freies Fahren)", currency="EUR",
                sold_out=bool(FULL_RE.search(line)),
                notes="; ".join(notes), session="day",
                external_id=eid, region="EU",
            ))
    return out
