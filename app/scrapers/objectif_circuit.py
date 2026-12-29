"""Objectif Circuit — https://site.objectif-circuit.com/

French club that hires circuits for track days with your own car (open pit
lane on the day page read in December 2026), plus a day on the ice circuit at
Tignes and wet-track "glisse" days at Ladoux. The days are open to everyone
("ouverte à tous"): non-members book through the same form; regulars can
become members after three outings.

The season is the "Calendrier 2027" block of the home page, one card per
outing, built from page-builder headings in this order:

  <h2>Magny-Cours F1</h2>  <h2>Samedi 13 mars 2027</h2>  <h3>330 €</h3>
  … "la journée complète", "Pilotes supplémentaires INCLUS" …
  <a href="…/circuit-de-nevers-magny-cours/">Plus d'infos</a>

The headings and the "Plus d'infos" links are read in page order: a heading
that holds a date closes on the name heading before it, then takes the next
price and the next link. A card whose date heading reads "Dates 2027 à venir"
(Ladoux in December 2026) has no date and is skipped. Cards the page builder
hides on every screen size are skipped too.

Kept: every dated card (asphalt, wet track and ice are all own-car days).
The price is for the whole day and extra drivers are included. A card that
says "complet" is marked sold out.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import find_date

SOURCE_SLUG = "objectif_circuit"
ORGANISER = "Objectif Circuit"
HOME_URL = "https://site.objectif-circuit.com/"

CIRCUITS = [
    ("magny", "Magny-Cours"), ("bresse", "Bresse"), ("mirecourt", "Mirecourt"),
    ("mas du clos", "Mas du Clos"), ("mas-du-clos", "Mas du Clos"),
    ("ledenon", "Lédenon"), ("lédenon", "Lédenon"), ("dijon", "Dijon-Prenois"),
    ("ladoux", "Ladoux"), ("tignes", "Tignes"), ("charade", "Charade"),
    ("lurcy", "Lurcy-Levis"), ("vaison", "Vaison-la-Romaine"), ("anneau du rhin", "Anneau du Rhin"),
]
PRICE_RE = re.compile(r"^(\d{2,4})\s*€$")
HIDDEN = ("elementor-hidden-desktop", "elementor-hidden-tablet", "elementor-hidden-mobile")


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _hidden(node) -> bool:
    while node is not None:
        cls = node.attributes.get("class") or ""
        if all(h in cls for h in HIDDEN):
            return True
        node = node.parent
    return False


def _circuit(*texts: str) -> str | None:
    for text in texts:
        low = text.lower()
        for key, name in CIRCUITS:
            if key in low:
                return name
    return None


async def fetch() -> list[RawEvent]:
    tree = await get_html(HOME_URL, timeout=40.0)
    today = date.today()

    cards: list[dict] = []
    last_heading = ""
    card: dict | None = None
    # traverse() walks the page in order; a css() of several selectors does not
    for node in (tree.body.traverse() if tree.body is not None else []):
        if node.tag == "a":
            if not node.attributes.get("href"):
                continue
        elif node.tag not in ("h2", "h3") or "elementor-heading-title" not in (node.attributes.get("class") or ""):
            continue
        if _hidden(node):
            continue
        text = _text(node)
        if node.tag == "a":
            href = node.attributes.get("href") or ""
            if card is not None and not card["url"] and "plus d" in text.lower():
                card["url"] = href
                card = None
            continue
        d = find_date(text)
        if d:
            card = {"name": last_heading, "date": d, "price": None, "url": "", "full": False}
            cards.append(card)
            continue
        if card is not None:
            m = PRICE_RE.match(text)
            if m and not card["price"]:
                card["price"] = f"€{m.group(1)}"
                continue
            if "complet" in text.lower() and "journ" not in text.lower():
                card["full"] = True
                continue
        if node.tag == "h2":
            last_heading = text
            if card is not None and card["price"]:
                card = None

    if not cards:
        if not re.search(r"calendrier", _text(tree.body), re.I):
            raise RuntimeError("no calendar block on the Objectif Circuit home page")
        return []

    out: list[RawEvent] = []
    seen: set[str] = set()
    for c in cards:
        d = c["date"]
        circuit = _circuit(c["name"], c["url"])
        if d < today or not circuit:
            continue
        ext = f"objectifcircuit-{circuit.lower().replace(' ', '-')}-{d.isoformat()}"
        ext = ext.replace("é", "e")
        if ext in seen:
            continue
        seen.add(ext)
        low = c["name"].lower()
        if "glace" in low:
            title, note = "Journée sur glace", "Ice circuit, own car; extra drivers included"
        elif "mouill" in low:
            title, note = "Journée glisse, piste mouillée", "Watered track, own car; extra drivers included"
        else:
            title, note = "Journée circuit", "Extra drivers included"
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
            event_date=d, booking_url=c["url"] or HOME_URL, title=title,
            price_text=c["price"], currency="EUR", sold_out=c["full"],
            notes=note, session="day", external_id=ext, region="EU",
        ))
    return out
