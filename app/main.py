from __future__ import annotations

import time
import os
import re
import html as _html
import secrets as _secrets
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlmodel import select
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from .models import Event, ScrapeRun, Click, User, Watch, AlertSent, init_db, session as db_session
from . import ingest

BASE = Path(__file__).resolve().parent

CANONICAL_HOST = "https://trackdayfinder.co.uk"

# Feature flags. Hidden from public unless explicitly enabled.
ALERTS_ENABLED = os.environ.get("ALERTS_ENABLED", "").strip() == "1"
# Trackday-space marketplace (noticeboard). Off until explicitly enabled.
MARKETPLACE_ENABLED = os.environ.get("MARKETPLACE_ENABLED", "").strip() == "1"
# Marketplace opt-ins put manage/unsubscribe links in emails, so those routes
# must work whenever either feature is live (signup stays alerts-only).
ALERT_LINKS_ENABLED = ALERTS_ENABLED or MARKETPLACE_ENABLED
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "").strip()
# Umami analytics (self-hosted). Both env vars must be set for the tracking
# tag to render. UMAMI_SRC is the script URL exposed by your Umami install
# (e.g. https://analytics.trackdayfinder.co.uk/script.js); UMAMI_WEBSITE_ID
# is the per-site UUID from Umami's settings.
UMAMI_SRC = os.environ.get("UMAMI_SRC", "").strip()
UMAMI_WEBSITE_ID = os.environ.get("UMAMI_WEBSITE_ID", "").strip()
# Google Analytics 4. Unset = no Google script is requested at all and the
# cookie banner stays hidden (Umami is cookieless, so there's nothing to
# consent to).
GA_MEASUREMENT_ID = os.environ.get("GA_MEASUREMENT_ID", "").strip()
# Search-engine ownership tokens; each renders a <meta> tag when set.
GOOGLE_SITE_VERIFICATION = os.environ.get("GOOGLE_SITE_VERIFICATION", "").strip()
BING_SITE_VERIFICATION = os.environ.get("BING_SITE_VERIFICATION", "").strip()


def slugify(s: str) -> str:
    """Convert a circuit / organiser name to a URL slug."""
    s = (s or "").lower().strip()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-")


templates = Jinja2Templates(directory=str(BASE / "templates"))
templates.env.filters["slugify"] = slugify


_META_TTL = 30.0                     # seconds; both numbers move slowly
_meta_cache: "tuple[float, dict] | None" = None


def _global_meta() -> dict:
    """Total upcoming events + last refresh time — exposed to every template.

    The `.limit(1)` is load-bearing, not tidiness. Without it,
    `select(ScrapeRun).order_by(...)` followed by `.first()` fetched the whole
    scraperun table and built an ORM object for every row before discarding
    all but one. This site scrapes hourly, so that table had grown to 19,456
    rows, and the base template asks for this twice per page: 38,912 model
    instances to print one timestamp. It cost roughly 900ms on EVERY templated
    page — the privacy page, which has no events on it at all, took as long as
    the event list. Only /robots.txt, which renders no template, was quick.

    The cache is the second half: two calls per render become one, and a burst
    of requests shares the result.
    """
    global _meta_cache
    now = time.monotonic()
    if _meta_cache is not None and now - _meta_cache[0] < _META_TTL:
        return _meta_cache[1]
    from sqlmodel import func
    today = date.today()
    with db_session() as s:
        n = s.exec(select(func.count(Event.id)).where(Event.event_date >= today)).one()
        last = s.exec(select(ScrapeRun).order_by(ScrapeRun.finished_at.desc())
                      .limit(1)).first()
    out = {
        "count": n if isinstance(n, int) else (n[0] if n else 0),
        "last_run": last.finished_at.strftime("%Y-%m-%d %H:%M") if last and last.finished_at else None,
    }
    _meta_cache = (now, out)
    return out

templates.env.globals["global_meta"] = _global_meta
templates.env.globals["alerts_enabled"] = ALERTS_ENABLED
templates.env.globals["marketplace_enabled"] = MARKETPLACE_ENABLED
from .ev_policy import ev_status as _ev_status, CHECKED as _EV_CHECKED  # noqa: E402
templates.env.globals["ev_status"] = _ev_status
templates.env.globals["ev_checked"] = _EV_CHECKED
templates.env.globals["umami_src"] = UMAMI_SRC
templates.env.globals["umami_website_id"] = UMAMI_WEBSITE_ID
templates.env.globals["ga_measurement_id"] = GA_MEASUREMENT_ID
templates.env.globals["google_site_verification"] = GOOGLE_SITE_VERIFICATION
templates.env.globals["bing_site_verification"] = BING_SITE_VERIFICATION


def _breadcrumbs(path: str) -> list[dict]:
    """Build breadcrumb trail items from a URL path. Used for both the visible
    nav.crumbs and the JSON-LD BreadcrumbList that Google reads."""
    items = [{"name": "Home", "url": "/"}]
    parts = [p for p in path.strip("/").split("/") if p]
    if not parts:
        return items
    # Friendly labels for top-level sections
    section_labels = {
        "map": "Map", "calendar": "Calendar",
        "circuit": "Circuits", "circuits": "Circuits",
        "organiser": "Organisers", "organisers": "Organisers",
        "trackday": "Trackday",
        "alerts": "Alerts",
    }
    head = parts[0]
    items.append({"name": section_labels.get(head, head.title()),
                  "url": f"/{head}" if head not in ("circuit", "organiser", "trackday") else f"/{head}s"})
    if len(parts) > 1:
        # last segment is the entity slug — humanise it
        tail = parts[-1].replace("-", " ").replace("_", " ").title()
        items.append({"name": tail, "url": "/" + "/".join(parts)})
    return items


templates.env.globals["breadcrumbs_for"] = _breadcrumbs
templates.env.globals["canonical_host"] = CANONICAL_HOST

from . import siblings as _siblings  # noqa: E402
templates.env.globals["sibling"] = _siblings.promo
from . import partner as _partner  # noqa: E402
templates.env.globals["gmr_promo"] = _partner.promo
templates.env.globals["promo_every"] = _partner.PROMO_EVERY
# Columns in the event table, so the promo row spans all of them. Counted
# from _event_row.html rather than guessed: the forks differ (11 here), and
# a colspan copied between them is silently wrong.
templates.env.globals["promo_colspan"] = 11

# Pages opened by an emailed link or an admin key. They load no analytics
# (_base.html), are never cached or indexed, and send no Referer onwards
# (security review 2026-12-13, A3/A11).
PRIVATE_PREFIXES = (
    "/alerts/manage/", "/alerts/confirm/", "/alerts/unsubscribe/",
    "/spaces/manage/", "/spaces/verify/", "/spaces/session/",
    "/account/security/", "/2fa", "/admin/",
)
templates.env.globals["private_prefixes"] = PRIVATE_PREFIXES

app = FastAPI(title="TrackdayFinder")
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")
scheduler = AsyncIOScheduler()


# Many scrapers (Facebook's link debugger, monitoring uptime checks, link
# previewers in Slack/iMessage etc.) probe URLs with HEAD before doing GET.
# FastAPI doesn't handle HEAD on GET routes by default and returns 405,
# which causes Facebook to report "Bad Response Code". Treat HEAD as GET
# and strip the body before sending.
@app.middleware("http")
async def head_as_get(request: Request, call_next):
    if request.method != "HEAD":
        return await call_next(request)
    request.scope["method"] = "GET"
    response = await call_next(request)
    # Empty body but keep status + headers so Content-Length stays accurate.
    from starlette.responses import Response as _R
    return _R(status_code=response.status_code, headers=dict(response.headers))


# Link-preview bots (Facebook, Twitter, LinkedIn, Slack, Discord etc.) only
# care about the <meta og:*> tags. Our index can be 1.5 MB which is over
# Facebook's OG-parse limit, so they fail to extract tags despite them
# being at the top of <head>. Serve a tiny standalone page when the UA matches.
_LINK_BOT_UA = re.compile(
    r"(facebookexternalhit|facebookcatalog|Twitterbot|LinkedInBot|Slackbot|"
    r"discordbot|WhatsApp|TelegramBot|Pinterestbot|SkypeUriPreview|"
    r"Embedly|Iframely|redditbot|vkShare|W3C_Validator|XING-contenttabreceiver|"
    r"Applebot|bingbot|Googlebot.*Snippet|Mastodon|Bluesky|google-imageproxy)",
    re.I,
)

@app.middleware("http")
async def private_page_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith(PRIVATE_PREFIXES):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@app.middleware("http")
async def slim_for_link_bots(request: Request, call_next):
    ua = request.headers.get("user-agent", "")
    if not _LINK_BOT_UA.search(ua):
        return await call_next(request)
    # Serve only the home/canonical page slim version. Other paths still
    # get the normal response (those have small templates anyway).
    if request.url.path not in ("/", ""):
        return await call_next(request)
    today_year = date.today().year
    canonical = f"{CANONICAL_HOST}/"
    html = f"""<!doctype html><html lang="en-GB"><head>
<meta charset="utf-8">
<title>TrackdayFinder.co.uk — Europe's largest trackday database</title>
<meta name="description" content="Europe's largest trackday database. Find car and bike trackdays across the UK and Europe — free, no sign-up.">
<link rel="canonical" href="{canonical}">

<meta property="og:site_name" content="TrackdayFinder.co.uk">
<meta property="og:type" content="website">
<meta property="og:title" content="TrackdayFinder — Europe's largest trackday database">
<meta property="og:description" content="Find car and bike trackdays across Europe. 1,600+ events, free to use, no sign-up.">
<meta property="og:url" content="{canonical}">
<meta property="og:image" content="{CANONICAL_HOST}/static/og-image.jpg">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">

<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="TrackdayFinder — Europe's largest trackday database">
<meta name="twitter:description" content="Find car and bike trackdays across Europe. 1,600+ events, free to use, no sign-up.">
<meta name="twitter:image" content="{CANONICAL_HOST}/static/og-image.jpg">
</head><body>
<h1>TrackdayFinder.co.uk</h1>
<p>Europe's largest trackday database. <a href="{canonical}">Visit the site</a>.</p>
</body></html>"""
    from starlette.responses import HTMLResponse as _H
    body_bytes = html.encode("utf-8")
    return _H(body_bytes, headers={
        # `no-transform` tells nginx + any intermediary to deliver the body
        # byte-for-byte, no gzip and no chunking. Some link-preview bots
        # (notably Facebook on small responses) misparse gzipped+chunked HTML.
        "Cache-Control": "public, max-age=300, no-transform",
        "Content-Length": str(len(body_bytes)),
        "X-Accel-Buffering": "no",
    })


def _build_month_choices(events) -> list[tuple[str, str]]:
    """Return list of (value="YYYY-MM", label) for months that have at least
    one upcoming event. Labels are bare month names ("May") unless the same
    month occurs in multiple years (then "May 26" / "May 27") — keeps the chip
    bar compact while staying unambiguous."""
    this_year = date.today().year
    keys: dict[str, str] = {}          # "2026-05" -> "May"
    for e in events:
        key = e.event_date.strftime("%Y-%m")
        if key in keys:
            continue
        keys[key] = e.event_date.strftime("%B")
    out: list[tuple[str, str]] = []
    for k in sorted(keys):
        name = keys[k]
        year = int(k.split("-")[0])
        # Bare month name for the current year; append a 2-digit year for any
        # future year so "Jan" reading as "next January" is unambiguous and
        # nobody mistakes it for a past month.
        if year == this_year:
            label = name
        else:
            label = f"{name[:3]} {str(year)[-2:]}"
        out.append((k, label))
    return out


WEEKDAY_CHOICES = [
    ("Mon", "Mon"), ("Tue", "Tue"), ("Wed", "Wed"), ("Thu", "Thu"),
    ("Fri", "Fri"), ("Sat", "Sat"), ("Sun", "Sun"),
]


_MOBILE_UA = re.compile(r"Mobile|Android|iPhone|iPod", re.I)


def _resolve_view(request: Request, view: Optional[str]) -> str:
    """Explicit ?view= always wins; with no param, phones default to the
    card view and desktop to the table. The toggle links are explicit in
    both directions so either device can switch and stay switched."""
    if view in ("cards", "table"):
        return view
    return "cards" if _MOBILE_UA.search(request.headers.get("user-agent", "")) else "table"


def _qs_without(request: Request, *drop: str) -> str:
    """Current query string with the named params stripped, urlencoded."""
    from urllib.parse import urlencode
    params = [(k, v) for k, v in request.query_params.multi_items() if k not in drop]
    return urlencode(params)


def _qs_no_sort(request: Request) -> str:
    """Current query string with the `sort` param stripped, urlencoded.
    Used by sort-link template macro so clicking a column preserves filters."""
    return _qs_without(request, "sort")


