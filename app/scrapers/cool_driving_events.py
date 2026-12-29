"""Cool Driving Events — https://www.cooldrivingevents.nl/ (Dutch)

A small Dutch driver-training firm. Its dated products are circuit courses
at the TT Circuit Assen, signed up for through a Formdesk form each:

  Racecursus   three-day race licence course; the KNAF licence exam is taken
               on the last day. The course page (?p=17) says it can be done
               in your own (race) car if it has a roll cage, or in a hired
               race-prepared BMW.
  Masterclass  two-day course for advanced drivers, the follow-on to the
               race course, run twice a year on days two and three of it.
               The form asks for your car and offers a hired BMW as an extra.

Both are taught days in the customer's own car OR a hired one, the customer
chooses, so they are listed and the notes say so.

Where the dates are:

  "Agenda 2027" page (?p=132)
    p > a[href*=formdesk.com]            one line per product on sale:
    "Racecursus Assen – 17,18 en 19 maart (Nog 8 plekken beschikbaar)"
    "Masterclass Assen – 18 en 19 maart (Volgeboekt)"
    No year on the line, and only the next edition is shown.

  the Formdesk form each line links to
    input[value="3-Daagse Racecursus 17,18 en 19 maart 2027"]   every edition
    input[value="3-Daagse Racecursus 3,4 en 5 november 2027"]   that can be booked
    input[value="(+ € 2000,00 ) Racecursus"]                    the price
    input[value="(+ € 2250,00) BMW E36 325i 192pk"]             car hire, extra

So the agenda names the forms and gives the places left; the forms give the
dates with their year and the price. Three requests a run (agenda + one per
form; never more than MAX_FORMS forms).

A course of several days is ONE event on its first day, with end_date on
its last.

Kept: the two products above. Dropped: a form on the agenda that is not one
of them (it would need reading first: own car or theirs?), and any line whose
place is not Assen. The site's other trainings (Bochten Training, Drift
Training, Rally Training, Verhoogde Rijvaardigheidstraining) carry no dates:
they are run on request.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import asyncio
import re
from datetime import date
from typing import Optional
from selectolax.parser import HTMLParser, Node
from ._base import RawEvent, get_html
from ._months import month_number

SOURCE_SLUG = "cool_driving_events"
ORGANISER = "Cool Driving Events"
AGENDA_URL = "https://www.cooldrivingevents.nl/?p=132"
FORM_HOST = "formdesk.com"
MAX_FORMS = 6
CIRCUIT = "TT Circuit Assen"

# Formdesk form name -> what it is. Only forms read and judged by hand.
PRODUCTS = {
    "RACECURSUS": {
        "key": "racecursus",
        "name": "Racecursus Assen",
        "what": "race licence course",
        "page": "https://www.cooldrivingevents.nl/?p=17",
        "notes": "{n}-day race licence course, KNAF licence exam on the last day. "
                 "Own car must have a roll cage",
    },
    "MASTERCLASS": {
        "key": "masterclass",
        "name": "Masterclass Assen",
        "what": "advanced circuit course",
        "page": AGENDA_URL,
        "notes": "{n}-day masterclass for advanced drivers, the follow-on to "
                 "the race licence course",
    },
}

# "17,18 en 19 maart 2027" | "18 en 19 maart" | "4 en 5 november 2027"
DAYS_RE = re.compile(
    r"(\d{1,2}(?:\s*(?:,|en|&|t/m|-|–)\s*\d{1,2})*)\s+([^\W\d_]{3,10})(?:\s+(20\d\d))?")
# "(+ € 2000,00 ) Racecursus" | "(+ € 1600) BMW E36 325i 192pk"
PRICE_RE = re.compile(r"\(\s*\+\s*€\s*([\d.]+)(?:,(\d{2}))?\s*\)\s*(.*)")
LEFT_RE = re.compile(r"nog\s+(\d+)\s+(?:plek|plaats)", re.I)
SOLD_OUT_RE = re.compile(r"volgeboekt|uitverkocht|\bvol\b|geen\s+plek", re.I)
HIRE_RE = re.compile(r"bmw|huur", re.I)


def _text(node: Optional[Node]) -> str:
    return " ".join(node.text(separator=" ", strip=True).split()) if node else ""


def _span(text: str, default_year: Optional[int] = None) -> Optional[tuple[date, date]]:
    """(first day, last day) from a Dutch list of days in one month. None
    when the text holds no such list, or more than one (a course across two
    months is not guessed at)."""
    hits = [m for m in DAYS_RE.finditer(text or "") if month_number(m.group(2))]
    if len(hits) != 1:
        return None
    m = hits[0]
    days = [int(n) for n in re.findall(r"\d{1,2}", m.group(1))]
    year = int(m.group(3)) if m.group(3) else default_year
    month = month_number(m.group(2))
    if not year or not month:
        return None
    try:
        first, last = date(year, month, days[0]), date(year, month, days[-1])
    except ValueError:
        return None
    return (first, last) if last >= first else None


def _agenda(tree: HTMLParser) -> dict[str, list[str]]:
    """Form address -> the agenda lines that link to it."""
    out: dict[str, list[str]] = {}
    for a in tree.css("a[href]"):
        href = (a.attributes.get("href") or "").strip()
        if FORM_HOST not in href:
            continue
        line = a.parent
        while line is not None and line.tag not in ("p", "li", "tr", "div"):
            line = line.parent
        out.setdefault(href, []).append(_text(line))
    return out


def _form(tree: HTMLParser) -> tuple[list[tuple[date, date]], list[tuple[int, str]]]:
    """The form's bookable editions and its priced options (euros, label)."""
    spans: list[tuple[date, date]] = []
    prices: list[tuple[int, str]] = []
    for node in tree.css("input[value]"):
        value = " ".join((node.attributes.get("value") or "").split())
        pm = PRICE_RE.match(value)
        if pm:
            prices.append((int(pm.group(1).replace(".", "")), pm.group(3).strip()))
            continue
        span = _span(value)
        if span and span not in spans:
            spans.append(span)
    return spans, prices


