"""111 Racing Team — https://www.111racingteam.fr/sorties

French association (Caluire, near Lyon) that hires circuits for open-pit-lane
days for owners of sports and GT cars: Le Luc, Paul Ricard, Dijon-Prenois,
Mas du Clos and Castellolí (which Europa Trackdays, and so our circuit list,
calls Kini Motorpark). Anyone can book: the association's membership (€20 for
the season) is bought with the first day, in the same basket.

The "Track Days" page has one tab per circuit, each with a "JE RÉSERVE"
button to that circuit's page in the site's shop:

  <a href="/boutique/LE-LUC-p180303156">JE RÉSERVE</a>

The tab itself lists the days without a year ("23 JANVIER / 21 FÉVRIER"), so
the days are read from the shop page instead, where they are the choices of
the "DATE" list, written in full:

  <select aria-label="DATE">
    <option value="Samedi 23 Janvier 2027">…
  <select aria-label="INSCRIPTION">
    <option value="1 voiture et 1 ou 2 pilotes" label="… (+€160.00)">

The shop adds up a price from the choices. Some circuits carry it on the
entry ("1 voiture et 1 ou 2 pilotes (+€160.00)"), others on the day
("Dimanche 14 Février 2027 (+€700.00)", the entry itself adding nothing). The
price given is the first entry choice (one car with one or two drivers) plus
whatever the day adds; the membership and the day's circuit insurance (€20,
for those who have none) come on top and are in the notes.

Kept: the circuits' shop pages linked from the Track Days page. Dropped:
everything else in the shop (the "Stage Evo" courses, hire of the team's
Lotus with an instructor, gift vouchers) and the Corsica road tours. A
circuit shown with "date à venir" has no shop page and gives nothing.

One request for the list and one per circuit (six a run in December 2026).
Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import asyncio
import re
from datetime import date
import httpx
from selectolax.parser import HTMLParser
from ._base import RawEvent, UA
from ._months import find_date

SOURCE_SLUG = "racing111"
ORGANISER = "111 Racing Team"
BASE_URL = "https://www.111racingteam.fr"
LISTING_URL = BASE_URL + "/sorties"
MAX_PRODUCTS = 12

# shop page name (lower case) -> our name for the circuit
CIRCUITS = [("castellol", "Kini Motorpark"), ("castellet", "Paul Ricard"),
            ("ricard", "Paul Ricard"), ("le-luc", "Le Luc (circuit du Var)"),
            ("dijon", "Dijon-Prenois"), ("mas-du-clos", "Mas du Clos"),
            ("spa", "Spa-Francorchamps"), ("ledenon", "Lédenon"),
            ("magny", "Magny-Cours"), ("bresse", "Circuit de Bresse"),
            ("charade", "Charade"), ("barcelon", "Barcelona-Catalunya")]

PRODUCT_RE = re.compile(r"/boutique/([^/?#]+)-p(\d+)")
PRICE_RE = re.compile(r"\+\s*€\s*([\d,]+)")


def _circuit(slug: str) -> str | None:
    low = slug.lower()
    return next((name for key, name in CIRCUITS if key in low), None)


def _extra(shown: str) -> int:
    """'1 voiture et 3 pilotes (+€1,100.00)' -> 1100; no surcharge -> 0."""
    m = PRICE_RE.search(shown or "")
    return int(m.group(1).replace(",", "")) if m else 0


def _options(tree: HTMLParser, label: str) -> list[tuple[str, str]]:
    """(value, shown label) of every real choice of the named list."""
    sel = next((s for s in tree.css("select")
                if (s.attributes.get("aria-label") or "").strip().upper() == label), None)
    if sel is None:
        return []
    return [(o.attributes.get("value") or "", o.attributes.get("label") or o.text() or "")
            for o in sel.css("option") if o.attributes.get("value")]


async def fetch() -> list[RawEvent]:
    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    async with httpx.AsyncClient(headers={"User-Agent": UA}, follow_redirects=True,
                                 timeout=40.0) as c:
        r = await c.get(LISTING_URL)
        r.raise_for_status()
        products: dict[str, tuple[str, str]] = {}       # shop id -> (path, circuit)
        for a in HTMLParser(r.text).css("a[href]"):
            m = PRODUCT_RE.search(a.attributes.get("href") or "")
            circuit = _circuit(m.group(1)) if m else None
            if m and circuit:
                products.setdefault(m.group(2), (m.group(0), circuit))
        if not products:
            raise RuntimeError("no circuit booking links on the 111 Racing Team track days page")

        for pid, (path, circuit) in list(products.items())[:MAX_PRODUCTS]:
            await asyncio.sleep(0.5)
            url = BASE_URL + path
            try:
                pr = await c.get(url)
                pr.raise_for_status()
            except httpx.HTTPError:
                continue                 # one circuit's page down must not lose the rest
            tree = HTMLParser(pr.text)
            entries = _options(tree, "INSCRIPTION")
            entry = _extra(entries[0][1]) if entries else 0
            for value, shown in _options(tree, "DATE"):
                amount = entry + _extra(shown)
                price = f"€{amount}" if amount else None
                d = find_date(value)
                if not d or d < today:
                    continue
                ext = f"111rt-{pid}-{d.isoformat()}"
                if ext in seen:
                    continue
                seen.add(ext)
                out.append(RawEvent(
                    source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit, event_date=d,
                    booking_url=url, title="Track Day (open pit lane)",
                    price_text=price, currency="EUR",
                    notes=("One car, one or two drivers. Association membership (€20 a season) "
                           "and circuit insurance (€20 a day, if you have none) are extra"),
                    session="day", external_id=ext, region="EU",
                ))
    out.sort(key=lambda e: (e.event_date, e.circuit_raw))
    return out
