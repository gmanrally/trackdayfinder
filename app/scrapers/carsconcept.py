"""Carsconcept (Alsace) — https://www.carsconcept.fr/agenda/

Small driving firm whose season is mostly road drives and coaching in its own
Porsche. Once or twice a year it hires the Michelin test track at Ladoux
(Clermont-Ferrand) for a "trackday glisse": a day of sliding with your own
car, 20 places, second driver free.

The agenda page is one table, a row per date:

  DATE          LIEU / PISTE                          TYPE     DISPONIBILITÉS
  6 mars 2027   Circuit Michelin Ladoux (Auvergne)    Glisse   <a href="…/produit/trackday-glisse-michelin-ladoux/">Réserver</a>

Kept: rows whose place is a circuit, whose type is "Glisse" or "Trackday" and
whose booking link is a "trackday" product. The price ("A partir de 350,00 €")
is read from that product page.
Dropped: "Roulage" (road drives in the Massif du Donon in the firm's car),
"Coaching", "Rencontre" (shows), "Porsche Days" (someone else's event), and
rows marked "Terminé", "Reporté" or "Annulé". "Complet" marks a row sold out.

Requests: the agenda plus each distinct product page (one in December 2026,
never more than three).

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import asyncio
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import find_date

SOURCE_SLUG = "carsconcept"
ORGANISER = "Carsconcept.fr"
AGENDA_URL = "https://www.carsconcept.fr/agenda/"
MAX_PRODUCT_PAGES = 3

CIRCUITS = [
    ("ladoux", "Ladoux"), ("anneau du rhin", "Anneau du Rhin"), ("chenevi", "Chenevières"),
    ("mirecourt", "Mirecourt"), ("chambley", "Chambley"), ("bresse", "Bresse"),
    ("dijon", "Dijon-Prenois"), ("spa", "Spa-Francorchamps"),
]
PRICE_RE = re.compile(r"(\d{2,4})(?:[.,]\d{2})?\s*€")
OFF_RE = re.compile(r"termin|report|annul", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def _price(url: str) -> str | None:
    try:
        tree = await get_html(url, timeout=40.0)
    except Exception:
        return None
    node = tree.css_first("div.summary p.price") or tree.css_first("p.price")
    m = PRICE_RE.search(_text(node))
    return f"€{m.group(1)}" if m else None


async def fetch() -> list[RawEvent]:
    tree = await get_html(AGENDA_URL, timeout=40.0)
    rows = tree.css("tr.pp-table-row") or tree.css("table tbody tr")
    if not rows:
        raise RuntimeError("no agenda table on the Carsconcept agenda page")

    today = date.today()
    kept: list[dict] = []
    for row in rows:
        cells = row.css("td")
        if len(cells) < 4:
            continue
        when, place, kind, status = (_text(c) for c in cells[:4])
        d = find_date(when)
        if not d or d < today or OFF_RE.search(status):
            continue
        if "circuit" not in place.lower() or not re.search(r"glisse|track\s*day", kind, re.I):
            continue
        link = cells[3].css_first("a[href]")
        href = (link.attributes.get("href") or "") if link is not None else ""
        if "trackday" not in href.lower():
            continue
        circuit = next((c for key, c in CIRCUITS if key in place.lower()), None)
        if not circuit:
            continue
        kept.append({"date": d, "circuit": circuit, "url": href,
                     "full": "complet" in status.lower()})

    prices: dict[str, str | None] = {}
    for url in sorted({k["url"] for k in kept})[:MAX_PRODUCT_PAGES]:
        await asyncio.sleep(0.5)
        prices[url] = await _price(url)

    out: list[RawEvent] = []
    seen: set[str] = set()
    for k in kept:
        slug = k["url"].rstrip("/").rsplit("/", 1)[-1]
        ext = f"carsconcept-{slug}-{k['date'].isoformat()}"
        if ext in seen:
            continue
        seen.add(ext)
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=k["circuit"],
            event_date=k["date"], booking_url=k["url"], title="Trackday glisse",
            price_text=prices.get(k["url"]), currency="EUR", sold_out=k["full"],
            notes="Sliding day (glisse) with your own car; price from",
            session="day", external_id=ext, region="EU",
        ))
    return out