# Each "page" of the index is a 30-day window.
INDEX_PAGE_DAYS = 30


async def _resolve_postcode_filter(postcode: Optional[str], radius_mi: Optional[str]
                                   ) -> tuple[Optional[tuple[float, float]], Optional[float]]:
    """Return (origin_lat_lng, radius_miles) if both inputs are usable, else (None, None)."""
    if not postcode or not radius_mi:
        return None, None
    try:
        r = float(radius_mi)
        if r <= 0:
            return None, None
    except (TypeError, ValueError):
        return None, None
    from .geo import postcode_to_latlng
    origin = await postcode_to_latlng(postcode)
    if origin is None:
        return None, None
    return origin, r


def _country_for_event(e) -> Optional[str]:
    """Best-guess country for an event. Uses the explicit circuit→country map
    first; if that's missing, falls back to 'United Kingdom' for UK-region
    events. EU-region events with no explicit tag stay untagged — we don't
    have enough info to pick a specific country from the region alone."""
    from .circuit_countries import CIRCUIT_COUNTRY
    c = CIRCUIT_COUNTRY.get(e.circuit)
    if c:
        return c
    if (e.region or "").upper() == "UK":
        return "United Kingdom"
    return None


import re as _re
# A day is "sessioned" (run in timed groups rather than open pit lane) when its
# title/notes say so. Open-pit-lane and unknown-format days are NOT sessioned.
_SESSIONED_RE = _re.compile(r"session", _re.I)
_OPEN_PIT_RE = _re.compile(r"open\s*pit", _re.I)


def _is_sessioned(e) -> bool:
    blob = f"{e.title or ''} {e.notes or ''}"
    if _OPEN_PIT_RE.search(blob):
        return False   # explicitly open pit lane
    return bool(_SESSIONED_RE.search(blob))


def _drop_sessioned(events):
    return [e for e in events if not _is_sessioned(e)]


def _within_countries(events, countries: list[str]):
    """Filter events to ones whose country is in `countries`."""
    wanted = set(countries)
    return [e for e in events if _country_for_event(e) in wanted]


def _within_radius(events, origin: tuple[float, float], radius_mi: float):
    """Filter Event list to ones whose circuit's CIRCUIT_COORDS entry is within radius_mi."""
    from .circuit_coords import CIRCUIT_COORDS
    from .geo import haversine_miles
    out = []
    for e in events:
        latlng = CIRCUIT_COORDS.get(e.circuit)
        if not latlng:
            continue  # unknown circuit → can't measure, drop
        if haversine_miles(origin, latlng) <= radius_mi:
            out.append(e)
    return out


def _multi(request: Request, name: str) -> list[str]:
    """Read repeated query params as a list, dropping empties.
    Supports both ?k=A&k=B and the legacy single-value ?k=A form."""
    return [v for v in request.query_params.getlist(name) if v]


def _filtered_events_query(circuit, vehicle, source, session,
                           from_, to, max_price, hide_sold_out, sort,
                           weekdays=None, month=None, ev_ok=None):
    """Build a select(Event) with all user filters + the chosen sort applied.
    Returns (query, sort_key) — caller handles execution.

    weekdays: list of 'Mon'|'Tue'|... (or 0..6 ints, Mon=0); only events whose
              `event_date.weekday()` matches will pass.
    month:    'YYYY-MM' string. Constrains to that calendar month."""
    from sqlmodel import func as _func
    today = date.today()
    q = select(Event).where(Event.event_date >= today)
    # circuit / source / session may arrive as a single string (legacy) or
    # a list of strings (multi-select). Normalise to a list and use IN.
    def _aslist(v):
        if v is None or v == "": return []
        return v if isinstance(v, (list, tuple)) else [v]
    circuits = _aslist(circuit)
    sources  = _aslist(source)
    sessions_ = _aslist(session)
    if circuits:
        q = q.where(Event.circuit.in_(circuits))
    if vehicle:
        q = q.where(Event.vehicle_type == vehicle)
    # Region pseudo-sources can sit alongside specific organiser slugs.
    region_filters = []
    real_sources = []
    for s in sources:
        if s == "region-uk": region_filters.append("UK")
        elif s == "region-eu": region_filters.append("EU")
        elif s: real_sources.append(s)
    if region_filters and not real_sources:
        q = q.where(Event.region.in_(region_filters))
    elif real_sources and not region_filters:
        q = q.where(Event.source.in_(real_sources))
    elif real_sources and region_filters:
        from sqlmodel import or_
        q = q.where(or_(Event.region.in_(region_filters), Event.source.in_(real_sources)))
    if sessions_:
        q = q.where(Event.session.in_(sessions_))
    if from_:
        try: q = q.where(Event.event_date >= date.fromisoformat(from_))
        except ValueError: pass
    if to:
        try: q = q.where(Event.event_date <= date.fromisoformat(to))
        except ValueError: pass
    if max_price:
        try: q = q.where(Event.price_gbp <= float(max_price))
        except ValueError: pass
    if hide_sold_out:
        q = q.where(Event.sold_out == False)  # noqa: E712
    if ev_ok:
        # Positive-knowledge filter: only organisers with a published
        # allowed/with-conditions EV policy, minus circuits that ban EVs
        # outright. Silence never counts as EV-friendly.
        from .ev_policy import EV_OK_SOURCES, BANNED_CIRCUITS
        q = q.where(Event.source.in_(EV_OK_SOURCES),
                    Event.circuit.not_in(BANNED_CIRCUITS))
    # Month — accept "YYYY-MM" string or list of them. OR them together.
    months_list = _aslist(month)
    if months_list:
        from calendar import monthrange
        from sqlmodel import or_, and_
        clauses = []
        for mv in months_list:
            try:
                y, m = mv.split("-")
                y, m = int(y), int(m)
                first = date(y, m, 1)
                last = date(y, m, monthrange(y, m)[1])
                clauses.append(and_(Event.event_date >= first, Event.event_date <= last))
            except (ValueError, IndexError):
                continue
        if clauses:
            q = q.where(or_(*clauses))
    # Weekdays — SQLite: strftime('%w', date) gives 0..6 with 0=Sunday.
    # We accept names ('Mon'..'Sun') or ints (0=Mon..6=Sun, Python convention).
    if weekdays:
        py_to_sqlite = {0: "1", 1: "2", 2: "3", 3: "4", 4: "5", 5: "6", 6: "0"}
        names = {"mon":0,"tue":1,"wed":2,"thu":3,"fri":4,"sat":5,"sun":6}
        sqlite_codes = []
        for w in weekdays:
            w = (w or "").strip().lower()
            if w in names:
                sqlite_codes.append(py_to_sqlite[names[w]])
            elif w.isdigit() and 0 <= int(w) <= 6:
                sqlite_codes.append(py_to_sqlite[int(w)])
        if sqlite_codes:
            q = q.where(_func.strftime("%w", Event.event_date).in_(sqlite_codes))

    from sqlmodel import asc, desc as sql_desc
    sort_key = (sort or "date").lower()
    if sort_key == "price":
        q = q.order_by(Event.price_gbp.is_(None), asc(Event.price_gbp), Event.event_date)
    elif sort_key == "price-desc":
        q = q.order_by(Event.price_gbp.is_(None), sql_desc(Event.price_gbp), Event.event_date)
    elif sort_key == "date-desc":
        q = q.order_by(sql_desc(Event.event_date))
    else:
        sort_key = "date"
        q = q.order_by(Event.event_date)
    return q, sort_key


async def _nightly_refresh() -> None:
    """The nightly job: rescrape everything, then tell the IndexNow engines
    about whatever that added. Submission failures are logged and ignored —
    they must never make the refresh look like it failed."""
    await ingest.run_all()
    try:
        n = ingest.prune_scrape_runs()
        if n:
            print(f"[prune] dropped {n} scrape-run rows past retention")
    except Exception as e:                      # never fail the refresh over history
        print(f"[prune] skipped: {type(e).__name__}: {e}")
    try:
        from . import indexnow
        n = await indexnow.submit_recent()
        print(f"[indexnow] submitted {n} urls")
    except Exception as e:                      # pragma: no cover
        print(f"[indexnow] submission skipped: {type(e).__name__}: {e}")


@app.on_event("startup")
async def _startup() -> None:
    init_db()
    import os
    # No auto-scrape on boot — startup tasks silently swallow exceptions which
    # made debugging painful. Population is handled by the nightly in-process
    # cron below + the host-side cron at /etc/cron.d/trackdayfinder-refresh,
    # plus an explicit `python -m app.cli refresh` for first-boot or on demand.
    hour = int(os.environ.get("TRACKDAYFINDER_REFRESH_HOUR", "3"))
    minute = int(os.environ.get("TRACKDAYFINDER_REFRESH_MINUTE", "0"))
    scheduler.add_job(_nightly_refresh, "cron", hour=hour, minute=minute, id="refresh")
    # An hour after the refresh, check what it did and say so only if
    # something is wrong. A leaked browser once killed thirty of the
    # thirty-three scrapers here for four days without anything noticing.
    from . import health as _health
    scheduler.add_job(_health.run_and_alert, "cron",
                      hour=(hour + 1) % 24, minute=minute, id="health")
    # Daily digest at 06:00 — 3 hours after the 03:00 refresh — only when
    # alerts are enabled via env var (otherwise no users to digest anyway).
    if ALERTS_ENABLED:
        digest_hour = int(os.environ.get("TRACKDAYFINDER_DIGEST_HOUR", "6"))
        digest_minute = int(os.environ.get("TRACKDAYFINDER_DIGEST_MINUTE", "0"))
        from . import alerts as _alerts
        scheduler.add_job(_alerts.run_digests, "cron", hour=digest_hour, minute=digest_minute, id="digests")
        # Targeted availability re-scrape: hourly during waking hours, but only
        # the sources that carry a watched upcoming event (no-op while nobody
        # has confirmed watches). Urgent kinds mail immediately; "new event"
        # alerts stay on the 06:00 digest. TRACKDAYFINDER_WATCH_REFRESH=0 disables.
        if os.environ.get("TRACKDAYFINDER_WATCH_REFRESH", "1").strip() != "0":
            # Every three hours, not hourly. This is meant to be a targeted
            # re-scrape of just the sources carrying a watched event, but one
            # user watching every source makes it a full site scrape — 562 a
            # day. In five months it produced 35 alerts (low_stock, reopened,
            # price_drop); the 2,896 "new event" ones come from the nightly
            # run and the daily digest instead. It also rate-limited two
            # Shopify sources into 429s for a day each. Six runs a day still
            # catches a price drop or a sell-out the same day.
            scheduler.add_job(ingest.refresh_watched, "cron",
                              hour="7-22/3", minute=15, id="watch_refresh")
    # Grey out marketplace listings whose event date has passed.
    if MARKETPLACE_ENABLED:
        from . import marketplace as _mkt
        scheduler.add_job(_mkt.expire_past_listings, "cron", hour=2, minute=30, id="expire_listings")
    # Sibling site's event count for the cross-promo. First run shortly after
    # boot (not during it), then every six hours; failures are swallowed and
    # the promo just renders without a number.
    from datetime import datetime as _dt, timedelta as _td
    from . import siblings as _sib
    scheduler.add_job(_sib.refresh, "interval", hours=6, id="sibling_meta",
                      next_run_time=_dt.now() + _td(seconds=20))
    scheduler.start()


