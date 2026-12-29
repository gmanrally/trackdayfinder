"""TrackAttack Motorsport — https://trackattack.net/Calendrier

Monaco company that runs open pit lane days in Spain and Portugal (MotorLand
Aragón, Seville, Portimão, Andalucia), some of them together with Trackforce.
The calendar page is one list of cards, each card a link:

  <ul class="grid masonry-items">
    <a id="motorland-circuit-open-pitlane-20-21-fevrier-2027"
       href="https://trackattack.net/Calendrier/trackdays/motorland-…-2027">
      <li><figure><figcaption>
        <h3>MotorLand Aragón</h3>
        <p><span>Du Sam. 20 Février 2027<br/>Au Dim. 21 Février 2027</span></p>
        <p>TRACKDAYS OPEN PIT LANE <h5>en collaboration avec trackforce</h5></p>
        <p>1 jour : €1700.00<br/>2 jours : €2950.00</p>
        <p>Open Pit Lane<br/>No dB limit<br/>Nombre de voitures limité</p>

Every card under /Calendrier/trackdays/ is kept: they are all own-car open
pit lane days. A card that runs "Du … Au …" becomes one row per day; the
price given for "1 jour" is the day price, the price for the whole event goes
in the notes. Nothing is dropped. The page only carries the events that are
open for booking (three when this was written), not the whole season.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date, timedelta
from ._base import RawEvent, get_html
from ._months import DAY_MONTH_YEAR_RE, make_date

SOURCE_SLUG = "trackattack_motorsport"
ORGANISER = "TrackAttack Motorsport"
LISTING_URL = "https://trackattack.net/Calendrier"
EVENT_PATH = "/Calendrier/trackdays/"

CIRCUITS = [
    ("motorland", "Aragon Motorland"), ("aragon", "Aragon Motorland"), ("aragón", "Aragon Motorland"),
    ("sevill", "Sevilla"), ("sévill", "Sevilla"),
    ("portim", "Portimão"), ("algarve", "Portimão"),
    ("andaluc", "Andalucia Circuit"), ("iberia", "Andalucia Circuit"),
    ("navarr", "Circuito de Navarra"), ("jerez", "Jerez"),
    ("valenc", "Valencia (Ricardo Tormo)"), ("brno", "Brno"), ("estoril", "Estoril"),
    ("barcelon", "Barcelona-Catalunya"), ("catalu", "Barcelona-Catalunya"),
]
DAY_PRICE_RE = re.compile(r"1\s*jour\s*:\s*€\s*(\d+)(?:[.,]\d+)?", re.I)
MULTI_PRICE_RE = re.compile(r"(\d+)\s*jours\s*:\s*€\s*(\d+)(?:[.,]\d+)?", re.I)
ANY_PRICE_RE = re.compile(r"€\s*(\d+)(?:[.,]\d+)?")
FULL_RE = re.compile(r"\bcomplet\b|sold\s*out|agotado", re.I)
MAX_DAYS = 6


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    if tree.css_first("ul.masonry-items") is None:
        raise RuntimeError("no calendar list on the TrackAttack calendar page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for card in tree.css("ul.masonry-items a[href]"):
        href = card.attributes.get("href") or ""
        if EVENT_PATH not in href:
            continue
        slug = href.rstrip("/").rsplit("/", 1)[-1]
        place = _text(card.css_first("h3"))
        low = (place + " " + slug).lower()
        circuit = next((name for key, name in CIRCUITS if key in low), None) or place
        when = _text(card.css_first("span")) or _text(card)
        days = [make_date(*m.groups()) for m in DAY_MONTH_YEAR_RE.finditer(when)]
        days = [d for d in days if d]
        if not circuit or not days:
            continue
        first, last = days[0], days[-1]
        if last < first or (last - first).days >= MAX_DAYS:
            continue
        span = [first + timedelta(days=i) for i in range((last - first).days + 1)]

        body = _text(card)
        day_m = DAY_PRICE_RE.search(body)
        multi_m = MULTI_PRICE_RE.search(body)
        amount = day_m.group(1) if day_m else None
        if not amount and len(span) == 1:
            any_m = ANY_PRICE_RE.search(body)
            amount = any_m.group(1) if any_m else None
        title_node = card.css_first("p.text-small")
        title = _text(title_node).title() if title_node is not None else ""
        title = title or "Trackday Open Pit Lane"
        partner = _text(card.css_first("h5"))

        for i, d in enumerate(span, 1):
            key = f"ta-{slug}-{d.isoformat()}"
            if d < today or key in seen:
                continue
            seen.add(key)
            notes = []
            if len(span) > 1:
                notes.append(f"Day {i} of {len(span)}")
                if multi_m:
                    notes.append(f"{multi_m.group(1)} days €{multi_m.group(2)}")
            if partner:
                notes.append(partner)
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
                event_date=d, booking_url=href, title=title,
                price_text=f"€{amount}" if amount else None, currency="EUR",
                sold_out=bool(FULL_RE.search(body)),
                notes="; ".join(notes) or None,
                session="day", external_id=key, region="EU",
            ))
    return out
