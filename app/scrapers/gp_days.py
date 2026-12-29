"""GP Days — https://gpdays.com/pages/gp-days-track-days

German organiser (GP Days GmbH) of open pit lane track days at Spa, the
Nordschleife, Bilster Berg, Zandvoort, the Salzburgring and others. The shop
is at gpdays.com (gpdays.de is only a "coming soon" page). Its event
calendar page lists the season as cards:

  <div class="kg-event-top-content"><h2>2027 EVENT CALENDAR</h2></div>
  <div class="kg-event-post kg-list-view">
    <div class="kg-events-cols">
      <span class="kg-event-date">18</span><span class="kg-event-month">mar</span>
      <span class="event-item--subheading">Thursday, 9:00am - 6:00pm | €265</span>
      <h3>Circuit Mettet (1)</h3>
      <span class="kg-location-wrap">Rue Saint-Donat 6, 5640 Mettet (BE)</span>
      <a href="/products/mettet-trackday" class="kg-event-btn">BOOK NOW</a>

The cards carry no year. It is taken from the heading and checked against
the weekday each card names; a card whose weekday fits neither that year nor
the next is dropped rather than guessed.

Kept: every card at a circuit we can name. All are own-car days: the open
pit lane track days and the "Drift on Track" evenings at Meppen (own car).
Nothing on the calendar is tuition or a supplied-car experience; the rental
cars are an extra on the same days.

Only this one page is read. The shop's product feeds answered our bot with
429 when tried, so availability is known only if the card's button says it.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import make_date

SOURCE_SLUG = "gp_days"
ORGANISER = "GP Days"
BASE_URL = "https://gpdays.com"
LISTING_URL = BASE_URL + "/pages/gp-days-track-days"

CIRCUITS = [
    ("nordschleife", "Nürburgring (Nordschleife)"),
    ("nürburgring", "Nürburgring (Grand Prix)"), ("nurburgring", "Nürburgring (Grand Prix)"),
    ("spa", "Spa-Francorchamps"), ("mettet", "Mettet"), ("zandvoort", "Zandvoort"),
    ("salzburgring", "Salzburgring"), ("bilster", "Bilster Berg"),
    ("red bull", "Red Bull Ring"), ("oschersleben", "Oschersleben"),
    ("meppen", "Meppen Racepark"), ("anneau du rhin", "Anneau du Rhin"),
    ("dijon", "Dijon-Prenois"), ("hockenheim", "Hockenheim"), ("zolder", "Zolder"),
    ("assen", "TT Circuit Assen"), ("lausitz", "Lausitzring"), ("sachsenring", "Sachsenring"),
]
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
YEAR_RE = re.compile(r"\b(20\d\d)\b")
HOURS_RE = re.compile(r"(\d{1,2}):(\d{2})\s*(am|pm)\s*-\s*(\d{1,2}):(\d{2})\s*(am|pm)", re.I)
PRICE_RE = re.compile(r"€\s*(\d{1,3}(?:[.,]\d{3})*|\d+)")
FULL_RE = re.compile(r"sold\s*out|ausverkauft|fully booked|waitlist|warteliste", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _hour(h: str, ampm: str) -> int:
    n = int(h) % 12
    return n + 12 if ampm.lower() == "pm" else n


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    cards = tree.css(".kg-event-post .kg-events-cols")
    ym = YEAR_RE.search(_text(tree.css_first(".kg-event-top-content h2")))
    if not cards or not ym:
        raise RuntimeError("no dated event calendar on the GP Days calendar page")
    year = int(ym.group(1))

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for card in cards:
        day = _text(card.css_first(".kg-event-date"))
        month = _text(card.css_first(".kg-event-month"))
        sub = _text(card.css_first(".event-item--subheading"))
        heading = _text(card.css_first("h3"))
        weekday = next((i for i, w in enumerate(WEEKDAYS) if sub.lower().startswith(w)), None)
        d = None
        for y in (year, year + 1):
            cand = make_date(day, month, y)
            if cand and (weekday is None or cand.weekday() == weekday):
                d = cand
                break
        if not d or d < today:
            continue
        low = heading.lower()
        circuit = next((name for key, name in CIRCUITS if key in low), None)
        if not circuit:
            continue                    # a venue we cannot name is not worth a guess

        link = card.css_first("a.kg-event-btn[href]") or card.css_first("a[href]")
        href = (link.attributes.get("href") or "") if link else ""
        handle = href.rstrip("/").rsplit("/", 1)[-1].split("?")[0] or re.sub(r"[^a-z0-9]+", "-", low).strip("-")
        drift = "drift" in low
        session, notes = "day", ["Open pit lane"] if not drift else ["Drifting, own car"]
        hm = HOURS_RE.search(sub)
        if hm:
            start, end = _hour(hm.group(1), hm.group(3)), _hour(hm.group(4), hm.group(6))
            session = "evening" if start >= 16 else "pm" if start >= 12 else "am" if end <= 13 else "day"
            notes.append(f"{start:02d}:{hm.group(2)} to {end:02d}:{hm.group(5)}")
        eid = f"gpd-{handle}-{d.isoformat()}"
        if eid in seen:
            continue
        seen.add(eid)
        pm = PRICE_RE.search(sub)
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
            event_date=d, booking_url=(BASE_URL + href) if href.startswith("/") else (href or LISTING_URL),
            title="Drift on Track" if drift else "Track Day (open pit lane)",
            price_text=("€" + re.sub(r"[.,]", "", pm.group(1))) if pm else None, currency="EUR",
            sold_out=bool(FULL_RE.search(_text(link) + " " + sub + " " + heading)),
            notes="; ".join(notes), session=session,
            external_id=eid, region="EU",
        ))
    return out
