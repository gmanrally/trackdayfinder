"""CMF Kranzberg e.V. — https://www.cmf-kranzberg.de/

Bavarian motor sport club that hires a circuit twice a year for an own-car
track day weekend (Slovakiaring in spring, Salzburgring in autumn). The
entry form prices members and non-members alike, so anyone may book.

Two places carry the dates, and both are read:

1. The yearly plan, /veranstaltungen/, a table of everything the club does:

     <table class="events minitext">
       <tr><td class="nday">Sa.</td><td class="ndate">25. April 2026</td>
           <td class="ntext">Frühjahrsveranstaltung Slovakiaring</td><td class="ntime">7:00</td></tr>

   Kept: rows that name a circuit. Dropped: the arrival evening before
   ("Anreise … mit Fahrzeugabnahme"), another club's days that the plan
   merely passes on ("Gordini Club/MSC Bavaria … Varano"), and all the club
   life (Stammtisch, Weihnachtsfeier, outings).

2. The entry form the home page links to, /kontakt/anmeldung-<circuit>.php:

     <h1>Anmeldung zum Trackday auf dem Slovakiaring am 24-25.04.2027</h1>
     <label …> 1 Tage Nichtmitglieder 495€*</label>
     <label …> 2 Tage Nichtmitglieder 895€*</label>

   This gives the days before the yearly plan is renewed, and the price. A
   day found in both places is listed once, linked to the entry form.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import asyncio
import re
from datetime import date, timedelta
import httpx
from selectolax.parser import HTMLParser
from ._base import RawEvent, UA
from ._months import find_date

SOURCE_SLUG = "cmf_kranzberg"
ORGANISER = "CMF Kranzberg"
BASE_URL = "https://www.cmf-kranzberg.de"
PLAN_URL = BASE_URL + "/veranstaltungen/"

CIRCUITS = [
    ("slovakia", "Slovakia Ring"), ("salzburgring", "Salzburgring"),
    ("pannonia", "Pannonia-Ring"), ("red bull", "Red Bull Ring"), ("brno", "Brno"),
    ("brünn", "Brno"), ("hockenheim", "Hockenheim"), ("most", "Most"),
]
FORM_RE = re.compile(r"/kontakt/anmeldung-[a-z0-9-]+\.php")
SKIP_ROW_RE = re.compile(r"anreise|gordini|msc\b|abgesagt|entfällt", re.I)
# "am 24-25.04.2027", "am 9. und 10.10.2027", "am 24.04.2027"
RANGE_RE = re.compile(r"(\d{1,2})\.?\s*(?:-|–|bis|und|\+|/)\s*(\d{1,2})\.(\d{1,2})\.(20\d\d)")
SINGLE_RE = re.compile(r"(\d{1,2})\.(\d{1,2})\.(20\d\d)")
ONE_DAY_RE = re.compile(r"1\s*Tag\w*\s+Nichtmitglieder\D{0,3}(\d{2,5})\s*€", re.I)
TWO_DAY_RE = re.compile(r"2\s*Tag\w*\s+Nichtmitglieder\D{0,3}(\d{2,5})\s*€", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _circuit(text: str) -> str | None:
    low = text.lower()
    return next((name for key, name in CIRCUITS if key in low), None)


def _heading_days(text: str) -> list[date]:
    try:
        m = RANGE_RE.search(text)
        if m:
            first = date(int(m.group(4)), int(m.group(3)), int(m.group(1)))
            last = date(int(m.group(4)), int(m.group(3)), int(m.group(2)))
            if first <= last and (last - first).days <= 4:
                return [first + timedelta(days=n) for n in range((last - first).days + 1)]
            return []
        m = SINGLE_RE.search(text)
        return [date(int(m.group(3)), int(m.group(2)), int(m.group(1)))] if m else []
    except ValueError:
        return []


async def fetch() -> list[RawEvent]:
    today = date.today()
    days: dict[tuple[date, str], dict] = {}
    found_structure = False
    async with httpx.AsyncClient(headers={"User-Agent": UA}, follow_redirects=True, timeout=40.0) as c:
        # 1. the yearly plan
        r = await c.get(PLAN_URL)
        r.raise_for_status()
        rows = HTMLParser(r.text).css("table.events tr")
        if rows:
            found_structure = True
        for row in rows:
            what = _text(row.css_first("td.ntext"))
            d = find_date(_text(row.css_first("td.ndate")))
            circuit = _circuit(what)
            if not d or not circuit or SKIP_ROW_RE.search(what):
                continue
            days[(d, circuit)] = {"url": PLAN_URL, "price": None, "two": None}

        # 2. the entry forms linked from the home page
        await asyncio.sleep(0.5)
        r = await c.get(BASE_URL + "/")
        r.raise_for_status()
        forms = sorted(set(FORM_RE.findall(r.text)))[:3]
        for path in forms:
            await asyncio.sleep(0.5)
            fr = await c.get(BASE_URL + path)
            if fr.status_code != 200:
                continue
            tree = HTMLParser(fr.text)
            heading = next((_text(h) for h in tree.css("h1") if SINGLE_RE.search(_text(h))), "")
            circuit = _circuit(heading + " " + path)
            if not heading or not circuit:
                continue
            found_structure = True
            body = _text(tree.body)
            one, two = ONE_DAY_RE.search(body), TWO_DAY_RE.search(body)
            for d in _heading_days(heading):
                days[(d, circuit)] = {"url": BASE_URL + path, "price": one.group(1) if one else None,
                                      "two": two.group(1) if two else None}

    if not found_structure:
        raise RuntimeError("neither the yearly plan table nor an entry form on the CMF Kranzberg site")

    out: list[RawEvent] = []
    for (d, circuit), info in sorted(days.items()):
        if d < today:
            continue
        # position within a run of consecutive days at the same circuit
        before = after = 0
        while (d - timedelta(days=before + 1), circuit) in days:
            before += 1
        while (d + timedelta(days=after + 1), circuit) in days:
            after += 1
        total = before + after + 1
        notes = []
        if total > 1:
            notes.append(f"Day {before + 1} of {total}")
        if info["price"]:
            notes.append("price for one day" + (f"; both days €{info['two']}" if info["two"] and total == 2 else ""))
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
            event_date=d, booking_url=info["url"], title="Trackday",
            price_text=f"€{info['price']}" if info["price"] else None, currency="EUR",
            notes="; ".join(notes) or None, session="day",
            external_id=f"cmf-{d.isoformat()}-{circuit.lower().replace(' ', '-')}", region="EU",
        ))
    return out
