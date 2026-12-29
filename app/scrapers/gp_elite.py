"""GP Elite — https://gp-elite.com/calendar

Dutch Porsche specialist that runs track days at Zandvoort, Assen and Spa
beside its driver training. The calendar is a definition list per month:

  <dl class="calendar-list">
    <dt><div class="date"><time datetime="07/04/2027">7</time></div>
        <span class="state">Open</span></dt>
    <dd><div class="title">Exclusive Trackday</div>
        <div class="location">Zandvoort</div>
        <a class="book" href="/training/gp-trackdays/exclusive-trackday?date=13279">…</a></dd>

Only entries whose booking link sits under /training/gp-trackdays/ are
read. The circuit, rally, drift and winter training products share the same
calendar and are left out: they are tuition, not track days.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html

SOURCE_SLUG = "gp_elite"
ORGANISER = "GP Elite"
BASE_URL = "https://gp-elite.com"
LISTING_URL = BASE_URL + "/calendar"

TRACKDAY_PATH = "/training/gp-trackdays/"
DATETIME_RE = re.compile(r"(\d{1,2})/(\d{1,2})/(20\d\d)")
DATE_ID_RE = re.compile(r"[?&]date=(\d+)")
CIRCUITS = [
    ("zandvoort", "Zandvoort"), ("assen", "TT Circuit Assen"), ("spa", "Spa-Francorchamps"),
    ("lelystad", "RDW Lelystad"), ("portim", "Portimão"), ("zolder", "Zolder"),
    ("nürburgring", "Nürburgring (Grand Prix)"), ("nurburgring", "Nürburgring (Grand Prix)"),
    ("meppen", "Meppen Racepark"), ("mettet", "Mettet"),
]


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    lists = tree.css("dl.calendar-list")
    if not lists:
        raise RuntimeError("no calendar list on the GP Elite calendar page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for dl in lists:
        current = None      # the <dt> that the next <dd> belongs to
        node = dl.child
        while node is not None:
            if node.tag == "dt":
                current = node
            elif node.tag == "dd" and current is not None:
                link = node.css_first("a.book[href]") or node.css_first("a[href]")
                href = (link.attributes.get("href") or "") if link else ""
                time_node = current.css_first("time[datetime]")
                m = DATETIME_RE.search(time_node.attributes.get("datetime") or "") if time_node else None
                if TRACKDAY_PATH in href and m:
                    try:
                        d = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
                    except ValueError:
                        d = None
                    place = _text(node.css_first(".location"))
                    circuit = next((name for key, name in CIRCUITS
                                    if key in place.lower() or key in href.lower()), None)
                    id_m = DATE_ID_RE.search(href)
                    key = id_m.group(1) if id_m else f"{href}-{d}"
                    if d and d >= today and circuit and key not in seen:
                        seen.add(key)
                        title = _text(node.css_first(".title")) or "GP Trackday"
                        low = title.lower()
                        state = _text(current.css_first(".state")).lower()
                        out.append(RawEvent(
                            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
                            event_date=d, booking_url=BASE_URL + href if href.startswith("/") else href,
                            title=title, currency="EUR", sold_out="full" in state,
                            session=("evening" if "evening" in low or "avond" in low
                                     else "pm" if "afternoon" in low or "middag" in low else "day"),
                            is_package="travel" in low,
                            external_id=f"gpe-{key}", region="EU",
                        ))
            node = node.next
    return out
