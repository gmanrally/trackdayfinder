"""European Speed Club — https://www.european-speed-club.com/veranstaltungkalendar

German club (Arrow-s Travel AG) that runs coached track days for sports cars
and, in winter, ice driving in Austria and Lapland. The calendar page is
rendered on the server as one <article> per event:

  <article>
    <header><p>23.10.2027 – 24.10.2027</p>
            <h3>Misano - 23. & 24. Oktober 2027</h3></header>
    <ul><li>Trainingsformen: Street, Clubsport</li><li>2 Fahrtage</li>
        <li>Eigene Anreise</li>
        <li>Anreise mit dem eigenen Sportwagen oder CarForGo. …</li></ul>
    ab 3.695 €   <a href="/events/misano-23-24-oktober-2027?categorie=summer">
    Fast ausverkauft (85%)   |   ausverkauft, auf die Warteliste

Kept: the circuit days, which is what Europa Trackdays listed for this club.
An event is read only if its title names a circuit we know AND its card says
you come with your own sports car. A two-day event becomes one row per day;
its price covers both days, so it goes in the notes rather than the price.
Spa days marked "Open Pitlane (Partner Event)" are kept: they are own-car
days sold by the club, run by a partner.

Left out: the winter ice driving at Katschberg and in Lapland (supplied
Porsches and travel packages) and the "Grand Touring" road tours.

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date, timedelta
from ._base import RawEvent, get_html

SOURCE_SLUG = "european_speed_club"
ORGANISER = "European Speed Club"
BASE_URL = "https://www.european-speed-club.com"
LISTING_URL = BASE_URL + "/veranstaltungkalendar"

# first match wins, so the Nordschleife sits above the bare "nürburgring"
CIRCUITS = [
    ("nordschleife", "Nürburgring (Nordschleife)", "nordschleife"),
    ("nürburgring", "Nürburgring (Grand Prix)", "nuerburgring-gp"),
    ("nuerburgring", "Nürburgring (Grand Prix)", "nuerburgring-gp"),
    ("hockenheim", "Hockenheim", "hockenheim"),
    ("boxberg", "Boxberg", "boxberg"),
    ("bilster", "Bilster Berg", "bilster-berg"),
    ("red bull ring", "Red Bull Ring", "red-bull-ring"),
    ("salzburgring", "Salzburgring", "salzburgring"),
    ("spa", "Spa-Francorchamps", "spa"),
    ("zandvoort", "Zandvoort", "zandvoort"),
    ("misano", "Misano", "misano"),
    ("mugello", "Mugello", "mugello"),
    ("imola", "Imola", "imola"),
    ("monza", "Monza", "monza"),
    ("paul ricard", "Paul Ricard", "paul-ricard"),
    ("portim", "Portimão", "portimao"),
    ("barcelona", "Barcelona-Catalunya", "barcelona"),
    ("oschersleben", "Oschersleben", "oschersleben"),
    ("lausitz", "Lausitzring", "lausitzring"),
    ("sachsenring", "Sachsenring", "sachsenring"),
    ("assen", "TT Circuit Assen", "assen"),
    ("zolder", "Zolder", "zolder"),
    ("dijon", "Dijon-Prenois", "dijon"),
    ("anneau du rhin", "Anneau du Rhin", "anneau-du-rhin"),
    ("hungaroring", "Hungaroring", "hungaroring"),
    ("slovakia", "Slovakia Ring", "slovakia-ring"),
]
SKIP_RE = re.compile(r"grand touring|katschberg|lappland|lapland|\beis\b|\bice\b|winter", re.I)
OWN_CAR_RE = re.compile(r"eigene[nms]?\s+(?:sportwagen|fahrzeug|auto|pkw)|own\s+(?:sports?\s*car|car|vehicle)", re.I)
DATE_RE = re.compile(r"(\d{2})\.(\d{2})\.(20\d\d)")
PRICE_RE = re.compile(r"\bab\s*(\d[\d.]*)\s*€", re.I)
FULL_RE = re.compile(r"(?<!fast )ausverkauft|warteliste|(?<!almost )sold out|waiting list|waitlist", re.I)
FEW_RE = re.compile(r"fast ausverkauft|wenige plätze|almost sold out|few places", re.I)
DAYS_LINE_RE = re.compile(r"^\d+\s+Fahrtag", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    dated = 0
    for art in tree.css("article"):
        found = DATE_RE.findall(_text(art.css_first("header p")))
        heading = _text(art.css_first("header h3"))
        if not found or not heading:
            continue
        dated += 1
        body = _text(art)
        if SKIP_RE.search(heading) or not OWN_CAR_RE.search(body):
            continue
        name = heading.split(" - ")[0].strip()
        hit = next(((c, s) for key, c, s in CIRCUITS if key in name.lower()), None)
        if not hit:
            continue        # a venue we cannot name is not worth a guess
        circuit, slug = hit
        try:
            first = date(int(found[0][2]), int(found[0][1]), int(found[0][0]))
            last = date(int(found[-1][2]), int(found[-1][1]), int(found[-1][0]))
        except ValueError:
            continue
        span = (last - first).days + 1
        if not 1 <= span <= 4:
            continue

        lines = [_text(li) for li in art.css("ul li")]
        forms = next((l for l in lines if l and not DAYS_LINE_RE.match(l)
                      and "anreise" not in l.lower()), "")
        forms = re.sub(r"^Trainingsformen:\s*", "", forms, flags=re.I)
        link = next((a.attributes.get("href") or "" for a in art.css("a[href]")
                     if "/events/" in (a.attributes.get("href") or "")), "")
        url = (BASE_URL + link if link.startswith("/") else link) or LISTING_URL
        pm = PRICE_RE.search(body)
        price = pm.group(1).replace(".", "") if pm else None
        full = bool(FULL_RE.search(body))

        for n in range(span):
            d = first + timedelta(days=n)
            ext = f"esc-{slug}-{d.isoformat()}"
            if d < today or ext in seen:
                continue
            seen.add(ext)
            notes = ["own sports car, coaching and pit service included"]
            if span > 1:
                notes.append(f"Day {n + 1} of {span}")
                if price:
                    notes.append(f"from €{price} for the {span} days")
            elif price:
                notes.append("from price")
            if FEW_RE.search(body) and not full:
                notes.append("few places left")
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
                event_date=d, booking_url=url,
                title=f"{name}: {forms}" if forms else name,
                price_text=f"€{price}" if price and span == 1 else None, currency="EUR",
                sold_out=full, notes="; ".join(notes), session="day",
                external_id=ext, region="EU",
            ))
    if not dated:
        raise RuntimeError("no dated event cards on the European Speed Club calendar page")
    return out