@app.get("/", response_class=HTMLResponse)
async def index(request: Request,
                circuit: Optional[str] = None,
                vehicle: Optional[str] = None,
                source: Optional[str] = None,
                session: Optional[str] = None,
                from_: Optional[str] = None,
                to: Optional[str] = None,
                max_price: Optional[str] = None,
                hide_sold_out: Optional[str] = None,
                sort: Optional[str] = None,
                from_offset: Optional[str] = None,
                month: Optional[str] = None,
                postcode: Optional[str] = None,
                radius_mi: Optional[str] = None,
                country: Optional[str] = None,
                hide_sessioned: Optional[str] = None,
                ev_ok: Optional[str] = None,
                view: Optional[str] = None):
    view = _resolve_view(request, view)
    weekdays = request.query_params.getlist("weekdays")
    circuits_sel  = _multi(request, "circuit")
    sources_sel   = _multi(request, "source")
    sessions_sel  = _multi(request, "session")
    months_sel    = _multi(request, "month")
    countries_sel = _multi(request, "country")
    hide_sess = bool(hide_sessioned)
    today = date.today()
    # `from_offset` is the JS pagination cursor — number of days from today
    # where the visible window starts. Default 0 → show today .. today+30d.
    try:
        offset = max(0, int(from_offset or 0))
    except ValueError:
        offset = 0
    win_start = today + timedelta(days=offset)
    win_end   = win_start + timedelta(days=INDEX_PAGE_DAYS)

    origin, radius_value = await _resolve_postcode_filter(postcode, radius_mi)
    geo_active = origin is not None

    with db_session() as s:
        q, sort_key = _filtered_events_query(circuits_sel, vehicle, sources_sel, sessions_sel,
                                             from_, to, max_price, hide_sold_out, sort,
                                             weekdays=weekdays, month=months_sel, ev_ok=ev_ok)
        # If the user is actively filtering, skip the rolling 30-day window
        # so they don't get a misleading "0 results" when matching events
        # exist further in the future.
        any_filter = bool(circuits_sel or sources_sel or sessions_sel or months_sel
                          or vehicle or from_ or to or weekdays or geo_active
                          or countries_sel or hide_sess or ev_ok)
        if any_filter:
            windowed = q
            has_more = False
        else:
            windowed = q.where(Event.event_date < win_end, Event.event_date >= win_start)
            beyond = s.exec(q.where(Event.event_date >= win_end).limit(1)).first()
            has_more = beyond is not None
        events = s.exec(windowed).all()
        if geo_active:
            events = _within_radius(events, origin, radius_value)
        if countries_sel:
            events = _within_countries(events, countries_sel)
        if hide_sess:
            events = _drop_sessioned(events)
        # Total matching the user's filters (no pagination) — for the count pill.
        if geo_active or countries_sel or hide_sess:
            base = s.exec(q).all()
            if geo_active:
                base = _within_radius(base, origin, radius_value)
            if countries_sel:
                base = _within_countries(base, countries_sel)
            if hide_sess:
                base = _drop_sessioned(base)
            total_count = len(base)
        else:
            from sqlmodel import func
            total_count = s.exec(select(func.count()).select_from(q.subquery())).one()
            if isinstance(total_count, tuple):
                total_count = total_count[0]

        # Only the columns the filter chips are built from. This used to be

        # select(Event), which hydrated every upcoming event into a full ORM

        # object — forty-odd columns each, 771 of them — so that six fields

        # could be read off them to populate some dropdowns. Selecting the

        # columns returns lightweight rows that still answer e.circuit and

        # friends, so nothing downstream changes.

        all_events = s.exec(select(

            Event.circuit, Event.region, Event.session, Event.source,

            Event.vehicle_type, Event.event_date,

        ).where(Event.event_date >= today)).all()

        # Build the Circuit dropdown so it ONLY shows circuits that have at
        # least one event matching the *currently active* Source/Vehicle/Session
        # filters (excluding the Circuit filter itself, so the user can change it).
        from .circuit_countries import CIRCUIT_COUNTRY
        def _matches_other_filters(e: Event) -> bool:
            if vehicle and e.vehicle_type != vehicle:
                return False
            if sessions_sel and e.session not in sessions_sel:
                return False
            if sources_sel:
                hits = []
                for s_ in sources_sel:
                    if s_ == "region-uk": hits.append(e.region == "UK")
                    elif s_ == "region-eu": hits.append(e.region == "EU")
                    else: hits.append(e.source == s_)
                if not any(hits): return False
            if countries_sel and _country_for_event(e) not in countries_sel:
                return False
            return True
        circuits = sorted({e.circuit for e in all_events if _matches_other_filters(e)})

        # Country dropdown: count active events per country across the current
        # event set (independent of the Country filter itself so users can pick
        # an additional one). Sorted by event count descending.
        from collections import Counter
        country_counts = Counter()
        for e in all_events:
            if vehicle and e.vehicle_type != vehicle: continue
            if sessions_sel and e.session not in sessions_sel: continue
            if circuits_sel and e.circuit not in circuits_sel: continue
            c = _country_for_event(e)
            if c: country_counts[c] += 1
        countries_list = [(c, n) for c, n in country_counts.most_common()]

        # Source dropdown grouped by region: UK organisers, then EU.
        from .scrapers import ORGANISER_DISPLAY, SOURCE_REGION
        source_slugs = sorted({e.source for e in all_events})
        def _row(slug):
            return (slug, ORGANISER_DISPLAY.get(slug, slug.replace("_", " ").title()))
        sources_grouped = [
            ("UK organisers", [_row(s) for s in source_slugs if SOURCE_REGION.get(s, "UK") == "UK"]),
            ("European",      [_row(s) for s in source_slugs if SOURCE_REGION.get(s, "UK") == "EU"]),
        ]
        sources_grouped = [g for g in sources_grouped if g[1]]
        sessions = sorted({e.session for e in all_events if e.session})
        months = _build_month_choices(all_events)

    # Event ids that have a space for sale — badges the row on the main list.
    listing_event_ids: set[int] = set()
    if MARKETPLACE_ENABLED:
        from . import marketplace as _mkt
        listing_event_ids = _mkt.event_ids_with_listings()

    return templates.TemplateResponse(request, "index.html", {
        "events": events,
        "listing_event_ids": listing_event_ids,
        "count": total_count,
        "total_count": total_count,
        "has_more": has_more,
        "next_from": offset + INDEX_PAGE_DAYS,
        "circuits": circuits,
        "sources_grouped": sources_grouped,
        "sessions": sessions,
        "months": months,
        "countries": countries_list,
        "weekday_choices": WEEKDAY_CHOICES,
        # Reuse the cached value rather than asking again. The query that
        # used to sit here was the same unlimited select(ScrapeRun) as
        # _global_meta had, and it hydrated all 10,859 rows of scrape
        # history into ORM objects on every page of the event list — 97% of
        # the objects this route created, to print one timestamp it already
        # had to hand.
        "last_run": _global_meta()["last_run"],
        "now_year": today.year,
        "today_iso": today.isoformat(),
        "sort": sort_key,
        "qs_no_sort": _qs_no_sort(request),
        "view": view,
        "qs_no_view": _qs_without(request, "view", "from_offset"),
        "filters": {
            "circuits": circuits_sel, "sources": sources_sel, "sessions": sessions_sel,
            "months": months_sel, "countries": countries_sel,
            "vehicle": vehicle,
            "from_": from_, "to": to, "max_price": max_price,
            "hide_sold_out": bool(hide_sold_out),
            "ev_ok": bool(ev_ok),
            "hide_sessioned": hide_sess,
            "weekdays": list(weekdays),
            "postcode": postcode, "radius_mi": radius_mi,
        },
    })


