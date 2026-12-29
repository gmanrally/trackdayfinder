"""Trackrat Club — https://www.trackratclub.com/calendario-track-days/

Catalan organiser of track days for people's own cars, mostly at the Circuit
de Barcelona-Catalunya (also Castellolí, Calafat, Navarra, Motorland Aragón).
Anyone can enter: the entry form has a "Trackrat Driver - Sin Membresía"
choice beside the paid memberships, which only lower the price.

The "Próximos eventos" page is written by hand in the site's page builder,
one column per event that is open for entries:

  <div class="wpb_wrapper">
    <h4>THE BCN WEEKEND<br/>CIRCUIT DE BARCELONA-CATALUNYA</h4>
    <h4><strong>30 y 31</strong> de Enero</h4>
    <p><strong>Plazas:</strong> Disponibles.</p>
    <h4><a href="/producto/inscripciones-bcnweekend-january-2027/">INSCRIPCIONES</a></h4>

The block gives no year. It is taken from the entry link when the link ends
in one ("…-january-2027"); otherwise the next such date from today is used.
"30 y 31" becomes one row per day (either day can be entered alone, or both
as a "combo").

Kept: blocks with an "INSCRIPCIONES" link to an entry product, a date and a
circuit we know. Anything that does not read cleanly is left out rather than
guessed. Dropped: the companions' tickets, dinner, photo packs, tyres and
memberships in the shop (they are not on this page), and the "Lap Challenge"
and "Fast Series" pages (timed competitions).

Price: it depends on the membership and on how early one enters, so none is
given.

One request a run. Written December 2026 when Europa Trackdays began refusing
our scraper.
"""
from __future__ import annotations
import re
import unicodedata
from datetime import date
from ._base import RawEvent, get_html

SOURCE_SLUG = "trackrat"
ORGANISER = "TrackRat Club"
BASE_URL = "https://www.trackratclub.com"
LISTING_URL = BASE_URL + "/calendario-track-days/"

MESES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
         "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
         "noviembre": 11, "diciembre": 12}
# circuit as the site writes it (accents stripped, lower case) -> our name
CIRCUITS = [("barcelona-catalunya", "Barcelona-Catalunya"), ("montmelo", "Barcelona-Catalunya"),
            ("castelloli", "Kini Motorpark"), ("parcmotor", "Kini Motorpark"),
            ("calafat", "Calafat"), ("navarra", "Circuito de Navarra"),
            ("motorland", "Aragon Motorland"), ("alcarras", "Alcarràs"),
            ("tormo", "Valencia (Ricardo Tormo)"), ("cheste", "Valencia (Ricardo Tormo)")]

ENTRY_RE = re.compile(r"/producto/(inscripciones-[a-z0-9-]+)/?")
SLUG_YEAR_RE = re.compile(r"-(20\d\d)$")
DAYS_RE = re.compile(r"((?:\d{1,2}\s*(?:,|y|e|-|–|al)\s*)*\d{1,2})\s+de\s+([a-z]+)")
FULL_RE = re.compile(r"plazas:\s*(agotad|complet|sin plazas|lista de espera)")


def _plain(text: str) -> str:
    s = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in s if not unicodedata.combining(ch)).lower()


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _days(spec: str) -> list[int]:
    nums = [int(n) for n in re.findall(r"\d{1,2}", spec)]
    if len(nums) == 2 and re.search(r"-|–|\bal\b", spec) and nums[1] > nums[0]:
        return list(range(nums[0], nums[1] + 1))
    return nums


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    if "proximos eventos" not in _plain(_text(tree.body)):
        raise RuntimeError("the Trackrat Club calendar page no longer has its events section")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for a in tree.css("a[href]"):
        entry_m = ENTRY_RE.search(a.attributes.get("href") or "")
        if not entry_m or "inscripciones" not in _plain(_text(a)):
            continue
        block = a.parent
        while block is not None and "wpb_wrapper" not in (block.attributes.get("class") or ""):
            block = block.parent
        if block is None:
            continue
        low = _plain(_text(block))
        days_m = DAYS_RE.search(low)
        month = MESES.get(days_m.group(2)) if days_m else None
        circuit = next((name for key, name in CIRCUITS if key in low), None)
        if not month or not circuit:
            continue
        slug = entry_m.group(1)
        year_m = SLUG_YEAR_RE.search(slug)
        days = _days(days_m.group(1))
        dates: list[date] = []
        for year in ([int(year_m.group(1))] if year_m else [today.year, today.year + 1]):
            try:
                dates = [date(year, month, n) for n in days]
            except ValueError:
                dates = []
            if dates and max(dates) >= today:
                break
        if not dates or len(dates) > 4:
            continue
        head = block.css_first("h4")
        lines = [" ".join(x.split()) for x in (head.text(separator="\n") if head else "").split("\n")]
        title = next((x for x in lines if x), "Trackday")       # the name; the circuit is line two
        url = BASE_URL + "/producto/" + slug + "/"
        for i, d in enumerate(dates):
            ext = f"trackrat-{slug}-{d.isoformat()}"
            if d < today or ext in seen:
                continue
            seen.add(ext)
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit, event_date=d,
                booking_url=url, title=title, currency="EUR",
                sold_out=bool(FULL_RE.search(low)),
                notes=f"Day {i + 1} of {len(dates)}; either day or both" if len(dates) > 1 else None,
                session="day", external_id=ext, region="EU",
            ))
    out.sort(key=lambda e: e.event_date)
    return out
