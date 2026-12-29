"""HARC (Historische Auto Ren Club) — https://www.harc.nl/nl/evenementen

The Dutch historic racing club. Besides its race meetings it runs a few
"Vrij rijden" track days a year at Zandvoort, open to anyone with a driving
licence and to modern as well as historic cars: group 1 is ordinary road
cars, groups 2 to 4 racing cars and single-seaters. Members only get first
call and a lower price; "niet leden" (non-members) book at the higher one.

The events page fills itself from the club's own fragment feed:

  /nl/evenementen?task=fragment&type=agenda          -> {"html": "…"}
    <div class="qcevent-item"><a href="/nl/evenementen/event/5347">
      <p class="day">02</p><p class="month">apr</p>
      <h3>Vrijrijden 02-04-2027  Trackday Zandvoort</h3>
      <div class="qcevent-location">Circuit Zandvoort , …</div>

  /nl/evenementen?task=fragment&type=event&id=5347   -> {"html": "…"}
    02 apr 2027 … PRIJZEN VRIJ RIJDEN 2027:
    Inschrijving groep 1: € 225,-- HARC leden, € 290,-- niet leden

The list has no year, so the day is read from the title ("02-04-2027") and,
failing that, from the event's own fragment ("02 apr 2027").

Kept: events whose title starts "Vrijrijden" / "Vrij rijden" (the "Friends
and Family" one included: the club's news says everyone is welcome).
Dropped: race meetings (Historic Zandvoort Trophy, Historic Grand Prix, the
250 km endurance), the members' meeting, shows and karting.

Price: the non-member price for road cars (group 1); the member price is in
the notes.

One request for the list and one per track day (six a run in December 2026).
Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import asyncio
import re
from datetime import date
from selectolax.parser import HTMLParser
from ._base import RawEvent, get_json
from ._months import find_date

SOURCE_SLUG = "harc"
ORGANISER = "HARC"
BASE_URL = "https://www.harc.nl"
LISTING_URL = BASE_URL + "/nl/evenementen"
AGENDA_URL = LISTING_URL + "?task=fragment&type=agenda"
EVENT_URL = LISTING_URL + "?task=fragment&type=event&id={id}"
MAX_DETAILS = 12

CIRCUITS = [("zandvoort", "Zandvoort"), ("assen", "TT Circuit Assen"), ("zolder", "Zolder")]

OWN_CAR_RE = re.compile(r"^\s*vrij\s*rijden", re.I)
ID_RE = re.compile(r"/event/(\d+)")
TITLE_DATE_RE = re.compile(r"\b(\d{1,2})-(\d{1,2})-(20\d\d)\b")
GROUP1_RE = re.compile(r"Inschrijving\s+groep\s*1\s*:\s*([^\n]+)", re.I)
NON_MEMBER_RE = re.compile(r"€\s*(\d+)[\s,.\-]*niet[\s-]*leden", re.I)
MEMBER_RE = re.compile(r"€\s*(\d+)[\s,.\-]*(?:HARC[\s-]*)?leden", re.I)
FULL_RE = re.compile(r"volgeboekt|uitverkocht|geen plaatsen|inschrijving gesloten", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _lines(html: str) -> str:
    tree = HTMLParser(html or "")
    raw = tree.body.text(separator="\n") if tree.body else ""
    return "\n".join(" ".join(line.split()) for line in raw.split("\n") if line.strip())


async def fetch() -> list[RawEvent]:
    data, _ = await get_json(AGENDA_URL, timeout=40.0)
    html = data.get("html") if isinstance(data, dict) else None
    if not isinstance(html, str) or "qcevent" not in html:
        raise RuntimeError("the HARC events feed returned no event list")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    details = 0
    for item in HTMLParser(html).css(".qcevent-item"):
        title = _text(item.css_first("h3"))
        link = item.css_first("a[href]")
        id_m = ID_RE.search(link.attributes.get("href") or "") if link else None
        if not id_m or not OWN_CAR_RE.search(title):
            continue
        place = (_text(item.css_first(".qcevent-location")) + " " + title).lower()
        circuit = next((name for key, name in CIRCUITS if key in place), None)
        if not circuit or id_m.group(1) in seen:
            continue

        d = None
        dm = TITLE_DATE_RE.search(title)
        if dm:
            try:
                d = date(int(dm.group(3)), int(dm.group(2)), int(dm.group(1)))
            except ValueError:
                d = None
        if d and d < today:
            continue

        text = ""
        if details < MAX_DETAILS:
            details += 1
            await asyncio.sleep(0.5)
            try:
                detail, _ = await get_json(EVENT_URL.format(id=id_m.group(1)), timeout=40.0)
                text = _lines(detail.get("html") if isinstance(detail, dict) else "")
            except Exception:
                text = ""                # the day is still listed, without a price
        if not d:
            d = find_date(text)
        if not d or d < today:
            continue

        price, notes = None, "Road cars run in group 1; racing cars and single-seaters in their own groups"
        gm = GROUP1_RE.search(text)
        if gm:
            non_member = NON_MEMBER_RE.search(gm.group(1))
            member = MEMBER_RE.search(gm.group(1))
            if non_member:
                price = f"€{non_member.group(1)}"
                if member and member.group(1) != non_member.group(1):
                    notes = f"Road cars (group 1), non-member price; HARC members €{member.group(1)}"
        seen.add(id_m.group(1))
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit, event_date=d,
            booking_url=f"{LISTING_URL}/event/{id_m.group(1)}",
            title=" ".join(TITLE_DATE_RE.sub("", title).split()),
            price_text=price, currency="EUR", sold_out=bool(FULL_RE.search(text)),
            notes=notes, session="day", external_id=f"harc-{id_m.group(1)}", region="EU",
        ))
    return out
