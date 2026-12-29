"""Circuit Glace de Flaine — https://circuitglace.com/

Ice and snow circuit at Flaine (Haute-Savoie). Most of what it sells is
courses in its own cars, but it also holds "Journée Open" days: free driving
with your own car on winter or studded tyres, 20 cars a day in two groups, on
the 1000 m or the 1500 m layout.

Each layout has a page with its price and a booking link that names its
calendar category:

  /stages/journee-open/circuit-1000m/   <div class="price_stage">240€/VEHICULE</div>
                                        <a href="…/reservation/?c=33">JE RÉSERVE</a>

The booking calendar itself is filled by script from the site's own
admin-ajax endpoint (robots.txt allows it), one call per month and category:

  POST /wp-admin/admin-ajax.php
       action=get_calendar_month_events  year=2027  month=1  selectedCategories[]=33
  ->   {"events":[{"start":"2027-01-16T08:00:00","end":"2027-01-16T18:00:00",
                   "title":"Voir les stages"}, …]}

The calendar only runs December to March, so those four months are asked for
each layout (two page reads and eight small calls a run).

Kept: the two Journée Open categories. Dropped: every course category
(Porsche, Alpine, Toyota GR, Renault, Subaru, Crosslé, private lessons),
which are never asked for. The feed gives dates only: no places left.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import asyncio
import re
from datetime import date
import httpx
from selectolax.parser import HTMLParser
from ._base import RawEvent, UA

SOURCE_SLUG = "circuit_glace_flaine"
ORGANISER = "Circuit glace de Flaine"
CIRCUIT = "Flaine"
BASE_URL = "https://circuitglace.com"
AJAX_URL = BASE_URL + "/wp-admin/admin-ajax.php"
LAYOUTS = [
    ("1000m", BASE_URL + "/stages/journee-open/circuit-1000m/"),
    ("1500m", BASE_URL + "/stages/journee-open/circuit-1500m/"),
]
SEASON_MONTHS = (12, 1, 2, 3)
CATEGORY_RE = re.compile(r"/reservation/\?c=(\d+)")
PRICE_RE = re.compile(r"(\d+)\s*€\s*/\s*v[ée]hicule", re.I)


def _season(today: date) -> list[tuple[int, int]]:
    """The next December-to-March months, starting with the current one."""
    out, year, month = [], today.year, today.month
    for _ in range(12):
        if month in SEASON_MONTHS:
            out.append((year, month))
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return out[:len(SEASON_MONTHS)]


async def fetch() -> list[RawEvent]:
    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    async with httpx.AsyncClient(headers={"User-Agent": UA}, follow_redirects=True, timeout=40.0) as client:
        for layout, page_url in LAYOUTS:
            r = await client.get(page_url)
            r.raise_for_status()
            tree = HTMLParser(r.text)
            link = next((a.attributes.get("href") or "" for a in tree.css("a[href]")
                         if CATEGORY_RE.search(a.attributes.get("href") or "")), "")
            cat = CATEGORY_RE.search(link)
            if not cat:
                raise RuntimeError(f"no booking calendar link on the Flaine {layout} open day page")
            price_node = tree.css_first(".price_stage")
            price_m = PRICE_RE.search(price_node.text() if price_node is not None else "")
            for year, month in _season(today):
                await asyncio.sleep(0.5)
                resp = await client.post(AJAX_URL, data={
                    "action": "get_calendar_month_events", "year": str(year), "month": str(month),
                    "selectedCategories[]": [cat.group(1)],
                })
                resp.raise_for_status()
                data = resp.json()
                if not isinstance(data, dict) or "events" not in data:
                    raise RuntimeError("Flaine calendar endpoint returned no event list")
                for ev in data.get("events") or []:
                    try:
                        d = date.fromisoformat((ev.get("start") or "")[:10])
                    except ValueError:
                        continue
                    key = f"flaine-{layout}-{d.isoformat()}"
                    if d < today or key in seen:
                        continue
                    seen.add(key)
                    out.append(RawEvent(
                        source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
                        event_date=d,
                        booking_url=f"{BASE_URL}/reservation/?c={cat.group(1)}&date={d.isoformat()}",
                        title=f"Journée Open, circuit {layout}",
                        price_text=f"€{price_m.group(1)}" if price_m else None, currency="EUR",
                        notes="Ice and snow circuit, own car on winter or studded tyres; price per car",
                        session="day", external_id=key, region="EU",
                    ))
    return out
