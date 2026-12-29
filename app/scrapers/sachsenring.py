"""Fahrsicherheitszentrum Sachsenring — https://www.sachsenring.de/sportfahrertraining/pkw-sportfahrprogramme/trackday/

The driving centre at the Sachsenring sells its own car programmes. Their
dates are on one overview page per year,
/sportfahrertraining/pkw-sportfahrprogramme/terminuebersicht-2027-fuer-pkw-sportfahrprogramme/,
a run of headings and small tables:

  <h2><u>Drift-Trackday</u></h2>
  <h3>JULI 2027</h3>
  <table class="contenttable">
    <tr><td>TERMINE</td><td>BUCHUNGSSTAND</td></tr>
    <tr><td>23.07. (Freitag)</td>
        <td>Plätze FREI - <a href="…/buchungsformular/?termin=…">zur BUCHUNGSANFRAGE</a></td></tr>
                                              (or "AUSGEBUCHT" when full)

The address of that page changes with the year, so the Trackday page, whose
address does not, is read first: it links to the overview and carries the
Trackday price ("pro Person NUR mit eigenem Auto 596,50 €"). The
Drift-Trackday page gives its own-car price the same way. Three requests.

Kept, by heading:
  Trackday        free driving in your own car on the Grand Prix circuit
  Drift-Trackday  free drifting in your own car on the watered circuit
Both ask for an earlier course (a circuit training for the Trackday, a
Perfektions-Drifttraining here for the Drift-Trackday); that is in the notes.
The booking link is the programme's own page, not the row's pre-filled
request form: one of those carried the wrong date when this was written.

Kept since the owner's ruling of 29 December 2026 that courses in your own car
are listed:
  Drifttraining              one-day drift course on the watered handling
                             course, your own car or one hired from the centre
  Perfektions-Drifttraining  the advanced drift course, same choice of car
  Rennstreckentraining       circuit driving course on the Grand Prix circuit,
                             own car only
Each programme's own page gives its own-car price, so a run makes one request
per programme that has a coming date: six at most.

Left out: AREA M Track Drift Experience, driven in the centre's BMW M cars,
and "Trackday on Ice (Österreich)", which is not at the Sachsenring and whose
venue the page does not name.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import asyncio
import re
from datetime import date
from ._base import RawEvent, get_html

SOURCE_SLUG = "sachsenring"
ORGANISER = "Fahrsicherheitszentrum Sachsenring"
CIRCUIT = "Sachsenring"
BASE_URL = "https://www.sachsenring.de"
PROGRAMMES = BASE_URL + "/sportfahrertraining/pkw-sportfahrprogramme"
TRACKDAY_URL = PROGRAMMES + "/trackday/"
DRIFT_URL = PROGRAMMES + "/drift-trackday/"
DRIFT_COURSE_URL = PROGRAMMES + "/drifttraining/"
DRIFT_ADVANCED_URL = PROGRAMMES + "/perfektions-drifttraining/"
CIRCUIT_COURSE_URL = PROGRAMMES + "/rennstreckentraining/"

# heading on the overview page (lower case) -> (id part, title, programme page, note)
KEEP = {
    "trackday": ("trackday", "Trackday (free driving on the Grand Prix circuit)", TRACKDAY_URL,
                 "own car, two groups; at least one circuit training course is required beforehand"),
    "drift-trackday": ("drift", "Drift-Trackday (free drifting on the watered circuit)", DRIFT_URL,
                       "own car; a Perfektions-Drifttraining at the Sachsenring is required beforehand"),
    "drifttraining": ("driftkurs", "Drifttraining (drift course)", DRIFT_COURSE_URL,
                      "Course, own car or one hired from the centre: a day on the watered handling "
                      "course, at most 8 cars; a car basic training course is required beforehand"),
    "perfektions-drifttraining": ("perfdrift", "Perfektions-Drifttraining (advanced drift course)",
                                  DRIFT_ADVANCED_URL,
                                  "Course, own car or one hired from the centre; a Sachsenring "
                                  "Drifttraining is required beforehand"),
    "rennstreckentraining": ("rennkurs", "Rennstreckentraining (circuit driving course)", CIRCUIT_COURSE_URL,
                             "Course, own car only: taught laps of the Grand Prix circuit, helmet required"),
}
OWN_CAR_RE = re.compile(r"eigene[mns]\s+auto", re.I)
OVERVIEW_RE = re.compile(r"/terminuebersicht-(20\d\d)-fuer-pkw-sportfahrprogramme/?")
DAY_RE = re.compile(r"^\s*(\d{1,2})\.(\d{1,2})\.\s*(.*)$")
PRICE_RE = re.compile(r"(\d[\d.]*)(?:,(\d\d))?(?:,-)?\s*€")
FULL_RE = re.compile(r"ausgebucht|ausverkauft|warteliste", re.I)
CANCELLED_RE = re.compile(r"abgesagt|entfällt|storniert", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _own_car_price(tree) -> str | None:
    """'596.50' from the price table row that says 'mit eigenem Auto'."""
    for row in tree.css("table tr"):
        line = _text(row)
        if OWN_CAR_RE.search(line):
            m = PRICE_RE.search(line)
            if m:
                whole = m.group(1).replace(".", "")
                return f"{whole}.{m.group(2)}" if m.group(2) and m.group(2) != "00" else whole
    return None


async def fetch() -> list[RawEvent]:
    today = date.today()
    trackday_page = await get_html(TRACKDAY_URL, timeout=40.0)
    overviews: dict[int, str] = {}
    for a in trackday_page.css("a[href]"):
        href = a.attributes.get("href") or ""
        m = OVERVIEW_RE.search(href)
        if m and int(m.group(1)) >= today.year:
            overviews[int(m.group(1))] = (BASE_URL + href if href.startswith("/") else href).split("?")[0]
    if not overviews:
        raise RuntimeError("no link to a dates overview on the Sachsenring Trackday page")

    found: list[tuple] = []     # (kind, date, annotation, full)
    sections = 0
    for page_year, url in sorted(overviews.items())[:2]:
        await asyncio.sleep(0.5)
        tree = await get_html(url, timeout=40.0)
        for h2 in tree.css("h2"):
            kind = _text(h2).lower()
            if kind not in KEEP:
                continue
            sections += 1
            year = page_year
            node = h2.next
            while node is not None and node.tag != "h2":
                if node.tag == "h3":
                    ym = re.search(r"20\d\d", _text(node))
                    year = int(ym.group(0)) if ym else page_year
                elif node.tag == "table":
                    for row in node.css("tr"):
                        cells = row.css("td")
                        dm = DAY_RE.match(_text(cells[0])) if len(cells) >= 2 else None
                        if not dm:
                            continue
                        state = _text(cells[1])
                        try:
                            d = date(year, int(dm.group(2)), int(dm.group(1)))
                        except ValueError:
                            continue
                        if CANCELLED_RE.search(state):
                            continue
                        extra = re.sub(r"\([^)]*\)", "", dm.group(3)).strip()
                        found.append((kind, d, extra, bool(FULL_RE.search(state))))
                node = node.next
    if not sections:
        raise RuntimeError("none of the known programme sections on the Sachsenring dates overview")

    prices = {"trackday": _own_car_price(trackday_page)}
    for kind in KEEP:
        if kind == "trackday" or not any(k == kind and d >= today for k, d, *_ in found):
            continue
        await asyncio.sleep(0.5)
        try:
            prices[kind] = _own_car_price(await get_html(KEEP[kind][2], timeout=40.0))
        except Exception:
            pass        # the dates still stand without a price

    out: list[RawEvent] = []
    seen: set[str] = set()
    for kind, d, extra, full in found:
        slug, title, page, note = KEEP[kind]
        ext = f"sr-{slug}-{d.isoformat()}"
        if d < today or ext in seen:
            continue
        seen.add(ext)
        notes = [note]
        if extra:
            notes.append(f'marked "{extra}" on the dates page')
        price = prices.get(kind)
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
            event_date=d, booking_url=page, title=title,
            price_text=f"€{price}" if price else None, currency="EUR",
            sold_out=full, notes="; ".join(notes), session="day",
            external_id=ext, region="EU",
        ))
    return out
