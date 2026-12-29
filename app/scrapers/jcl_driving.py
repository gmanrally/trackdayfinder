"""JCL Driving by FM — https://jcl-by-fm.be/trackevents/

Belgian organiser of own-car track days at Spa-Francorchamps (at least seven
hours of track a day). The old address jcldriving.be sends bookings here.

The track events page is a list:

  <li class="trackdays-item" data-type="trackday">
    <a href=" https://jcl-by-fm.be/trackevents/trackday-juillet/" class="trackdays-link">
      <h3>Trackday Juillet</h3> <time datetime="2027-07-08">08.07.2027</time>

and each day's own page gives the place and the price:

  <div class="events-single_slider_inner">
    <h4><time datetime="2027-03-25">25.03.27</time></h4> <h5>SPA-Francorchamps</h5>
  … <fieldset><legend class="radio_group_title">Prix de base – Mars</legend>
        <input type="radio" data-price="750" …><label>Prix de base - 750 € </label>

The price is the first choice under the "Prix de base" heading (its label
differs from day to day: "Prix de base - 750 €", "Journée - 890 €").

Kept: items of data-type "trackday". Dropped: items of no type (in December
2026 "Gentlemen on Track – Red Bull Ring", another organiser's day resold as
a package with hotel) and the two-day "forfait" when each of its days is
also listed on its own (it is the same two days sold together). The same
list is repeated in the page footer; a day is read once.

The circuit is read from the day's page and a day whose page cannot be read
is left out rather than guessed. Taxi laps and coaching are options on the
form, not separate events.

One request for the list and one per day (four a run in December 2026).
Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import asyncio
import re
from datetime import date
import httpx
from selectolax.parser import HTMLParser
from ._base import RawEvent, UA

SOURCE_SLUG = "jcl_driving"
ORGANISER = "JCL Driving"
LISTING_URL = "https://jcl-by-fm.be/trackevents/"
MAX_DETAILS = 14

CIRCUITS = [("francorchamps", "Spa-Francorchamps"), ("zolder", "Zolder"), ("mettet", "Mettet"),
            ("red bull ring", "Red Bull Ring"), ("spielberg", "Red Bull Ring"),
            ("zandvoort", "Zandvoort"), ("nordschleife", "Nürburgring (Nordschleife)"),
            ("nürburgring", "Nürburgring (Grand Prix)"), ("hockenheim", "Hockenheimring")]

LIST_DATE_RE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(20\d\d)\b")
FULL_RE = re.compile(r"complet\b|sold\s*out|ausgebucht|liste d.attente", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _base_price(page: HTMLParser) -> str | None:
    for fs in page.css("fieldset"):
        if not _text(fs.css_first("legend")).lower().startswith("prix de base"):
            continue
        first = fs.css_first("input[data-price]")
        raw = (first.attributes.get("data-price") or "") if first is not None else ""
        try:
            amount = int(float(raw))
        except ValueError:
            return None
        return f"€{amount}" if amount > 0 else None
    return None


def _list_dates(text: str) -> list[date]:
    found = []
    for day, month, year in LIST_DATE_RE.findall(text):
        try:
            found.append(date(int(year), int(month), int(day)))
        except ValueError:
            pass
    return found


async def fetch() -> list[RawEvent]:
    today = date.today()
    async with httpx.AsyncClient(headers={"User-Agent": UA}, follow_redirects=True,
                                 timeout=40.0) as c:
        r = await c.get(LISTING_URL)
        r.raise_for_status()
        tree = HTMLParser(r.text)
        if tree.css_first(".trackdays-list") is None and not tree.css("li.trackdays-item"):
            raise RuntimeError("no track event list on the JCL Driving track events page")

        singles: dict[str, tuple[date, str]] = {}        # page address -> (day, title)
        packages: list[tuple[str, list[date], str]] = []
        for li in tree.css("li.trackdays-item"):
            link = li.css_first("a[href]")
            href = (link.attributes.get("href") or "").strip() if link else ""
            if (li.attributes.get("data-type") or "").strip().lower() != "trackday" or not href:
                continue
            days = _list_dates(_text(li))
            title = _text(li.css_first("h3"))
            if len(days) == 1:
                singles.setdefault(href, (days[0], title))
            elif len(days) > 1 and href not in {p[0] for p in packages}:
                packages.append((href, days, title))
        covered = {d for d, _ in singles.values()}
        for href, days, title in packages:
            if not all(d in covered for d in days):      # sold only as a package
                for d in days:
                    if d not in covered:
                        singles.setdefault(f"{href}#{d.isoformat()}", (d, title))

        out: list[RawEvent] = []
        seen: set[str] = set()
        fetched = 0
        for href, (d, title) in singles.items():
            if d < today or fetched >= MAX_DETAILS:
                continue
            fetched += 1
            await asyncio.sleep(0.5)
            url = href.split("#")[0]
            try:
                pr = await c.get(url)
                pr.raise_for_status()
            except httpx.HTTPError:
                continue
            page = HTMLParser(pr.text)
            box = page.css_first(".events-single_slider_inner")
            place = (_text(box.css_first("h5")) if box is not None else "").lower()
            circuit = next((name for key, name in CIRCUITS if key in place), None)
            slug = url.rstrip("/").rsplit("/", 1)[-1]
            ext = f"jcl-{slug}-{d.isoformat()}"
            if not circuit or ext in seen:
                continue
            seen.add(ext)
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit, event_date=d,
                booking_url=url, title=title or "Trackday",
                price_text=_base_price(page), currency="EUR",
                sold_out=bool(FULL_RE.search(_text(page.css_first("h1")) + " " + title)),
                session="day", external_id=ext, region="EU",
            ))
    out.sort(key=lambda e: e.event_date)
    return out
