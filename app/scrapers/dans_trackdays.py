"""DANS Trackdays — https://www.dans-trackdays.de/trackdays/

DANS Automotive & Consulting (Düsseldorf) runs two kinds of circuit days:

  Trackdays   open to anyone, road cars and race cars in separate groups
              ("Street & Race") or open pit lane: Hockenheim, Bilster Berg,
              Cartagena
  RaceTests   test days for GT4 / GT3 / Cup / LMP3 cars and teams (Valencia,
              Imola, Zandvoort, Hungaroring, Portimão …); their pages say the
              offer is for business customers only (B2B)

Only the Trackdays are read, from the /trackdays/ page, which is an Elementor
page with one group of widgets per day:

  <h3 class="elementor-icon-box-title"><span>Hockenheim<br>13.02.2027</span></h3>
  … text-editor widget:  <p>Format: Gruppen</p><p>(ab 30 min buchbar)</p>
  … button widget:       <a class="elementor-button" href="…/trackday-hockenheimring-…/">Jetzt buchen</a>

Dates are written "13.02.2027", "16./17.02.2027" or "07.-09.01.2027"; each
day of a range becomes one row. A day that cannot be booked yet has a
mailto: button ("Jetzt vormerken") and is listed without a price.

For a day that can be booked the event page is fetched for its price list
(<ul class="elementor-price-list">). The entry price is only given as the
price when it is one plain "Teilnahmepreis" for a one-day event with VAT
included; anything else (per 30 minutes, afternoon ticket, price for several
days, net prices) is put in the notes as the site words it.

Dropped: the RaceTests, the Nordschleife "Masterclass" training and the
coaching products, none of which are on the /trackdays/ page. (The "Alle
Termine" page mixes all of them without saying which is which.)

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import asyncio
import re
from datetime import date, timedelta
import httpx
from selectolax.parser import HTMLParser
from ._base import RawEvent, UA

SOURCE_SLUG = "dans_trackdays"
ORGANISER = "DANS Trackdays"
LISTING_URL = "https://www.dans-trackdays.de/trackdays/"
MAX_DETAIL_PAGES = 8
MAX_DAYS = 5

CIRCUITS = [
    ("hockenheim", "Hockenheim"), ("bilster", "Bilster Berg"), ("cartagena", "Cartagena"),
    ("nordschleife", "Nürburgring (Nordschleife)"), ("nürburgring", "Nürburgring (Grand Prix)"),
    ("spa", "Spa-Francorchamps"), ("zandvoort", "Zandvoort"), ("zolder", "Zolder"),
    ("oschersleben", "Oschersleben"), ("lausitz", "Lausitzring"), ("sachsenring", "Sachsenring"),
    ("assen", "TT Circuit Assen"), ("meppen", "Meppen Racepark"), ("mettet", "Mettet"),
    ("valencia", "Valencia (Ricardo Tormo)"), ("imola", "Imola"), ("hungaroring", "Hungaroring"),
    ("portim", "Portimão"),
]
# "13.02.2027", "16./17.02.2027", "07.-09.01.2027"
DATE_RE = re.compile(r"(\d{1,2})\.\s*(?:[-–/]\s*(\d{1,2})\.)?\s*(\d{1,2})\.\s*(20\d\d)")
EURO_RE = re.compile(r"€\s*([\d.]+)")
NOT_A_TRACKDAY_RE = re.compile(r"racetest|race-test|masterclass|coaching|training", re.I)
FULL_RE = re.compile(r"ausgebucht|sold\s*out|abgesagt", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


def _has_class(node, name: str) -> bool:
    return name in (node.attributes.get("class") or "").split()


def _days(text: str) -> list[date]:
    m = DATE_RE.search(text)
    if not m:
        return []
    try:
        last = date(int(m.group(4)), int(m.group(3)), int(m.group(2) or m.group(1)))
        first = date(int(m.group(4)), int(m.group(3)), int(m.group(1)))
    except ValueError:
        return []
    if first > last or (last - first).days >= MAX_DAYS:
        return []
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def _entry_prices(tree: HTMLParser) -> list[tuple[str, int]]:
    """The "Teilnahmepreis …" lines of an event page's price list."""
    out = []
    for item in tree.css("ul.elementor-price-list li"):
        title = _text(item.css_first(".elementor-price-list-title"))
        m = EURO_RE.search(_text(item.css_first(".elementor-price-list-price")))
        if title.lower().startswith("teilnahmepreis") and m:
            digits = m.group(1).replace(".", "")
            if digits.isdigit():
                out.append((title, int(digits)))
    return out


