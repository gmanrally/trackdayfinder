"""Fredy Barth - Motorsport & Events — https://fredybarth.ch/angebot.php

Swiss racing driver's company. Its track days are own-car days with open pit
lane and about six hours of free driving (Anneau du Rhin, Hockenheim,
Dijon-Prenois, Red Bull Ring, Mugello). The calendar page is an accordion,
one panel per event, repeated further down once per filter tab (those copies
have ids like "heading485485tab" and are skipped):

  <div class="panel-heading" role="tab" id="heading485">
    <h5>So. 25 / Mo. 26. April 2027</h5>
    <h2>Hockenheimring (GER)<br><span>Street Cars Only</span></h2>
    <span class="free-places"></span>
  <div id="collapse485" class="panel-collapse collapse">
    <h5>ORT<br>RENNSTRECKE</h5><ul><li>Hockenheim (GER)</li></ul>
    <h5>TEILNAHME-<br>GEBÜHR</h5><ul><li>CHF 1`360.-<br>Box: CHF 160.-</li></ul>
    <h5>LÄRMBE-<br>SCHRÄNKUNG</h5><ul><li>100 dB</li></ul>
    <h5>ORGANISIERT<br>DURCH</h5><ul><li>Fredy Barth - Motorsport &amp; Events</li></ul>

Dates are written by hand: "Sa. 03. April 2027", "So. 25 / Mo. 26. April
2027" (two days), "Mo. 17. - Mi. 19. Mai 2027" (a span). One row per day.

Kept: the track days. Dropped: tuition ("Trackday Academy", the Nordschleife
"Lehrgang"), and any panel whose "organisiert durch" names somebody else
only (the Spa trip run by NJ Sportfahrerschule, the Scuderia S7 courses).
Fees are in Swiss francs, so they go in the notes as listed; the page does
not say whether a two-day fee is per day.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date, timedelta
from ._base import RawEvent, get_html
from ._months import month_number

SOURCE_SLUG = "fredy_barth"
ORGANISER = "Fredy Barth - Motorsport & Events"
LISTING_URL = "https://fredybarth.ch/angebot.php"

CIRCUITS = [
    ("nordschleife", "Nürburgring (Nordschleife)"), ("nürburgring", "Nürburgring (Grand Prix)"),
    ("anneau", "Anneau du Rhin"), ("hockenheim", "Hockenheim"), ("dijon", "Dijon-Prenois"),
    ("red bull", "Red Bull Ring"), ("spielberg", "Red Bull Ring"), ("mugello", "Mugello"),
    ("spa", "Spa-Francorchamps"), ("monza", "Monza"), ("imola", "Imola"), ("misano", "Misano"),
    ("salzburgring", "Salzburgring"), ("magny", "Magny-Cours"), ("bresse", "Circuit de Bresse"),
]
PANEL_ID_RE = re.compile(r"heading(\d+)")
MONTH_YEAR_RE = re.compile(r"([^\W\d_]{3,10})\s+(20\d\d)")
DAY_NUM_RE = re.compile(r"\b(\d{1,2})\b")
TUITION_RE = re.compile(r"lehrgang|academy|akademie|kurs\b|coaching|training|experience", re.I)
OFF_RE = re.compile(r"abgesagt|annulliert|cancel", re.I)
FULL_RE = re.compile(r"ausgebucht|warteliste|sold\s*out|complet", re.I)
FEE_RE = re.compile(r"(CHF|€|EUR)\s*(\d[\d`'’.]*\d)|(\d[\d`'’.]*\d)\s*(CHF|EUR|€)")
COUNTRY_ONLY_RE = re.compile(r"\(?[A-Z]{3}\)?")


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _days(text: str) -> list[date]:
    """'So. 25 / Mo. 26. April 2027' -> two days; 'Mo. 17. - Mi. 19. Mai 2027' -> three."""
    m = MONTH_YEAR_RE.search(text)
    month = month_number(m.group(1)) if m else None
    if not month:
        return []
    head = text[:m.start()]
    nums = [int(n) for n in DAY_NUM_RE.findall(head)]
    try:
        days = [date(int(m.group(2)), month, n) for n in nums]
    except ValueError:
        return []
    if len(days) == 2 and re.search(r"\s[-–]\s|\bbis\b", head) and days[0] < days[1] \
            and (days[1] - days[0]).days <= 4:
        days = [days[0] + timedelta(days=k) for k in range((days[1] - days[0]).days + 1)]
    return sorted(set(days))


def _details(panel) -> dict[str, str]:
    """{'ort rennstrecke': 'Hockenheim (GER)', 'teilnahme- gebühr': 'CHF 1`360.- …', …}"""
    found: dict[str, str] = {}
    if panel is None:
        return found
    for label in panel.css("h5"):
        value = label.parent.css_first("ul") if label.parent is not None else None
        found[_text(label).lower()] = _text(value)
    return found


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    heads = [(h, PANEL_ID_RE.fullmatch(h.attributes.get("id") or "")) for h in tree.css("div.panel-heading")]
    heads = [(h, m.group(1)) for h, m in heads if m]
    if not heads:
        raise RuntimeError("no event panels on the Fredy Barth calendar page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for head, pid in heads:
        when = _text(head.css_first("h5"))
        sub_node = head.css_first("h2 span")
        sub = _text(sub_node)
        name = _text(head.css_first("h2"))
        if COUNTRY_ONLY_RE.fullmatch(sub):
            sub = ""
        info = _details(tree.css_first(f"#collapse{pid}"))
        place = next((v for k, v in info.items() if "rennstrecke" in k), "")
        organiser = next((v for k, v in info.items() if "organisiert" in k), "")
        fee = next((v for k, v in info.items() if "geb" in k), "")
        noise = next((v for k, v in info.items() if "rmbe" in k), "")
        blurb = " ".join(_text(p) for p in head.css("p"))
        if TUITION_RE.search(name) or OFF_RE.search(name + " " + when + " " + blurb):
            continue
        if organiser and "barth" not in organiser.lower():
            continue        # another organiser's event, passed on
        low = (name + " " + place).lower()
        circuit = next((c for key, c in CIRCUITS if key in low), None)
        days = _days(when)
        if not circuit or not days:
            continue
        tail = when[MONTH_YEAR_RE.search(when).end():].strip()      # "Saison Finale"
        label = sub or tail
        notes = []
        if re.search(r"street\s+cars?\s+only", label, re.I):
            notes.append("road cars only")
        elif re.search(r"race\s+cars?\s+only", label, re.I):
            notes.append("race cars only")
        fm = FEE_RE.search(fee)
        price_text = None
        if fm:
            cur = (fm.group(1) or fm.group(4)).replace("€", "EUR")
            amount = re.sub(r"\D", "", fm.group(2) or fm.group(3))
            if cur == "EUR" and len(days) == 1:
                price_text = f"€{amount}"
            else:
                notes.append(f"listed fee {cur} {amount}" + (" (not stated whether per day)" if len(days) > 1 else ""))
        if re.search(r"\d", noise):
            notes.append("noise limit " + noise)
        partner = re.sub(r"Fredy Barth\s*-?\s*Motorsport\s*&\s*Events", "", organiser).strip(" ,/&-")
        if partner:
            notes.append("with " + partner)
        for n, d in enumerate(days, 1):
            ext = f"barth-{pid}-{d.isoformat()}"
            if d < today or ext in seen:
                continue
            seen.add(ext)
            day_notes = ([f"Day {n} of {len(days)}"] if len(days) > 1 else []) + notes
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
                event_date=d, booking_url=LISTING_URL,
                title="Trackday" + (f", {label}" if label else ""),
                price_text=price_text, currency="EUR",
                sold_out=bool(FULL_RE.search(_text(head))),
                notes="; ".join(day_notes) or None, session="day",
                external_id=ext, region="EU",
            ))
    return out
