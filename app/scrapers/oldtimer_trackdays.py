"""Oldtimer Trackdays — https://www.oldtimertrackdays.de/

German organiser of track days and festivals for classic cars, youngtimers,
race cars, formula cars and prototypes; no race licence needed. The season
is published twice on the home page, and both are read (the home page is
used rather than /trackdays-2027, which shows the same block, because its
address does not change with the year):

  the calendar block
    <section id="otd-calendar-2027"> … <h2>Termine <span>2027</span></h2>
      <article class="otd-event">
        <div class="otd-date">09.–11.04.</div>
        <h4>Frühzündung · Oschersleben</h4>
        <p>Oldtimer, Youngtimer, Piccolo, Rennwagen, Formel & Prototypen</p>

  the "Termine 2027" menu, one link per event page
    <a class="unifiednav__item" href="/18--20-06-2027-schleizer-dreieck">
      18.-20.06.27 Schleizer Dreieck</a>

The calendar has the vehicle groups and every event; the menu has the link
to the event's own page. The two do not always give the same span (the
calendar had the Friday of the Oschersleben weekend that the menu left out,
the menu had the Friday at Schleiz that the calendar left out, and each
event page agreed with the longer one), so entries at the same circuit whose
days overlap or touch are treated as one event covering all those days.

Kept: every dated entry at a circuit we can name, one row per day, with the
vehicle groups in the notes. They are all own-car days, though many are
limited to classics by year of build. No prices: they are only on the event
pages, which are each laid out by hand.

Left out: entries that are not at a circuit (the Bremen Classic Motorshow
stand) and the Piccolo Cup endurance races, which had no dates yet.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date, timedelta
from ._base import RawEvent, get_html

SOURCE_SLUG = "oldtimer_trackdays"
ORGANISER = "Oldtimer Trackdays"
BASE_URL = "https://www.oldtimertrackdays.de"
LISTING_URL = BASE_URL + "/"

CIRCUITS = [
    (re.compile(r"bilster", re.I), "Bilster Berg", "bilster-berg"),
    (re.compile(r"oschersleben", re.I), "Oschersleben", "oschersleben"),
    (re.compile(r"meppen", re.I), "Meppen Racepark", "meppen"),
    (re.compile(r"\bmost\b", re.I), "Most", "most"),
    (re.compile(r"schleiz", re.I), "Schleizer Dreieck", "schleiz"),
    (re.compile(r"salzburgring", re.I), "Salzburgring", "salzburgring"),
    (re.compile(r"lausitz", re.I), "Lausitzring", "lausitzring"),
    (re.compile(r"nordschleife", re.I), "Nürburgring (Nordschleife)", "nordschleife"),
    (re.compile(r"n[uü]e?rburgring", re.I), "Nürburgring (Grand Prix)", "nuerburgring-gp"),
    (re.compile(r"\bspa\b", re.I), "Spa-Francorchamps", "spa"),
    (re.compile(r"hockenheim", re.I), "Hockenheim", "hockenheim"),
    (re.compile(r"zolder", re.I), "Zolder", "zolder"),
    (re.compile(r"padborg", re.I), "Padborg Park", "padborg"),
    (re.compile(r"spreewald", re.I), "Spreewaldring", "spreewaldring"),
    (re.compile(r"d[oö]e?lln", re.I), "Groß Dölln", "gross-doelln"),
    (re.compile(r"sachsenring", re.I), "Sachsenring", "sachsenring"),
    (re.compile(r"assen", re.I), "TT Circuit Assen", "assen"),
]
DASH = r"\s*[–—-]\s*"
YEAR = r"(?:(20\d\d|\d\d)\b)?"
# "30.04.–01.05.", "09.–11.04.", "07.03.", each with an optional year after it
SPAN_RES = [
    re.compile(r"^\s*(\d{1,2})\.(\d{1,2})\." + DASH + r"(\d{1,2})\.(\d{1,2})\." + YEAR),
    re.compile(r"^\s*(\d{1,2})\." + DASH + r"(\d{1,2})\.(\d{1,2})\." + YEAR),
    re.compile(r"^\s*(\d{1,2})\.(\d{1,2})\." + YEAR),
]


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _span(text: str, default_year: int | None) -> tuple[list[date], str]:
    """(the days a leading date or date range covers, the text after it)."""
    for n, pattern in enumerate(SPAN_RES):
        m = pattern.match(text)
        if not m:
            continue
        g = m.groups()
        if n == 0:
            d1, m1, d2, m2 = g[0], g[1], g[2], g[3]
        elif n == 1:
            d1, m1, d2, m2 = g[0], g[2], g[1], g[2]
        else:
            d1, m1, d2, m2 = g[0], g[1], g[0], g[1]
        year = int(g[-1]) if g[-1] else default_year
        if not year:
            return [], text
        if year < 100:
            year += 2000
        try:
            first, last = date(year, int(m1), int(d1)), date(year, int(m2), int(d2))
        except ValueError:
            return [], text
        if not 0 <= (last - first).days <= 4:
            return [], text
        return [first + timedelta(days=k) for k in range((last - first).days + 1)], text[m.end():].strip()
    return [], text


def _circuit(text: str):
    return next(((name, slug) for pattern, name, slug in CIRCUITS if pattern.search(text)), None)


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)

    # Each sighting: circuit, slug, days, title, vehicle groups, link.
    sightings: list[dict] = []
    structure = 0
    for section in tree.css("section[id^=otd-calendar]"):
        ym = (re.search(r"20\d\d", _text(section.css_first("h2")))
              or re.search(r"20\d\d", section.attributes.get("id") or ""))
        year = int(ym.group(0)) if ym else None
        for art in section.css("article.otd-event"):
            structure += 1
            days, _ = _span(_text(art.css_first(".otd-date")), year)
            heading = _text(art.css_first("h4"))
            hit = _circuit(heading)
            if days and hit:
                sightings.append({"circuit": hit[0], "slug": hit[1], "days": set(days),
                                  "title": heading.replace(" · ", ", "), "nav_title": None,
                                  "groups": _text(art.css_first("p")), "href": None})
    seen_links: set[str] = set()
    for a in tree.css("a.unifiednav__item[href]"):
        href = a.attributes.get("href") or ""
        days, name = _span(_text(a), None)
        if not days or href in seen_links:
            continue
        seen_links.add(href)
        structure += 1
        hit = _circuit(name)
        if hit:
            sightings.append({"circuit": hit[0], "slug": hit[1], "days": set(days),
                              "title": None, "nav_title": name, "groups": "",
                              "href": BASE_URL + href if href.startswith("/") else href})
    if not structure:
        raise RuntimeError("no calendar entries or dated menu links on the Oldtimer Trackdays page")

    # Same circuit, days overlapping or touching: one event.
    events: list[dict] = []
    for s in sorted(sightings, key=lambda x: (x["circuit"], min(x["days"]))):
        last = events[-1] if events else None
        near = s["days"] | {d + timedelta(days=1) for d in s["days"]} | {d - timedelta(days=1) for d in s["days"]}
        if last and last["circuit"] == s["circuit"] and last["days"] & near:
            last["days"] |= s["days"]
            for key in ("title", "nav_title", "groups", "href"):
                last[key] = last[key] or s[key]
        else:
            events.append(dict(s))

    today = date.today()
    out: list[RawEvent] = []
    for ev in sorted(events, key=lambda x: min(x["days"])):
        days = sorted(ev["days"])
        for n, d in enumerate(days, start=1):
            if d < today:
                continue
            notes = [ev["groups"]] if ev["groups"] else []
            if len(days) > 1:
                notes.append(f"Day {n} of {len(days)}")
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=ev["circuit"],
                event_date=d, booking_url=ev["href"] or LISTING_URL,
                title=ev["nav_title"] or ev["title"] or "Trackday",
                currency="EUR", notes="; ".join(notes) or None, session="day",
                external_id=f"otd-{ev['slug']}-{d.isoformat()}", region="EU",
            ))
    return out