async def fetch() -> list[RawEvent]:
    today = date.today()
    out: list[RawEvent] = []
    async with httpx.AsyncClient(headers={"User-Agent": UA}, follow_redirects=True, timeout=40.0) as client:
        r = await client.get(LISTING_URL)
        r.raise_for_status()
        tree = HTMLParser(r.text)
        heads = tree.css("h3.elementor-icon-box-title")
        if not heads:
            raise RuntimeError("no track day boxes on the DANS Trackdays page")

        entries = []
        for head in heads:
            label = _text(head)
            span = _days(label)
            place = DATE_RE.split(label)[0].strip(" -–|")
            if not span or not place:
                continue
            # the format text and the button are the widgets that follow the box
            widget = head
            while widget is not None and not _has_class(widget, "elementor-widget-icon-box"):
                widget = widget.parent
            fmt, href, button = "", "", ""
            node = widget.next if widget is not None else None
            while node is not None:
                if node.tag == "div":
                    if _has_class(node, "elementor-widget-icon-box"):
                        break
                    if _has_class(node, "elementor-widget-text-editor") and not fmt:
                        fmt = "; ".join(_text(p) for p in node.css("p") if _text(p)) or _text(node)
                    link = node.css_first("a.elementor-button[href]")
                    if link is not None and not href:
                        href, button = link.attributes.get("href") or "", _text(link)
                node = node.next
            if NOT_A_TRACKDAY_RE.search(href) or NOT_A_TRACKDAY_RE.search(fmt):
                continue
            if span[-1] < today:
                continue
            entries.append((place, span, fmt, href, button))

        fetched = 0
        seen: set[str] = set()
        for place, span, fmt, href, button in entries:
            circuit = next((c for key, c in CIRCUITS if key in place.lower()), None) or place.title()
            bookable = href.startswith("http")
            prices: list[tuple[str, int]] = []
            net = False
            if bookable and fetched < MAX_DETAIL_PAGES:
                if fetched:
                    await asyncio.sleep(0.5)
                fetched += 1
                try:
                    page = await client.get(href)
                    page.raise_for_status()
                    detail = HTMLParser(page.text)
                    prices = _entry_prices(detail)
                    net = "netto" in _text(detail.css_first("body")).lower()
                except httpx.HTTPError:
                    prices = []
            plain = (len(prices) == 1 and len(span) == 1 and not net
                     and prices[0][0].strip().lower() == "teilnahmepreis")
            afternoon = bool(prices) and all("nachmittag" in t.lower() or "minuten" in t.lower()
                                             for t, _ in prices) and any("nachmittag" in t.lower() for t, _ in prices)
            fmt_text = (fmt.replace("Format: ", "").replace("openpitlane", "open pit lane")
                        .replace("Gruppen", "groups").replace("(", "").replace(")", ""))
            for i, d in enumerate(span, 1):
                key = f"dans-{circuit.lower().replace(' ', '-')}-{d.isoformat()}"
                if d < today or key in seen:
                    continue
                seen.add(key)
                notes = [f"Day {i} of {len(span)}"] if len(span) > 1 else []
                if fmt_text:
                    notes.append(fmt_text)
                if prices and not plain:
                    notes.append(", ".join(f"{t} €{p}" for t, p in prices)
                                 + (" (net, plus VAT)" if net else ""))
                if not bookable:
                    notes.append("not yet on sale, register interest by email")
                out.append(RawEvent(
                    source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
                    event_date=d, booking_url=href if bookable else LISTING_URL,
                    title="Trackday", price_text=f"€{prices[0][1]}" if plain else None,
                    currency="EUR", sold_out=bool(FULL_RE.search(button) or FULL_RE.search(fmt)),
                    notes="; ".join(notes) or None,
                    session="pm" if afternoon else "day",
                    external_id=key, region="EU",
                ))
    return out