async def fetch() -> list[RawEvent]:
    tree = await get_html(AGENDA_URL)
    lines = _agenda(tree)
    if not lines:
        if not any("agenda" in _text(h).lower() for h in tree.css("h1")):
            raise RuntimeError("Cool Driving Events: no agenda on the page — "
                               "the site has changed")
        return []
    heading = next((_text(h) for h in tree.css("h1") if "agenda" in _text(h).lower()), "")
    ym = re.search(r"20\d\d", heading)
    agenda_year = int(ym.group()) if ym else None

    out: list[RawEvent] = []
    known = editions = 0
    today = date.today()
    for form_url, texts in list(lines.items())[:MAX_FORMS]:
        product = PRODUCTS.get(form_url.rstrip("/").rsplit("/", 1)[-1].upper())
        if not product:
            continue
        if not any("assen" in t.lower() for t in texts):
            continue                     # moved to a place this has not seen
        known += 1
        await asyncio.sleep(0.5)
        spans, prices = _form(await get_html(form_url))
        editions += len(spans)

        course = next((p for p, label in prices
                       if product["key"] in label.lower()), None)
        hire = min((p for p, label in prices if HIRE_RE.search(label)), default=None)

        # What the agenda says about the edition it shows, by first day.
        state: dict[tuple[int, int], str] = {}
        for t in texts:
            shown = _span(t, agenda_year or today.year)
            if shown:
                state[(shown[0].month, shown[0].day)] = t

        for first, last in spans:
            if last < today:
                continue
            n = (last - first).days + 1
            line = state.get((first.month, first.day), "")
            if agenda_year and first.year != agenda_year:
                line = ""
            sold_out = bool(SOLD_OUT_RE.search(line))
            lm = LEFT_RE.search(line)
            left = int(lm.group(1)) if lm and not sold_out else None

            parts = ["Course, own car: " + product["notes"].format(n=n)]
            parts.append("a race-prepared BMW can be hired instead"
                         + (f" (from €{hire} extra)" if hire else ""))
            notes = "; ".join(parts) + "."
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER,
                circuit_raw=CIRCUIT, event_date=first,
                booking_url=product["page"],
                title=f"{product['name']} ({n}-day {product['what']})",
                price_text=f"€{course}" if course else None,
                currency="EUR", region="EU",
                sold_out=sold_out, spaces_left=0 if sold_out else left,
                spaces_text=f"{left} places left" if left is not None else None,
                stock_status="Sold Out" if sold_out else None,
                notes=notes, session="day",
                external_id=f"cool-{product['key']}-{first.isoformat()}",
                end_date=last if last > first else None,
            ))
    if known and not editions:
        raise RuntimeError("Cool Driving Events: the sign-up forms list no "
                           "dates — the forms have changed")
    return out
