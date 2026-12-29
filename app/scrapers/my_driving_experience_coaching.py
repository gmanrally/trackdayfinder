"""My Driving Experience, coaching days — https://my-drivingexperience.com/coaching/ (French)

Pascal Fabre's school in the south of France. Its open pit lane days
("Trackday Prestige") are read by my_driving_experience.py, which left the
coaching days out as tuition. Taught days in the customer's own car are now
listed, and this reads them:

  /coaching/   "Coaching de pilotage glisse sur véhicule personnel": drift
               and car-control coaching with your own instructor, in your
               own rear-wheel-drive car (the school approves the car first).
               Half a day or a whole day, at the Goodyear test track at
               Mireval near Montpellier, or at the Pôle Mécanique d'Alès.

The page is one WooCommerce product whose options are drawn by the "Custom
Product Addons" plugin from one JSON blob in the page source:

  div.wcpa_form_outer[data-wcpa]      -> {"fields": {section: {"fields": [[field, ...]]}}}
    field type "image-group"          "Votre circuit": values [{label "Mireval Goodyear", value "3"},
                                                               {label "Pôle Mécanique d'Alès", value "2"}]
    field type "select"               "Choisissez votre formule": values with a price
                                      ("Demi-Journée Coaching" 765, "Journée Coaching" 1104)
    field type "radio-group", className "date", "Choisissez votre date", one per circuit:
        values [{label "Dimanche 17 Janvier 2027"}, ..., {label "Bon cadeau valable 6 mois"}]
        relations -> rules {cl_field: <circuit field>, cl_val: "3"}   the circuit the dates are for

One request a run.

The price shown is the whole day; the half-day price goes in the notes.
Mireval is filed as "Montpellier", the name Europa Trackdays used for it.

Kept: the dated coaching days at each circuit. Dropped: the "Bon cadeau"
gift-voucher choice in the date lists. Not read at all: the stages de
pilotage drift/glisse (Mireval, Alès, Château-Gaillard) and the baptêmes,
which are driven in the school's BMWs.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import json
import re
import unicodedata
from datetime import date
from typing import Iterator, Optional
from ._base import RawEvent, get_html
from ._months import find_date

SOURCE_SLUG = "my_driving_experience_coaching"
ORGANISER = "My Driving Experience"
COACHING_URL = "https://my-drivingexperience.com/coaching/"
TITLE = "Coaching glisse (drift coaching in your own car)"

# A word in the site's circuit label -> (the name we file it under, id part).
VENUES = (
    ("mireval", "Montpellier", "mireval"),
    ("ales", "Alès", "ales"),
)


def _fold(text: str) -> str:
    """'Pôle Mécanique d'Alès' -> 'pole mecanique d'ales'."""
    s = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in s if not unicodedata.combining(ch)).lower()


def _fields(node) -> Iterator[dict]:
    """Every form field in the plugin's nested sections / rows."""
    if isinstance(node, dict):
        if isinstance(node.get("type"), str) and "elementId" in node:
            yield node
        for v in node.values():
            yield from _fields(v)
    elif isinstance(node, list):
        for v in node:
            yield from _fields(v)


def _values(field: Optional[dict]) -> list[dict]:
    vals = field.get("values") if field else None
    return [v for v in vals if isinstance(v, dict)] if isinstance(vals, list) else []


def _shown_for(node, field_id: str) -> set[str]:
    """Values of field `field_id` that a field's display rules name."""
    found: set[str] = set()
    if isinstance(node, dict):
        if node.get("cl_field") == field_id and node.get("cl_relation") == "is":
            found.add(str(node.get("cl_val")))
        for v in node.values():
            found |= _shown_for(v, field_id)
    elif isinstance(node, list):
        for v in node:
            found |= _shown_for(v, field_id)
    return found


