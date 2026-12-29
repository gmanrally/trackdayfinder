"""TWENTYSEVEN Trackdays — https://twentyseven-trackdays.de/pages/termine

German organiser (Shopify shop) of track days, after-work sessions and test
days. The dates page lists the season as rows grouped by month:

  <li class="tw27-te__zeile" data-art="sportwagen" data-strecke="hockenheimring">
    <time datetime="2027-07-16">16. Jul</time>          ("30.–31. Mär" for two days)
    <p class="tw27-te__art">Sportwagen</p>
    <h4 class="tw27-te__titel"><a href="/products/afterwork-trackday-…">…</a></h4>
    <p class="tw27-te__ort">Hockenheimring · Deutschland</p>
    <ul class="tw27-te__fakten"><li>2,5 Std Open Pitlane</li><li>max. 45 Fahrzeuge</li></ul>
    <p class="tw27-te__preis">ab €399,00</p>             (or "Ausgebucht", "Auf Anfrage")

Kept, by data-art:
  sportwagen   track days and after-work sessions for road sports cars
  rennwagen    the race car group of the same days
  formel       formula car test days
  drift        winter drift training on snow at the Zenzsee (own car or hired)
Where one day has a sports car group and a race car group they are separate
products with their own price and page, so each gets its own row and the
group is named in the title. A two-day row becomes one row per day; its
"ab" price is then put in the notes, since the row does not say whether it
is for one day or both.

Left out:
  gtlmp        GT and LMP team test days, "Auf Anfrage" (on request, no price)
  einsteiger   the Rookie Day, a beginners' course that ends in the after-work
               session already listed for that evening

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import re
from datetime import date, timedelta
from ._base import RawEvent, get_html

SOURCE_SLUG = "twentyseven"
ORGANISER = "Twentyseven Trackdays"
BASE_URL = "https://twentyseven-trackdays.de"
LISTING_URL = BASE_URL + "/pages/termine"

KEEP = {"sportwagen", "rennwagen", "formel", "drift"}
DROP = {"gtlmp", "einsteiger"}
# matched on "<data-strecke> <place line>", first match wins
CIRCUITS = [
    ("nordschleife", "Nürburgring (Nordschleife)"),
    ("nuerburgring", "Nürburgring (Grand Prix)"), ("nürburgring", "Nürburgring (Grand Prix)"),
    ("hockenheim", "Hockenheim"),
    ("bilster", "Bilster Berg"),
    ("salzburgring", "Salzburgring"),
    ("red-bull-ring", "Red Bull Ring"), ("red bull ring", "Red Bull Ring"),
    ("zenzsee", "Zenzsee (Tragöß)"),
    ("barcelona", "Barcelona-Catalunya"),
    ("dijon", "Dijon-Prenois"),
    ("paul-ricard", "Paul Ricard"), ("paul ricard", "Paul Ricard"),
    ("magny", "Magny-Cours"),
    ("mugello", "Mugello"), ("misano", "Misano"), ("imola", "Imola"),
    ("jerez", "Jerez"), ("aragon", "Aragon Motorland"), ("aragón", "Aragon Motorland"),
    ("valencia", "Valencia (Ricardo Tormo)"),
    ("algarve", "Portimão"), ("portim", "Portimão"),
    ("bruenn", "Brno"), ("brünn", "Brno"), ("brno", "Brno"),
    ("hungaroring", "Hungaroring"), ("pannonia", "Pannonia-Ring"),
    ("assen", "TT Circuit Assen"), ("zandvoort", "Zandvoort"),
    ("spa-francorchamps", "Spa-Francorchamps"), ("spa francorchamps", "Spa-Francorchamps"),
]
RANGE_RE = re.compile(r"^\s*(\d{1,2})\.\s*[–—-]\s*(\d{1,2})\.")
PRICE_RE = re.compile(r"€\s*(\d[\d.]*)(?:,(\d\d))?")
FULL_RE = re.compile(r"ausgebucht|ausverkauft|sold out", re.I)


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    tree = await get_html(LISTING_URL, timeout=40.0)
    rows = tree.css("li.tw27-te__zeile")
    if not rows:
        raise RuntimeError("no date rows on the TWENTYSEVEN Termine page")

    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    for row in rows:
        kinds = set((row.attributes.get("data-art") or "").lower().split())
        if not kinds & KEEP or kinds & DROP:
            continue
        time_node = row.css_first("time[datetime]")
        link = row.css_first(".tw27-te__titel a[href]")
        if time_node is None or link is None:
            continue
        try:
            first = date.fromisoformat((time_node.attributes.get("datetime") or "")[:10])
        except ValueError:
            continue
        last = first
        rm = RANGE_RE.match(_text(time_node))
        if rm and int(rm.group(1)) == first.day:
            # "30.–31. Mär", or "31.–01." when the second day is in the next month
            for step in range(1, 4):
                if (first + timedelta(days=step)).day == int(rm.group(2)):
                    last = first + timedelta(days=step)
                    break
        span = (last - first).days + 1

        place = f"{row.attributes.get('data-strecke') or ''} {_text(row.css_first('.tw27-te__ort'))}".lower()
        circuit = next((name for key, name in CIRCUITS if key in place), None)
        if not circuit:
            continue        # a venue we cannot name is not worth a guess
        href = (link.attributes.get("href") or "").split("#")[0].split("?")[0]
        handle = href.rstrip("/").rsplit("/", 1)[-1]
        title = _text(link)
        group = _text(row.css_first(".tw27-te__art"))
        if group and not any(word.lower() in title.lower() for word in re.findall(r"[^\W\d_]{4,}", group)):
            title = f"{title} ({group})"
        facts = [_text(li) for li in row.css(".tw27-te__fakten li")]
        price_line = _text(row.css_first(".tw27-te__preis"))
        pm = PRICE_RE.search(price_line)
        price = (pm.group(1).replace(".", "") + (f".{pm.group(2)}" if pm.group(2) and pm.group(2) != "00" else "")) if pm else None
        full = "tw27-te__zeile--weg" in (row.attributes.get("class") or "") or bool(FULL_RE.search(price_line))

        for n in range(span):
            d = first + timedelta(days=n)
            ext = f"t27-{handle}-{d.isoformat()}"
            if d < today or ext in seen:
                continue
            seen.add(ext)
            notes = [f for f in facts if f]
            if span > 1:
                notes.append(f"Day {n + 1} of {span}")
                if price:
                    notes.append(f"from €{price}")
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=circuit,
                event_date=d, booking_url=BASE_URL + href if href.startswith("/") else href,
                title=title,
                price_text=f"€{price}" if price and span == 1 else None, currency="EUR",
                sold_out=full, notes="; ".join(notes) or None,
                session="evening" if "afterwork" in title.lower() else "day",
                external_id=ext, region="EU",
            ))
    return out
