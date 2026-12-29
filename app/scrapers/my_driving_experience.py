"""My Driving Experience — https://my-drivingexperience.com/trackday-prestige/

Pascal Fabre's school on the Goodyear proving-ground circuit at Mireval,
near Montpellier (Europa Trackdays, and so our circuit list, calls it
"Montpellier"). Most of the site is drift courses in the school's BMWs; two
products are for a customer's own car and those are the ones read:

  /trackday-prestige/   open pit lane day, morning, afternoon or whole day
  /coaching/            one-to-one drift coaching in your own car, at
                        Mireval or at the Pôle Mécanique d'Alès

Each is a single WooCommerce product whose choices come from the "product
add-ons" form. The whole form is JSON in one attribute:

  <div class="wcpa_form_outer" data-wcpa='{"product": {…}, "fields": {…}}'>

In it, a radio group labelled "Choisissez votre date" lists the days
("Samedi 13 Mars 2027"), a group labelled "… formule …" lists the prices,
and on the coaching page each date group is tied by a display rule to one
value of the "Votre circuit" picker.

Kept: the Trackday Prestige days. Not read here: the /coaching/ days
(one-to-one tuition in your own car), which my_driving_experience_coaching.py
has read since the owner ruled on 29 December 2026 that courses in your own
car are listed. Dropped: the "stage de pilotage" courses and the "baptême"
rides (the school's cars), and the "Bon cadeau" gift voucher choice in the
date lists.

One request a run. Written December 2026 when Europa Trackdays began
refusing our scraper.
"""
from __future__ import annotations
import json
from datetime import date
from ._base import RawEvent, get_html
from ._months import find_date

SOURCE_SLUG = "my_driving_experience"
ORGANISER = "My Driving Experience"
BASE_URL = "https://my-drivingexperience.com"
TRACKDAY_URL = BASE_URL + "/trackday-prestige/"

CIRCUITS = [("mireval", "Montpellier"), ("goodyear", "Montpellier"),
            ("alès", "Alès"), ("ales", "Alès")]


def _fields(node) -> list[dict]:
    """Every field of the add-ons form, in page order."""
    found: list[dict] = []

    def walk(x):
        if isinstance(x, dict):
            if "type" in x and "label" in x and "name" in x:
                found.append(x)
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(node)
    return found


def _values(field: dict) -> list[dict]:
    return [v for v in (field.get("values") or []) if isinstance(v, dict)]


def _circuit(text: str) -> str | None:
    low = (text or "").lower()
    return next((name for key, name in CIRCUITS if key in low), None)


def _euros(value: dict) -> int | None:
    try:
        amount = float(str(value.get("price") or "").replace(",", "."))
    except ValueError:
        return None
    return int(amount) if amount > 0 else None


async def _form(url: str) -> list[dict] | None:
    tree = await get_html(url, timeout=40.0)
    node = tree.css_first("div.wcpa_form_outer[data-wcpa]")
    if node is None:
        return None
    try:
        data = json.loads(node.attributes.get("data-wcpa") or "")
    except ValueError:
        return None
    return _fields(data.get("fields")) if isinstance(data, dict) else None


def _dated(fields: list[dict]) -> list[tuple[date, str]]:
    """(day, circuit) for every dated choice, the circuit read from the
    picker value that the date list's display rule names."""
    picker = next((f for f in fields if "circuit" in (f.get("label") or "").lower()
                   and _values(f)), None)
    choices = {str(v.get("value")): _circuit(v.get("label") or "") for v in _values(picker)} if picker else {}
    only = next(iter(choices.values())) if len(choices) == 1 else None
    out: list[tuple[date, str]] = []
    for f in fields:
        if "date" not in (f.get("label") or "").lower() or f.get("type") != "radio-group":
            continue
        circuit = only
        rule = json.dumps(f.get("relations") or "")
        if picker and (picker.get("elementId") or "\0") in rule:
            hits = [c for val, c in choices.items() if f'"cl_val": "{val}"' in rule]
            circuit = hits[0] if len(hits) == 1 else None
        if not circuit:
            continue
        for v in _values(f):
            d = find_date(v.get("label") or "")
            if d:
                out.append((d, circuit))
    return out


async def fetch() -> list[RawEvent]:
    fields = await _form(TRACKDAY_URL)
    if not fields or not any("date" in (f.get("label") or "").lower() for f in fields):
        raise RuntimeError("no date list in the Trackday Prestige booking form")
    today = date.today()
    out: list[RawEvent] = []

    formulas = next((f for f in fields if "formule" in (f.get("label") or "").lower()), None)
    prices = {(v.get("label") or "").lower(): _euros(v) for v in _values(formulas)} if formulas else {}
    full = next((p for label, p in prices.items() if "journ" in label and p), None)
    half = next((p for label, p in prices.items() if "journ" not in label and p), None)
    for d, circuit in sorted(set(_dated(fields))):
        if d < today:
            continue
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit, event_date=d,
            booking_url=TRACKDAY_URL, title="Trackday Prestige (open pit lane)",
            price_text=f"€{full}" if full else None, currency="EUR",
            notes=f"Morning or afternoon only €{half}" if half else None, session="day",
            external_id=f"mde-td-{d.isoformat()}", region="EU",
        ))

    return out
