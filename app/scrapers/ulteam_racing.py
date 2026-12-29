"""Ulteam Racing — https://www.ulteam-racing.fr/journees-glisse/

Runs "journées glisse": drift days in your own car on a watered track, at Les
Écuyers, Chambley and the Bourbonnais circuit (Lurcy-Lévis). Two pages each
carry a "Toutes nos prochaines dates" grid, one WordPress post per day:

  <article id="post-159848" class="… category-les-ecuyers tag-7-mars-2027">
    <a class="elementor-cta" href="https://www.ulteam-racing.fr/ecuyers-journee-glisse-7-mars-2027/">
      <h2 class="elementor-cta__title">Les Écuyers : Journée Glisse sur piste arrosée</h2>
      <div class="elementor-cta__description"><span>7 Mars 2027</span></div>

  /journees-glisse/       the ordinary days (two groups, 6 x 25 min each)
  /journees-glisse-vip/   the VIP days (16 cars, open pit lane)

Both kinds are kept: every one is a day in your own car. The price for one
car and one driver is printed once per page ("1 accès piste : … 275 €",
"Accès piste : 600 €") and is used for the days of that page. Nothing else on
the site is dated (coaching, car hire and events are on request).

Written December 2026 when Europa Trackdays began refusing our scraper.
"""
from __future__ import annotations
import asyncio
import re
from datetime import date
from ._base import RawEvent, get_html
from ._months import find_date

SOURCE_SLUG = "ulteam_racing"
ORGANISER = "Ulteam Racing"
BASE_URL = "https://www.ulteam-racing.fr"
PAGES = [
    # (url, VIP page?, price pattern on the page text)
    (BASE_URL + "/journees-glisse/", False,
     re.compile(r"1\s+accès\s+piste\s*:\s*\([^)]*\)\s*([^:€]{0,80}):\s*(\d+)\s*€", re.I)),
    (BASE_URL + "/journees-glisse-vip/", True,
     re.compile(r"()Accès\s+piste\s*:\s*(\d+)\s*€", re.I)),
]
# (key in the title before the colon, circuit name, key in the price label)
CIRCUITS = [
    ("cuyers", "Circuit des Ecuyers", "cuyers"),
    ("chambley", "Chambley", "chambley"),
    ("bourbonnais", "Bourbonnais", "bourbonnais"),
    ("lurcy", "Bourbonnais", "lurcy"),
]
POST_ID_RE = re.compile(r"post-(\d+)")


def _text(node) -> str:
    return " ".join((node.text(separator=" ") if node is not None else "").split())


async def fetch() -> list[RawEvent]:
    today = date.today()
    out: list[RawEvent] = []
    seen: set[str] = set()
    structure = False
    for n, (url, vip, price_re) in enumerate(PAGES):
        if n:
            await asyncio.sleep(0.5)
        tree = await get_html(url, timeout=40.0)
        body = _text(tree.body)
        if "prochaines dates" in body.lower():
            structure = True
        pm = price_re.search(body)
        for article in tree.css("article"):
            link = article.css_first("a.elementor-cta[href]")
            title = _text(article.css_first(".elementor-cta__title")).lstrip("★ ").strip()
            d = find_date(_text(article.css_first(".elementor-cta__description")))
            id_m = POST_ID_RE.search(article.attributes.get("id") or "")
            if not (link and title and d and id_m):
                continue
            structure = True
            place = title.split(":")[0].lower()
            hit = next((c for c in CIRCUITS if c[0] in place), None)
            if "glisse" not in title.lower() or not hit or d < today or id_m.group(1) in seen:
                continue
            seen.add(id_m.group(1))
            price = None
            if pm and (vip or hit[2] in pm.group(1).lower()):
                price = f"€{pm.group(2)}"
            href = link.attributes.get("href") or url
            out.append(RawEvent(
                source=SOURCE_SLUG, organiser=ORGANISER, circuit_raw=hit[1],
                event_date=d, booking_url=BASE_URL + href if href.startswith("/") else href,
                title="Journée Glisse VIP" if vip else "Journée Glisse",
                price_text=price, currency="EUR", session="day",
                notes=("Own car on a watered track, 16 cars, open pit lane" if vip
                       else "Own car on a watered track, 6 x 25 min sessions"),
                external_id=f"ulteam-{id_m.group(1)}", region="EU",
            ))
    if not structure:
        raise RuntimeError("no dates grid on the Ulteam Racing glisse pages")
    return out