def _venue(label: str) -> tuple[str, str]:
    folded = _fold(label)
    for word, name, part in VENUES:
        if word in folded:
            return name, part
    part = re.sub(r"[^a-z0-9]+", "-", folded).strip("-")
    return label.strip(), part           # a circuit new to this: as the site names it


def _euro(raw) -> Optional[float]:
    try:
        value = float(str(raw).replace(",", "."))
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _money(value: float) -> str:
    return f"€{value:.0f}" if value == int(value) else f"€{value:.2f}"


def _prices(fields: list[dict]) -> tuple[Optional[float], Optional[float]]:
    """(whole-day price, half-day price) from the formula field."""
    day = half = None
    for f in fields:
        if "formule" not in _fold(f.get("label") or ""):
            continue
        for v in _values(f):
            price = _euro(v.get("price"))
            label = _fold(v.get("label") or "")
            if price is None:
                continue
            if "journee" in label and "demi" not in label:
                day = price if day is None else min(day, price)
            else:
                half = price if half is None else min(half, price)
    return day, half


def _is_date_field(field: dict) -> bool:
    if field.get("type") not in ("radio-group", "select"):
        return False
    return "date" in _fold(field.get("className") or "").split() \
        or "votre date" in _fold(field.get("label") or "")


async def fetch() -> list[RawEvent]:
    tree = await get_html(COACHING_URL, timeout=40.0)
    holder = tree.css_first("div.wcpa_form_outer[data-wcpa]")
    if holder is None:
        raise RuntimeError("My Driving Experience coaching: no options form "
                           "on the page — the page has changed")
    try:
        data = json.loads(holder.attributes.get("data-wcpa") or "")
    except ValueError as exc:
        raise RuntimeError("My Driving Experience coaching: the options are "
                           "not readable JSON") from exc
    fields = [f for f in _fields(data.get("fields") if isinstance(data, dict) else None)
              if f.get("active", True)]
    date_fields = [f for f in fields if _is_date_field(f)]
    if not date_fields:
        raise RuntimeError("My Driving Experience coaching: no date choice in "
                           "the booking form — the form has changed")

    # The circuit choice: the picture group whose label or options name a circuit.
    circuits = next(
        (f for f in fields if f.get("type") == "image-group" and (
            "circuit" in _fold(f.get("label") or "")
            or any(w in _fold(v.get("label") or "") for v in _values(f) for w, _, _ in VENUES))),
        None)
    venue_labels = {str(v.get("value")): (v.get("label") or "") for v in _values(circuits)}

    day, half = _prices(fields)
    parts = ["Course, own car: drift and car-control coaching with your own instructor"]
    if day and half:
        parts.append(f"half day {_money(half)}")
    elif half:
        parts.append(f"from {_money(half)}")
    parts.append("rear-wheel-drive car, to be approved by the organiser")
    notes = "; ".join(parts) + "."

    out: list[RawEvent] = []
    seen: set[str] = set()
    today = date.today()
    for f in date_fields:
        shown = _shown_for(f.get("relations"), circuits.get("elementId")) if circuits else set()
        labels = [venue_labels[v] for v in sorted(shown) if v in venue_labels]
        if not labels and len(venue_labels) == 1:
            labels = list(venue_labels.values())
        if len(labels) != 1:
            continue                     # which circuit the dates are for is not stated
        circuit_raw, part = _venue(labels[0])
        for v in _values(f):
            d = find_date(v.get("label") or "")
            if not d or d < today:       # also skips "Bon cadeau valable 6 mois"
                continue
            ext = f"mde-coaching-{part}-{d.isoformat()}"
            if ext in seen:
                continue
            seen.add(ext)
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER,
                circuit_raw=circuit_raw, event_date=d,
                booking_url=COACHING_URL, title=TITLE,
                price_text=_money(day) if day else None,
                currency="EUR", region="EU",
                notes=notes, session="day", external_id=ext,
            ))
    out.sort(key=lambda e: (e.event_date, e.circuit_raw))
    return out