@app.get("/_chunk")
async def index_chunk(request: Request,
                      circuit: Optional[str] = None,
                      vehicle: Optional[str] = None,
                      source: Optional[str] = None,
                      session: Optional[str] = None,
                      from_: Optional[str] = None,
                      to: Optional[str] = None,
                      max_price: Optional[str] = None,
                      hide_sold_out: Optional[str] = None,
                      sort: Optional[str] = None,
                      from_offset: Optional[str] = None,
                      month: Optional[str] = None,
                      postcode: Optional[str] = None,
                      radius_mi: Optional[str] = None,
                      country: Optional[str] = None,
                      hide_sessioned: Optional[str] = None,
                      ev_ok: Optional[str] = None,
                      view: Optional[str] = None):
    """Returns rendered <tr>s (or cards when view=cards) for the next 30-day
    window, plus a has_more flag. Used by the index page's infinite-scroll JS."""
    weekdays = request.query_params.getlist("weekdays")
    circuits_sel  = _multi(request, "circuit")
    sources_sel   = _multi(request, "source")
    sessions_sel  = _multi(request, "session")
    months_sel    = _multi(request, "month")
    countries_sel = _multi(request, "country")
    hide_sess = bool(hide_sessioned)
    today = date.today()
    try:
        offset = max(0, int(from_offset or 0))
    except ValueError:
        offset = 0
    win_start = today + timedelta(days=offset)
    win_end   = win_start + timedelta(days=INDEX_PAGE_DAYS)

    origin, radius_value = await _resolve_postcode_filter(postcode, radius_mi)
    geo_active = origin is not None

    with db_session() as s:
        q, _ = _filtered_events_query(circuits_sel, vehicle, sources_sel, sessions_sel,
                                      from_, to, max_price, hide_sold_out, sort,
                                      weekdays=weekdays, month=months_sel, ev_ok=ev_ok)
        any_filter = bool(circuits_sel or sources_sel or sessions_sel or months_sel
                          or vehicle or from_ or to or weekdays or geo_active
                          or countries_sel or hide_sess or ev_ok)
        if any_filter:
            events = s.exec(q).all()
            has_more = False
        else:
            events = s.exec(q.where(Event.event_date < win_end,
                                    Event.event_date >= win_start)).all()
            beyond = s.exec(q.where(Event.event_date >= win_end).limit(1)).first()
            has_more = beyond is not None
        if geo_active:
            events = _within_radius(events, origin, radius_value)
        if countries_sel:
            events = _within_countries(events, countries_sel)
        if hide_sess:
            events = _drop_sessioned(events)

    tmpl = templates.env.get_template(
        "_event_card.html" if _resolve_view(request, view) == "cards"
        else "_event_row.html")
    chunk_listing_ids: set[int] = set()
    if MARKETPLACE_ENABLED:
        from . import marketplace as _mkt
        chunk_listing_ids = _mkt.event_ids_with_listings()
    # Continue the promo cadence from what the page already holds. Chunks
    # are date windows, not fixed counts, so without this the row lands on
    # the 50th of EACH chunk - which on a quiet month is every few rows.
    try:
        rendered = max(0, int(request.query_params.get("rendered") or 0))
    except ValueError:
        rendered = 0
    every = _partner.PROMO_EVERY
    promo_tmpl = templates.env.get_template(
        "_promo_card.html" if _resolve_view(request, view) == "cards"
        else "_promo_row.html")
    parts = []
    for i, ev in enumerate(events, start=1):
        parts.append(tmpl.render(e=ev, request=request,
                                 listing_event_ids=chunk_listing_ids))
        n = rendered + i
        if every and n % every == 0:
            parts.append(promo_tmpl.render(request=request,
                                           promo_slot=n // every))
    html = "".join(parts)
    return {
        "html": html,
        "rendered": rendered + len(events),
        "has_more": has_more,
        "next_from": offset + INDEX_PAGE_DAYS,
    }


@app.get("/trackday/{source}/{key}", response_class=HTMLResponse)
async def event_detail(request: Request, source: str, key: str):
    """SEO-friendly per-event detail page."""
    from .models import EventSnapshot
    today = date.today()
    with db_session() as s:
        e = s.exec(select(Event).where(Event.source == source, Event.dedup_key == key)).first()
        if not e:
            raise HTTPException(status_code=404, detail="Event not found")
        related = s.exec(
            select(Event)
            .where(Event.circuit == e.circuit, Event.event_date >= today, Event.dedup_key != key)
            .order_by(Event.event_date)
            .limit(8)
        ).all()
        snapshots = s.exec(
            select(EventSnapshot)
            .where(EventSnapshot.event_id == e.id)
            .order_by(EventSnapshot.captured_at)
        ).all()
    history = [
        {"at": sn.captured_at.strftime("%d %b"),
         "price": sn.price_gbp,
         "spaces": sn.spaces_left,
         "sold_out": sn.sold_out}
        for sn in snapshots
    ]
    return templates.TemplateResponse(request, "event.html", {
        "e": e, "related": related, "history": history, "now_year": today.year,
    })


@app.get("/circuits", response_class=HTMLResponse)
async def circuits_index(request: Request):
    """Hub page listing every circuit (with or without current events)."""
    from .circuit_coords import CIRCUIT_COORDS
    today = date.today()
    with db_session() as s:
        events = s.exec(select(Event).where(Event.event_date >= today).order_by(Event.event_date)).all()
    by_circuit: dict[str, list] = {}
    for e in events:
        by_circuit.setdefault(e.circuit, []).append(e)

    # Crude UK/EU split — circuits in coords have known regions via the events.
    def region_of(name: str) -> str:
        evs = by_circuit.get(name, [])
        if evs:
            return "United Kingdom" if any(e.region == "UK" for e in evs) else "Europe"
        # No events — guess from EXTERNAL_REGION or coords latitude (UK roughly < 60° N, > 49° N, longitude < 2° E)
        from .circuit_coords import EXTERNAL_REGION
        if name in EXTERNAL_REGION:
            return "United Kingdom" if EXTERNAL_REGION[name] == "UK" else "Europe"
        lat, lng = CIRCUIT_COORDS.get(name, (0, 0))
        return "United Kingdom" if (49 <= lat <= 60 and -8 <= lng <= 2) else "Europe"

    rows = []
    for name in sorted(CIRCUIT_COORDS):
        evs = by_circuit.get(name, [])
        prices = [e.price_gbp for e in evs if e.price_gbp]
        rows.append({
            "name": name,
            "slug": slugify(name),
            "count": len(evs),
            "next": evs[0].event_date.strftime("%d %b") if evs else "",
            "cheapest": min(prices) if prices else None,
            "region": region_of(name),
        })
    rows.sort(key=lambda r: (-r["count"], r["name"]))
    rows_by_region = {"United Kingdom": [r for r in rows if r["region"] == "United Kingdom"],
                      "Europe":         [r for r in rows if r["region"] == "Europe"]}
    rows_by_region = {k: v for k, v in rows_by_region.items() if v}
    return templates.TemplateResponse(request, "circuits_index.html", {
        "rows": rows, "rows_by_region": rows_by_region,
        "active": sum(1 for r in rows if r["count"]),
        "now_year": today.year,
    })


@app.get("/organisers", response_class=HTMLResponse)
async def organisers_index(request: Request):
    """Hub page listing every organiser with their event count + circuit count."""
    from .scrapers import ORGANISER_DISPLAY, SOURCE_REGION
    today = date.today()
    with db_session() as s:
        events = s.exec(select(Event).where(Event.event_date >= today).order_by(Event.event_date)).all()
    by_source: dict[str, list] = {}
    for e in events:
        by_source.setdefault(e.source, []).append(e)
    rows = []
    for slug, evs in by_source.items():
        prices = [e.price_gbp for e in evs if e.price_gbp]
        rows.append({
            "name": ORGANISER_DISPLAY.get(slug, slug.replace("_", " ").title()),
            "slug": slug,
            "count": len(evs),
            "circuits": len({e.circuit for e in evs}),
            "cheapest": min(prices) if prices else None,
            "region": "United Kingdom" if SOURCE_REGION.get(slug, "UK") == "UK" else "Europe",
        })
    rows.sort(key=lambda r: (-r["count"], r["name"]))
    rows_by_region = {"United Kingdom": [r for r in rows if r["region"] == "United Kingdom"],
                      "Europe":         [r for r in rows if r["region"] == "Europe"]}
    rows_by_region = {k: v for k, v in rows_by_region.items() if v}
    return templates.TemplateResponse(request, "organisers_index.html", {
        "rows": rows, "rows_by_region": rows_by_region,
        "now_year": today.year,
    })


@app.get("/circuit/{slug}", response_class=HTMLResponse)
async def circuit_page(request: Request, slug: str):
    """SEO landing page for one circuit — all upcoming dates there."""
    from .circuit_coords import CIRCUIT_COORDS
    today = date.today()
    with db_session() as s:
        all_events = s.exec(select(Event).where(Event.event_date >= today)).all()
    matching = [e for e in all_events if slugify(e.circuit) == slug]
    matching.sort(key=lambda e: e.event_date)
    organisers = sorted({e.organiser for e in matching})

    if matching:
        circuit_name = matching[0].circuit
    else:
        circuit_name = next((c for c in CIRCUIT_COORDS if slugify(c) == slug), None)
    if not circuit_name:
        raise HTTPException(status_code=404, detail="Circuit not found")

    # Precompute SEO stats + narrative text for this page
    seo = _circuit_seo(circuit_name, matching, organisers)

    return templates.TemplateResponse(request, "circuit.html", {
        "circuit": circuit_name,
        "events": matching,
        "organisers": organisers,
        "now_year": today.year,
        "seo": seo,
    })


def _circuit_seo(name: str, events: list, organisers: list[str]) -> dict:
    """Build search-intent title + meta description + narrative paragraphs
    using actual data so each circuit page has unique content."""
    n = len(events)
    today = date.today()
    prices = [e.price_gbp for e in events if e.price_gbp]
    cheapest = min(prices) if prices else None
    priciest = max(prices) if prices else None
    sold_out = sum(1 for e in events if e.sold_out)
    upcoming = [e for e in events if e.event_date >= today]
    next_date = upcoming[0].event_date if upcoming else None
    last_date = events[-1].event_date if events else None
    layouts = sorted({e.circuit_raw for e in events})
    noises = sorted({e.noise_limit_db for e in events if e.noise_limit_db})
    vehicle_kinds = sorted({e.vehicle_type for e in events if e.vehicle_type})
    year = today.year

    # Title for search results
    if n:
        bits = [f"{name} Trackdays {year}", f"{n} upcoming dates"]
        if cheapest:
            bits.append(f"from £{cheapest:.0f}")
        title = " · ".join(bits) + " | TrackdayFinder.co.uk"
    else:
        title = f"{name} Trackdays — schedule | TrackdayFinder.co.uk"

    # Meta description
    desc_parts = []
    if n:
        desc_parts.append(f"{n} upcoming trackdays at {name} from {len(organisers)} organisers.")
        if cheapest and priciest and cheapest != priciest:
            desc_parts.append(f"Prices £{cheapest:.0f}–£{priciest:.0f}.")
        elif cheapest:
            desc_parts.append(f"From £{cheapest:.0f}.")
        if next_date:
            desc_parts.append(f"Next session {next_date:%a %d %b %Y}.")
        desc_parts.append("Compare dates, prices and availability in one place.")
    else:
        desc_parts.append(f"Trackdays at {name}. Schedule, organisers, prices, noise limits.")
    description = " ".join(desc_parts)[:300]

    # Narrative content blocks (renders as paragraphs in the page body)
    intro = (
        f"{name} hosts {n} upcoming public trackday{'s' if n != 1 else ''} "
        f"between {next_date:%B %Y} and {last_date:%B %Y}, run by "
        f"{len(organisers)} organiser{'s' if len(organisers) != 1 else ''}: "
        f"{', '.join(organisers)}." if n else
        f"There are no scheduled public trackdays at {name} on TrackdayFinder right now."
    )

    facts = []
    if cheapest and priciest:
        if cheapest == priciest:
            facts.append(f"Prices are typically £{cheapest:.0f}.")
        else:
            facts.append(f"Prices range from £{cheapest:.0f} to £{priciest:.0f}.")
    if vehicle_kinds:
        facts.append(f"Available for {', '.join(vehicle_kinds)}.")
    if noises:
        if len(noises) == 1:
            facts.append(f"Standard noise limit is {noises[0]}dB.")
        else:
            facts.append(f"Noise limits vary by organiser ({min(noises)}–{max(noises)}dB).")
    if sold_out:
        facts.append(f"{sold_out} listed event{'s are' if sold_out != 1 else ' is'} already sold out.")
    if len(layouts) > 1:
        facts.append(f"Layout variants: {', '.join(layouts[:6])}.")

    return {
        "title": title,
        "description": description,
        "intro": intro,
        "facts": facts,
        "n": n, "cheapest": cheapest, "priciest": priciest,
        "next_date": next_date, "last_date": last_date,
        "sold_out": sold_out, "vehicle_kinds": vehicle_kinds, "noises": noises,
    }


@app.get("/organiser/{source}", response_class=HTMLResponse)
async def organiser_page(request: Request, source: str):
    """SEO landing page for one organiser — all their upcoming events."""
    from .scrapers import ORGANISER_DISPLAY
    today = date.today()
    with db_session() as s:
        events = s.exec(
            select(Event).where(Event.source == source, Event.event_date >= today)
            .order_by(Event.event_date)
        ).all()
    if not events:
        raise HTTPException(status_code=404, detail="Organiser not found")
    circuits = sorted({e.circuit for e in events})
    organiser_name = ORGANISER_DISPLAY.get(source, source.title())
    seo = _organiser_seo(organiser_name, events, circuits)
    return templates.TemplateResponse(request, "organiser.html", {
        "source": source,
        "organiser_name": organiser_name,
        "events": events,
        "circuits": circuits,
        "now_year": today.year,
        "seo": seo,
    })


def _organiser_seo(name: str, events: list, circuits: list[str]) -> dict:
    n = len(events)
    today = date.today()
    prices = [e.price_gbp for e in events if e.price_gbp]
    cheapest = min(prices) if prices else None
    priciest = max(prices) if prices else None
    next_date = events[0].event_date if events else None
    last_date = events[-1].event_date if events else None
    vehicle_kinds = sorted({e.vehicle_type for e in events if e.vehicle_type})
    year = today.year

    if n:
        bits = [f"{name} Trackday Calendar {year}", f"{n} dates", f"{len(circuits)} circuits"]
        if cheapest:
            bits.append(f"from £{cheapest:.0f}")
        title = " · ".join(bits) + " | TrackdayFinder.co.uk"
    else:
        title = f"{name} Trackdays — calendar | TrackdayFinder.co.uk"

    desc_parts = []
    if n:
        desc_parts.append(f"{n} upcoming trackdays from {name} across {len(circuits)} circuits.")
        if cheapest and priciest and cheapest != priciest:
            desc_parts.append(f"Prices £{cheapest:.0f}–£{priciest:.0f}.")
        if next_date:
            desc_parts.append(f"Next: {next_date:%a %d %b %Y}.")
        desc_parts.append("Compare dates, prices and stock at every UK + European circuit they run.")
    else:
        desc_parts.append(f"{name} trackday schedule. Dates, circuits, prices.")
    description = " ".join(desc_parts)[:300]

    intro = (
        f"{name} runs {n} upcoming trackday{'s' if n != 1 else ''} "
        f"between {next_date:%B %Y} and {last_date:%B %Y}, across "
        f"{len(circuits)} circuit{'s' if len(circuits) != 1 else ''}: "
        f"{', '.join(circuits[:8])}{'…' if len(circuits) > 8 else ''}." if n else
        f"No upcoming trackdays from {name} listed on TrackdayFinder right now."
    )

    facts = []
    if cheapest and priciest:
        if cheapest == priciest:
            facts.append(f"All listed events are £{cheapest:.0f}.")
        else:
            facts.append(f"Entry fees range £{cheapest:.0f}–£{priciest:.0f}.")
    if vehicle_kinds:
        facts.append(f"Catering for {', '.join(vehicle_kinds)}.")
    sold_out = sum(1 for e in events if e.sold_out)
    if sold_out:
        facts.append(f"{sold_out} event{'s are' if sold_out != 1 else ' is'} already sold out — book early.")

    return {"title": title, "description": description, "intro": intro, "facts": facts,
            "n": n, "cheapest": cheapest, "priciest": priciest,
            "next_date": next_date, "last_date": last_date}


@app.get("/calendar", response_class=HTMLResponse)
async def calendar_page(request: Request,
                        circuit: Optional[str] = None,
                        vehicle: Optional[str] = None,
                        source: Optional[str] = None,
                        session: Optional[str] = None,
                        from_: Optional[str] = None,
                        to: Optional[str] = None,
                        max_price: Optional[str] = None,
                        hide_sold_out: Optional[str] = None,
                        month: Optional[str] = None,
                        postcode: Optional[str] = None,
                        radius_mi: Optional[str] = None,
                        country: Optional[str] = None,
                        hide_sessioned: Optional[str] = None,
                        ev_ok: Optional[str] = None):
    """Month-grid calendar view of all upcoming events. Same filters as index."""
    from .scrapers import ORGANISER_DISPLAY, SOURCE_REGION
    from .circuit_countries import CIRCUIT_COUNTRY
    weekdays = request.query_params.getlist("weekdays")
    circuits_sel  = _multi(request, "circuit")
    sources_sel   = _multi(request, "source")
    sessions_sel  = _multi(request, "session")
    months_sel    = _multi(request, "month")
    countries_sel = _multi(request, "country")
    hide_sess = bool(hide_sessioned)
    today = date.today()
    # Pick an initial date for the calendar so it lands on the user's filtered
    # range. Priority: first selected month > from_ filter > earliest matching event > today.
    initial_iso = today.isoformat()
    if months_sel:
        initial_iso = f"{sorted(months_sel)[0]}-01"
    elif from_:
        try: date.fromisoformat(from_); initial_iso = from_
        except ValueError: pass
    origin, radius_value = await _resolve_postcode_filter(postcode, radius_mi)
    with db_session() as s:
        q, _ = _filtered_events_query(circuits_sel, vehicle, sources_sel, sessions_sel,
                                      from_, to, max_price, hide_sold_out, sort=None,
                                      weekdays=weekdays, month=months_sel, ev_ok=ev_ok)
        events = s.exec(q).all()
        if origin is not None:
            events = _within_radius(events, origin, radius_value)
        if countries_sel:
            events = _within_countries(events, countries_sel)
        if hide_sess:
            events = _drop_sessioned(events)
        all_events_today = s.exec(select(Event).where(Event.event_date >= today)).all()
    # If no explicit date filter set but other filters narrow events, jump to
    # the earliest matching one so the user actually sees results immediately.
    if initial_iso == today.isoformat() and events:
        earliest = min(e.event_date for e in events)
        if earliest > today:
            initial_iso = earliest.isoformat()

    # Build events array for FullCalendar
    events_json = []
    for e in events:
        klass = "uk" if e.region == "UK" else "eu"
        if e.source == "nurburgring_tf":
            klass = "tf"
        if e.sold_out:
            klass += " soldout"
        title = f"{e.circuit} · {e.organiser}"
        events_json.append({
            "title": title,
            "start": e.event_date.isoformat(),
            "url":   f"/go/{e.id}",
            "classNames": [c for c in klass.split() if c],
        })

    # Filter dropdown context (mirror of index)
    def _matches_other_filters(e: Event) -> bool:
        if vehicle and e.vehicle_type != vehicle: return False
        if sessions_sel and e.session not in sessions_sel: return False
        if sources_sel:
            hits = []
            for s_ in sources_sel:
                if s_ == "region-uk": hits.append(e.region == "UK")
                elif s_ == "region-eu": hits.append(e.region == "EU")
                else: hits.append(e.source == s_)
            if not any(hits): return False
        if countries_sel and _country_for_event(e) not in countries_sel:
            return False
        return True
    circuits = sorted({e.circuit for e in all_events_today if _matches_other_filters(e)})
    source_slugs = sorted({e.source for e in all_events_today})
    def _row(slug):
        return (slug, ORGANISER_DISPLAY.get(slug, slug.replace("_", " ").title()))
    sources_grouped = [
        ("UK organisers", [_row(s) for s in source_slugs if SOURCE_REGION.get(s, "UK") == "UK"]),
        ("European",      [_row(s) for s in source_slugs if SOURCE_REGION.get(s, "UK") == "EU"]),
    ]
    sources_grouped = [g for g in sources_grouped if g[1]]
    sessions = sorted({e.session for e in all_events_today if e.session})
    months = _build_month_choices(all_events_today)
    from collections import Counter
    country_counts = Counter()
    for e in all_events_today:
        c = _country_for_event(e)
        if c: country_counts[c] += 1
    countries_list = country_counts.most_common()

    return templates.TemplateResponse(request, "calendar.html", {
        "events_json": events_json,
        "now_year": today.year,
        "today_iso": today.isoformat(),
        "initial_iso": initial_iso,
        "circuits": circuits,
        "sources_grouped": sources_grouped,
        "sessions": sessions,
        "months": months,
        "countries": countries_list,
        "weekday_choices": WEEKDAY_CHOICES,
        "filters": {
            "circuits": circuits_sel, "sources": sources_sel, "sessions": sessions_sel,
            "months": months_sel, "countries": countries_sel,
            "vehicle": vehicle,
            "from_": from_, "to": to, "max_price": max_price,
            "hide_sold_out": bool(hide_sold_out),
            "ev_ok": bool(ev_ok),
            "hide_sessioned": hide_sess,
            "weekdays": list(weekdays),
            "postcode": postcode, "radius_mi": radius_mi,
        },
    })


@app.get("/map", response_class=HTMLResponse)
async def map_page(request: Request,
                   circuit: Optional[str] = None,
                   vehicle: Optional[str] = None,
                   source: Optional[str] = None,
                   session: Optional[str] = None,
                   from_: Optional[str] = None,
                   to: Optional[str] = None,
                   max_price: Optional[str] = None,
                   hide_sold_out: Optional[str] = None,
                   month: Optional[str] = None,
                   postcode: Optional[str] = None,
                   radius_mi: Optional[str] = None,
                   country: Optional[str] = None,
                   hide_sessioned: Optional[str] = None,
                   ev_ok: Optional[str] = None):
    """Interactive map of UK + EU circuits with upcoming events.
    Honours the same filter set as the index calendar."""
    from collections import Counter
    from .circuit_coords import CIRCUIT_COORDS
    from .circuit_countries import CIRCUIT_COUNTRY
    from .scrapers import ORGANISER_DISPLAY, SOURCE_REGION
    weekdays = request.query_params.getlist("weekdays")
    circuits_sel  = _multi(request, "circuit")
    sources_sel   = _multi(request, "source")
    sessions_sel  = _multi(request, "session")
    months_sel    = _multi(request, "month")
    countries_sel = _multi(request, "country")
    hide_sess = bool(hide_sessioned)
    today = date.today()
    origin, radius_value = await _resolve_postcode_filter(postcode, radius_mi)
    with db_session() as s:
        q, _ = _filtered_events_query(circuits_sel, vehicle, sources_sel, sessions_sel,
                                      from_, to, max_price, hide_sold_out, sort=None,
                                      weekdays=weekdays, month=months_sel, ev_ok=ev_ok)
        events = s.exec(q).all()
        if origin is not None:
            events = _within_radius(events, origin, radius_value)
        if countries_sel:
            events = _within_countries(events, countries_sel)
        if hide_sess:
            events = _drop_sessioned(events)

        all_events_today = s.exec(select(Event).where(Event.event_date >= today)).all()

    # Build dropdown context (same shape as index)
    def _matches_other_filters(e: Event) -> bool:
        if vehicle and e.vehicle_type != vehicle: return False
        if sessions_sel and e.session not in sessions_sel: return False
        if sources_sel:
            hits = []
            for s_ in sources_sel:
                if s_ == "region-uk": hits.append(e.region == "UK")
                elif s_ == "region-eu": hits.append(e.region == "EU")
                else: hits.append(e.source == s_)
            if not any(hits): return False
        if countries_sel and _country_for_event(e) not in countries_sel:
            return False
        return True
    circuits = sorted({e.circuit for e in all_events_today if _matches_other_filters(e)})
    source_slugs = sorted({e.source for e in all_events_today})
    def _row(slug):
        return (slug, ORGANISER_DISPLAY.get(slug, slug.replace("_", " ").title()))
    sources_grouped = [
        ("UK organisers", [_row(s) for s in source_slugs if SOURCE_REGION.get(s, "UK") == "UK"]),
        ("European",      [_row(s) for s in source_slugs if SOURCE_REGION.get(s, "UK") == "EU"]),
    ]
    sources_grouped = [g for g in sources_grouped if g[1]]
    sessions = sorted({e.session for e in all_events_today if e.session})
    months = _build_month_choices(all_events_today)
    country_counts: Counter = Counter()
    for e in all_events_today:
        c_ = _country_for_event(e)
        if c_: country_counts[c_] += 1
    countries_list = country_counts.most_common()

    from .circuit_coords import CIRCUIT_WEBSITES, EXTERNAL_CIRCUITS, EXTERNAL_REGION
    # External venues have no scraped events — decide if they can plausibly
    # match the active filter set. If not, hide them so the map doesn't
    # mislead the user into thinking the filter applies.
    def _external_passes(name: str) -> bool:
        # Specific organiser slug picked → external venues have no events from any source.
        real_sources = [s_ for s_ in sources_sel if s_ not in ("region-uk", "region-eu")]
        if real_sources:
            return False
        # Region: only require match if at least one region pseudo-source is set.
        if "region-uk" in sources_sel and EXTERNAL_REGION.get(name) != "UK": return False
        if "region-eu" in sources_sel and EXTERNAL_REGION.get(name) != "EU": return False
        # Specific circuits picked → only those circuits' external markers.
        if circuits_sel and name not in circuits_sel: return False
        # Date / month / weekday / vehicle filters set → we don't know
        # external dates or which vehicle types they cover; hide rather
        # than mislead.
        if from_ or to or months_sel: return False
        if weekdays: return False
        if vehicle: return False
        return True
    counts = Counter(e.circuit for e in events)
    next_dates: dict[str, str] = {}
    next_events: dict[str, list[dict]] = {}   # circuit -> up to 5 next events
    for e in sorted(events, key=lambda x: x.event_date):
        next_dates.setdefault(e.circuit, e.event_date.isoformat())
        bucket = next_events.setdefault(e.circuit, [])
        if len(bucket) < 5:
            bucket.append({
                "date": e.event_date.strftime("%a %d %b %Y"),
                "iso":  e.event_date.isoformat(),
                "title": (e.title or "Trackday")[:60],
                "organiser": e.organiser,
                "url": f"/go/{e.id}",
                "sold_out": e.sold_out,
            })
    points = []                # circuits with upcoming matches — red numbered
    external_points = []       # active venues we don't scrape — red "?" marker
    inactive_points = []       # circuits we know but have no current events — grey
    from .geo import haversine_miles
    for circuit_name, (lat, lng) in CIRCUIT_COORDS.items():
        # Skip circuits outside the postcode radius (applies to all marker
        # buckets — events, external "?" markers, and inactive greys).
        if origin is not None and haversine_miles(origin, (lat, lng)) > radius_value:
            continue
        # Skip circuits outside the country filter.
        if countries_sel and CIRCUIT_COUNTRY.get(circuit_name) not in countries_sel:
            continue
        n = counts.get(circuit_name, 0)
        marker = {
            "name": circuit_name,
            "slug": slugify(circuit_name),
            "lat": lat,
            "lng": lng,
            "count": n,
            "next": next_dates.get(circuit_name, ""),
            "events": next_events.get(circuit_name, []),
            "website": CIRCUIT_WEBSITES.get(circuit_name),
        }
        if circuit_name in EXTERNAL_CIRCUITS:
            if _external_passes(circuit_name):
                external_points.append(marker)
            # else: silently drop — filter wouldn't realistically include them
        elif n > 0:
            points.append(marker)
        else:
            # Same logic for greyed-out inactive markers: if a specific source
            # or circuit-restricting filter is on, hide them too.
            real_sources = [s_ for s_ in sources_sel if s_ not in ("region-uk", "region-eu")]
            if real_sources:
                continue
            if circuits_sel and circuit_name not in circuits_sel:
                continue
            if from_ or to or months_sel or weekdays or vehicle:
                continue
            inactive_points.append(marker)

    # Query string of the currently-active filters (minus circuit, which the
    # popup sets itself) so the "All dates" link lands on the filtered list
    # view keeping vehicle/source/etc applied instead of dropping to the
    # filter-less circuit SEO page.
    from urllib.parse import urlencode
    _carry = [(k, v) for k, v in request.query_params.multi_items()
              if k not in ("circuit", "from_offset")]
    map_carry_qs = urlencode(_carry)

    return templates.TemplateResponse(request, "map.html", {
        "points": points,
        "external_points": external_points,
        "inactive_points": inactive_points,
        "now_year": today.year,
        "today_iso": today.isoformat(),
        "circuits": circuits,
        "sources_grouped": sources_grouped,
        "sessions": sessions,
        "months": months,
        "countries": countries_list,
        "map_carry_qs": map_carry_qs,
        "weekday_choices": WEEKDAY_CHOICES,
        "filters": {
            "circuits": circuits_sel, "sources": sources_sel, "sessions": sessions_sel,
            "months": months_sel, "countries": countries_sel,
            "vehicle": vehicle,
            "from_": from_, "to": to, "max_price": max_price,
            "hide_sold_out": bool(hide_sold_out),
            "ev_ok": bool(ev_ok),
            "hide_sessioned": hide_sess,
            "weekdays": list(weekdays),
            "postcode": postcode, "radius_mi": radius_mi,
        },
    })


# ============ Trackday-space marketplace ============

BUYER_COOKIE = "tdf_buyer"


def _buyer_from_request(request: Request):
    """The signed-in buyer from their signed cookie, or None. A cookie still
    holding the old permanent token (set before 2026-12-13) signs nobody in."""
    from . import links
    uid = links.verify(request.cookies.get(BUYER_COOKIE) or "", ("buyer",))
    if uid is None:
        return None
    with db_session() as s:
        return s.exec(select(User).where(User.id == uid)).first()


def _user_from_link(token: str, purposes: tuple):
    """(user, stale) for an emailed link. `user` comes from a valid signed
    link of one of `purposes`. `stale` is True for an expired signed link or
    an old permanent token (which only unsubscribes now): the caller shows the
    "send me a fresh link" page instead of a bare 404."""
    from . import links
    from .alerts import find_user_by_token
    uid = links.verify(token, purposes)
    if uid is not None:
        with db_session() as s:
            u = s.exec(select(User).where(User.id == uid)).first()
        if u:
            return u, False
    if links.looks_signed(token) or find_user_by_token(token):
        return None, True
    return None, False


def _link_expired(request: Request, what: str = "alerts"):
    return templates.TemplateResponse(request, "alerts/expired.html", {
        "what": what, "now_year": date.today().year,
    }, status_code=410)


@app.get("/privacy", response_class=HTMLResponse)
async def privacy(request: Request):
    """UK GDPR privacy notice. Always public (no feature flag)."""
    return templates.TemplateResponse(request, "privacy.html", {
        "now_year": date.today().year,
    })


@app.get("/spaces", response_class=HTMLResponse)
async def spaces_board(request: Request, circuit: Optional[str] = None):
    """Public noticeboard of trackday spaces for sale."""
    if not MARKETPLACE_ENABLED: raise HTTPException(status_code=404)
    from . import marketplace as mkt
    active = mkt.active_listings()
    if circuit:
        active = [l for l in active if l.circuit == circuit]
    circuits = sorted({l.circuit for l in mkt.active_listings()})
    from . import links
    buyer = _buyer_from_request(request)
    return templates.TemplateResponse(request, "spaces/board.html", {
        "listings": active,
        "past": mkt.past_listings(),
        "circuits": circuits,
        "selected_circuit": circuit,
        "buyer": buyer,
        "buyer_manage": links.manage_path(buyer.id, ttl=86400) if buyer else None,
        "buyer_security": links.security_path(buyer.id) if buyer else None,
        "now_year": date.today().year,
    })


@app.get("/spaces/new", response_class=HTMLResponse)
async def spaces_new(request: Request):
    """Seller form."""
    if not MARKETPLACE_ENABLED: raise HTTPException(status_code=404)
    today = date.today()
    with db_session() as s:
        rows = s.exec(select(Event).where(Event.event_date >= today)).all()
    return templates.TemplateResponse(request, "spaces/new.html", {
        "circuits": sorted({e.circuit for e in rows}),
        "organisers": sorted({e.organiser for e in rows}),
        "now_year": today.year, "error": None,
    })


@app.post("/spaces/new", response_class=HTMLResponse)
async def spaces_create(request: Request):
    if not MARKETPLACE_ENABLED: raise HTTPException(status_code=404)
    from . import marketplace as mkt
    form = await request.form()

    def _f(name: str) -> str:
        return (form.get(name) or "").strip()

    email = _f("seller_email").lower()
    circuit = _f("circuit")
    date_raw = _f("event_date")

    today = date.today()
    with db_session() as s:
        rows = s.exec(select(Event).where(Event.event_date >= today)).all()
    circuits = sorted({e.circuit for e in rows})
    organisers = sorted({e.organiser for e in rows})

    # Organiser is a closed list — anything else (tampered POST) drops to None.
    organiser = _f("organiser")
    if organiser not in organisers:
        organiser = None

    errors = []
    if "@" not in email or "." not in email:
        errors.append("A valid email address is required.")
    if not circuit:
        errors.append("Pick the circuit.")
    try:
        event_date = date.fromisoformat(date_raw)
    except ValueError:
        event_date = None
        errors.append("Pick a valid date.")
    if event_date and event_date < date.today():
        errors.append("That date has already passed.")

    def _num(name: str) -> Optional[float]:
        raw = _f(name).replace("£", "").replace(",", "")
        try:
            return float(raw) if raw else None
        except ValueError:
            return None

    if errors:
        return templates.TemplateResponse(request, "spaces/new.html", {
            "circuits": circuits,
            "organisers": organisers,
            "now_year": today.year,
            "error": " ".join(errors),
        }, status_code=400)

    mkt.create_listing(
        circuit=circuit,
        event_date=event_date,
        organiser=organiser,
        asking_price_gbp=_num("asking_price_gbp"),
        original_price_gbp=_num("original_price_gbp"),
        transferable=_f("transferable") or "unsure",
        seller_email=email,
        seller_name=_f("seller_name") or None,
        note=_f("note") or None,
        alerts_opt_in=bool(_f("alerts_opt_in")),
    )
    return templates.TemplateResponse(request, "spaces/submitted.html", {
        "email": email, "now_year": date.today().year,
    })


@app.get("/spaces/verify/{token}", response_class=HTMLResponse)
async def spaces_verify(request: Request, token: str):
    """Seller clicks the emailed link — publishes the listing."""
    if not MARKETPLACE_ENABLED: raise HTTPException(status_code=404)
    from . import marketplace as mkt
    listing = mkt.verify_listing(token)
    if not listing:
        raise HTTPException(status_code=404, detail="Listing not found")
    return templates.TemplateResponse(request, "spaces/verified.html", {
        "listing": listing, "now_year": date.today().year,
    })


def _seller_challenge(request: Request, listing) -> Optional[str]:
    """If the seller has a TOTP-enabled account, their listing manage links
    get the same challenge as their other bearer links. Sellers without an
    account (never opted into alerts) are unchanged."""
    from . import links
    from .twofa import needs_challenge
    with db_session() as s:
        u = s.exec(select(User).where(User.email == listing.seller_email)).first()
    if u and needs_challenge(request, u):
        return links.twofa_path(u.id, request.url.path)
    return None


def _listing_from_link(token: str):
    """(listing, stale) for a seller's manage link - signed, valid until a
    week after the event. The old permanent manage_token is stale now."""
    from . import links
    from .models import Listing
    lid = links.verify(token, ("listing",))
    with db_session() as s:
        if lid is not None:
            listing = s.exec(select(Listing).where(Listing.id == lid)).first()
            if listing:
                return listing, False
        if links.looks_signed(token) or s.exec(
                select(Listing).where(Listing.manage_token == token)).first():
            return None, True
    return None, False


@app.get("/spaces/manage/{token}", response_class=HTMLResponse)
async def spaces_manage(request: Request, token: str):
    """Seller self-manage page — mark sold / remove."""
    if not MARKETPLACE_ENABLED: raise HTTPException(status_code=404)
    listing, stale = _listing_from_link(token)
    if not listing:
        if stale:
            return _link_expired(request, "listing")
        raise HTTPException(status_code=404, detail="Listing not found")
    challenge = _seller_challenge(request, listing)
    if challenge:
        return RedirectResponse(challenge, status_code=302)
    return templates.TemplateResponse(request, "spaces/manage.html", {
        "listing": listing, "link_token": token, "now_year": date.today().year,
    })


@app.post("/spaces/manage/{token}", response_class=HTMLResponse)
async def spaces_manage_post(request: Request, token: str):
    if not MARKETPLACE_ENABLED: raise HTTPException(status_code=404)
    from . import marketplace as mkt
    existing, stale = _listing_from_link(token)
    if not existing:
        if stale:
            return _link_expired(request, "listing")
        raise HTTPException(status_code=404, detail="Listing not found")
    challenge = _seller_challenge(request, existing)
    if challenge:
        return RedirectResponse(challenge, status_code=302)
    form = await request.form()
    listing = mkt.set_status(existing.manage_token, (form.get("status") or "").strip())
    if not listing:
        raise HTTPException(status_code=404, detail="Listing not found")
    return templates.TemplateResponse(request, "spaces/manage.html", {
        "listing": listing, "link_token": token, "now_year": date.today().year, "saved": True,
    })


@app.get("/spaces/contact/{listing_id}", response_class=HTMLResponse)
async def spaces_contact(request: Request, listing_id: int):
    """Buyer → seller relay: message form. Contact details never render on-site."""
    if not MARKETPLACE_ENABLED: raise HTTPException(status_code=404)
    from starlette.responses import RedirectResponse
    buyer = _buyer_from_request(request)
    if not buyer:
        return RedirectResponse("/spaces/login", status_code=302)
    from .models import Listing
    with db_session() as s:
        listing = s.exec(select(Listing).where(
            Listing.id == listing_id, Listing.status == "active")).first()
    if not listing:
        raise HTTPException(status_code=404, detail="Listing not found")
    return templates.TemplateResponse(request, "spaces/contact.html", {
        "listing": listing, "buyer": buyer, "now_year": date.today().year,
    })


@app.post("/spaces/contact/{listing_id}", response_class=HTMLResponse)
async def spaces_contact_post(request: Request, listing_id: int):
    if not MARKETPLACE_ENABLED: raise HTTPException(status_code=404)
    from starlette.responses import RedirectResponse
    buyer = _buyer_from_request(request)
    if not buyer:
        return RedirectResponse("/spaces/login", status_code=302)
    from . import marketplace as mkt
    from .models import Listing
    with db_session() as s:
        listing = s.exec(select(Listing).where(
            Listing.id == listing_id, Listing.status == "active")).first()
    if not listing:
        raise HTTPException(status_code=404, detail="Listing not found")
    form = await request.form()
    ok, msg = mkt.send_intro(listing_id, buyer, form.get("message") or "")
    # Opt-in: watch this circuit. Buyer's email is already proven (magic-link
    # session), so the watch can go straight to confirmed.
    watched = False
    if ok and (form.get("watch_circuit") or "").strip():
        from .alerts import add_watch, set_confirmed
        try:
            set_confirmed(buyer.id)
            add_watch(buyer.id, "circuit", listing.circuit)
            watched = True
        except Exception:
            pass
    return templates.TemplateResponse(request, "spaces/contact.html", {
        "listing": listing, "buyer": buyer, "now_year": date.today().year,
        "sent": ok, "error": None if ok else msg, "confirmation": msg if ok else None,
        "watched": watched,
    }, status_code=200 if ok else 400)


@app.get("/spaces/login", response_class=HTMLResponse)
async def spaces_login(request: Request):
    """Buyer login — magic link so contact details stay off the public page."""
    if not MARKETPLACE_ENABLED: raise HTTPException(status_code=404)
    return templates.TemplateResponse(request, "spaces/login.html", {
        "now_year": date.today().year, "sent": False,
    })


@app.post("/spaces/login", response_class=HTMLResponse)
async def spaces_login_post(request: Request):
    if not MARKETPLACE_ENABLED: raise HTTPException(status_code=404)
    from .alerts import get_or_create_user, send_mail, CANONICAL_HOST
    form = await request.form()
    email = (form.get("email") or "").strip().lower()
    if "@" not in email or "." not in email:
        return templates.TemplateResponse(request, "spaces/login.html", {
            "now_year": date.today().year, "sent": False,
            "error": "Enter a valid email address.",
        }, status_code=400)
    user, _ = get_or_create_user(email)
    from . import links
    link = links.absolute(links.session_path(user.id))
    send_mail(email, "Your TrackdayFinder sign-in link", f"""
        <p>Click below to sign in and contact sellers on the spaces board:</p>
        <p><a href="{link}" style="background:#dc2626;color:#fff;padding:10px 18px;
           border-radius:6px;text-decoration:none;font-weight:600">Sign in</a></p>
        <p style="color:#94a3b8;font-size:12px">The link works for 24 hours.
           If you didn't request this, ignore it.</p>
    """)
    return templates.TemplateResponse(request, "spaces/login.html", {
        "now_year": date.today().year, "sent": True, "email": email,
    })


@app.get("/spaces/session/{token}")
async def spaces_session(request: Request, token: str):
    """Consume the buyer magic link — set the cookie and go to the board."""
    if not MARKETPLACE_ENABLED: raise HTTPException(status_code=404)
    from starlette.responses import RedirectResponse
    from . import links
    from .twofa import needs_challenge
    user, stale = _user_from_link(token, ("session",))
    if not user:
        if stale:
            return _link_expired(request, "spaces")
        raise HTTPException(status_code=404, detail="Invalid or expired link")
    if needs_challenge(request, user):
        return RedirectResponse(links.twofa_path(user.id, f"/spaces/session/{token}"), status_code=302)
    resp = RedirectResponse("/spaces", status_code=302)
    resp.set_cookie(
        BUYER_COOKIE, links.sign("buyer", user.id), max_age=links.TTL["buyer"],
        httponly=True, samesite="lax", secure=True,
    )
    return resp


@app.get("/spaces/logout")
async def spaces_logout(request: Request):
    if not MARKETPLACE_ENABLED: raise HTTPException(status_code=404)
    from starlette.responses import RedirectResponse
    resp = RedirectResponse("/spaces", status_code=302)
    resp.delete_cookie(BUYER_COOKIE)
    return resp


# ============ Email alerts ============

@app.get("/alerts", response_class=HTMLResponse)
async def alerts_signup(request: Request):
    if not ALERTS_ENABLED: raise HTTPException(status_code=404)
    """Landing/signup page — pick what to watch + enter email."""
    today = date.today()
    with db_session() as s:
        rows = s.exec(select(Event).where(Event.event_date >= today)).all()
    circuits = sorted({e.circuit for e in rows})
    from .scrapers import ORGANISER_DISPLAY, SOURCE_REGION
    source_slugs = sorted({e.source for e in rows})
    sources_grouped = [
        ("UK organisers", [(s, ORGANISER_DISPLAY.get(s, s)) for s in source_slugs if SOURCE_REGION.get(s, "UK") == "UK"]),
        ("European",      [(s, ORGANISER_DISPLAY.get(s, s)) for s in source_slugs if SOURCE_REGION.get(s, "UK") == "EU"]),
    ]
    sources_grouped = [g for g in sources_grouped if g[1]]
    # ?circuit=X / ?source=Y pre-tick their checkboxes — used by the
    # "Get alerts for this circuit" CTAs on circuit/organiser pages.
    return templates.TemplateResponse(request, "alerts/signup.html", {
        "circuits": circuits, "sources_grouped": sources_grouped,
        "preselect_circuits": set(_multi(request, "circuit")),
        "preselect_sources": set(_multi(request, "source")),
        "now_year": today.year, "submitted": False,
    })


@app.post("/alerts", response_class=HTMLResponse)
async def alerts_submit(request: Request):
    if not ALERTS_ENABLED: raise HTTPException(status_code=404)
    from .alerts import get_or_create_user, add_watch, send_confirmation
    form = await request.form()
    email = (form.get("email") or "").strip().lower()
    if "@" not in email or "." not in email:
        return HTMLResponse("<p>Invalid email. <a href='/alerts'>Try again</a>.</p>", status_code=400)
    circuits = form.getlist("circuit")
    sources  = form.getlist("source")
    events   = form.getlist("event")           # one or more Event.id values
    if not circuits and not sources and not events:
        return HTMLResponse("<p>Pick at least one circuit, organiser, or event. <a href='/alerts'>Back</a>.</p>", status_code=400)

    user, created = get_or_create_user(email)
    for c in circuits:
        add_watch(user.id, "circuit", c)
    for s_ in sources:
        add_watch(user.id, "source", s_)
    # Event watches: validate each id exists, take its title for the summary.
    event_titles: list[str] = []
    if events:
        with db_session() as ses:
            for ev_id in events:
                if not ev_id.isdigit():
                    continue
                ev = ses.exec(select(Event).where(Event.id == int(ev_id))).first()
                if not ev:
                    continue
                add_watch(user.id, "event", ev_id)
                event_titles.append(f"{ev.event_date:%d %b %Y} · {ev.circuit}")

    parts = []
    if circuits:
        parts.append("Circuits: " + ", ".join(circuits))
    if sources:
        parts.append("Organisers: " + ", ".join(sources))
    if event_titles:
        parts.append("Events: " + " · ".join(event_titles))
    send_confirmation(user, " · ".join(parts))

    today = date.today()
    return templates.TemplateResponse(request, "alerts/submitted.html", {
        "email": email, "now_year": today.year,
    })


@app.post("/alerts/recover", response_class=HTMLResponse)
async def alerts_recover(request: Request):
    """Email the manage link to an existing subscriber — the recovery path for
    someone who deleted their alert emails. Responds identically whether the
    address exists or not (no account enumeration)."""
    if not ALERT_LINKS_ENABLED: raise HTTPException(status_code=404)
    from . import links
    from .alerts import send_mail
    from .models import Listing
    form = await request.form()
    email = (form.get("email") or "").strip().lower()
    if "@" in email and "." in email:
        with db_session() as s:
            user = s.exec(select(User).where(User.email == email)).first()
            listings = s.exec(select(Listing).where(
                Listing.seller_email == email, Listing.status == "active",
                Listing.event_date >= date.today())).all()
        parts = []
        if user:
            manage = links.absolute(links.manage_path(user.id, ttl=86400))
            parts.append(f"""<p>Here's the link to manage your alerts (add or remove
                circuits and organisers, or unsubscribe). It works for 24 hours:</p>
                <p><a href="{manage}">Manage your alerts</a></p>""")
        for l in listings:
            lm = links.absolute(links.listing_path(l))
            parts.append(f"""<p>Your listing: <strong>{_html.escape(l.circuit)}</strong> on
                {l.event_date:%a %d %b %Y} - <a href="{lm}">mark it sold or remove it</a>.</p>""")
        if parts:
            try:
                send_mail(email, "Your TrackdayFinder links", "".join(parts) + """
                    <p style="font-size:12px;color:#94a3b8">If you didn't ask for
                    this, you can ignore it.</p>""")
            except Exception:
                pass
    today = date.today()
    return templates.TemplateResponse(request, "alerts/submitted.html", {
        "email": email, "now_year": today.year, "recover": True,
    })


@app.get("/alerts/confirm/{token}", response_class=HTMLResponse)
async def alerts_confirm(request: Request, token: str):
    if not ALERT_LINKS_ENABLED: raise HTTPException(status_code=404)
    from . import links
    from .alerts import find_user_by_token
    user, stale = _user_from_link(token, ("confirm",))
    show = user is not None
    if user is None and not links.looks_signed(token):
        # A confirmation email sent before 2026-12-13 carries the permanent
        # token: it still confirms, but the page shows no address or links.
        user = find_user_by_token(token)
    if user is None:
        if stale:
            return _link_expired(request)
        raise HTTPException(status_code=404, detail="Invalid or expired link")
    with db_session() as s:
        u = s.exec(select(User).where(User.id == user.id)).first()
        u.confirmed = True
        s.commit()
    return templates.TemplateResponse(request, "alerts/confirmed.html", {
        "user": user if show else None,
        "manage_link": links.manage_path(user.id) if show else None,
        "now_year": date.today().year,
    })


@app.get("/alerts/manage/{token}", response_class=HTMLResponse)
async def alerts_manage(request: Request, token: str):
    if not ALERT_LINKS_ENABLED: raise HTTPException(status_code=404)
    from . import links
    from .twofa import needs_challenge
    user, stale = _user_from_link(token, ("manage",))
    if not user:
        if stale:
            return _link_expired(request)
        raise HTTPException(status_code=404, detail="Invalid link")
    if needs_challenge(request, user):
        return RedirectResponse(links.twofa_path(user.id, f"/alerts/manage/{token}"), status_code=302)
    with db_session() as s:
        watches = s.exec(select(Watch).where(Watch.user_id == user.id)).all()
        # Resolve event watches to readable titles
        event_titles: dict[str, str] = {}
        for w in watches:
            if w.kind == "event" and w.value.isdigit():
                ev = s.exec(select(Event).where(Event.id == int(w.value))).first()
                if ev:
                    event_titles[w.value] = f"{ev.event_date:%d %b %Y} · {ev.circuit} · {ev.organiser}"
    return templates.TemplateResponse(request, "alerts/manage.html", {
        "user": user, "watches": watches, "event_titles": event_titles,
        "link_token": token, "security_link": links.security_path(user.id),
        "now_year": date.today().year,
    })


@app.post("/alerts/manage/{token}/remove/{watch_id}")
async def alerts_remove_watch(request: Request, token: str, watch_id: int):
    if not ALERT_LINKS_ENABLED: raise HTTPException(status_code=404)
    from . import links
    from .alerts import remove_watch
    from .twofa import needs_challenge
    from starlette.responses import RedirectResponse
    user, stale = _user_from_link(token, ("manage",))
    if not user:
        if stale:
            return _link_expired(request)
        raise HTTPException(status_code=404)
    if needs_challenge(request, user):
        return RedirectResponse(links.twofa_path(user.id, f"/alerts/manage/{token}"), status_code=302)
    remove_watch(watch_id, user.id)
    return RedirectResponse(f"/alerts/manage/{token}", status_code=303)


@app.get("/alerts/unsubscribe/{token}", response_class=HTMLResponse)
async def alerts_unsubscribe(request: Request, token: str):
    """Unsubscribe. Takes the permanent token (every alert email ever sent
    carries it, and PECR wants it to keep working) or the signed manage link
    the manage page passes along. Shows nothing about the account."""
    if not ALERT_LINKS_ENABLED: raise HTTPException(status_code=404)
    from .alerts import find_user_by_token
    user, _stale = _user_from_link(token, ("manage",))
    if not user:
        user = find_user_by_token(token)
    if not user:
        raise HTTPException(status_code=404)
    with db_session() as s:
        u = s.exec(select(User).where(User.id == user.id)).first()
        # Delete watches; keep user row for audit but mark unconfirmed.
        for w in s.exec(select(Watch).where(Watch.user_id == user.id)).all():
            s.delete(w)
        u.confirmed = False
        s.commit()
    return templates.TemplateResponse(request, "alerts/unsubscribed.html", {
        "now_year": date.today().year,
    })


# ============ Optional TOTP second factor ============

def _safe_next(nxt: str | None) -> str:
    """Only same-site paths — never absolute URLs (open-redirect guard)."""
    nxt = (nxt or "").strip()
    if nxt.startswith("/") and not nxt.startswith("//"):
        return nxt
    return "/"


def _twofa_user(t: str):
    """The user a /2fa page is for: `t` is a 15-minute signed value, never
    the permanent token."""
    from . import links
    uid = links.verify(t, ("2fa",))
    if uid is None:
        return None
    with db_session() as s:
        return s.exec(select(User).where(User.id == uid)).first()


@app.get("/2fa", response_class=HTMLResponse)
async def twofa_challenge(request: Request, t: str = "", next: str = "/"):
    if not ALERT_LINKS_ENABLED: raise HTTPException(status_code=404)
    user = _twofa_user(t)
    if not user or not user.totp_enabled:
        return RedirectResponse(_safe_next(next), status_code=302)
    return templates.TemplateResponse(request, "_2fa.html", {
        "t": t, "next": _safe_next(next), "error": None,
        "now_year": date.today().year,
    })


@app.post("/2fa", response_class=HTMLResponse)
async def twofa_challenge_post(request: Request):
    if not ALERT_LINKS_ENABLED: raise HTTPException(status_code=404)
    from .twofa import totp_verify, challenge_cookie_value, CHALLENGE_COOKIE, CHALLENGE_TTL
    form = await request.form()
    t = (form.get("t") or "").strip()
    nxt = _safe_next(form.get("next"))
    user = _twofa_user(t)
    if not user or not user.totp_enabled:
        return RedirectResponse(nxt, status_code=302)
    if not totp_verify(user.totp_secret or "", form.get("code") or ""):
        return templates.TemplateResponse(request, "_2fa.html", {
            "t": t, "next": nxt, "error": "That code didn't match — try again.",
            "now_year": date.today().year,
        }, status_code=400)
    resp = RedirectResponse(nxt, status_code=302)
    resp.set_cookie(CHALLENGE_COOKIE, challenge_cookie_value(user.id),
                    max_age=CHALLENGE_TTL, httponly=True, samesite="lax", secure=True)
    return resp


@app.get("/account/security/{token}", response_class=HTMLResponse)
async def account_security(request: Request, token: str, done: str = ""):
    """Enable / disable the authenticator. Reached from alert emails' manage
    page and the signed-in spaces board."""
    if not ALERT_LINKS_ENABLED: raise HTTPException(status_code=404)
    from . import links
    from .twofa import (needs_challenge, new_totp_secret, otpauth_uri,
                        qr_svg_data_uri)
    user, stale = _user_from_link(token, ("security",))
    if not user:
        if stale:
            return _link_expired(request)
        raise HTTPException(status_code=404)
    if needs_challenge(request, user):
        return RedirectResponse(links.twofa_path(user.id, f"/account/security/{token}"), status_code=302)
    qr = manual_key = None
    if not user.totp_enabled:
        if not user.totp_secret:
            with db_session() as s:
                u = s.exec(select(User).where(User.id == user.id)).first()
                u.totp_secret = new_totp_secret()
                s.commit()
                s.refresh(u)  # commit expires attrs; reload before session closes
                user = u
        uri = otpauth_uri(user.totp_secret, user.email)
        qr = qr_svg_data_uri(uri)
        manual_key = user.totp_secret
    return templates.TemplateResponse(request, "account/security.html", {
        "user": user, "qr": qr, "manual_key": manual_key, "link_token": token,
        "done": done, "error": None, "now_year": date.today().year,
    })


@app.post("/account/security/{token}/enable", response_class=HTMLResponse)
async def account_security_enable(request: Request, token: str):
    if not ALERT_LINKS_ENABLED: raise HTTPException(status_code=404)
    from .twofa import totp_verify, challenge_cookie_value, CHALLENGE_COOKIE, CHALLENGE_TTL
    user, stale = _user_from_link(token, ("security",))
    if not user and stale:
        return _link_expired(request)
    if not user or not user.totp_secret or user.totp_enabled:
        raise HTTPException(status_code=404)
    form = await request.form()
    if not totp_verify(user.totp_secret, form.get("code") or ""):
        from .twofa import otpauth_uri, qr_svg_data_uri
        return templates.TemplateResponse(request, "account/security.html", {
            "user": user, "qr": qr_svg_data_uri(otpauth_uri(user.totp_secret, user.email)),
            "manual_key": user.totp_secret, "done": "", "link_token": token,
            "error": "That code didn't match — scan again and enter the current code.",
            "now_year": date.today().year,
        }, status_code=400)
    with db_session() as s:
        u = s.exec(select(User).where(User.id == user.id)).first()
        u.totp_enabled = True
        s.commit()
    resp = RedirectResponse(f"/account/security/{token}?done=on", status_code=303)
    resp.set_cookie(CHALLENGE_COOKIE, challenge_cookie_value(user.id),
                    max_age=CHALLENGE_TTL, httponly=True, samesite="lax", secure=True)
    return resp


@app.post("/account/security/{token}/disable", response_class=HTMLResponse)
async def account_security_disable(request: Request, token: str):
    if not ALERT_LINKS_ENABLED: raise HTTPException(status_code=404)
    from .twofa import totp_verify
    user, stale = _user_from_link(token, ("security",))
    if not user and stale:
        return _link_expired(request)
    if not user or not user.totp_enabled:
        raise HTTPException(status_code=404)
    form = await request.form()
    if not totp_verify(user.totp_secret or "", form.get("code") or ""):
        return templates.TemplateResponse(request, "account/security.html", {
            "user": user, "qr": None, "manual_key": None, "done": "", "link_token": token,
            "error": "That code didn't match.", "now_year": date.today().year,
        }, status_code=400)
    with db_session() as s:
        u = s.exec(select(User).where(User.id == user.id)).first()
        u.totp_enabled = False
        u.totp_secret = None
        s.commit()
    return RedirectResponse(f"/account/security/{token}?done=off", status_code=303)


@app.get("/manifest.webmanifest")
async def pwa_manifest():
    """PWA manifest served from the root so its default scope covers the site."""
    from starlette.responses import FileResponse
    return FileResponse(BASE / "static" / "manifest.webmanifest",
                        media_type="application/manifest+json")


@app.get("/sw.js")
async def service_worker():
    """Service worker must be served from the root to claim scope '/'."""
    from starlette.responses import FileResponse
    return FileResponse(BASE / "static" / "sw.js", media_type="application/javascript")


@app.get("/favicon.ico")
async def favicon_legacy():
    """Legacy /favicon.ico — used by Google's favicon crawler if a real ICO
    is dropped at /static/favicon.ico we serve that, otherwise fall back to
    the square SVG (modern browsers can handle either)."""
    from starlette.responses import FileResponse, RedirectResponse
    ico = BASE / "static" / "favicon.ico"
    png = BASE / "static" / "favicon-192.png"
    if ico.exists():
        return FileResponse(ico, media_type="image/vnd.microsoft.icon")
    if png.exists():
        return FileResponse(png, media_type="image/png")
    return RedirectResponse("/static/logo-square.svg", status_code=302)


@app.get("/sitemap.xml")
async def sitemap():
    from .models import BlogPost
    today = date.today()
    with db_session() as s:
        events = s.exec(select(Event).where(Event.event_date >= today)).all()
        blog_posts = s.exec(select(BlogPost).where(BlogPost.status == "publish")).all()
    organisers = sorted({e.source for e in events})
    circuits = sorted({slugify(e.circuit) for e in events})

    urls = [(f"{CANONICAL_HOST}/", "1.0", "daily")]
    for src in organisers:
        urls.append((f"{CANONICAL_HOST}/organiser/{src}", "0.7", "daily"))
    for c in circuits:
        urls.append((f"{CANONICAL_HOST}/circuit/{c}", "0.8", "daily"))
    for e in events:
        urls.append((f"{CANONICAL_HOST}/trackday/{e.source}/{e.dedup_key}", "0.6", "weekly"))
    if blog_posts:
        urls.append((f"{CANONICAL_HOST}/blog", "0.7", "weekly"))
        for bp in blog_posts:
            urls.append((f"{CANONICAL_HOST}/blog/{bp.slug}/", "0.6", "monthly"))

    body = ['<?xml version="1.0" encoding="UTF-8"?>',
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for loc, prio, freq in urls:
        body.append(f"<url><loc>{loc}</loc><changefreq>{freq}</changefreq><priority>{prio}</priority></url>")
    body.append("</urlset>")
    return Response("\n".join(body), media_type="application/xml")


# Native blog + WordPress-REST facade for seo-studio (replaces the WP stack).
from . import blog as _blog  # noqa: E402
app.include_router(_blog.router)


# IndexNow key file at /<key>.txt, so Bing/Yandex can verify our submissions.
from . import indexnow as _indexnow  # noqa: E402
_indexnow.register(app)


@app.get("/robots.txt", response_class=PlainTextResponse)
async def robots():
    return (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /api/\n"
        # Every booking link on the site lives under /go/. Crawlers walking
        # them inflate the click counts we report to organisers, and the
        # redirect is worthless to an index anyway.
        "Disallow: /go/\n"
        f"Sitemap: {CANONICAL_HOST}/sitemap.xml\n"
    )


_BOT_UA_RE = re.compile(
    r"(bot|crawl|spider|slurp|bing(?!-image)|baidu|yandex|duckduck|"
    r"facebookexternalhit|facebookcatalog|twitterbot|linkedinbot|slackbot|"
    r"discordbot|whatsapp|telegrambot|pinterestbot|skypeuripreview|"
    r"embedly|iframely|redditbot|vkshare|w3c_validator|"
    r"applebot|mastodon|bluesky|google-imageproxy|petalbot|amazonbot|"
    r"semrushbot|ahrefsbot|mj12bot|dataforseo|dotbot|httpx|wget|curl|"
    r"python-requests|go-http-client|java/|ruby|scrapy|monitoring|uptimerobot|"
    r"headlesschrome|phantomjs|puppeteer)",
    re.I,
)


def _looks_like_bot(ua: str) -> bool:
    return bool(_BOT_UA_RE.search(ua or ""))


@app.get("/go/{event_id}")
async def click_through(request: Request, event_id: int):
    """Logged redirect to the organiser's booking page. Records click then 302s.
    Skips the Click insert for bot/crawler user-agents — they bias the stats
    heavily and we don't redirect for genuine human interest."""
    from starlette.responses import RedirectResponse
    ua = request.headers.get("user-agent") or ""
    with db_session() as s:
        ev = s.exec(select(Event).where(Event.id == event_id)).first()
        if not ev:
            raise HTTPException(status_code=404, detail="Event not found")
        if not _looks_like_bot(ua):
            ref = request.headers.get("referer") or ""
            s.add(Click(
                event_id=event_id,
                source=ev.source,
                circuit=ev.circuit,
                referrer=ref or None,
                user_agent=ua[:200],
                onsite="trackdayfinder.co.uk" in ref,
            ))
            s.commit()
        target = ev.booking_url
    return RedirectResponse(target, status_code=302)


ADMIN_COOKIE = "tdf_admin"


def _admin_gate(request: Request, token: Optional[str]):
    """None when this request may see an admin page, else the response to
    send. A correct ?token= swaps itself for a signed 12-hour cookie and a
    redirect to the same page without it, so the token sits in one request
    line only and never in a page address that analytics or a Referer could
    carry (security review 2026-12-13, A11). Unset ADMIN_TOKEN = 404."""
    from urllib.parse import urlencode
    from . import links
    if not ADMIN_TOKEN:
        raise HTTPException(status_code=404)
    if token:
        if not _secrets.compare_digest(token.encode(), ADMIN_TOKEN.encode()):
            raise HTTPException(status_code=404)
        rest = [(k, v) for k, v in request.query_params.multi_items() if k != "token"]
        resp = RedirectResponse(request.url.path + ("?" + urlencode(rest) if rest else ""),
                                status_code=303)
        resp.set_cookie(ADMIN_COOKIE, links.admin_cookie(ADMIN_TOKEN),
                        max_age=links.TTL["admin"], httponly=True, samesite="lax",
                        secure=True, path="/admin")
        return resp
    if links.admin_cookie_ok(request.cookies.get(ADMIN_COOKIE) or "", ADMIN_TOKEN):
        return None
    raise HTTPException(status_code=404)


@app.get("/admin/health", response_class=HTMLResponse)
async def admin_health(request: Request, token: str = ""):
    """Per-source scrape health: last run, event counts, and a STALE flag when
    a source's latest run returned 0 while upcoming events still exist (the
    zero-events watchdog's persistent view). Gated like /admin/clicks."""
    gate = _admin_gate(request, token)
    if gate is not None:
        return gate
    from .scrapers import SCRAPERS, ORGANISER_DISPLAY
    from .ingest import VIRTUAL_SOURCE_PARENT
    today = date.today()
    with db_session() as s:
        runs = {}
        for slug in SCRAPERS:
            r = s.exec(select(ScrapeRun).where(ScrapeRun.source == slug)
                       .order_by(ScrapeRun.started_at.desc()).limit(1)).first()
            runs[slug] = r
        upcoming: dict[str, int] = {}
        rows = s.exec(select(Event).where(Event.event_date >= today)).all()
        for e in rows:
            parent = VIRTUAL_SOURCE_PARENT.get(e.source, e.source)
            upcoming[parent] = upcoming.get(parent, 0) + 1
    out = ["<h1>Scrape health</h1><table border=1 cellpadding=6 style='border-collapse:collapse;font:14px sans-serif'>",
           "<tr><th>source</th><th>last run</th><th>events</th><th>error</th><th>upcoming in DB</th><th>status</th></tr>"]
    for slug in sorted(SCRAPERS):
        r = runs.get(slug)
        up = upcoming.get(slug, 0)
        name = ORGANISER_DISPLAY.get(slug, slug)
        if r is None:
            out.append(f"<tr><td>{name}</td><td>never</td><td>—</td><td>—</td><td>{up}</td><td>never ran</td></tr>")
            continue
        stale = (r.n_events or 0) == 0 and not r.error and up > 0
        status = ("<b style='color:#b91c1c'>STALE — scraper returning 0, rows rotting</b>" if stale
                  else ("error" if r.error else "ok"))
        out.append(
            f"<tr><td>{name}</td><td>{r.started_at:%Y-%m-%d %H:%M}</td>"
            f"<td>{r.n_events}</td><td>{(r.error or '')[:60]}</td><td>{up}</td><td>{status}</td></tr>")
    out.append("</table>")
    return HTMLResponse("".join(out))


@app.get("/admin/clicks", response_class=HTMLResponse)
async def admin_clicks(request: Request, token: Optional[str] = None,
                       days: Optional[int] = None):
    """Internal dashboard of outbound-booking clicks. Gated by ?token=<ADMIN_TOKEN>
    matching the ADMIN_TOKEN env var. Returns 404 when the env var is unset (so
    the route is invisible until you opt in) or when the token doesn't match."""
    from .models import Click
    gate = _admin_gate(request, token)
    if gate is not None:
        return gate
    from collections import Counter
    from datetime import timedelta
    with db_session() as s:
        clicks = s.exec(select(Click).order_by(Click.clicked_at.desc())).all()
        events = {e.id: e for e in s.exec(select(Event)).all()}
    total = len(clicks)
    by_source = Counter(); by_circuit = Counter(); by_event: Counter = Counter()
    now = datetime.utcnow()
    last7 = sum(1 for c in clicks if c.clicked_at >= now - timedelta(days=7))
    last30 = sum(1 for c in clicks if c.clicked_at >= now - timedelta(days=30))
    for c in clicks:
        e = events.get(c.event_id)
        if not e: continue
        by_source[e.source] += 1
        by_circuit[e.circuit] += 1
        by_event[(e.id, e.event_date.isoformat(), e.circuit, e.organiser)] += 1
    # Daily counts for the last 30 days
    daily: dict[str, int] = {}
    for c in clicks:
        if c.clicked_at >= now - timedelta(days=30):
            daily[c.clicked_at.strftime("%Y-%m-%d")] = daily.get(c.clicked_at.strftime("%Y-%m-%d"), 0) + 1
    daily_sorted = sorted(daily.items())
    recent = []
    for c in clicks[:50]:
        e = events.get(c.event_id)
        recent.append({
            "at": c.clicked_at.strftime("%Y-%m-%d %H:%M"),
            "source": e.source if e else "?",
            "organiser": e.organiser if e else "?",
            "circuit": e.circuit if e else "?",
            "event_date": e.event_date.isoformat() if e else "?",
            "referrer": (c.referrer or "")[:60],
        })
    return templates.TemplateResponse(request, "admin_clicks.html", {
        "total": total, "last7": last7, "last30": last30,
        "by_source": by_source.most_common(20),
        "by_circuit": by_circuit.most_common(20),
        "by_event": [(t[1], t[2], t[3], n) for t, n in by_event.most_common(20)],
        "daily": daily_sorted,
        "recent": recent,
        "now_year": date.today().year,
        "token": token,
    })


@app.get("/api/meta")
async def api_meta():
    """Public one-line summary of the site. Small and cheap on purpose: our
    sibling site polls it to show a live trackday count in its cross-promo."""
    meta = _global_meta()
    return {
        "site": "TrackdayFinder",
        "url": CANONICAL_HOST,
        "events_upcoming": meta["count"],
        "last_refresh": meta["last_run"],
    }


@app.get("/api/events")
async def api_events():
    with db_session() as s:
        rows = s.exec(select(Event).where(Event.event_date >= date.today()).order_by(Event.event_date)).all()
        return [r.model_dump() for r in rows]


def main():
    import uvicorn
    uvicorn.run("app.main:app", host="127.0.0.1", port=8766, reload=False)


if __name__ == "__main__":
    main()
