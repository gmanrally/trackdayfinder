"""Speed4Fun — https://www.speed4fun.be/speed4fun-calendrier.php

Belgian organiser at the Jules Tacheny circuit in Mettet: car track days and
"Drift On Race Track" days. The calendar page is a flat run of Bootstrap
columns, three per day:

  <div class='col-md-1 py-2' id='131'>2027<div class='cal'><h3>fév</h3>
       <div class='calday'>20</div></div></div>
  <div class='col-md-3 …'><h4>… <span>Trackday Mettet</span></h4>
       <p class='description'>… Mettet</p></div>
  <div class='col-md-3 …'><div class='lightborder'>… 09:00:00 › 17:00:00
       : 315&euro; … member : 285&euro;
       <span class='label label-success'>PLACES DISPONIBLES</span>
       <a href='inscription.php?des=o&id_cal=…'>Inscription</a></div></div>

The month is cut to three or four letters ("avri", "aoû", "octo"), so it is
matched as the start of a month name.

Kept: the track days and the drift days (the drift page says you may bring
your own car). Dropped: anything else the calendar may carry (racing school,
"stage", hire cars), by title. The public price is listed; the member price
goes in the notes.

One request a run. Written December 2026 when Europa Trackdays began
refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import month_number, _plain

SOURCE_SLUG = "speed4fun"
ORGANISER = "Speed4Fun"
BASE_URL = "https://www.speed4fun.be/"
LISTING_URL = BASE_URL + "speed4fun-calendrier.php"

FULL_MONTHS = ("janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout",
               "septembre", "octobre", "novembre", "decembre",
               "january", "february", "march", "april", "may", "june", "july", "august",
               "september", "october", "november", "december")
KEEP_RE = re.compile(r"track\s*day|drift", re.I)
SKIP_RE = re.compile(r"stage|school|[ée]cole|bapt|location|rental|priv|annul|cancel", re.I)
YEAR_RE = re.compile(r"20\d\d")
TIMES_RE = re.compile(r"(\d{1,2}:\d\d)(?::\d\d)?\D+?(\d{1,2}:\d\d)")
PRICE_RE = re.compile(r"(member)?\s*:\s*(\d{2,4})\s*€", re.I)
CIRCUITS = [("mettet", "Mettet"), ("spa", "Spa-Francorchamps"), ("zolder", "Zolder")]


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _month(word: str) -> int | None:
    """'fév', 'avri', 'aoû', 'octo' -> 2, 4, 8, 10."""
    num = month_number(word)
    if num:
        return num
    short = _plain(word)
    if len(short) < 3:
        return None
    hits = {i % 12 + 1 for i, name in enumerate(FULL_MONTHS) if name.startswith(short)}
    return hits.pop() if len(hits) == 1 else None


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    heads = [n for n in tree.css("div.col-md-1") if n.css_first("div.calday")]
    if not heads:
        if "calendrier" in _text(tree.body).lower() or "calendar" in _text(tree.body).lower():
            return []           # the page is there, the season is not entered yet
        raise RuntimeError("no calendar rows on the Speed4Fun calendar page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for head in heads:
        what = head.next
        while what is not None and what.tag != "div":
            what = what.next
        detail = what.next if what is not None else None
        while detail is not None and detail.tag != "div":
            detail = detail.next
        if what is None or detail is None:
            continue
        year_m = YEAR_RE.search(_text(head))
        month = _month(_text(head.css_first("h3")))
        day = _text(head.css_first("div.calday"))
        if not (year_m and month and day.isdigit()):
            continue
        try:
            d = date(int(year_m.group(0)), month, int(day))
        except ValueError:
            continue
        title = _text(what.css_first("h4"))
        if d < today or not KEEP_RE.search(title) or SKIP_RE.search(title):
            continue
        place = _text(what.css_first("p")) or title
        circuit = next((name for key, name in CIRCUITS if key in place.lower()), None)
        if not circuit:
            continue
        body = _text(detail)
        public = member = None
        for m in PRICE_RE.finditer(body):
            if m.group(1):
                member = member or m.group(2)
            else:
                public = public or m.group(2)
        notes = []
        tm = TIMES_RE.search(body)
        if tm:
            notes.append(f"{tm.group(1)} to {tm.group(2)}")
        if member:
            notes.append(f"members €{member}")
        label = _text(detail.css_first("span.label")).lower()
        link = detail.css_first("a[href*='inscription']")
        href = (link.attributes.get("href") or "") if link else ""
        row_id = (head.attributes.get("id") or "").strip()
        ext = f"s4f-{row_id}" if row_id.isdigit() else f"s4f-{d.isoformat()}-{'drift' if 'drift' in title.lower() else 'td'}"
        if ext in seen:
            continue
        seen.add(ext)
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit, event_date=d,
            booking_url=BASE_URL + href if href and not href.startswith("http") else (href or LISTING_URL),
            title=title, price_text=f"€{public}" if public else None, currency="EUR",
            sold_out=bool(re.search(r"complet|sold|full|volzet", label)),
            notes="; ".join(notes) or None, session="day",
            external_id=ext, region="EU",
        ))
    return out
