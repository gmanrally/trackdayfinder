"""CREVENTIC CR Track Days — https://cr-trackdays.com/

Test days for race cars run by the 24H Series promoter. The home page is a
run of cards; read as text, each card is

  PORTIMÃO CIRCUIT
  29-30 January 2027
  3.000 (per day)
  Pit box - € 500 per day
  8 hours (per day)
  …
  TIME SCHEDULE            <- or "ORGANISED BY RSZ"

A card can cover two or three days ("5-6-7 January 2027"); each day becomes
its own event, priced per day as the card says.

Two kinds of card are left out:
  - cards that end "ORGANISED BY RSZ": those are RSZ's Zandvoort days, which
    arrive through RSZ's own source;
  - circuits outside Europe (Kyalami).

The booking form further down repeats every day as "Portimão Circuit 29
January 2027". Those lines carry text before the date, so the card reader
does not pick them up twice.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import make_date

SOURCE_SLUG = "creventic"
ORGANISER = "Creventic"
LISTING_URL = "https://cr-trackdays.com/"

DATE_LINE_RE = re.compile(r"^(\d{1,2}(?:\s*-\s*\d{1,2})*)\s+([^\W\d_]+)\s+(20\d\d)$")
PRICE_RE = re.compile(r"^(\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?|\d+(?:,\d{1,2})?)\b")
HOURS_RE = re.compile(r"^(\d{1,2})\s+hours\b", re.I)
RSZ_RE = re.compile(r"organised by rsz", re.I)

CIRCUITS = [
    ("portim", "Portimão"), ("barcelona", "Barcelona-Catalunya"), ("zandvoort", "Zandvoort"),
    ("mugello", "Mugello"), ("spa", "Spa-Francorchamps"), ("red bull", "Red Bull Ring"),
    ("ricard", "Paul Ricard"), ("pergusa", "Pergusa"), ("estoril", "Estoril"),
    ("imola", "Imola"), ("misano", "Misano"), ("nürburgring", "Nürburgring (Grand Prix)"),
    ("nurburgring", "Nürburgring (Grand Prix)"), ("hockenheim", "Hockenheim"),
    ("valencia", "Valencia (Ricardo Tormo)"), ("jerez", "Jerez"), ("monza", "Monza"),
    ("assen", "TT Circuit Assen"), ("zolder", "Zolder"), ("magny", "Magny-Cours"),
]
OUTSIDE_EUROPE = ("kyalami", "dubai", "yas marina", "abu dhabi", "sebring", "cota", "sepang", "bahrain")


def _circuit(line: str) -> str | None:
    low = line.lower()
    if any(k in low for k in OUTSIDE_EUROPE):
        return None
    for key, name in CIRCUITS:
        if key in low:
            return name
    cleaned = re.sub(r"\b(circuit|autodromo|di|de)\b", " ", line, flags=re.I)
    cleaned = " ".join(cleaned.split()).title()
    return cleaned or None


def _days(spec: str) -> list[int]:
    nums = [int(x) for x in re.findall(r"\d{1,2}", spec)]
    if len(nums) == 2 and nums[0] < nums[1]:
        return list(range(nums[0], nums[1] + 1))
    return nums


def _amount(text: str) -> str | None:
    """'3.950 (per day)' -> '3950'; '1.499,99' -> '1499.99'."""
    m = PRICE_RE.match(text.replace("€", "").strip())
    if not m:
        return None
    value = m.group(1).replace(".", "").replace(",", ".")
    try:
        return value if float(value) >= 100 else None
    except ValueError:
        return None


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    for junk in tree.css("script,style,noscript,svg"):
        junk.decompose()
    lines = [" ".join(x.split()) for x in (tree.body.text(separator="\n") if tree.body else "").split("\n")]
    lines = [x for x in lines if x]
    marks = [i for i, x in enumerate(lines) if DATE_LINE_RE.match(x)]
    if not marks:
        raise RuntimeError("no dated cards on the CR Track Days page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[tuple[str, date]] = set()
    for n, i in enumerate(marks):
        m = DATE_LINE_RE.match(lines[i])
        # The card runs to just before the next card's circuit line.
        stop = (marks[n + 1] - 1) if n + 1 < len(marks) else min(len(lines), i + 12)
        tail = lines[i + 1:stop]
        if any(RSZ_RE.search(x) for x in tail):
            continue
        circuit = _circuit(lines[i - 1]) if i > 0 else None
        if not circuit:
            continue
        amount = _amount(tail[0]) if tail else None
        hours = next((HOURS_RE.match(x).group(1) for x in tail if HOURS_RE.match(x)), None)
        notes = ["race cars"]
        if hours:
            notes.append(f"{hours} hours of track time a day")
        notes.append("pit box extra")
        for day in _days(m.group(1)):
            d = make_date(day, m.group(2), m.group(3))
            if not d or d < today or (circuit, d) in seen:
                continue
            seen.add((circuit, d))
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
                event_date=d, booking_url=LISTING_URL, title="CR Track Day (test day)",
                price_text=f"€{amount}" if amount else None, currency="EUR",
                notes=", ".join(notes).capitalize(), session="day",
                external_id=f"cr-{re.sub(r'[^a-z0-9]+', '-', circuit.lower()).strip('-')}-{d.isoformat()}",
                region="EU",
            ))
    return out
