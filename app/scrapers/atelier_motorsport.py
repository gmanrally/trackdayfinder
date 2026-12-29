"""Atelier MotorSport (AMS) — https://ateliermotorsport.fr/evenements-circuit-ams/

French sports-car workshop that also runs a few days of its own for customers
and anyone else who asks for a place: open pit lane track days (25 cars at
most, at Mirecourt and Bresse) and half days on ice circuits in winter
(Flaine; the page also names Abondance, Tignes, Alpe d'Huez, Isola 2000).

The page has three sections, each opened by an anchor and each with a request
form whose "choose your date(s)" field carries the dates as option labels:

  id="trackday-ams"    "Circuit de Mirecourt - 19 Avril 2027"
  id="trackday-part"   "Castellet : 20/21 Février", …            (see below)
  id="trackday-glace"  "Flaine - 4 Janvier 2027 - de 13h30 à 18h30 - 2h30 en
                        série - 305€ RC incluse - 1 pilote"
                       "Flaine - 4 Janvier 2027 - de 13h30 à 18h30 - 5h en
                        open - 475€ RC incluse - 1 ou 2 pilote(s)"

The options sit in the form field's data-settings (JSON, HTML-escaped), which
is what is read; the section is told from where the field lies between the
anchors. Booking is a request form with no payment, so no stock is shown; a
date whose options are all switched off in the form is marked sold out.

Kept: the AMS track days and the ice half days. An ice half day has two
formulas (driving in series, or open), so its prices go in the notes and the
session is "am" or "pm" from its hours.
Dropped: the "trackday partenaires" section. Those are other organisers' days
that AMS attends with its customers, and the page does not name the organiser.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import html
import json
import re
from datetime import date
import httpx
from ._base import RawEvent, UA
from ._months import find_date

SOURCE_SLUG = "atelier_motorsport"
ORGANISER = "Atelier MotorSport"
PAGE_URL = "https://ateliermotorsport.fr/evenements-circuit-ams/"

SECTIONS = ["trackday-ams", "trackday-part", "trackday-glace", "team-building"]
CIRCUITS = [
    ("mirecourt", "Mirecourt"), ("bresse", "Bresse"), ("flaine", "Flaine"),
    ("abondance", "Abondance"), ("tignes", "Tignes"), ("huez", "Alpe d'Huez"),
    ("isola", "Isola 2000"), ("dijon", "Dijon-Prenois"), ("magny", "Magny-Cours"),
    ("castellet", "Paul Ricard"), ("ricard", "Paul Ricard"),
]
SETTINGS_RE = re.compile(r'data-settings="(\{&quot;mf_input_name&quot;[^"]*)"')
ESCAPE_RE = re.compile(r"\\u([0-9a-fA-F]{4})")
HOURS_RE = re.compile(r"de\s+(\d{1,2})h(\d{2})?\s+à\s+(\d{1,2})h(\d{2})?", re.I)
FORMULA_RE = re.compile(r"-\s*([^-]*?)\s*-\s*(\d{2,4})\s*€")


def _label(raw: str) -> str:
    text = ESCAPE_RE.sub(lambda m: chr(int(m.group(1), 16)), raw or "").replace("\\/", "/")
    return " ".join(text.split())


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


async def fetch() -> list[RawEvent]:
    async with httpx.AsyncClient(headers={"User-Agent": UA}, follow_redirects=True, timeout=60.0) as c:
        r = await c.get(PAGE_URL)
        r.raise_for_status()
        raw = r.text

    marks = sorted((raw.find(f'id="{name}"'), name) for name in SECTIONS)
    marks = [(pos, name) for pos, name in marks if pos >= 0]
    fields = list(SETTINGS_RE.finditer(raw))
    if not marks or not fields:
        raise RuntimeError("Atelier MotorSport events page: sections or form fields not found")

    def section(pos: int) -> str:
        current = ""
        for start, name in marks:
            if start <= pos:
                current = name
        return current

    today = date.today()
    # (section, circuit, day) -> option labels, and whether any option is on
    found: dict[tuple[str, str, date], dict] = {}
    for m in fields:
        try:
            settings = json.loads(html.unescape(m.group(1)))
        except ValueError:
            continue
        where = section(m.start())
        if where not in ("trackday-ams", "trackday-glace"):
            continue
        for option in settings.get("mf_input_list") or []:
            label = _label(option.get("label") if isinstance(option, dict) else "")
            d = find_date(label)
            circuit = next((c for key, c in CIRCUITS if key in label.lower()), None)
            if not d or not circuit:
                continue
            slot = found.setdefault((where, circuit, d), {"labels": [], "open": False})
            slot["labels"].append(label)
            if option.get("mf_input_option_status") != "disabled":
                slot["open"] = True

    out: list[RawEvent] = []
    for (where, circuit, d), slot in sorted(found.items(), key=lambda kv: (kv[0][2], kv[0][1])):
        if d < today:
            continue
        ice = where == "trackday-glace"
        notes: list[str] = []
        session = "day"
        if ice:
            hours = HOURS_RE.search(slot["labels"][0])
            if hours:
                start, end = int(hours.group(1)), int(hours.group(3))
                notes.append(f"{hours.group(1)}h{hours.group(2) or '00'} to {hours.group(3)}h{hours.group(4) or '00'}")
                session = "am" if end <= 14 else ("pm" if start >= 12 else "day")
            formulas = []
            for label in slot["labels"]:
                tail = label[HOURS_RE.search(label).end():] if HOURS_RE.search(label) else label
                fm = FORMULA_RE.search(tail)
                if fm:
                    formulas.append(f"{fm.group(1)} €{fm.group(2)}")
            if formulas:
                notes.append(", ".join(formulas) + " (circuit liability insurance included)")
            notes.insert(0, "Ice circuit, half day")
        else:
            notes.append("Open pit lane, 25 cars at most; place by request form")
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
            event_date=d, booking_url=PAGE_URL + ("#trackday-glace" if ice else "#trackday-ams"),
            title="Journée circuit glace AMS" if ice else "Trackday AMS",
            currency="EUR", sold_out=not slot["open"],
            notes="; ".join(notes), session=session,
            external_id=f"ams-{'glace-' if ice else ''}{_slug(circuit)}-{d.isoformat()}",
            region="EU",
        ))
    return out
