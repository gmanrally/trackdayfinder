"""Hockenheimring — https://www.hockenheimring.de/activities/fahrerlebnisse/touristenfahrten/

The circuit's own tourist laps (Touristenfahrten): anyone may drive their
own road vehicle on the track in 15-minute slots, cars and motorbikes taking
turns in separate groups. The dates sit in one card on the page:

  <div class="contentCard__inner">
    <h2>Termine</h2>
    <h3>full day edition</h3>
    <ul><li>Freitag, 16.04.2027 – <a href="…Zeitplan….pdf">Zeitplan</a> – Grand-Prix-Kurs</li> …</ul>
    <p>Ein Ticket entspricht zwei Timeslots zu je 15 Minuten für insgesamt 55€ …</p>
    <p><a class="button" href="https://tickets.hockenheimring.de/…">Tickets sichern</a></p>
    <h3>Special Evening edition</h3>
    <ul>…</ul> <p>…einem Timeslot mit 15 Minuten für insgesamt 25 € …</p> <p><a …></p>

Kept: every dated line, with the edition and the layout (Grand-Prix-Kurs or
the shorter IDM-Kurs) in the title. The ticket price buys slots, not a day,
so it goes in the notes. A line marked as bikes only or cancelled is left
out; none was when this was written, every date ran both cars and bikes.

Left out: everything else under "Fahrerlebnisse" (Renntaxi, Race'n'Roll,
Formel4You, safety training), which are supplied cars or courses.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html

SOURCE_SLUG = "hockenheimring"
ORGANISER = "HockenheimRing"
CIRCUIT = "Hockenheim"
LISTING_URL = "https://www.hockenheimring.de/activities/fahrerlebnisse/touristenfahrten/"

DATE_RE = re.compile(r"(\d{1,2})\.(\d{1,2})\.(20\d\d)")
LAYOUT_RE = re.compile(r"([\w-]*Kurs\b)")
TICKET_RE = re.compile(r"Ticket entspricht\s+(\w+)\s+Timeslots?.*?(\d+)\s*Minuten.*?(\d+(?:,\d\d)?)\s*€", re.I)
COUNT_WORDS = {"einem": 1, "ein": 1, "zwei": 2, "drei": 3, "vier": 4}
BIKES_ONLY_RE = re.compile(r"nur\s+(?:für\s+)?motorr|motorrad-?termin|bikes? only", re.I)
CANCELLED_RE = re.compile(r"abgesagt|entfällt|storniert|cancelled", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    card = next((c for c in tree.css("div.contentCard__inner")
                 if _text(c.css_first("h2")).lower() == "termine"), None)
    if card is None:
        raise RuntimeError("no 'Termine' card on the Hockenheimring Touristenfahrten page")

    # Walk the card in order: a heading opens an edition, the list holds its
    # dates, and the paragraphs after the list give its ticket and shop link.
    editions: list[dict] = []
    node = card.child
    while node is not None:
        if node.tag == "h3":
            editions.append({"name": _text(node), "lines": [], "ticket": None, "url": None})
        elif node.tag == "ul":
            if not editions or editions[-1]["lines"]:
                editions.append({"name": "", "lines": [], "ticket": None, "url": None})
            editions[-1]["lines"] = [_text(li) for li in node.css("li")]
        elif node.tag == "p" and editions and editions[-1]["lines"]:
            tm = TICKET_RE.search(_text(node))
            if tm and not editions[-1]["ticket"]:
                count = COUNT_WORDS.get(tm.group(1).lower()) or (int(tm.group(1)) if tm.group(1).isdigit() else None)
                slots = (f"{count} slot{'s' if count != 1 else ''} of {tm.group(2)} minutes"
                         if count else f"{tm.group(2)}-minute slots")
                editions[-1]["ticket"] = f"€{tm.group(3).replace(',', '.')} per ticket ({slots}), plus booking fee"
            link = node.css_first("a[href]")
            href = (link.attributes.get("href") or "") if link else ""
            if "ticket" in href and not editions[-1]["url"]:
                editions[-1]["url"] = href
        node = node.next

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for ed in editions:
        evening = bool(re.search(r"evening|abend", ed["name"], re.I))
        for line in ed["lines"]:
            m = DATE_RE.search(line)
            if not m or BIKES_ONLY_RE.search(line) or CANCELLED_RE.search(line):
                continue
            try:
                d = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            except ValueError:
                continue
            session = "evening" if evening else "day"
            ext = f"hhr-tf-{d.isoformat()}-{session}"
            if d < today or ext in seen:
                continue
            seen.add(ext)
            lm = LAYOUT_RE.search(line[m.end():])
            title = "Touristenfahrten"
            if ed["name"]:
                title += f" ({ed['name']})"
            if lm:
                title += f", {lm.group(1)}"
            notes = ["tourist laps in 15-minute slots; cars and motorbikes run in separate groups"]
            if ed["ticket"]:
                notes.append(ed["ticket"])
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=CIRCUIT,
                event_date=d, booking_url=ed["url"] or LISTING_URL, title=title,
                currency="EUR", notes="; ".join(notes), session=session,
                external_id=ext, region="EU",
            ))
    return out
