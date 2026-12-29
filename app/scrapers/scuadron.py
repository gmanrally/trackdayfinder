"""Scuadron Track Racing — https://www.scuadrontrackracing.com/

Catalan organiser of own-car "tandas" (open track, no timing) at Calafat,
Castellolí (which Europa Trackdays, and so our circuit list, calls Kini
Motorpark), Alcarràs and Motorland Aragón. Booking is by message to the
organiser; the site has no per-day page, so every day links to the calendar
on the home page.

The home page draws its calendar from one small script the organiser's own
panel writes out:

  /js/eventos.js
  const EVENTOS = [ {"tipo": "tandas", "titulo": "Calafat Trackday",
                     "inicio": "2027-01-23", "circuito": "Circuit Calafat",
                     "precios": [{"opcion": "Fullday · 7 h", "precio": "240"}, …],
                     "destacado": "LOWCOST"}, … ];

The array is plain JSON, read here straight out of the script.

Kept: "tipo": "tandas" with a fixed day. Dropped: "tipo": "cts" (the Calafat
Track Series: a five-round season sold by the weekend, with a timed session,
classification and trophies on the Sunday), and entries flagged "mes" (only
the month is known: "Circuito sorpresa, fecha exacta por confirmar").

Price: a day is sold as morning, afternoon or full day. The full-day price is
given as the price of the day, the half-day prices go in the notes. A day
whose prices are not out yet ("precios_pendientes") has none.

One request a run. Written December 2026 when Europa Trackdays began refusing
our scraper.
"""
from __future__ import annotations
import json
import re
import unicodedata
from datetime import date, timedelta
import httpx
from ._base import RawEvent, UA

SOURCE_SLUG = "scuadron"
ORGANISER = "Scuadron Track Racing"
BASE_URL = "https://www.scuadrontrackracing.com"
FEED_URL = BASE_URL + "/js/eventos.js"
LISTING_URL = BASE_URL + "/#calendario"

# site's name for the circuit (accents stripped, lower case) -> our name
CIRCUITS = [("castelloli", "Kini Motorpark"), ("parcmotor", "Kini Motorpark"),
            ("calafat", "Calafat"), ("alcarras", "Alcarràs"),
            ("motorland", "Aragon Motorland"), ("aragon", "Aragon Motorland"),
            ("navarra", "Circuito de Navarra"), ("montmelo", "Barcelona-Catalunya"),
            ("catalunya", "Barcelona-Catalunya"), ("jarama", "Jarama"),
            ("cheste", "Valencia (Ricardo Tormo)"), ("ricardo tormo", "Valencia (Ricardo Tormo)")]

ARRAY_RE = re.compile(r"\bEVENTOS\s*=\s*(?=\[)")
FULL_DAY_RE = re.compile(r"full\s*day", re.I)
PRICE_RE = re.compile(r"\d+")


def _plain(text: str) -> str:
    s = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in s if not unicodedata.combining(ch)).lower()


def _circuit(text: str) -> str | None:
    low = _plain(text)
    return next((name for key, name in CIRCUITS if key in low), None)


def _prices(ev: dict) -> tuple[str | None, str | None]:
    """(full-day price, the other options as a note)."""
    full, others = None, []
    for p in ev.get("precios") or []:
        if not isinstance(p, dict):
            continue
        option = " ".join(str(p.get("opcion") or "").split())
        m = PRICE_RE.search(str(p.get("precio") or ""))
        if not m:
            continue
        if FULL_DAY_RE.search(option) and full is None:
            full = f"€{m.group(0)}"
            special = PRICE_RE.search(str(p.get("especial") or ""))
            if special:
                txt = " ".join(str(p.get("especial_txt") or "").split())
                others.append(f"€{special.group(0)}" + (f" ({txt})" if txt else " (oferta)"))
        elif option:
            others.append(f"{option}: €{m.group(0)}")
    return full, ("; ".join(others) or None)


async def fetch() -> list[RawEvent]:
    async with httpx.AsyncClient(headers={"User-Agent": UA}, follow_redirects=True,
                                 timeout=30.0) as c:
        r = await c.get(FEED_URL)
        r.raise_for_status()
    m = ARRAY_RE.search(r.text)
    if not m:
        raise RuntimeError("no EVENTOS list in the Scuadron calendar script")
    try:
        events, _ = json.JSONDecoder().raw_decode(r.text, m.end())
    except ValueError as exc:
        raise RuntimeError("the Scuadron EVENTOS list is no longer plain JSON") from exc
    if not isinstance(events, list):
        raise RuntimeError("the Scuadron EVENTOS list is not a list")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for ev in events:
        if not isinstance(ev, dict) or ev.get("tipo") != "tandas" or ev.get("mes"):
            continue
        circuit = _circuit(ev.get("circuito") or "") or _circuit(ev.get("titulo") or "")
        try:
            first = date.fromisoformat(str(ev.get("inicio") or "")[:10])
            last = date.fromisoformat(str(ev.get("fin") or ev.get("inicio") or "")[:10])
        except ValueError:
            continue
        if not circuit or last < first or (last - first).days > 6:
            continue
        title = " ".join(str(ev.get("titulo") or "Tandas").split())
        price, options = _prices(ev)
        flag = _plain(str(ev.get("destacado") or ""))
        total = (last - first).days + 1
        for i in range(total):
            d = first + timedelta(days=i)
            if d < today:
                continue
            ext = f"scuadron-{d.isoformat()}-{_plain(circuit).split()[0]}"
            if ext in seen:
                continue
            seen.add(ext)
            notes = [f"Day {i + 1} of {total}"] if total > 1 else []
            if options:
                notes.append(options)
            if not ev.get("precios"):
                notes.append("Prices not published yet")
            notes.append("Booking by message to the organiser")
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit, event_date=d,
                booking_url=LISTING_URL, title=title, price_text=price, currency="EUR",
                sold_out=("agotad" in flag or "complet" in flag),
                notes="; ".join(notes), session="day", external_id=ext, region="EU",
            ))
    return out
