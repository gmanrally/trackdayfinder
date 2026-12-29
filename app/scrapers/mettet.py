"""Circuit de Mettet (Mettet XP) — https://mettet-xp.be/mettet-rx-trackdays/

The Circuit Jules Tacheny runs its own car days under the name "Mettet RX
Experience": rallycross track days on the asphalt-and-dirt layout, free
driving with an open pit lane ("roulage libre en open pitlane"), sold per
day and per driver. One page carries everything, twice over:

  <h2>DATES & HORAIRES</h2>
  <div class="textbox"> … <ul><li>17 janvier 2027</li>
                              <li>6 novembre 2027 (demi journée)</li> …

  and, in the sign-up form, one checkbox per day that can be booked:
  <input type="checkbox" name="daterx[]" value="17-01-2027">

Both are read and joined on the date, because the hand-typed list can name a
day before the form offers it (and the other way round).

Kept: the RX (rallycross, cars) days only.
Left out: the supermoto, quad, dirt track and mini-moto days on the same
form (`datesm[]` and the rest: bikes), and everything else on the circuit's
calendar: other organisers' days (Speed4fun and the like have their own
sources), the schools and the "baptême / stage" providers, which the circuit
says it does not run itself.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import DAY_MONTH_YEAR_RE, make_date

SOURCE_SLUG = "mettet"
ORGANISER = "Circuit de Mettet"
LISTING_URL = "https://mettet-xp.be/mettet-rx-trackdays/"
CIRCUIT = "Mettet"

FORM_DATE_RE = re.compile(r"^(\d{2})-(\d{2})-(20\d\d)$")
PRICE_RE = re.compile(r"Roulage libre\s*:?\s*(\d{2,4})\s*€", re.I)
NOISE_RE = re.compile(r"(\d{2,3})\s*db\b", re.I)
HALF_RE = re.compile(r"demi[\s-]*journ", re.I)
FULL_RE = re.compile(r"complet|sold[\s-]*out", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)

    # 1. The typed list under "DATES & HORAIRES".
    box = None
    for h2 in tree.css("h2"):
        if _text(h2).upper().startswith("DATES"):
            box = h2.parent
            break
    listed: dict[date, str] = {}
    if box is not None:
        for li in box.css("li"):
            line = _text(li)
            m = DAY_MONTH_YEAR_RE.search(line)
            d = make_date(m.group(1), m.group(2), m.group(3)) if m else None
            if d:
                listed[d] = line

    # 2. The days the sign-up form offers for the RX discipline.
    boxes = tree.css('input[name="daterx[]"]')
    bookable: set[date] = set()
    for inp in boxes:
        m = FORM_DATE_RE.match((inp.attributes.get("value") or "").strip())
        if m:
            try:
                bookable.add(date(int(m.group(3)), int(m.group(2)), int(m.group(1))))
            except ValueError:
                pass

    if box is None and not boxes:
        raise RuntimeError("neither the dates box nor the RX date checkboxes on the Mettet RX page")

    page_text = _text(tree.body)
    pm = PRICE_RE.search(page_text)
    nm = NOISE_RE.search(page_text)

    today = date.today()
    out: list[RawEvent] = []
    for d in sorted(set(listed) | bookable):
        if d < today:
            continue
        line = listed.get(d, "")
        if "annul" in line.lower():
            continue                    # a day struck off as cancelled
        notes = ["Rallycross layout (asphalt and dirt), open pit lane", "price per driver"]
        if HALF_RE.search(line):
            notes.append("half day")
        if d not in bookable and boxes:
            notes.append("not yet on the sign-up form")
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
            event_date=d, booking_url=LISTING_URL,
            title="Mettet RX Experience (rallycross track day)",
            price_text=f"€{pm.group(1)}" if pm else None, currency="EUR",
            noise_text=f"{nm.group(1)} dB" if nm else None,
            sold_out=bool(FULL_RE.search(line)),
            notes="; ".join(notes), session="day",
            external_id=f"mettet-rx-{d.isoformat()}", region="EU",
        ))
    return out
