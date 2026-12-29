"""Knockhill Racing Circuit — https://www.knockhill.com/trackdays/carTrackdayEvents

The Scottish circuit's own car track days (open pit lane sessions, track
nights, hot hatch and newcomers sessions), all for the driver's own car.

The "Full Car Trackday List" page gives every published day in date order:

  <div class="eventhead"><h4>February</h4></div>
  <div class="evb tgs" data-7="true"><div class="eventbox nologo">
    <p>Car Track Day Open Pitlane</p>
    <h3><a href="…/trackdays/cartrackdayopenpitlane">Car Trackday Open Session 10-4</a></h3>
    <h5>21st <span class="mob_Hide">February </span><span class="mob_Show"> Feb</span></h5>
    <h5>10.00am - 4.00pm</h5> <h5>Clockwise</h5>
    … <div class="btn btn-more" onclick="showTrackExp(1174)"> Book

The list has no year. It only shows days still to come, in order, so the
year is worked out by walking forward from today. For the nearest days the
site's own day panel is then asked for (the endpoint the calendar on the
Car Trackdays page calls when a date is clicked):

  POST /ajax/getTrackList.php   fix_Id=0  fixcat_Id=7  date=2027-02-21
  <div class="datename spin">Sun 21st February</div>
  <h3>Car Trackday Open Session 10-4</h3>
  <h4>Driver (10-4 Open Pitlane)</h4> <h5> £199.00</h5>

which gives the driver's price, and a weekday that must agree with the date
worked out: a day whose weekday does not fit is left out rather than guessed.

Kept: everything on the car list. Dropped: anything there that names bikes
or a private / club day. Bike track days are a separate list and are not
read. Gift vouchers and the Trackday Club membership are not on the list.

One request for the list and one per day for the nearest eight days (three a
run in December 2026, when only two days were published).

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import asyncio
import re
from datetime import date
import httpx
from selectolax.parser import HTMLParser
from ._base import RawEvent, UA
from ._months import month_number

SOURCE_SLUG = "knockhill"
ORGANISER = "Knockhill Racing Circuit"
CIRCUIT = "Knockhill"
BASE_URL = "https://www.knockhill.com"
LISTING_URL = BASE_URL + "/trackdays/carTrackdayEvents"
BOOKING_URL = BASE_URL + "/trackdays/CarTrackday"
DAY_URL = BASE_URL + "/ajax/getTrackList.php"
CAR_CATEGORY = "7"          # the page's own fixcat_Id for car track days
MAX_DAY_PANELS = 8

DAY_MONTH_RE = re.compile(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})")
EXP_ID_RE = re.compile(r"showTrackExp\((\d+)\)")
START_RE = re.compile(r"(\d{1,2})[.:](\d\d)\s*(am|pm)", re.I)
PRICE_RE = re.compile(r"£\s*(\d+(?:\.\d\d)?)")
NOT_OURS_RE = re.compile(r"\bbike|motorcycle|private|club\s+only|closed", re.I)
FULL_RE = re.compile(r"fully\s+booked|sold\s*out", re.I)
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _key(title: str) -> str:
    return re.sub(r"[^a-z0-9]", "", title.lower())


def _panel(markup: str) -> tuple[str, dict[str, tuple[str | None, bool]]]:
    """A day panel -> (weekday as 'sun', {title key: (driver price, full)})."""
    tree = HTMLParser(markup)
    weekday = _text(tree.css_first(".datename"))[:3].lower()
    options: dict[str, list[tuple[str, str | None, bool]]] = {}
    current = None
    for node in tree.css(".fixname, .eventbox"):
        if "fixname" in (node.attributes.get("class") or ""):
            current = _key(_text(node.css_first("h3")))
            options.setdefault(current, [])
        elif current is not None:
            text = _text(node)
            pm = PRICE_RE.search(text)
            options[current].append((_text(node.css_first("h4")).lower(),
                                     "£" + pm.group(1).removesuffix(".00") if pm else None,
                                     bool(FULL_RE.search(text))))
    classes: dict[str, tuple[str | None, bool]] = {}
    for key, found in options.items():
        priced = [o for o in found if o[1]]
        driver = next((o for o in priced if o[0].startswith("driver")), priced[0] if priced else None)
        classes[key] = (driver[1] if driver else None,
                        bool(found) and all(o[2] for o in found))
    return weekday, classes


async def fetch() -> list[RawEvent]:
    today = date.today()
    async with httpx.AsyncClient(headers={"User-Agent": UA}, follow_redirects=True,
                                 timeout=40.0) as c:
        r = await c.get(LISTING_URL)
        r.raise_for_status()
        tree = HTMLParser(r.text)
        section = tree.css_first("#fullshd")
        if section is None:
            raise RuntimeError("no trackday list section on the Knockhill car trackday list page")

        rows = []
        cursor = today
        for box in section.css(".evb"):
            heads = [_text(h) for h in box.css(".eventbox h5")]
            title = _text(box.css_first(".eventbox h3"))
            category = _text(box.css_first(".eventbox p"))
            id_m = EXP_ID_RE.search(box.html or "")
            dm = DAY_MONTH_RE.search(heads[0]) if heads else None
            month = month_number(dm.group(2)) if dm else None
            if not (id_m and dm and month and title):
                continue
            d = None
            for year in (cursor.year, cursor.year + 1):
                try:
                    cand = date(year, month, int(dm.group(1)))
                except ValueError:
                    continue
                if cand >= cursor:
                    d = cand
                    break
            if d is None:
                continue
            cursor = d
            if NOT_OURS_RE.search(title + " " + category):
                continue
            rows.append({"d": d, "id": id_m.group(1), "title": title, "category": category,
                         "time": heads[1] if len(heads) > 1 else "",
                         "way": heads[2] if len(heads) > 2 else ""})

        panels: dict[date, tuple[str, dict]] = {}
        for d in sorted({row["d"] for row in rows})[:MAX_DAY_PANELS]:
            await asyncio.sleep(0.5)
            try:
                pr = await c.post(DAY_URL, data={"orderid": "", "fix_Id": "0",
                                                 "fixcat_Id": CAR_CATEGORY, "date": d.isoformat()})
                pr.raise_for_status()
                panels[d] = _panel(pr.text)
            except httpx.HTTPError:
                continue

    out: list[RawEvent] = []
    seen: set[str] = set()
    for row in rows:
        d = row["d"]
        weekday, classes = panels.get(d, ("", {}))
        if weekday in WEEKDAYS and WEEKDAYS[d.weekday()] != weekday:
            continue                      # the year worked out does not fit the site's weekday
        price, full = classes.get(_key(row["title"]), (None, False))
        ext = f"knockhill-{row['id']}"
        if ext in seen:
            continue
        seen.add(ext)
        sm = START_RE.search(row["time"])
        start = (int(sm.group(1)) % 12 + (12 if sm.group(3).lower() == "pm" else 0)) if sm else None
        evening = (start is not None and start >= 16) or "night" in row["title"].lower() \
            or "evening" in row["title"].lower()
        notes = "; ".join(x for x in (row["time"], row["way"]) if x) or None
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT, event_date=d,
            booking_url=BOOKING_URL, title=row["title"], price_text=price, currency="GBP",
            sold_out=full, notes=notes, session="evening" if evening else "day",
            external_id=ext, region="UK",
        ))
    return out
