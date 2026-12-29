"""Track4fun — https://www.track4fun.com/calendario/

Italian organiser of open-pit-lane days (Tazio Nuvolari at Cervesina,
Balocco, Franciacorta, Cremona, Misano, Vallelunga, an ice evening at
Crévacol) with a few days abroad. The calendar page is a grid of cards:

  <div data-types="trackday noleggio" class="t4f-tdc live"
       data-td="https://www.track4fun.com/trackday/tazio-nuvolari-07-03-2027/">
    <span class="av avtd ok">Posti Trackday disponibili</span>
    <span class="av avnl ok">Posti disponibili</span>        (Porsche hire)
    <span class="when">Domenica 7 Marzo 2027</span><h3>Tazio Nuvolari</h3>
    <p>Si riparte: il primo appuntamento della stagione</p>

A day whose programme is not out yet has an empty data-td and the label
"Programma in arrivo". Once it is out, the event page carries the booking
choices as JSON in a script, `window.T4F={"events":[{"turni":[{"k":"full",
"label":"Full Day","price":500,…},…],"price_from":250,…}]}`, and that is
where the price comes from.

Kept: every card of type "trackday" (own car). Dropped: the Porsche hire
("noleggio") side of a card, which is the organiser's cars, and the
PalmerSport day in England, which is driven in the venue's cars. The
Nürburgring day is places Track4fun holds on a partner's track day.

The circuit Europa Trackdays filed these under as "Autodromo di Vairano"
is the Tazio Nuvolari circuit; it is given its own name here.

One request for the calendar and one per day that has an event page, the
ten nearest at most. Written December 2026 when Europa Trackdays began
refusing our scraper.
"""
from __future__ import annotations
import asyncio
import json
import re
from datetime import date
import httpx
from selectolax.parser import HTMLParser
from ._base import RawEvent, UA
from ._months import month_number, _plain

SOURCE_SLUG = "track4fun"
ORGANISER = "Track4fun"
LISTING_URL = "https://www.track4fun.com/calendario/"
MAX_DETAIL_PAGES = 10

CIRCUITS = [
    ("crevacol", "Crevacol"), ("tazio nuvolari", "Circuito Tazio Nuvolari"),
    ("cervesina", "Circuito Tazio Nuvolari"), ("balocco", "Balocco"),
    ("franciacorta", "Franciacorta"), ("red bull ring", "Red Bull Ring"), ("misano", "Misano"),
    ("nordschleife", "Nürburgring (Nordschleife)"), ("vallelunga", "Vallelunga"),
    ("ledenon", "Lédenon"), ("cremona", "Cremona"), ("vairano", "Autodromo di Vairano"),
    ("mugello", "Mugello"), ("monza", "Monza"), ("imola", "Imola"),
]
SKIP_RE = re.compile(r"palmer|annullat|cancel", re.I)
FULL_RE = re.compile(r"esaurit|sold out|completo|al completo", re.I)
YEAR_RE = re.compile(r"20\d\d")
DAY_RE = re.compile(r"\b(\d{1,2})\b(?:\s+([^\W\d_]{3,}))?")
T4F_RE = re.compile(r"window\.T4F\s*=\s*(?=\{)")


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _days(when: str) -> list[date]:
    """'Domenica 7 Marzo 2027' -> one day; 'Venerdì 29 e Sabato 30 Ottobre
    2027' -> two. A day with no month of its own takes the next one named."""
    year_m = YEAR_RE.search(when)
    if not year_m:
        return []
    parts = [(int(m.group(1)), month_number(m.group(2) or ""))
             for m in DAY_RE.finditer(when[:year_m.start()])]
    out: list[date] = []
    month = None
    for day, own_month in reversed(parts):
        month = own_month or month
        if month:
            try:
                out.append(date(int(year_m.group(0)), month, day))
            except ValueError:
                pass
    return sorted(set(out))


def _circuit(name: str) -> str:
    low = _plain_words(name)
    known = next((c for key, c in CIRCUITS if key in low), None)
    return known or " ".join(re.sub(r"\([A-Z]{2}\)", " ", name).split())


def _plain_words(text: str) -> str:
    return " ".join(_plain(w) for w in (text or "").split())


