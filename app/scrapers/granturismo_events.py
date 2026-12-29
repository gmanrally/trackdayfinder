"""Gran Turismo Events — https://www.granturismoevents.com/

Supercar owners' events run from Geneva since 2002. Nearly all of them are
road tours (Andalusia, Amalfi, Riviera, Corsica …); one a year is track
driving: Gran Turismo Nurburgring, two days of exclusive open pit lane on
the Nordschleife in the owner's own car, sold as a package with hotel and
dinners (there is a cheaper ticket without the hotel room). Road cars only,
previous experience of the track required.

The home page lists the season:

  <div class="event"><a class="title" href="/gran-turismo-nurburgring-2027/">
      <div class="infoBlock"><h4>Gran Turismo Nurburgring </h4>
        <p class="datelocation">31 May - 3 June</p>
        <div class="fullybooked">Fully booked</div></div></a></div>

and each event page has a day-by-day schedule under "Event schedule":

  <P><STRONG>31 May - Arrival and official opening</STRONG></P>
  <P><STRONG>1 June - Nurburgring Nordschleife</STRONG></P>
  <P><STRONG>2 June - Nurburgring Nordschleife</STRONG></P>

Kept: events whose title names a circuit, and from their schedule only the
days whose heading names the circuit (so arrival and departure days are
left out). Dropped: every road tour and special event. The year comes from
the page address (…-2027/). The price is for the whole package, so it is in
the notes, and the rows are marked as a package.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import asyncio
import re
from datetime import date
import httpx
from selectolax.parser import HTMLParser
from ._base import RawEvent, UA
from ._months import make_date

SOURCE_SLUG = "granturismo_events"
ORGANISER = "Granturismo Events"
BASE_URL = "https://www.granturismoevents.com"

# event title keyword -> schedule keywords -> circuit name (first match wins)
TRACKS = [
    ("nurburgring", [("nordschleife", "Nürburgring (Nordschleife)"),
                     ("grand prix", "Nürburgring (Grand Prix)"), ("gp", "Nürburgring (Grand Prix)")]),
    ("nürburgring", [("nordschleife", "Nürburgring (Nordschleife)"),
                     ("grand prix", "Nürburgring (Grand Prix)"), ("gp", "Nürburgring (Grand Prix)")]),
    ("spa", [("spa", "Spa-Francorchamps")]),
    ("monza", [("monza", "Monza")]),
    ("mugello", [("mugello", "Mugello")]),
    ("imola", [("imola", "Imola")]),
]
YEAR_RE = re.compile(r"-(20\d\d)/?$")
DAY_RE = re.compile(r"^(\d{1,2})\s+([A-Za-z]{3,9})\s*[-–]\s*(.+)$")
PRICE_RE = re.compile(r"The event is\s+(\d[\d\s\xa0]*)\s*EUR")
FULL_RE = re.compile(r"fully\s+booked|sold\s+out|waiting\s+list", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    today = date.today()
    out: list[RawEvent] = []
    async with httpx.AsyncClient(headers={"User-Agent": UA}, follow_redirects=True, timeout=40.0) as c:
        r = await c.get(BASE_URL + "/")
        r.raise_for_status()
        cards = HTMLParser(r.text).css("div.event a.title")
        if not cards:
            raise RuntimeError("no event cards on the Gran Turismo Events home page")

        wanted = []
        for card in cards:
            href = card.attributes.get("href") or ""
            name = _text(card.css_first("h4"))
            # whole words, so "Spa" is not found inside another name
            words = re.findall(r"[a-zü]+", name.lower())
            track = next((sched for key, sched in TRACKS if key in words), None)
            ym = YEAR_RE.search(href)
            if track and ym and href.startswith("/"):
                wanted.append((href, name, int(ym.group(1)), track, bool(card.css_first(".fullybooked"))))

        for href, name, year, track, full in wanted[:4]:
            await asyncio.sleep(0.5)
            pr = await c.get(BASE_URL + href)
            if pr.status_code != 200:
                continue
            tree = HTMLParser(pr.text)
            status = " ".join(_text(v) for v in tree.css(".details-value"))
            sold_out = full or bool(FULL_RE.search(status))
            prices = [re.sub(r"\D", "", p) for p in PRICE_RE.findall(_text(tree.body))]
            days = []
            for strong in tree.css("strong"):
                m = DAY_RE.match(_text(strong))
                if not m:
                    continue
                low = m.group(3).lower()
                circuit = next((cname for key, cname in track if re.search(rf"\b{key}\b", low)), None)
                d = make_date(m.group(1), m.group(2), year)
                if circuit and d and (d, circuit) not in days:
                    days.append((d, circuit))
            slug = href.strip("/")
            for n, (d, circuit) in enumerate(sorted(days), 1):
                if d < today:
                    continue
                notes = [f"Day {n} of {len(days)}"] if len(days) > 1 else []
                notes.append("supercar owners' event sold as a package (hotel, dinners); "
                             "road cars only, previous experience of the track required")
                if prices:
                    notes.append("whole event " + " or ".join(f"€{p}" for p in prices[:2])
                                 + (" (with or without hotel room)" if len(prices) > 1 else ""))
                out.append(RawEvent(
                    source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
                    event_date=d, booking_url=BASE_URL + href, title=name.strip(),
                    currency="EUR", sold_out=sold_out, notes="; ".join(notes),
                    session="day", external_id=f"gte-{slug}-{d.isoformat()}",
                    is_package=True, region="EU",
                ))
    return out
