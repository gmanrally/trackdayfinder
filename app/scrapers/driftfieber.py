"""DriftFieber — https://www.driftfieber.de/ (DriftFieber KG, Weilerswist near Cologne)

Drift courses in the customer's own car: "Winter DriftFieber" on snow and ice
at the Winterfahrcenter Muhr (Lungau, Austria) in January, and "DriftFieber"
evenings on the watered skid surfaces of the ADAC Fahrsicherheitszentrum
Rhein-Erft in Weilerswist through the year. Each course comes as "1st step"
(beginners) and "2nd step".

The site is WordPress with The Events Calendar; the dates on the home page and
on /events are the plugin's events, read here from its public REST feed (two
requests a run):

  /wp-json/tribe/events/v1/events?per_page=50        upcoming events
    {"id": 2094, "title": "Winter DriftFieber (1st step) – 18.01.2027",
     "url": ".../event/winter-driftfieber-1st-step-18-01-2027",
     "start_date": "2027-01-18 00:00:00", "all_day": true,
     "cost_details": {"values": ["619"]},
     "venue": {"venue": "Winterfahrcenter Muhr", ...}, "description": "..."}
  /wp-json/tribe/tickets/v1/tickets?include_post=<event ids>   places left
    {"post_id": 2094, "is_available": true,
     "capacity_details": {"available": 6}}

Kept: events named "... DriftFieber ... 1st/2nd step" at the two venues in
VENUES. The winter days say a hire car can be asked for on site; the default
is your own car, and the notes say so. The Weilerswist evenings run 17:30 to
22:00 and are filed as evening sessions.

Dropped: the "Bundle" events (the same two Muhr days sold together at a
bundle price; the bundle price is quoted in the notes of the days it covers),
vouchers, and anything at a venue not in VENUES.

Two events with the same name, day and venue are two groups of one course and
become one row, places added up.

If the tickets feed cannot be read the rows are still returned, without
places. A day is sold out only when its tickets say no places are left; a
ticket that is merely no longer on sale is noted as "online booking closed".

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import html
import re
from datetime import date, datetime
import httpx
from ._base import RawEvent, UA

SOURCE_SLUG = "driftfieber"
ORGANISER = "DriftFieber"
EVENTS_URL = "https://www.driftfieber.de/wp-json/tribe/events/v1/events?per_page=50"
TICKETS_URL = "https://www.driftfieber.de/wp-json/tribe/tickets/v1/tickets?per_page=50&include_post="
MAX_PAGES = 3

# venue name on the site (lower case, part of it) -> (circuit name, what the surface is)
VENUES = [
    ("muhr", "Muhr", "drift course on snow and ice"),
    # Left out for now: the Weilerswist evenings are on a road-safety centre's skid
    # surface, not a circuit, and Europa Trackdays never listed them. Uncomment to list.
    # ("rhein-erft", "ADAC Fahrsicherheitszentrum Rhein-Erft", "drift course on a watered skid surface"),
]
STEP_RE = re.compile(r"\(?\b(\d(?:st|nd|rd|th))\s*step\)?", re.I)
DATE_TAIL_RE = re.compile(r"\s*[–—-]\s*\d\d\.\d\d\.20\d\d.*$")
SKIP_RE = re.compile(r"bundle|gutschein|voucher|abgesagt|cancel", re.I)


def _when(s: str) -> datetime | None:
    try:
        return datetime.strptime(s or "", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def _cost(ev: dict) -> int | None:
    values = (ev.get("cost_details") or {}).get("values") or []
    try:
        return int(float(str(values[0]).replace(",", "."))) if values else None
    except ValueError:
        return None


async def _places(c: httpx.AsyncClient, ids: list[int]) -> dict[int, list[dict]]:
    """event id -> its tickets. Empty when the feed cannot be read."""
    out: dict[int, list[dict]] = {}
    if not ids:
        return out
    try:
        r = await c.get(TICKETS_URL + ",".join(str(i) for i in ids))
        if r.status_code != 200:
            return out
        for t in r.json().get("tickets") or []:
            out.setdefault(int(t.get("post_id") or 0), []).append(t)
    except (httpx.HTTPError, ValueError, TypeError):
        return {}
    return out


async def fetch() -> list[RawEvent]:
    today = date.today()
    events: list[dict] = []
    async with httpx.AsyncClient(headers={"User-Agent": UA}, follow_redirects=True, timeout=40.0) as c:
        url = EVENTS_URL
        for _ in range(MAX_PAGES):
            r = await c.get(url)
            r.raise_for_status()
            data = r.json()
            if "events" not in data:
                raise RuntimeError("DriftFieber events feed has no 'events' list")
            events.extend(data["events"])
            url = data.get("next_rest_url")
            if not url:
                break

        groups: dict[tuple, dict] = {}
        bundles: list[tuple[date, date, int]] = []
        for ev in events:
            title = html.unescape(ev.get("title") or "")
            start, end = _when(ev.get("start_date")), _when(ev.get("end_date"))
            if start is None:
                continue
            venue = ev.get("venue") or {}
            venue_name = (venue.get("venue") or "") if isinstance(venue, dict) else ""
            place = next((v for v in VENUES if v[0] in html.unescape(venue_name).lower()), None)
            cost = _cost(ev)
            if place and "bundle" in title.lower() and end and cost:
                bundles.append((start.date(), end.date(), cost))
            step = STEP_RE.search(title)
            if place is None or SKIP_RE.search(title) or not step or "driftfieber" not in title.lower():
                continue
            if start.date() < today:
                continue
            name = DATE_TAIL_RE.sub("", title)
            name = " ".join(STEP_RE.sub(lambda m: f"{m.group(1)} step", name).split())
            evening = not ev.get("all_day") and start.hour >= 16
            g = groups.setdefault((start.date(), place[1], name.lower()), {
                "ids": [], "name": name, "place": place, "url": ev.get("url"), "cost": cost,
                "evening": evening, "start": start, "end": end, "all_day": bool(ev.get("all_day")),
                "hire": "leihfahrzeug" in (ev.get("description") or "").lower(),
            })
            g["ids"].append(int(ev["id"]))

        tickets = await _places(c, sorted(i for g in groups.values() for i in g["ids"]))

    out: list[RawEvent] = []
    for (day, circuit, _), g in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][2])):
        mine = [t for i in g["ids"] for t in tickets.get(i, [])]
        left = [(t.get("capacity_details") or {}).get("available") for t in mine]
        left = [n for n in left if isinstance(n, int) and n >= 0]
        sold_out = bool(mine) and len(left) == len(mine) and sum(left) == 0
        closed = bool(mine) and not sold_out and not any(t.get("is_available") for t in mine)

        notes = ["Course, own car" + (" (a hire car can be asked for from the organiser)" if g["hire"] else "")]
        if not g["all_day"] and g["end"]:
            notes.append(f"{g['start']:%H:%M} to {g['end']:%H:%M}")
        deals = sorted((cost, first, last) for first, last, cost in bundles if first <= day <= last)
        if deals:
            cost, first, last = deals[0]
            notes.append(f"also sold as a bundle of both days ({first:%d.%m.} + {last:%d.%m.}) from €{cost}")
        if closed:
            notes.append("online booking closed")
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
            event_date=day, booking_url=g["url"] or "https://www.driftfieber.de/events",
            title=f"{g['name']} ({g['place'][2]})",
            price_text=f"€{g['cost']}" if g["cost"] else None, currency="EUR",
            sold_out=sold_out, spaces_left=0 if sold_out else (sum(left) if left and not closed else None),
            stock_status="Sold Out" if sold_out else None,
            notes="; ".join(notes), session="evening" if g["evening"] else "day",
            external_id=f"driftfieber-{min(g['ids'])}", region="EU",
        ))
    return out
