"""8000vueltas — https://8000vueltas.com/experiences

Spanish motoring magazine and community that runs a few open-pit-lane track
days a year for its readers' own cars (Navarra, Portimão, Jarama, Sevilla),
plus trips and an endurance race. Booking is through a form on each
experience's page; the page shows no price.

The experiences page lists everything, coming and past, as cards:

  <article class="card event-card post-41088 event type-event …">
    <div class="card__meta"><span>Track day</span>
      <span class="status status--open">Inscripciones abiertas</span></div>
    <h2 class="card__title"><a href="…/experiences/2027-trackday-navarra-marzo">
      Trackday Circuito de Navarra</a></h2>
    <ul class="event-card__details"><li>13 de marzo de 2027</li>
      <li>Circuito de Navarra · Los Arcos</li></ul>

A two-day event gives its dates as "28 de mayo de 2027 — 29 de mayo de 2027"
and becomes one row per day.

Kept: cards of the kind "Track day". Dropped: "Carrera de resistencia" (the
24h Andalucía race), "Viaje" and cards with no kind (the Nürburgring and Spa
trip: a package over several circuits), and anything finished or cancelled.
"Próximamente" (booking not open yet) is kept and says so in the notes.

One request a run. Written December 2026 when Europa Trackdays began refusing
our scraper.
"""
from __future__ import annotations
import re
import unicodedata
from datetime import date, timedelta
from ._base import RawEvent, get_html

SOURCE_SLUG = "ochomilvueltas"
ORGANISER = "8000vueltas"
LISTING_URL = "https://8000vueltas.com/experiences"

MESES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
         "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
         "noviembre": 11, "diciembre": 12}
# venue as the site writes it (accents stripped, lower case) -> our name
CIRCUITS = [("navarra", "Circuito de Navarra"), ("algarve", "Portimão"), ("portim", "Portimão"),
            ("jarama", "Jarama"), ("andaluc", "Andalucia Circuit"), ("monteblanco", "Monteblanco"),
            ("jerez", "Jerez"), ("tormo", "Valencia (Ricardo Tormo)"),
            ("cheste", "Valencia (Ricardo Tormo)"), ("motorland", "Aragon Motorland"),
            ("aragon", "Aragon Motorland"), ("montmelo", "Barcelona-Catalunya"),
            ("catalunya", "Barcelona-Catalunya"), ("estoril", "Estoril"),
            ("calafat", "Calafat"), ("castelloli", "Kini Motorpark"),
            ("sevilla", "Sevilla Circuit")]

DATE_RE = re.compile(r"(\d{1,2})\s+de\s+([a-z]+)\s+de\s+(20\d\d)")
POST_RE = re.compile(r"\bpost-(\d+)\b")
TRACKDAY_RE = re.compile(r"track\s*day", re.I)
GONE_RE = re.compile(r"finalizad|cancelad|suspendid|aplazad", re.I)
FULL_RE = re.compile(r"complet|agotad|sin plazas|lista de espera", re.I)
SOON_RE = re.compile(r"pr[oó]ximamente", re.I)


def _plain(text: str) -> str:
    s = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in s if not unicodedata.combining(ch)).lower()


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _dates(text: str) -> list[date]:
    found = []
    for day, month_word, year in DATE_RE.findall(_plain(text)):
        month = MESES.get(month_word)
        if not month:
            continue
        try:
            found.append(date(int(year), month, int(day)))
        except ValueError:
            pass
    return found


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    cards = tree.css("article.event-card")
    if not cards:
        raise RuntimeError("no experience cards on the 8000vueltas experiences page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for card in cards:
        spans = card.css(".card__meta span")
        status = _text(card.css_first(".card__meta .status"))
        kind = next((_text(s) for s in spans if "status" not in (s.attributes.get("class") or "")), "")
        if not TRACKDAY_RE.search(kind) or GONE_RE.search(status):
            continue
        link = card.css_first(".card__title a[href]")
        post_m = POST_RE.search(card.attributes.get("class") or "")
        details = [_text(li) for li in card.css(".event-card__details li")]
        days = _dates(details[0]) if details else []
        venue = details[1] if len(details) > 1 else ""
        if link is None or not post_m or not days or not venue:
            continue
        first, last = days[0], days[-1]
        if last < first or (last - first).days > 6:
            continue
        low = _plain(venue)
        circuit = next((name for key, name in CIRCUITS if key in low), None) \
            or venue.split("·")[0].strip()
        title = _text(link)
        total = (last - first).days + 1
        for i in range(total):
            d = first + timedelta(days=i)
            ext = f"8000v-{post_m.group(1)}-{d.isoformat()}"
            if d < today or ext in seen:
                continue
            seen.add(ext)
            notes = [f"Day {i + 1} of {total}"] if total > 1 else []
            if SOON_RE.search(status):
                notes.append("Booking not open yet")
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit, event_date=d,
                booking_url=link.attributes.get("href") or LISTING_URL, title=title,
                currency="EUR", sold_out=bool(FULL_RE.search(status)),
                notes="; ".join(notes) or None, session="day", external_id=ext, region="EU",
            ))
    out.sort(key=lambda e: e.event_date)
    return out
