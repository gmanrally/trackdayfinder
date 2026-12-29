"""Circuit de Chambley (Chambley Grand Est) — https://www.circuit-chambley.fr/

The circuit's own-car days are its "OPEN" days: turn up without booking, pay
on the day, 30 € per 20 minute session, saloon cars only. They have no page of
their own; the home page gives them twice:

  <li><strong>Prochaines dates provisoires 2027</strong> : 14 février , 21 mars,
      18 avril, … 10 octobre et 14 novembre</li>

and in the month tabs of "Evènements à venir" (tab title "FEV. 2027", then
list items such as "14 février : Journée OPEN Circuit Chambley").

Both are read and joined on the date. A day that is only in the "provisoires"
line and not yet in a month tab is marked provisional in the notes.

Kept: "Journée OPEN" days only. Dropped from the month tabs: "Roulage Auto"
and "Roulage Auto Drift" (days run by clubs and organisers who hire the
circuit, with no organiser or booking route given), the Expert Pilot "stages"
(supplied cars), bike days, children's courses and the Retro meeting. The
weekday "roulage sur réservation" is by phone and has no dates.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import make_date, month_number

SOURCE_SLUG = "chambley"
ORGANISER = "Circuit de Chambley"
CIRCUIT = "Chambley"
HOME_URL = "https://www.circuit-chambley.fr/"

NEXT_DATES_RE = re.compile(r"Prochaines\s+dates\s*(provisoires)?\s*(20\d\d)\s*:?\s*(.+)", re.I | re.S)
DAY_MONTH_RE = re.compile(r"(\d{1,2})(?:er)?\s+([^\W\d_]{3,10})")
TAB_TITLE_RE = re.compile(r"([^\W\d_]{3,10})\.?\s+(20\d\d)")
# "14 février : Journée OPEN Circuit Chambley", "05 et 06 mars : …", "12 au 14 août : …"
ENTRY_RE = re.compile(r"^\s*(\d{1,2}(?:[\s,]*(?:et|au|,)?\s*\d{1,2})*)\s+([^\W\d_]{3,10})\s*:\s*(.+)$", re.S)
PRICE_NOTE = "€30 per 20-minute session, no booking, pay on the day; saloon cars only"


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _days(prefix: str) -> list[int]:
    nums = [int(n) for n in re.findall(r"\d{1,2}", prefix)]
    if " au " in f" {prefix} " and len(nums) == 2 and nums[0] < nums[1]:
        return list(range(nums[0], nums[1] + 1))
    return nums


async def fetch() -> list[RawEvent]:
    tree = await get_html(HOME_URL, timeout=40.0)
    today = date.today()
    found: dict[date, bool] = {}        # date -> provisional
    structure = False

    # 1. the month tabs: the year is in the tab title, the days in its panel
    years: dict[str, tuple[int, int]] = {}
    for button in tree.css("button.e-n-tab-title"):
        m = TAB_TITLE_RE.search(_text(button))
        month = month_number(m.group(1)) if m else None
        if month:
            years[button.attributes.get("data-tab-index") or ""] = (month, int(m.group(2)))
    for panel in tree.css('div[role="tabpanel"]'):
        tab = years.get(panel.attributes.get("data-tab-index") or "")
        if not tab:
            continue
        structure = True
        for li in panel.css("li"):
            m = ENTRY_RE.match(_text(li))
            if not m or not re.search(r"\bopen\b", m.group(3), re.I):
                continue
            if month_number(m.group(2)) != tab[0]:
                continue
            for day in _days(m.group(1)):
                d = make_date(day, m.group(2), tab[1])
                if d:
                    found[d] = False

    # 2. the "Prochaines dates provisoires 2027 : …" line of the OPEN box
    for li in tree.css("li"):
        m = NEXT_DATES_RE.search(_text(li))
        if not m:
            continue
        structure = True
        for day, word in DAY_MONTH_RE.findall(m.group(3)):
            d = make_date(day, word, m.group(2))
            if d and d not in found:
                found[d] = bool(m.group(1))

    if not structure:
        raise RuntimeError("no OPEN dates line and no event tabs on the Chambley home page")

    out: list[RawEvent] = []
    for d in sorted(found):
        if d < today:
            continue
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
            event_date=d, booking_url=HOME_URL, title="Journée Open",
            currency="EUR", session="day",
            notes=PRICE_NOTE + ("; provisional date" if found[d] else ""),
            external_id=f"chambley-open-{d.isoformat()}", region="EU",
        ))
    return out
