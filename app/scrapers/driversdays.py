"""DriversDays — https://driversdays.nl/

Dutch track day club (since 2004): open pit lane days at Zandvoort, Assen,
Spa and Bilster Berg. The home page carries the whole calendar as cards:

  <section class="cal" id="kalender"> … <div class="cal-grid">
    <div class="ev">
      <div class="ev-top"><span class="ev-date">zo 28 feb 2027</span>
                          <span class="ev-flag">Nederland</span></div>
      <div class="ev-body"><h3>TT Circuit Assen <span>hele dag</span></h3>
        <div class="ev-meta">… Open pitlane, hele dag … Geluidsnorm 98 dB</div>
        <div class="ev-price"><b>€ 780</b></div>      (or "Prijs nader te bepalen")
        <a class="btn" href="#inschrijven">Aanmelden</a></div></div>

Kept: every card with a full date and a circuit we can name (all of them are
own-car open pit lane days).
Left out: the "Roadtour" card (a road trip, dated only "juni 2027").

The €780 on the Assen card is what the page shows; the site does not say
whether that is per car or per driver, so it is passed on as shown.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import make_date

SOURCE_SLUG = "driversdays"
ORGANISER = "DriversDays.nl"
BASE_URL = "https://driversdays.nl"
LISTING_URL = BASE_URL + "/"

# key in the card heading -> (circuit name, key of its /trackday-… page)
CIRCUITS = [
    ("zandvoort", "Zandvoort"), ("assen", "TT Circuit Assen"),
    ("spa", "Spa-Francorchamps"), ("bilster", "Bilster Berg"),
    ("zolder", "Zolder"), ("meppen", "Meppen Racepark"), ("mettet", "Mettet"),
    ("nürburgring", "Nürburgring (Grand Prix)"), ("nurburgring", "Nürburgring (Grand Prix)"),
]
DATE_RE = re.compile(r"(\d{1,2})\s+([^\W\d_]{3,10})\.?\s+(20\d\d)")
PRICE_RE = re.compile(r"€\s*(\d{1,3}(?:\.\d{3})*|\d+)(?:,(\d{2}))?")
NOISE_RE = re.compile(r"(\d{2,3})\s*dB", re.I)
FULL_RE = re.compile(r"\b(vol|volgeboekt|uitverkocht|volzet)\b", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    cards = tree.css(".cal-grid .ev")
    if not cards:
        raise RuntimeError("no calendar cards on the DriversDays home page")

    # The footer links each circuit's own page: /trackday-assen, /trackday-zandvoort …
    pages = {}
    for a in tree.css('a[href^="/trackday-"]'):
        href = a.attributes.get("href") or ""
        pages.setdefault(href.split("/trackday-", 1)[1].lower(), BASE_URL + href)

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for card in cards:
        m = DATE_RE.search(_text(card.css_first(".ev-date")))
        d = make_date(m.group(1), m.group(2), m.group(3)) if m else None
        if not d or d < today:
            continue                    # "juni 2027" (the road tour) has no day
        heading = _text(card.css_first("h3"))
        low = heading.lower()
        hit = next(((key, name) for key, name in CIRCUITS if key in low), None)
        if not hit:
            continue                    # a venue we cannot name is not worth a guess
        key, circuit = hit
        session = ("evening" if "avond" in low else "am" if "ochtend" in low
                   else "pm" if "middag" in low and "hele" not in low else "day")
        eid = f"dd-{key.replace('ü', 'u')}-{d.isoformat()}" + ("" if session == "day" else f"-{session}")
        if eid in seen:
            continue
        seen.add(eid)

        meta = _text(card.css_first(".ev-meta"))
        price_box = _text(card.css_first(".ev-price"))
        button = _text(card.css_first("a.btn"))
        pm = PRICE_RE.search(price_box)
        price = None
        if pm:
            price = "€" + pm.group(1).replace(".", "") + (f".{pm.group(2)}" if pm.group(2) else "")
        nm = NOISE_RE.search(meta)
        notes = []
        if "open pitlane" in meta.lower():
            notes.append("Open pit lane")
        if "lunchpauze" in meta.lower():
            notes.append("lunch break included")
        if not price and "nader te bepalen" in price_box.lower():
            notes.append("price to be announced")
        booking = next((url for slug, url in pages.items() if key in slug), LISTING_URL + "#kalender")
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
            event_date=d, booking_url=booking, title="Trackday (open pit lane)",
            price_text=price, currency="EUR",
            noise_text=f"{nm.group(1)} dB" if nm else None,
            sold_out=bool(FULL_RE.search(price_box + " " + button)),
            notes=", ".join(notes) or None, session=session,
            external_id=eid, region="EU",
        ))
    return out
