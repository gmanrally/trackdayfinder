"""Driving Center Groß Dölln — https://drivingcenter.de/freies-fahren/freies-fahren-pkw-track-days/

Driver training centre with a circuit on the old airfield north of Berlin.
Its "Track Day für PKW mit Straßenzulassung" (road-legal cars, own car, run
in two groups that take turns of 30 minutes) is sold through the centre's
booking shop. Category 12 of the shop is exactly those days, as one table
that the server renders in full (page size 50):

  <div id="Grid"><table> …
    <tr><td>Track Day für PKW mit Straßenzulassung</td>
        <td>24.04.2027 08:00</td><td>24.04.2027 18:00</td>
        <td>T3 A+B+C Gruppe 1</td><td>Templin OT Groß Dölln</td>
        <td><label>16</label></td>      places left
        <td>350,00 €</td><td>2078</td></tr>      price, shop id

Each day appears once per group. The groups are joined into one event per
day: places left are added up, and the day is sold out only when every group
is at nought.

Kept: category 12 rows whose name says "Track Day". Nothing else is read:
the driver training courses and the motorbike days are other categories.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html

SOURCE_SLUG = "gross_doelln"
ORGANISER = "Driving Center Groß Dölln"
SHOP_URL = "https://booking.drivingcenter.de/DC.BookingApp"
LISTING_URL = SHOP_URL + "/Event/EventListByCategory?id=12"
CIRCUIT = "Groß Dölln"

DATE_RE = re.compile(r"(\d{2})\.(\d{2})\.(20\d\d)(?:\s+(\d{2}):(\d{2}))?")
PRICE_RE = re.compile(r"(\d{1,3}(?:\.\d{3})*|\d+)(?:,(\d{2}))?\s*€")
GROUP_RE = re.compile(r"Gruppe\s*(\d+)", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    grid = tree.css_first("#Grid table")
    if grid is None:
        raise RuntimeError("no event grid on the Groß Dölln booking page")

    today = date.today()
    days: dict[date, list[dict]] = {}
    for row in grid.css("tr"):
        cells = row.css("td")
        if len(cells) < 8:
            continue                    # the header row, or an empty-grid notice
        name = _text(cells[0])
        if "track day" not in name.lower():
            continue
        m = DATE_RE.search(_text(cells[1]))
        if not m:
            continue
        try:
            d = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            continue
        if d < today:
            continue
        places = _text(cells[5].css_first("label")) or _text(cells[5])
        pm = PRICE_RE.search(_text(cells[6]))
        gm = GROUP_RE.search(_text(cells[3]))
        end = DATE_RE.search(_text(cells[2]))
        days.setdefault(d, []).append({
            "name": name,
            "group": gm.group(1) if gm else None,
            "places": int(places) if places.isdigit() else None,
            "price": int(pm.group(1).replace(".", "")) if pm else None,
            "id": _text(cells[7]),
            "hours": (f"{m.group(4)}:{m.group(5)} to {end.group(4)}:{end.group(5)}"
                      if m.group(4) and end and end.group(4) else None),
        })

    out: list[RawEvent] = []
    for d in sorted(days):
        groups = sorted(days[d], key=lambda g: g["group"] or "")
        known = [g["places"] for g in groups if g["places"] is not None]
        left = sum(known) if len(known) == len(groups) else None
        prices = [g["price"] for g in groups if g["price"]]
        # Send the visitor to a group that still has room.
        best = next((g for g in groups if g["places"]), groups[0])
        notes = ["Road-legal cars only"]
        if len(groups) > 1:
            notes.append(f"{len(groups)} groups taking turns")
        if groups[0]["hours"]:
            notes.append(groups[0]["hours"])
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
            event_date=d,
            booking_url=(f"{SHOP_URL}/Event/Details?id={best['id']}" if best["id"].isdigit() else LISTING_URL),
            title="Track Day für PKW mit Straßenzulassung",
            price_text=f"€{min(prices)}" if prices else None, currency="EUR",
            sold_out=left == 0, spaces_left=left,
            spaces_text=f"{left} places left" if left is not None else None,
            notes="; ".join(notes), session="day",
            external_id=f"gd-trackday-{d.isoformat()}", region="EU",
        ))
    return out
