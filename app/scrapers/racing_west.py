"""Racing-WEST — https://racing-west.com/evenements

Volunteer association (loi 1901) that hires circuits in the west of France
for own-car track days: Fay de Bretagne, Fontenay le Comte (Circuits de
Vendée), Haute Saintonge, Lohéac, Val de Vienne. Anyone may join (a yearly
membership is needed to book), so the days are open to the public.

The events page lists the outing that is open for booking as a card and the
later ones as table rows; both link to /sortie/<id>-<slug>:

  <article class="rw-card is-open">
    <span class="rw-badge rw-badge--open">Inscriptions ouvertes</span>
    <h3>Fay de bretagne Samedi 16 janvier 2027</h3>
    <p class="rw-card__meta">16 janvier 2027<br><small>Inscriptions du …</small></p>
    <span class="rw-card__price">130 €</span>
    <a class="rw-btn" href="/sortie/108-fay-de-bretagne-samedi-16-janvier-2027">Détails</a>

  <tr><td class="rw-t-title"><strong>Fontenay Le Comte Samedi 20 février 2027</strong></td>
      <td class="rw-t-info">17 janvier 2027 → 14 février 2027</td>   (booking window)
      <td class="rw-t-date">20 février 2027</td>
      <td class="rw-t-price">130 €</td>
      <td class="rw-t-go"><a href="/sortie/109-…">Détails</a></td></tr>

Kept: every outing. Dropped: an outing whose title says it is kept for
members who have already driven that year ("essentiellement pour les membres
ayant déjà roulé…", "réservée aux membres…"), which is a club-closed day.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import find_date

SOURCE_SLUG = "racing_west"
ORGANISER = "Racing-WEST"
BASE_URL = "https://racing-west.com"
LISTING_URL = BASE_URL + "/evenements"

CIRCUITS = [
    ("fay", "Fay de Bretagne"), ("fontenay", "Circuits de Vendée"), ("vendee", "Circuits de Vendée"),
    ("vendée", "Circuits de Vendée"), ("saintonge", "Haute Saintonge"),
    ("loheac", "Lohéac"), ("lohéac", "Lohéac"),
    ("vienne", "Val de Vienne / Le Vigeant"), ("vigeant", "Val de Vienne / Le Vigeant"),
    ("bugatti", "Le Mans (Bugatti)"), ("le mans", "Le Mans (Bugatti)"),
    ("nogaro", "Nogaro"), ("pau", "Pau-Arnos"), ("magny", "Magny-Cours"),
]
SORTIE_RE = re.compile(r"/sortie/(\d+)-([a-z0-9-]+)")
PRICE_RE = re.compile(r"(\d+)(?:[.,]\d+)?\s*€")
CLOSED_RE = re.compile(r"r[ée]serv[ée]e?s?\s+aux\s+membres|pour\s+les\s+membres\s+ayant", re.I)
FULL_RE = re.compile(r"\bcomplet\b", re.I)
CANCELLED_RE = re.compile(r"annul", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _row(link):
    """The card or table row that a 'Détails' link belongs to."""
    node = link.parent
    while node is not None and node.tag not in ("article", "tr"):
        node = node.parent
    return node


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    if tree.css_first(".rw-races, .rw-races-table") is None:
        raise RuntimeError("no outings list on the Racing-WEST events page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for link in tree.css("a[href]"):
        href = link.attributes.get("href") or ""
        m = SORTIE_RE.search(href)
        row = _row(link) if m else None
        if row is None or m.group(1) in seen:
            continue
        name = _text(row.css_first("h3, .rw-t-title"))
        when = row.css_first(".rw-t-date")
        if when is None:
            # the card puts the date first and the booking window in <small>
            meta = row.css_first(".rw-card__meta")
            when_text = _text(meta).split("Inscriptions")[0] if meta is not None else ""
        else:
            when_text = _text(when)
        d = find_date(when_text)
        low = (name + " " + m.group(2)).lower()
        circuit = next((c for key, c in CIRCUITS if key in low), None)
        if (not d or d < today or not circuit or CLOSED_RE.search(name)
                or CANCELLED_RE.search(_text(row))):
            continue
        seen.add(m.group(1))
        body = _text(row)
        price_m = PRICE_RE.search(_text(row.css_first(".rw-card__price, .rw-t-price")))
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
            event_date=d, booking_url=BASE_URL + href if href.startswith("/") else href,
            title="Journée piste", price_text=f"€{price_m.group(1)}" if price_m else None,
            currency="EUR", sold_out=bool(FULL_RE.search(body)),
            notes="Racing-WEST yearly membership needed to book",
            session="day", external_id=f"rw-{m.group(1)}", region="EU",
        ))
    return out
