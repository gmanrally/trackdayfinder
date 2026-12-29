"""Tandas Privadas — https://www.tandasprivadas.com/

Spanish organiser (since 2006) of open-pit-lane days for people's own cars,
mostly at Jarama. A day is sold in several lengths (one hour up to the whole
day) and under several labels by driver experience (Tandas Privadas, Luxe
Track Days, Pro Drivers, Master Drivers, Retrotandas for 60s to 80s cars).

The events page itself fills in through JavaScript, but the home page lists
the coming events ("Próximos Eventos") and carries them as structured data:

  <script type="application/ld+json">
  [{"@type": "SportsEvent", "name": "JARAMA…. Tandas Privadas 14.02.2027",
    "startDate": "2027-02-14T11:00:00+01:00", "endDate": "2027-02-14T20:00:00+01:00",
    "eventStatus": "https://schema.org/EventScheduled",
    "location": {"@type": "Place", "name": "Circuito de Madrid Jarama - RACE"},
    "url": "https://www.tandasprivadas.com/eventos/e867bc34-…",
    "offers": {"availability": "https://schema.org/InStock"}}, …]

Kept: every scheduled event in that list. Dropped: cancelled or postponed
ones. Only the date, place, link and availability are read; the description
(which names instructors) is not.

Price: the day is priced by the hours bought and by when you book, so no
single price is given.

One request a run. Written December 2026 when Europa Trackdays began refusing
our scraper.
"""
from __future__ import annotations
import json
import re
import unicodedata
from datetime import date, datetime
import httpx
from selectolax.parser import HTMLParser
from ._base import RawEvent, UA

SOURCE_SLUG = "tandas_privadas"
ORGANISER = "Tandas Privadas"
LISTING_URL = "https://www.tandasprivadas.com/"

# place as the site writes it (accents stripped, lower case) -> our name
CIRCUITS = [("jarama", "Jarama"), ("navarra", "Circuito de Navarra"),
            ("motorland", "Aragon Motorland"), ("aragon", "Aragon Motorland"),
            ("tormo", "Valencia (Ricardo Tormo)"), ("cheste", "Valencia (Ricardo Tormo)"),
            ("montmelo", "Barcelona-Catalunya"), ("catalunya", "Barcelona-Catalunya"),
            ("jerez", "Jerez"), ("monteblanco", "Monteblanco"), ("andaluc", "Andalucia Circuit"),
            ("portim", "Portimão"), ("algarve", "Portimão"), ("estoril", "Estoril"),
            ("calafat", "Calafat"), ("alcarras", "Alcarràs")]

NAME_DATE_RE = re.compile(r"\s*\b\d{1,2}[./]\d{1,2}[./]20\d\d\b\s*")
DOTS_RE = re.compile(r"\s*[….]{2,}\s*")
ID_RE = re.compile(r"/eventos/([0-9a-f-]{8,})")


def _plain(text: str) -> str:
    s = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in s if not unicodedata.combining(ch)).lower()


def _events(markup: str) -> list[dict] | None:
    """The schema.org events on the page; None when the page carries no such block."""
    found, any_block = [], False
    for script in HTMLParser(markup).css('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.text())
        except ValueError:
            continue
        any_block = True
        items = data if isinstance(data, list) else data.get("@graph") or [data]
        found += [i for i in items if isinstance(i, dict) and "Event" in str(i.get("@type"))]
    return found if any_block else None


async def fetch() -> list[RawEvent]:
    async with httpx.AsyncClient(headers={"User-Agent": UA}, follow_redirects=True,
                                 timeout=40.0) as c:
        r = await c.get(LISTING_URL)
        r.raise_for_status()
    events = _events(r.text)
    if events is None:
        if 'id="eventos"' in r.text:
            return []                    # the events section is there, with nothing coming
        raise RuntimeError("no events section on the Tandas Privadas home page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for ev in events:
        status = str(ev.get("eventStatus") or "")
        if "Cancel" in status or "Postpon" in status:
            continue
        try:
            start = datetime.fromisoformat(str(ev.get("startDate") or ""))
            end = datetime.fromisoformat(str(ev.get("endDate") or ev.get("startDate") or ""))
        except ValueError:
            continue
        d = start.date()
        location = ev.get("location") if isinstance(ev.get("location"), dict) else {}
        place = str(location.get("name") or "")
        low = _plain(place + " " + str(ev.get("name") or ""))
        circuit = next((name for key, name in CIRCUITS if key in low), None) or place
        url = str(ev.get("url") or "")
        id_m = ID_RE.search(url)
        if d < today or end.date() != d or not circuit or not id_m:
            continue
        ext = f"tandaspriv-{id_m.group(1)}"
        if ext in seen:
            continue
        seen.add(ext)
        title = DOTS_RE.sub(": ", NAME_DATE_RE.sub(" ", str(ev.get("name") or ""))).strip(" :")
        offers = ev.get("offers") if isinstance(ev.get("offers"), dict) else {}
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit, event_date=d,
            booking_url=url, title=title or "Tandas Privadas", currency="EUR",
            sold_out="SoldOut" in str(offers.get("availability") or ""),
            notes=f"Open pit lane {start:%H:%M} to {end:%H:%M}; sold by the hour or the whole day",
            session="day", external_id=ext, region="EU",
        ))
    out.sort(key=lambda e: e.event_date)
    return out
