"""PureDriving — https://puredriving.nl/trackdays

Dutch racing school at the TT Circuit Assen. Its "Trackdays (vrij rijden)"
page ends in one table of every coming own-car track day:

  <table class="table table-events …">
    <tr class="event-item puredriving-experience trackday">
      <td data-label="Datum"><time datetime="2027-03-07">zo 7 maart</time></td>
      <td data-label="Locatie">TT Circuit Assen</td>
      <td data-label="Tijd"><span class="time">12:30-16:30 u</span></td>
      <td data-label="Prijs"><span class="price">€ 490,00</span></td>
      <td>(remarks)</td>
      <td><a href="/inschrijven?eventID=rec…&type=trackday">Inschrijven</a> …</td>

Kept: the rows of that table (class "trackday"): free driving in your own
car, about four hours of track time, priced per car with two people.
Left out, because they are not on this page at all: the Track / Race
Experience and Race Clinic (school cars), the courses, the drift course and
the PDC cup races, which live on /agenda.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html

SOURCE_SLUG = "puredriving"
ORGANISER = "PureDriving"
BASE_URL = "https://puredriving.nl"
LISTING_URL = BASE_URL + "/trackdays"

CIRCUITS = [
    ("assen", "TT Circuit Assen"), ("meppen", "Meppen Racepark"),
    ("zandvoort", "Zandvoort"), ("spa", "Spa-Francorchamps"),
    ("zolder", "Zolder"), ("mettet", "Mettet"), ("bilster", "Bilster Berg"),
    ("oschersleben", "Oschersleben"),
]
EVENT_ID_RE = re.compile(r"eventID=([A-Za-z0-9]+)")
PRICE_RE = re.compile(r"€\s*(\d{1,3}(?:\.\d{3})*|\d+)(?:,(\d{2}))?")
HOURS_RE = re.compile(r"(\d{1,2})[:.](\d{2})\s*-\s*(\d{1,2})[:.](\d{2})")
FULL_RE = re.compile(r"\b(vol|volgeboekt|uitverkocht|volzet)\b", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _session(start_h: int, end_h: int) -> str:
    if start_h >= 17:
        return "evening"
    if start_h >= 12:
        return "pm"
    if end_h <= 13:
        return "am"
    return "day"


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    if tree.css_first("table.table-events") is None:
        raise RuntimeError("no track day table on the PureDriving trackdays page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for row in tree.css("table.table-events tr.event-item"):
        if "trackday" not in (row.attributes.get("class") or "").split():
            continue
        time_node = row.css_first("time[datetime]")
        try:
            d = date.fromisoformat((time_node.attributes.get("datetime") or "")[:10])
        except (AttributeError, ValueError):
            continue
        if d < today:
            continue
        cells = row.css("td")
        place = _text(row.css_first('td[data-label="Locatie"]')).lower()
        circuit = next((name for key, name in CIRCUITS if key in place), None)
        if not circuit:
            continue                    # a venue we cannot name is not worth a guess

        link = next((a for a in row.css("a[href]") if "inschrijven" in (a.attributes.get("href") or "")), None)
        href = (link.attributes.get("href") or "") if link else ""
        id_m = EVENT_ID_RE.search(href) or EVENT_ID_RE.search(row.html or "")
        eid = f"pd-{id_m.group(1)}" if id_m else f"pd-{circuit.split()[-1].lower()}-{d.isoformat()}"
        if eid in seen:
            continue
        seen.add(eid)

        hours = _text(row.css_first(".time"))
        hm = HOURS_RE.search(hours)
        pm = PRICE_RE.search(_text(row.css_first(".price")))
        price = None
        if pm:
            price = "€" + pm.group(1).replace(".", "")
            if pm.group(2) and pm.group(2) != "00":
                price += "." + pm.group(2)
        remarks = _text(cells[4]) if len(cells) >= 6 else ""
        action = _text(cells[-1]) if cells else ""
        notes = []
        if hm:
            notes.append(f"{hm.group(1)}:{hm.group(2)} to {hm.group(3)}:{hm.group(4)}")
        notes.append("price per car, two people included")
        if remarks:
            notes.append(remarks[:120])
        if not link and "gesloten" in action.lower():
            notes.append("registration closed")
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
            event_date=d, booking_url=(BASE_URL + href) if href.startswith("/") else (href or LISTING_URL),
            title="Trackday (vrij rijden)", price_text=price, currency="EUR",
            sold_out=bool(FULL_RE.search(remarks + " " + action)),
            notes="; ".join(notes), session=_session(int(hm.group(1)), int(hm.group(3))) if hm else "day",
            external_id=eid, region="EU",
        ))
    return out
