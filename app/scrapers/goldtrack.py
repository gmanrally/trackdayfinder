"""Goldtrack — https://goldtrack.co.uk/racing/track-days/

WordPress + Avada/Fusion Builder. Each event is an <article class="... category-track-days ...">.
Each article contains a link with the full title like:
  "Anglesey Int Circuit Track day Monday 18th May 2026"
URL slug: e.g. /anglesey-circuit-track-day-mon-18-may-goldtrack-2026/

December 2026: the listing was rebuilt without the <article> cards. A day is
now a plain "Book Now" link to /track-days/<circuit>-track-day-DD-month-YYYY/
and the only label on the page is an image caption written for social media,
so the circuit and the date are read from the link itself. The old cards are
still read first in case the theme brings them back.

Late December 2026: the 2027 season went up as cards linking to
/<circuit-page>/<slug>-YYYY-MM-DD/, which neither reader above matches, so
only one day of some thirty was being read. `_iso_cards` reads those.
"""
from __future__ import annotations
import re
from datetime import date, datetime
from pathlib import Path
from typing import Optional
from selectolax.parser import Node
from ._base import RawEvent, get_html_js

SOURCE_SLUG = "goldtrack"
ORGANISER = "Goldtrack"
LISTING_URL = "https://goldtrack.co.uk/racing/track-days/"
DEBUG_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "debug"

TITLE_DATE_RE = re.compile(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)\s+(\d{4})")
SLUG_DATE_RE = re.compile(r"(\d{1,2})-([a-z]+)-(?:goldtrack-)?(\d{4})", re.I)
DAY_LINK_RE = re.compile(r"/track-days/([a-z0-9-]+-\d{1,2}-[a-z]+-\d{4})/?$", re.I)
ISO_LINK_RE = re.compile(r"-(20\d\d)-(\d{2})-(\d{2})/?$")
CIRCUIT_SPLIT_RE = re.compile(r"\s+(?:Circuit|Track\s*day|GP|Int|International|Grand)", re.I)
PRICE_RE = re.compile(r"£\s*([\d,]+(?:\.\d\d)?)")
SPAN_RE = re.compile(r"\d{1,2}\s*[–-]\s*\d{1,2}\s+[A-Za-z]+\s+20\d\d")
NOISE_RE = re.compile(r"(\d{2,3})\s*dB", re.I)


async def fetch() -> list[RawEvent]:
    DEBUG_DIR.mkdir(parents=True, exist_ok=True)
    tree = await get_html_js(LISTING_URL, wait_selector='a[href*="/track-days/"]')
    (DEBUG_DIR / "goldtrack.html").write_text(tree.html or "", encoding="utf-8", errors="ignore")

    out: list[RawEvent] = []
    seen_urls = set()
    for art in tree.css("article.category-track-days"):
        for a in art.css("a[aria-label]"):
            label = a.attributes.get("aria-label") or ""
            href = a.attributes.get("href") or ""
            if not label or href in seen_urls:
                continue
            seen_urls.add(href)
            ev = _parse(label, href)
            if ev:
                out.append(ev)
            break

    for a in tree.css("a[href]"):
        href = (a.attributes.get("href") or "").split("?")[0]
        m = DAY_LINK_RE.search(href)
        if not m:
            continue
        # The page writes this link both site-relative and with a mangled
        # scheme ("s://www..."), so the address is rebuilt from the slug:
        # one day, one working link.
        href = f"https://www.goldtrack.co.uk/track-days/{m.group(1)}/"
        if href in seen_urls:
            continue
        seen_urls.add(href)
        ev = _parse(_title_from_slug(m.group(1)), href)
        if ev:
            out.append(ev)

    out.extend(_iso_cards(tree, {(e.circuit_raw.lower(), e.event_date) for e in out}))
    return out


def _iso_cards(tree, have: set) -> list[RawEvent]:
    """The 2027 season cards. Each day links three times (picture, title and
    button) to /<circuit-page>/<slug>-YYYY-MM-DD/; the title link carries the
    wording, e.g. "Snetterton 300 Circuit Track Day – Thursday 11 March 2027",
    and sits beside the noise limit and the "FROM £229" price."""
    best: dict[str, Node] = {}
    for a in tree.css("a[href]"):
        href = (a.attributes.get("href") or "").split("?")[0]
        if "goldtrack.co.uk" not in href or not ISO_LINK_RE.search(href):
            continue
        text = " ".join((a.text() or "").split())
        old = best.get(href)
        if old is None or (TITLE_DATE_RE.search(text) and not TITLE_DATE_RE.search(old.text() or "")):
            best[href] = a

    out: list[RawEvent] = []
    for href, a in best.items():
        y, mo, d = (int(x) for x in ISO_LINK_RE.search(href).groups())
        try:
            event_date = date(y, mo, d)
        except ValueError:
            continue
        text = " ".join((a.text() or "").split())
        slug = href.rstrip("/").rsplit("/", 1)[-1]
        title = text if TITLE_DATE_RE.search(text) else _title_from_slug(slug[:-11])
        circuit_raw = CIRCUIT_SPLIT_RE.split(title, maxsplit=1)[0].strip(" –-") or title
        if (circuit_raw.lower(), event_date) in have:
            continue        # the same day already read from a /track-days/ link
        have.add((circuit_raw.lower(), event_date))

        price = noise = None
        card = a.parent
        for _ in range(8):
            if card is None:
                break
            p = card.css_first(".gt27-card-price")
            if p is not None:
                pm = PRICE_RE.search(p.text() or "")
                price = f"£{pm.group(1)}" if pm else None
                n = card.css_first(".gt27-card-db")
                nm = NOISE_RE.search(n.text() or "") if n is not None else None
                noise = f"{nm.group(1)} dB" if nm else None
                break
            card = card.parent
        span = SPAN_RE.search(title)
        out.append(RawEvent(
            source=SOURCE_SLUG, organiser=ORGANISER,
            circuit_raw=circuit_raw, event_date=event_date, booking_url=href,
            title=title, price_text=price, noise_text=noise,
            notes=f"Two-day booking, {span.group(0)}" if span else None,
            session="day", external_id=slug,
            region="EU" if "spa-francorchamps" in href else "UK",
        ))
    return out


def _title_from_slug(slug: str) -> str:
    """'silverstone-grand-prix-circuit-track-day-01-march-2027' ->
    'Silverstone Grand Prix Circuit Track Day 01 March 2027'."""
    return " ".join(w.upper() if w.lower() == "gp" else w.capitalize()
                    for w in slug.split("-") if w)


def _parse(title: str, href: str) -> Optional[RawEvent]:
    event_date = _date_from_title(title) or _date_from_slug(href)
    if not event_date:
        return None

    # circuit name = leading words before "Circuit" / "Track"
    circuit_raw = re.split(r"\s+(?:Circuit|Track\s*day|GP|Int|International|Grand)", title, maxsplit=1, flags=re.I)[0].strip() or title
    sku = href.rstrip("/").rsplit("/", 1)[-1]

    return RawEvent(
        source=SOURCE_SLUG, organiser=ORGANISER,
        circuit_raw=circuit_raw, event_date=event_date, booking_url=href,
        title=title, session="day", external_id=sku,
    )


def _date_from_title(t: str) -> Optional[date]:
    m = TITLE_DATE_RE.search(t)
    if not m:
        return None
    for fmt in ("%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", fmt).date()
        except ValueError:
            continue
    return None


def _date_from_slug(href: str) -> Optional[date]:
    m = SLUG_DATE_RE.search(href.lower())
    if not m:
        return None
    for fmt in ("%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", fmt).date()
        except ValueError:
            continue
    return None
