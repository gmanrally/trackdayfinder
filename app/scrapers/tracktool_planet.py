"""TrackTool Planet — https://tracktoolplanet.com/calendario-2027/

Spanish YouTube channel and shop that runs "tandas" (open track for people's
own cars, sold as a whole day, a half day or an hour of hot laps) at
Monteblanco, Castellolí (Kini Motorpark in our circuit list), Sevilla
Circuit, Portimão and MotorLand Aragón.

The season is one list on its calendar page (written when Circuito do Sol
closed in late 2026 and every Do Sol day was cancelled):

  <h2 id="calendario-2027">Calendario 2027</h2>
  <ol> <li><b>06 MAR</b><span>Monteblanco<small>6 horas</small></span></li>
       <li><b>22 MAY o 06 JUN</b><span>Sevilla Circuit<small>Día por confirmar</small></span></li>
       <li><b>26 JUN</b><span>AIA Portimão · Atardecer<small>De 17:00 a 22:00 h</small></span></li> …

The year is the one in the heading. Each day's own page with prices only
appears on /trackdays/ some weeks before, so every day links there and no
price is read.

Kept: list entries with one fixed day and a circuit. Dropped: entries with
two candidate days ("22 MAY o 06 JUN", day to be confirmed), anything marked
cancelled, and the "more dates to be announced" line under the list.

The page is heavy (about 2 MB: its posters are embedded in it), so it is
fetched once and nothing else is. Written December 2026 when Europa
Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
import unicodedata
from datetime import date
from ._base import RawEvent, get_html

SOURCE_SLUG = "tracktool_planet"
ORGANISER = "TrackTool Planet"
LISTING_URL = "https://tracktoolplanet.com/calendario-2027/"
BOOKING_URL = "https://tracktoolplanet.com/trackdays/"

MESES = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8,
         "sep": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12}
# circuit as the site writes it (accents stripped, lower case) -> our name
CIRCUITS = [("monteblanco", "Monteblanco"), ("castelloli", "Kini Motorpark"),
            ("kini", "Kini Motorpark"), ("portim", "Portimão"), ("motorland", "Aragon Motorland"),
            ("sevilla", "Sevilla Circuit"), ("do sol", "Circuito do Sol"),
            ("jarama", "Jarama"), ("navarra", "Circuito de Navarra"), ("jerez", "Jerez"),
            ("estoril", "Estoril"), ("calafat", "Calafat"), ("tormo", "Valencia (Ricardo Tormo)"),
            ("cheste", "Valencia (Ricardo Tormo)"), ("andaluc", "Andalucia Circuit")]

YEAR_RE = re.compile(r"calendario\s+(20\d\d)", re.I)
ONE_DAY_RE = re.compile(r"^\s*(\d{1,2})\s+([a-z]{3})[a-z]*\.?\s*$")
OFF_RE = re.compile(r"cancelad|suspendid|aplazad|por confirmar")


def _plain(text: str) -> str:
    s = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in s if not unicodedata.combining(ch)).lower()


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=60.0)
    heading = next((h for h in tree.css("h2") if YEAR_RE.search(_text(h))), None)
    listing = heading.next if heading is not None else None
    while listing is not None and listing.tag != "ol":
        listing = listing.next
    if heading is None or listing is None:
        raise RuntimeError("no season list on the TrackTool Planet calendar page")
    year = int(YEAR_RE.search(_text(heading)).group(1))

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for li in listing.css("li"):
        when = _plain(_text(li.css_first("b")))
        span = li.css_first("span")
        small = _text(li.css_first("small"))
        whole = _text(span)
        place = whole[:len(whole) - len(small)].strip() if small and whole.endswith(small) else whole
        m = ONE_DAY_RE.match(when)
        month = MESES.get(m.group(2)) if m else None
        low = _plain(place)
        circuit = next((name for key, name in CIRCUITS if key in low), None)
        if not month or not circuit or OFF_RE.search(_plain(whole)):
            continue
        try:
            d = date(year, month, int(m.group(1)))
        except ValueError:
            continue
        ext = f"ttp-{d.isoformat()}-{_plain(circuit).split()[0]}"
        if d < today or ext in seen:
            continue
        seen.add(ext)
        evening = "atardecer" in low or "noche" in low
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit, event_date=d,
            booking_url=BOOKING_URL, title=f"Tanda {place}", currency="EUR",
            notes="; ".join(x for x in (small, "Booking opens on the organiser's trackdays page") if x),
            session="evening" if evening else "day", external_id=ext, region="EU",
        ))
    out.sort(key=lambda e: e.event_date)
    return out
