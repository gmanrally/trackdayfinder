"""Marc Duez Events — https://www.billetweb.fr/multi_event.php?multi=u207164

Marc Duez's firm (Marc Duez Events srl, Gembloux) runs a few "MD Driving
Day" open-pit-lane days a year at Spa-Francorchamps for people's own cars
("Roulez avec votre propre voiture"). It has no website of its own for them:
the days are sold on Billetweb, and the organiser's public list there is the
calendar. Billetweb's robots.txt admits us on these pages.

  <div id="multi_event_container_1500554" class="… multi_event_container …">
    <span class="multi_event_name_span">MD Driving Day</span>
    <div class="multi_event_date"><span class="text">Sun Mar 28, 2027 from 09:00 AM to 06:00 PM</span>
    <div class="multi_event_place"><span class="text …">Spa-Francorchamps, Route du Circuit, …</span>
    <div class="multi_event_button"><a href="https://www.billetweb.fr/md-driving-day?multi=…">Book</a>

Billetweb writes the date in the language asked for, so the request asks for
English ("Sun Mar 28, 2027"); a date written day first ("28 mars 2027") is
read as well.

Kept: single-day events at a circuit whose name says driving day, track day
or open pit lane. Dropped: "Taxi Lap" (passenger laps and their gift
voucher, which shows as one event running all year), "VIP Experience - Ice
Driving Sweden" (a four-day trip) and anything else.

The ticket prices are loaded by Billetweb's booking widget and are not in the
page, so no price is read.

One request a run. Written December 2026 when Europa Trackdays began refusing
our scraper.
"""
from __future__ import annotations
import re
from datetime import date
import httpx
from selectolax.parser import HTMLParser
from ._base import RawEvent, UA
from ._months import find_date, make_date

SOURCE_SLUG = "marc_duez"
ORGANISER = "Marc Duez"
LISTING_URL = "https://www.billetweb.fr/multi_event.php?multi=u207164"

CIRCUITS = [("francorchamps", "Spa-Francorchamps"), ("zolder", "Zolder"), ("mettet", "Mettet"),
            ("zandvoort", "Zandvoort"), ("nürburgring", "Nürburgring (Grand Prix)")]

OWN_CAR_RE = re.compile(r"driving\s*day|track\s*day|open\s*pit", re.I)
NOT_OWN_CAR_RE = re.compile(r"taxi|voucher|bon\b|kdo|cadeau|experience|bapt", re.I)
ID_RE = re.compile(r"multi_event_container_(\d+)")
# "Sun Mar 28, 2027 from 09:00 AM" (the day-first form goes through find_date)
EN_DATE_RE = re.compile(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2}),\s*(20\d\d)")
ANY_DATE_RE = re.compile(r"[A-Za-z]{3,9}\.?\s+\d{1,2},\s*20\d\d|\d{1,2}\.?\s+[^\W\d_]{3,10}\.?\s+20\d\d")


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _day(text: str) -> date | None:
    m = EN_DATE_RE.search(text)
    return (make_date(m.group(2), m.group(1), m.group(3)) if m else None) or find_date(text)


async def fetch() -> list[RawEvent]:
    async with httpx.AsyncClient(headers={"User-Agent": UA, "Accept-Language": "en"},
                                 follow_redirects=True, timeout=40.0) as c:
        r = await c.get(LISTING_URL)
        r.raise_for_status()
    tree = HTMLParser(r.text)
    boxes = tree.css(".multi_event_container")
    if not boxes and "billetweb" not in r.text.lower():
        raise RuntimeError("the Marc Duez Events list on Billetweb is not an event list any more")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for box in boxes:
        title = _text(box.css_first(".multi_event_name_span"))
        when = _text(box.css_first(".multi_event_date"))
        place = _text(box.css_first(".multi_event_place")).lower()
        id_m = ID_RE.search(box.attributes.get("id") or "")
        circuit = next((name for key, name in CIRCUITS if key in place), None)
        if not id_m or not circuit or not OWN_CAR_RE.search(title) or NOT_OWN_CAR_RE.search(title):
            continue
        if len(ANY_DATE_RE.findall(when)) != 1:          # several days: a pass or a trip
            continue
        d = _day(when)
        ext = f"duez-{id_m.group(1)}"
        if not d or d < today or ext in seen:
            continue
        seen.add(ext)
        link = box.css_first(".multi_event_button a[href]")
        url = (link.attributes.get("href") or "").split("?")[0] if link else ""
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit, event_date=d,
            booking_url=url or LISTING_URL, title=title, currency="EUR",
            notes="Open pit lane with your own car", session="day",
            external_id=ext, region="EU",
        ))
    out.sort(key=lambda e: e.event_date)
    return out
