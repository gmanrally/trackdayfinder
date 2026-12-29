"""kr-motorsports — https://www.kr-motorsports.ch/events_en/high-end-trackdays-en/

Swiss organiser of two-day "High end Track- and Testdays" on the big European
circuits (Mugello, Spa, Hockenheim, Dijon, Red Bull Ring, Paul Ricard). The
season is one page of event boxes:

  <div class="bannerview_itemBox bannerArtEvent …">
    <div class="bannercontentBox">
      <h3>Autodromo Internazionale del Mugello <span class="klein">Italy</span></h3>
      <div>Dates:&nbsp;<strong>15 - 16. March 2027</strong></div>
      <div>Road cars/classic cars</div>          (only on some)
      <div>…Details / Weather / Hotel buttons…</div>
      <div class="detailtext">…</div>

The dates are written "15 - 16. March 2027", "21. May 2027" or
"30. June - 01. July 2027"; each day of a range becomes one row.

Kept: every box at a circuit. Dropped: the "Snow and Ice Training" in
Arjeplog (Sweden), which is a course in supplied cars on a test ground. The
page shows no prices (they are on the registration form), so none are given.
The weather tables inside each box are full of other dates and are not read.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date, timedelta
from ._base import RawEvent, get_html
from ._months import make_date

SOURCE_SLUG = "kr_motorsports"
ORGANISER = "kr-motorsports"
LISTING_URL = "https://www.kr-motorsports.ch/events_en/high-end-trackdays-en/"

CIRCUITS = [
    ("mugello", "Mugello"), ("spa", "Spa-Francorchamps"), ("hockenheim", "Hockenheim"),
    ("dijon", "Dijon-Prenois"), ("redbull", "Red Bull Ring"), ("red bull", "Red Bull Ring"),
    ("paul ricard", "Paul Ricard"), ("castellet", "Paul Ricard"), ("brno", "Brno"),
    ("monza", "Monza"), ("imola", "Imola"), ("misano", "Misano"),
    ("barcelona", "Barcelona-Catalunya"), ("catalunya", "Barcelona-Catalunya"),
    ("portim", "Portimão"), ("magny", "Magny-Cours"), ("zandvoort", "Zandvoort"),
    ("nordschleife", "Nürburgring (Nordschleife)"), ("nürburgring", "Nürburgring (Grand Prix)"),
    ("nurburgring", "Nürburgring (Grand Prix)"), ("salzburgring", "Salzburgring"),
    ("lausitz", "Lausitzring"), ("most", "Autodrom Most"), ("slovakia", "Slovakiaring"),
]
DROP_RE = re.compile(r"training|snow|\bice\b|schnee|\beis\b|arjeplog", re.I)
FULL_RE = re.compile(r"sold\s*out|fully\s*booked|ausgebucht|cancel|abgesagt", re.I)
# "15", "15.", "30. June", "30. June 2027"
PART_RE = re.compile(r"(\d{1,2})\.?\s*([^\W\d_]{3,10})?\.?\s*(20\d\d)?")
MAX_DAYS = 6


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _days(text: str) -> list[date]:
    """'15 - 16. March 2027' / '21. May 2027' / '30. June - 01. July 2027'."""
    parts = [PART_RE.search(p) for p in re.split(r"\s*[-–]\s*", text.strip()) if p.strip()]
    if not parts or not all(parts) or len(parts) > 2:
        return []
    last = parts[-1]
    end = make_date(last.group(1), last.group(2) or "", last.group(3))
    if not end:
        return []
    if len(parts) == 1:
        return [end]
    first = parts[0]
    start = make_date(first.group(1), first.group(2) or last.group(2), first.group(3) or last.group(3))
    if not start or start > end or (end - start).days >= MAX_DAYS:
        return []
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    boxes = tree.css("div.bannerArtEvent")
    if not boxes:
        raise RuntimeError("no event boxes on the kr-motorsports events page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for box in boxes:
        content = box.css_first(".bannercontentBox")
        head = content.css_first("h3") if content is not None else None
        strong = content.css_first("strong") if content is not None else None
        if head is None or strong is None:
            continue
        country = _text(head.css_first("span"))
        name = _text(head)
        if country and name.endswith(country):
            name = name[: -len(country)].strip()
        if not name or DROP_RE.search(name) or DROP_RE.search(country):
            continue
        circuit = next((c for key, c in CIRCUITS if key in name.lower()), None) or name
        span = _days(_text(strong))
        if not span:
            continue
        # the line under the date carries a remark such as "Road cars/classic cars"
        remark = ""
        node = strong.parent.next if strong.parent is not None else None
        while node is not None and node.tag != "div":
            node = node.next
        if node is not None and node.css_first(".btn_mg") is None:
            remark = _text(node)
        full = bool(FULL_RE.search(remark))
        for i, d in enumerate(span, 1):
            key = f"kr-{circuit.lower().replace(' ', '-')}-{d.isoformat()}"
            if d < today or key in seen:
                continue
            seen.add(key)
            notes = [f"Day {i} of {len(span)}"] if len(span) > 1 else []
            if remark and not full:
                notes.append(remark)
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
                event_date=d, booking_url=LISTING_URL,
                title="High End Track- and Testday", currency="EUR", sold_out=full,
                notes="; ".join(notes) or None,
                session="day", external_id=key, region="EU",
            ))
    return out
