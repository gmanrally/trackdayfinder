"""DSK e.V. (Deutscher Sportfahrer Kreis) — https://www.dskev.de/trackdays/

German drivers' club whose track days are open to guests at a higher price
than members pay. The page lists the whole season as cards:

  <a class="dsk-td-card" href="/trackdays/20-03-2027-hockenheim-gp-kurs/">
    <time class="dsk-td-date" datetime="2027-03-20">
    <h3 class="dsk-td-card__title">Hockenheim</h3>
    <li class="dsk-td-chip">PKW – zugelassen</li>
    <p class="dsk-td-status">Anmeldung ab 04.01.2027, 09:00 Uhr</p>
    <dl class="dsk-td-prices"> Mitglieder 399 € / Gäste 699 € </dl>

Most days appear twice, once for road-registered cars ("PKW – zugelassen")
and once for cars without registration ("PKW – nicht zugelassen"): two run
groups on the same day, same circuit, same price. They are listed here as
ONE day, linked to the first card, with the groups named in the notes. The
price shown is the guest price, since that is what a non-member pays; the
member price is in the notes.

"Nürburgring Gesamtstrecke" (Nordschleife and Grand Prix track joined) is
filed under the Nordschleife. A card whose group chip names anything other
than cars (PKW) is left out, and so is a cancelled one.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html

SOURCE_SLUG = "dsk"
ORGANISER = "DSK e.V."
LISTING_URL = "https://www.dskev.de/trackdays/"

# first match wins, so the Nordschleife names sit above the bare "nürburgring"
CIRCUITS = [
    ("gesamtstrecke", "Nürburgring (Nordschleife)"),
    ("nordschleife", "Nürburgring (Nordschleife)"),
    ("nürburgring", "Nürburgring (Grand Prix)"),
    ("nuerburgring", "Nürburgring (Grand Prix)"),
    ("hockenheim", "Hockenheim"),
    ("bilster", "Bilster Berg"),
    ("oschersleben", "Oschersleben"),
    ("zandvoort", "Zandvoort"),
    ("spa", "Spa-Francorchamps"),
    ("assen", "TT Circuit Assen"),
    ("zolder", "Zolder"),
    ("lausitz", "Lausitzring"),
    ("sachsenring", "Sachsenring"),
    ("meppen", "Meppen Racepark"),
    ("red bull", "Red Bull Ring"),
    ("salzburg", "Salzburgring"),
]
PRICE_RE = re.compile(r"(\d[\d.]*)\s*€")
FULL_RE = re.compile(r"ausgebucht|warteliste|ausverkauft", re.I)
CANCELLED_RE = re.compile(r"abgesagt|entfällt|storniert", re.I)
OPENS_RE = re.compile(r"Anmeldung ab\s*(\d{2}\.\d{2}\.\d{4})", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _prices(card) -> dict[str, str]:
    """{'mitglieder': '399', 'gäste': '699'} from the card's price list."""
    found: dict[str, str] = {}
    for item in card.css(".dsk-td-prices__item"):
        m = PRICE_RE.search(_text(item.css_first("dd")))
        if m:
            found[_text(item.css_first("dt")).lower()] = m.group(1).replace(".", "")
    return found


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    cards = tree.css("a.dsk-td-card")
    if not cards:
        raise RuntimeError("no track day cards on the DSK trackdays page")

    today = date.today()
    days: dict[tuple[date, str], dict] = {}     # one entry per day and circuit
    for card in cards:
        time_node = card.css_first("time[datetime]")
        try:
            d = date.fromisoformat((time_node.attributes.get("datetime") or "")[:10])
        except (AttributeError, ValueError):
            continue
        if d < today:
            continue
        track = _text(card.css_first(".dsk-td-card__title"))
        circuit = next((name for key, name in CIRCUITS if key in track.lower()), None)
        if not circuit:
            continue        # a venue we cannot name is not worth a guess
        chips = [_text(c) for c in card.css(".dsk-td-chip")]
        if chips and not any("pkw" in c.lower() for c in chips):
            continue        # not a car group
        status = _text(card.css_first(".dsk-td-status"))
        if CANCELLED_RE.search(status):
            continue
        day = days.setdefault((d, circuit), {
            "href": card.attributes.get("href") or LISTING_URL, "track": track,
            "groups": [], "full": [], "status": status, "prices": _prices(card)})
        day["groups"].extend(c for c in chips if c not in day["groups"])
        day["full"].append(bool(FULL_RE.search(status)))

    out: list[RawEvent] = []
    for (d, circuit), day in sorted(days.items()):
        groups = " ".join(day["groups"]).lower()
        notes = []
        if "nicht zugelassen" in groups and re.search(r"(?<!nicht )zugelassen", groups):
            notes.append("separate groups for road-registered cars and cars without registration")
        elif "nicht zugelassen" in groups:
            notes.append("cars without road registration")
        elif "zugelassen" in groups:
            notes.append("road-registered cars")
        guest, member = day["prices"].get("gäste"), day["prices"].get("mitglieder")
        if guest and member:
            notes.append(f"guest price; DSK members €{member}")
        om = OPENS_RE.search(day["status"])
        if om:
            notes.append(f"booking opens {om.group(1)}")
        title = "DSK Trackday"
        if "gesamtstrecke" in day["track"].lower():
            title = "DSK Trackday, Gesamtstrecke (Nordschleife and Grand Prix track)"
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
            event_date=d, booking_url=day["href"], title=title,
            price_text=f"€{guest or member}" if (guest or member) else None, currency="EUR",
            sold_out=all(day["full"]), notes="; ".join(notes) or None, session="day",
            external_id=f"dsk-{d.isoformat()}-{re.sub(r'[^a-z]+', '-', circuit.lower().replace('ü', 'u')).strip('-')}",
            region="EU",
        ))
    return out
