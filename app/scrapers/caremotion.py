"""Caremotion — https://www.caremotion.swiss/ (Swiss driving school, Winterthur)

Caremotion runs winter driving courses on its own closed snow track at Zernez
(Engadin, Switzerland) and, in summer, car track days in France under the name
speedemotion (run with Coast Racing). Its own pages (/termine/, the course
pages) hold no dates in the markup: a script on every page reads the public
offer list of Caremotion's edoobox booking account and draws the dates from it.
This reads that same list, one request:

  https://app1.edoobox.com/cmo/?edref=cmo

  <tr class="angebot_row clickable">
    <td>05.01.2027, Winterfahrtraining Zernez - FVS Zertifiziert</td>
    <td>04.01.2027 – 05.01.2027</td>          (one date for a one-day offer)
    <td>Mo Di</td>
    <td>520.00 CHF</td>                        ("389.00 EUR – 449.00 EUR" on some)
    <td><a href="https://app1.edoobox.com/de/cmo/Personenwagen/Wintertrainings%20Zernez/Kurs.ed.…">Details</a></td>
    <td><span class="glyphicon glyphicon-hourglass …"></span></td>   (hourglass = full)
    <td>2</td>                                 (free places)

The folders in the link say what an offer is. Kept, all in the customer's own
car:

  Personenwagen / Wintertrainings Zernez
    "Winterfahrtraining Zernez - FVS Zertifiziert"  two dates: the evening
        before (18:15 at the hotel in Zernez, theory, dinner, room) and the
        training day. The organiser names the course by the training day, and
        all the driving is on that day, so the row is filed on the TRAINING
        day with the evening before in the notes.
    "Tageskurs - Winterfahrtraining Zernez"         the training day only.
    "Driftkurs Zernez"                              one day of drifting on snow.
  Personenwagen / Rennstrecke  Sport / <circuit>
    "… Trackday Auto", "… Openpitlane"              speedemotion track days
        (Anneau du Rhin, Mirecourt, Dijon in 2027).

Dropped: everything under Motorrad (motorbike courses), everything under
Fahrlehrerweiterbildung (further training for driving instructors, including
the "Kat.B Winterfahrtraining Zernez" day, which the public cannot book), and
any car offer whose name is none of the above. The trips to Sweden (Porsche,
GR Yaris: supplied cars) are not in this list at all.

Two groups of the same course on the same day are one row: places added up,
sold out only when every group is full.

Prices are in Swiss francs except Mirecourt (euro). A franc price goes in the
notes. The winter course prices shown are for holders of a Swiss driving
licence: the course pages say a CHF 100 road-safety fund (FVS) contribution is
already taken off, so others pay CHF 100 more. That, the evening-before
programme and the tyre rule come from the course pages on caremotion.swiss
(read December 2026), not from the offer list.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from urllib.parse import unquote, urlsplit
from ._base import RawEvent, get_html

SOURCE_SLUG = "caremotion"
ORGANISER = "Caremotion"
LISTING_URL = "https://app1.edoobox.com/cmo/?edref=cmo"

DATE_RE = re.compile(r"(\d\d)\.(\d\d)\.(20\d\d)")
LEAD_DATE_RE = re.compile(r"^\s*\d\d\.\d\d\.20\d\d\s*,?\s*")
PRICE_RE = re.compile(r"(\d[\d'’]*)(?:\.\d\d)?\s*(CHF|EUR)")
TRACKDAY_RE = re.compile(r"track\s*day|open\s*pit", re.I)
OPEN_PIT_RE = re.compile(r"open\s*pit", re.I)
COUNTRY_TAIL_RE = re.compile(r"\s+[A-Z]{1,3}$")
# Names as Europa Trackdays spelled them, so the map and the hand-over agree.
CIRCUITS = [
    ("anneau du rhin", "Anneau du Rhin"), ("mirecourt", "Mirecourt"),
    ("dijon", "Dijon-Prenois"),
]
TYRES = "Winter tyres required, no studs."
FVS = "with a Swiss driving licence, CHF 100 more without (road-safety fund contribution)"


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _money(cell: str) -> tuple[list[int], str | None]:
    """'420.00 CHF – 490.00 CHF' -> ([420, 490], 'CHF')."""
    found = PRICE_RE.findall(cell)
    amounts = sorted({int(re.sub(r"\D", "", a)) for a, _ in found})
    return amounts, (found[0][1] if found else None)


def _classify(folders: list[str], name: str, days: list[date]):
    """(kind, circuit, title) for an offer we list, else None."""
    if not folders or folders[0].lower() != "personenwagen":
        return None                         # motorbikes, instructors' courses
    low = name.lower()
    area = " ".join(folders[1:]).lower()
    if "zernez" in area or "zernez" in low:
        if "drift" in low:
            return "drift", "Zernez", f"{name} (drift course on snow)"
        if "winterfahrtraining" in low:
            if "tageskurs" in low or len(set(days)) == 1:
                return "day", "Zernez", "Winterfahrtraining Zernez, Tageskurs (winter driving course on snow and ice)"
            return "hotel", "Zernez", "Winterfahrtraining Zernez, 2 Tage mit Hotel (winter driving course on snow and ice)"
        return None
    if "rennstrecke" in area and TRACKDAY_RE.search(name):
        where = (name + " " + area).lower()
        circuit = next((c for key, c in CIRCUITS if key in where), None)
        if circuit is None and len(folders) > 2:
            circuit = COUNTRY_TAIL_RE.sub("", folders[2]).strip()
        if not circuit:
            return None
        title = "speedemotion Trackday" + (" (open pit lane)" if OPEN_PIT_RE.search(name) else "")
        return "track", circuit, title
    return None


def _notes(kind: str, amounts: list[int], cur: str | None, first: date, last: date) -> tuple[str | None, str | None]:
    """(price_text, notes). Only a euro price goes in price_text."""
    price_text = None
    money = ""
    if amounts and cur == "CHF":
        money = "CHF " + " to ".join(str(a) for a in amounts)
    elif amounts and cur == "EUR":
        price_text = f"€{amounts[0]}"
        if len(amounts) > 1:
            money = f"€{amounts[0]} to €{amounts[-1]} depending on the option booked"
    if kind == "track":
        parts = ["Own car", money]
        if last > first:
            parts.append(f"{(last - first).days + 1} days")
        return price_text, ". ".join(p for p in parts if p) + "."
    parts = ["Course, own car"]
    if kind in ("hotel", "day") and money and cur == "CHF":
        parts.append(f"{money} {FVS}")
    elif money:
        parts.append(money)
    if kind == "hotel" and (last - first).days == 1:
        parts.append(f"Starts the evening before ({first.day}.{first.month}., 18:15 at the hotel in Zernez: "
                     "theory and dinner); single room and meals included")
    elif kind == "hotel":
        parts.append(f"{(last - first).days + 1} days, hotel included")
    return price_text, ". ".join(parts) + ". " + TYRES


async def fetch() -> list[RawEvent]:
    today = date.today()
    tree = await get_html(LISTING_URL, timeout=40.0)
    rows = tree.css("tr.angebot_row")
    if not rows:
        raise RuntimeError("no offer rows in Caremotion's edoobox list")

    groups: dict[tuple, dict] = {}
    readable = 0
    for tr in rows:
        cells = [_text(td) for td in tr.css("td")]
        link = tr.css_first("a[href*='/cmo/']")
        if link is None or len(cells) < 5:
            continue
        href = link.attributes.get("href") or ""
        path = [unquote(p).strip() for p in urlsplit(href).path.split("/") if p]
        if "cmo" not in path:
            continue
        folders = path[path.index("cmo") + 1:-1]
        days = []
        for m in DATE_RE.finditer(cells[1]):
            try:
                days.append(date(int(m.group(3)), int(m.group(2)), int(m.group(1))))
            except ValueError:
                pass
        if not days:
            continue
        readable += 1
        name = LEAD_DATE_RE.sub("", cells[0]).strip(" ,")
        what = _classify(folders, name, days)
        if what is None:
            continue
        kind, circuit, title = what
        first, last = min(days), max(days)
        # The two-date winter course: evening before + training day. It is
        # filed on the training day. Anything longer runs first day to last.
        on = last if kind == "hotel" and (last - first).days == 1 else first
        if last < today:
            continue
        free = int(cells[-1]) if cells[-1].isdigit() else None
        full = tr.css_first(".glyphicon-hourglass") is not None or (free is not None and free <= 0)
        amounts, cur = _money(cells[3])
        g = groups.setdefault((kind, circuit, on), {
            "title": title, "first": first, "last": last, "amounts": amounts, "cur": cur,
            "url": None, "first_url": href, "free": None, "all_full": True,
        })
        if not full:
            g["all_full"] = False
            g["url"] = g["url"] or href
            if free is not None:
                g["free"] = (g["free"] or 0) + free

    if not readable:
        raise RuntimeError("Caremotion's edoobox list has offer rows but none could be read")

    out: list[RawEvent] = []
    for (kind, circuit, on), g in sorted(groups.items(), key=lambda kv: (kv[0][2], kv[0][0])):
        price_text, notes = _notes(kind, g["amounts"], g["cur"], g["first"], g["last"])
        slug = re.sub(r"[^a-z0-9]+", "-", circuit.lower()).strip("-")
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
            event_date=on, booking_url=g["url"] or g["first_url"], title=g["title"],
            price_text=price_text, currency="EUR",
            sold_out=g["all_full"], spaces_left=0 if g["all_full"] else g["free"],
            stock_status="Sold Out" if g["all_full"] else None,
            notes=notes, session="day",
            external_id=f"caremotion-{kind}-{slug}-{on.isoformat()}", region="EU",
            end_date=g["last"] if g["last"] > on else None,
        ))
    return out