def _event_json(page: str) -> dict:
    m = T4F_RE.search(page)
    if not m:
        return {}
    try:
        data, _ = json.JSONDecoder().raw_decode(page[m.end():])
    except ValueError:
        return {}
    events = data.get("events") if isinstance(data, dict) else None
    return events[0] if isinstance(events, list) and events and isinstance(events[0], dict) else {}


def _price(event: dict) -> tuple[str | None, str | None]:
    """(price for the whole day, note about part-day choices)."""
    turni = [t for t in (event.get("turni") or []) if isinstance(t, dict) and t.get("price")]
    full = next((t for t in turni if t.get("k") == "full"), None) or (turni[0] if len(turni) == 1 else None)
    cheapest = event.get("price_from")
    if not full:
        return None, (f"from €{cheapest}" if cheapest else None)
    note = None
    if isinstance(cheapest, (int, float)) and cheapest < full["price"]:
        note = f"part-day sessions from €{int(cheapest)}"
    return f"€{int(full['price'])}", note


async def fetch() -> list[RawEvent]:
    today = date.today()
    async with httpx.AsyncClient(headers={"User-Agent": UA}, timeout=40.0,
                                 follow_redirects=True) as client:
        resp = await client.get(LISTING_URL)
        resp.raise_for_status()
        cards = HTMLParser(resp.text).css("div.t4f-tdc")
        if not cards:
            raise RuntimeError("no event cards on the Track4fun calendar page")

        rows: list[dict] = []
        for card in cards:
            name = _text(card.css_first("h3"))
            if "trackday" not in (card.attributes.get("data-types") or "") or not name \
                    or SKIP_RE.search(name):
                continue
            days = [d for d in _days(_text(card.css_first(".when"))) if d >= today]
            if not days:
                continue
            labels = [s for s in card.css("span.av") if "avnl" not in (s.attributes.get("class") or "")]
            rows.append({
                "name": name, "days": days, "all_days": _days(_text(card.css_first(".when"))),
                "url": (card.attributes.get("data-td") or "").strip(),
                "state": " ".join(_text(s) for s in labels), "text": _text(card),
                "soon": any("soon" in (s.attributes.get("class") or "") for s in labels),
            })

        rows.sort(key=lambda r: r["days"][0])
        fetched = 0
        for row in rows:
            row["event"] = {}
            if not row["url"].startswith("https://www.track4fun.com/") or fetched >= MAX_DETAIL_PAGES:
                continue
            fetched += 1
            await asyncio.sleep(0.5)
            try:
                page = await client.get(row["url"])
                page.raise_for_status()
                row["event"] = _event_json(page.text)
            except httpx.HTTPError:
                pass        # the day is still listed, without its price

    out: list[RawEvent] = []
    seen: set[str] = set()
    for row in rows:
        event = row["event"]
        if event and event.get("type") not in (None, "trackday"):
            continue
        price, part = _price(event) if event else (None, None)
        status = event.get("status") if isinstance(event.get("status"), list) else []
        state = f"{row['state']} {' '.join(str(s) for s in status)}"
        evening = bool(re.search(r"evening|serale|notturn", row["text"], re.I))
        key = re.sub(r"[^a-z0-9]+", "-", _plain_words(row["name"])).strip("-")
        shown = " ".join(re.sub(r"\([A-Z]{2}\)", " ", row["name"]).split())
        for d in row["days"]:
            ext = f"t4f-{d.isoformat()}-{key}"
            if ext in seen:
                continue
            seen.add(ext)
            notes = [part] if part else []
            if len(row["all_days"]) > 1:
                which = f"Day {row['all_days'].index(d) + 1} of {len(row['all_days'])}"
                notes.append(f"{which}; price is for the whole event" if price else which)
            if row["soon"] and not event:
                notes.append("programme to come, booking not open yet")
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=_circuit(row["name"]),
                event_date=d, booking_url=row["url"] or LISTING_URL,
                title=shown if "ice" in shown.lower() else f"Trackday {shown}",
                price_text=price, currency="EUR", sold_out=bool(FULL_RE.search(state)),
                notes="; ".join(notes) or None, session="evening" if evening else "day",
                external_id=ext, region="EU",
            ))
    return out
