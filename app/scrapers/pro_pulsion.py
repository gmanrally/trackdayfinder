"""Pro'Pulsion, Circuits de l'Ouest Parisien (Dreux) — https://www.pro-pulsion.com/

The circuit's operator sells driving courses in its own cars and, at
week-ends, two kinds of track day with your own car. Each kind has one page
and gives its dates as a line of text in a heading:

  /pages/essais-libres    TRACK DAY, asphalt, open pit lane
      <h4>1er SEMESTRE 2027 : 7 MArs - 4 AVRIL - 2 MAi - 6 JUIN :</h4>
      a price table: MATIN 119 €, APRES MIDI 149 €, JOURNEE 199 €
  /pages/trackday-glisse  TRACK DAY GLISSE, on a layout set aside for sliding
      <h2>Prochaines dates : dimanche 21 février et Samedi 6 mars 2027</h2>
      one price, 199 €

A date heading is one that holds a single year and at least one "day month"
pair; every pair in it takes that year. The price is for one car and one
driver and does not include the compulsory circuit liability insurance.
Noise limit 95 dB.

Kept: those two pages. Dropped: everything else on the site (GT, single-seater
and drift "stages" in supplied cars, road-safety courses, motorbike courses).
The site also links a PDF table of dates (/files/dates.pdf); it is not read.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import asyncio
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import make_date, month_number

SOURCE_SLUG = "pro_pulsion"
ORGANISER = "Pro'Pulsion"
CIRCUIT = "Circuits de l'Ouest Parisien (Dreux)"
BASE = "https://www.pro-pulsion.com"
# (page, id prefix, title, fixed part of the notes)
PAGES = [
    ("/pages/essais-libres", "trackday", "Track Day, roulage libre",
     "Open pit lane; insurance not included"),
    ("/pages/trackday-glisse", "glisse", "Track Day Glisse",
     "Layout set aside for sliding (glisse), open pit lane; insurance not included"),
]

YEAR_RE = re.compile(r"\b(20\d\d)\b")
DAY_MONTH_RE = re.compile(r"(\d{1,2})(?:er)?\s+([^\W\d_]{3,10})")
PRICE_RE = re.compile(r"(\d{2,4})\s*€")


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _heading_dates(text: str) -> list[date]:
    years = set(YEAR_RE.findall(text))
    if len(years) != 1:
        return []
    year = years.pop()
    out = []
    for day, word in DAY_MONTH_RE.findall(text):
        if month_number(word):
            d = make_date(day, word, year)
            if d:
                out.append(d)
    return out


def _prices(tree) -> dict[str, str]:
    """{'matin': '€119', 'apres midi': '€149', 'journee': '€199'} or {'': '€199'}."""
    found: dict[str, str] = {}
    for row in tree.css("tr"):
        label = _text(row.css_first("td.td-dark")).lower()
        m = PRICE_RE.search(_text(row.css_first("span.new-price")))
        if label and m:
            found[label] = f"€{m.group(1)}"
    if not found:
        m = PRICE_RE.search(_text(tree.css_first("span.new-price")))
        if m:
            found[""] = f"€{m.group(1)}"
    return found


async def fetch() -> list[RawEvent]:
    today = date.today()
    out: list[RawEvent] = []
    recognised = 0
    for n, (path, prefix, title, fixed) in enumerate(PAGES):
        if n:
            await asyncio.sleep(0.5)
        url = BASE + path
        tree = await get_html(url, timeout=40.0)
        if "track day" not in _text(tree.body).lower():
            continue
        recognised += 1
        days: set[date] = set()
        for heading in tree.css("h2, h3, h4"):
            days.update(_heading_dates(_text(heading)))
        prices = _prices(tree)
        whole = prices.get("journee") or prices.get("journée") or prices.get("")
        notes = [fixed]
        halves = [f"{name} only {prices[key]}" for key, name in
                  (("matin", "morning"), ("apres midi", "afternoon"), ("après midi", "afternoon"))
                  if key in prices]
        if halves:
            notes.append(", ".join(halves))
        for d in sorted(days):
            if d < today:
                continue
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
                event_date=d, booking_url=url, title=title,
                price_text=whole, currency="EUR", noise_text="95 dB",
                notes="; ".join(notes), session="day",
                external_id=f"propulsion-{prefix}-{d.isoformat()}", region="EU",
            ))
    if not recognised:
        raise RuntimeError("neither Pro'Pulsion track day page was recognised")
    return out
