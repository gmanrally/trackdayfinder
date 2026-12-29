"""Run scrapers and upsert results into the DB."""
from __future__ import annotations
import asyncio
import os
from datetime import datetime, timedelta, date as _date
from sqlmodel import select, delete as sql_delete
from .models import Event, ScrapeRun, EventSnapshot, init_db, session
from .normalise import canonical_circuit, parse_price, parse_noise, make_dedup_key, to_gbp
from .scrapers import SCRAPERS
from .circuit_noise import CIRCUIT_STATIC_NOISE_DB

# Stale-event guardrails. After a successful per-source scrape we delete
# upcoming events from that source whose last_seen is older than this many
# days; it runs after any successful scrape, however few events that scrape
# found, because fourteen days of absence is itself the protection against a
# transient problem. MIN_EVENTS_TO_PRUNE guards only the immediate delta-prune,
# where a partial scrape really could wipe live listings in one pass.
STALE_PRUNE_DAYS = 14
MIN_EVENTS_TO_PRUNE = 3


# Scrape-run history. Nothing reads a run older than a day or two —
# /admin/health shows the latest per source and the zero-events watchdog looks
# at the last three — but the table was never trimmed, so it had grown to
# 19,456 rows since May at 562 runs a day. That is the table _global_meta was
# hydrating in full to print one timestamp, which is how a latent query bug
# became a 900ms tax on every page. Keeping it small keeps that class of
# mistake cheap.
RUN_RETENTION_DAYS = int(os.environ.get("RUN_RETENTION_DAYS", "30"))
RUN_KEEP_PER_SOURCE = 5


def prune_scrape_runs() -> int:
    """Drop scrape-run history past the retention window, but always keep the
    most recent few runs for each source however old they are — a source that
    has gone quiet must still have enough history for the watchdog to judge
    it, rather than looking brand new for ever."""
    cutoff = datetime.utcnow() - timedelta(days=RUN_RETENTION_DAYS)
    with session() as s:
        keep: set[int] = set()
        # exec() on a single-column select yields bare scalars, not 1-tuples,
        # so unpacking them as rows shreds each string into its characters.
        sources = [r if isinstance(r, str) else r[0]
                   for r in s.exec(select(ScrapeRun.source).distinct()).all()]
        for src in sources:
            recent = s.exec(select(ScrapeRun.id)
                            .where(ScrapeRun.source == src)
                            .order_by(ScrapeRun.started_at.desc())
                            .limit(RUN_KEEP_PER_SOURCE)).all()
            keep.update(r if isinstance(r, int) else r[0] for r in recent)
        stmt = sql_delete(ScrapeRun).where(ScrapeRun.started_at < cutoff)
        if keep:
            stmt = stmt.where(ScrapeRun.id.notin_(keep))
        n = s.exec(stmt).rowcount or 0
        s.commit()
    return n


def _prune_stale(source: str) -> int:
    """Delete upcoming events from `source` whose last_seen is older than
    STALE_PRUNE_DAYS. Returns number deleted. Safe to call repeatedly."""
    cutoff = datetime.utcnow() - timedelta(days=STALE_PRUNE_DAYS)
    today = _date.today()
    with session() as s:
        stmt = sql_delete(Event).where(
            Event.source == source,
            Event.event_date >= today,
            Event.last_seen.is_not(None),
            Event.last_seen < cutoff,
        )
        result = s.exec(stmt)
        n = result.rowcount or 0
        s.commit()
    return n


def _delta_prune(source: str, run_start: datetime) -> int:
    """Delete upcoming events from `source` that weren't touched in the
    current scrape run. This is the right behaviour for aggregator sources
    where the live listing is the source of truth — anything the scraper
    didn't re-emit this run has been removed upstream and should drop from
    our display. `run_start` is captured before the per-row upsert loop so
    every row touched this run has last_seen >= run_start."""
    today = _date.today()
    with session() as s:
        stmt = sql_delete(Event).where(
            Event.source == source,
            Event.event_date >= today,
            Event.last_seen.is_not(None),
            Event.last_seen < run_start,
        )
        result = s.exec(stmt)
        n = result.rowcount or 0
        s.commit()
    return n


# Sources that only fill gaps: a row of theirs stands until a direct source
# lists the same day, then gives way to it.
GAP_FILLER_SOURCES = {"europa"}
# Circuits the europa scraper filed under another circuit's name. Its alias
# table sent "Tazio Nuvolari" (Cervesina) to Vairano as a placeholder, so a
# held row for a Cervesina day reads "Autodromo di Vairano".
_GAP_FILLER_CIRCUIT = {"Autodromo di Vairano": "Circuito Tazio Nuvolari"}
_ORG_STOP = {"circuit", "circuits", "de", "du", "la", "le", "les", "des", "di", "et", "the",
             "of", "and", "trackday", "trackdays", "track", "events", "event", "day", "days",
             "club", "racing", "motorsport", "autodromo", "arena", "team"}


def _org_flat(name: str | None) -> str:
    return "".join(ch for ch in (name or "").lower() if ch.isalnum())


def _same_organiser(a: str | None, b: str | None) -> bool:
    """The europa scraper's own organiser test, so a row it would have
    skipped as covered is the row that gives way here: equal or contained
    once flattened ('DFTrackdays' / 'DF Trackdays'), or sharing a
    meaningful word."""
    fa, fb = _org_flat(a), _org_flat(b)
    if not fa or not fb:
        return False
    if fa == fb or (len(fa) >= 5 and len(fb) >= 5 and (fa in fb or fb in fa)):
        return True
    ta = {w for w in "".join(c if c.isalnum() else " " for c in (a or "").lower()).split()
          if len(w) >= 4 and w not in _ORG_STOP}
    tb = {w for w in "".join(c if c.isalnum() else " " for c in (b or "").lower()).split()
          if len(w) >= 4 and w not in _ORG_STOP}
    return bool(ta & tb)


# An event listed once but running longer than this is taken for a misread
# date range, and only its first day counts.
MAX_MULTI_DAY_SPAN = 6


def _yield_gap_fillers(source: str, multi_day: dict[int, _date] | None = None) -> int:
    """Remove gap-filler rows that `source` now lists itself: same date, same
    circuit, same organiser. Returns the number removed.

    `multi_day` maps an event id of this run to its last day, for events the
    source lists once on their first day. Europa listed every day of those,
    so its row for the second day gives way to the same event.

    The europa scraper does this from its own side on every run, by not
    re-emitting a day some other source already has. Since 19 December 2026
    Europa has refused our scraper, so it cannot run, and each day a new
    direct source picked up would have shown twice for as long as the held
    Europa row lasted. A watch on the old row moves to the row that replaces
    it."""
    if source in GAP_FILLER_SOURCES:
        return 0
    from .models import Watch
    today = _date.today()
    removed = 0
    with session() as s:
        direct = s.exec(select(Event).where(Event.source == source,
                                            Event.event_date >= today)).all()
        if not direct:
            return 0
        by_day: dict[tuple, list[Event]] = {}
        for e in direct:
            by_day.setdefault((e.event_date, e.circuit), []).append(e)
            last = (multi_day or {}).get(e.id)
            if last and 0 < (last - e.event_date).days <= MAX_MULTI_DAY_SPAN:
                for extra in range(1, (last - e.event_date).days + 1):
                    by_day.setdefault((e.event_date + timedelta(days=extra), e.circuit),
                                      []).append(e)
        held = s.exec(select(Event).where(Event.source.in_(GAP_FILLER_SOURCES),
                                          Event.event_date >= today)).all()
        for g in held:
            circuit = _GAP_FILLER_CIRCUIT.get(g.circuit, g.circuit)
            match = next((d for d in by_day.get((g.event_date, g.circuit), [])
                          + (by_day.get((g.event_date, circuit), []) if circuit != g.circuit else [])
                          if _same_organiser(g.organiser, d.organiser)), None)
            if match is None:
                continue
            for w in s.exec(select(Watch).where(Watch.kind == "event",
                                                Watch.value == str(g.id))).all():
                w.value = str(match.id)
                s.add(w)
            s.delete(g)
            removed += 1
        s.commit()
    return removed


def _infer_session(session: str | None, title: str | None, notes: str | None) -> str | None:
    """If the scraper said 'day' (or nothing) but the title/notes suggest
    a partial-day session, refine it. Trust an explicit non-'day' value."""
    if session and session not in ("day", "", None):
        return session
    blob = " ".join(filter(None, [title, notes])).lower()
    if not blob:
        return session
    if "evening" in blob or "twilight" in blob:
        return "evening"
    if "am only" in blob or "morning" in blob or "am session" in blob:
        return "am"
    if "pm only" in blob or "afternoon" in blob or "pm session" in blob:
        return "pm"
    if "half day" in blob or "half-day" in blob or "am+pm" in blob or "am/pm" in blob:
        return "am_pm"
    return session or "day"


async def run_one(slug: str) -> tuple[int, str | None]:
    init_db()
    module = SCRAPERS[slug]
    run = ScrapeRun(source=slug)
    n = 0
    err: str | None = None
    try:
        # Capture run_start BEFORE the upsert loop so every row touched
        # this run gets last_seen >= run_start. Anything in the DB from
        # this source with last_seen < run_start is what the source no
        # longer lists and gets delta-pruned at the end. We track every
        # distinct event_source we emit rows for so virtual sources (e.g.
        # nurburgring_tf split out from rsr_nurburg) get pruned too.
        run_start = datetime.utcnow()
        emitted_sources: set[str] = set()
        multi_day: dict[int, _date] = {}
        raws = await module.fetch()
        with session() as s:
            for raw in raws:
                # No legitimate trackday runs on Christmas Day. Aggregator
                # sources (notably trackdays.events) sometimes carry
                # speculative or test rows that land on 25 Dec — block them.
                if raw.event_date.month == 12 and raw.event_date.day == 25:
                    continue
                circuit = canonical_circuit(raw.circuit_raw)
                # Honour raw.source if a scraper splits its output into multiple
                # logical sources (e.g. RSR pulls out Touristenfahrten as "nurburgring_tf").
                event_source = raw.source or slug
                emitted_sources.add(event_source)
                key = make_dedup_key(event_source, circuit, raw.event_date, raw.organiser,
                                     external_id=raw.external_id, session=raw.session)
                existing = s.exec(select(Event).where(Event.dedup_key == key)).first()
                # Snapshot the previous state BEFORE we overwrite it, so we can
                # detect price/availability changes and store history.
                prev = None
                if existing:
                    prev = (existing.price_gbp, existing.spaces_left, existing.sold_out)
                ev = existing or Event(dedup_key=key, source=event_source, organiser=raw.organiser,
                                       circuit=circuit, circuit_raw=raw.circuit_raw,
                                       event_date=raw.event_date, booking_url=raw.booking_url)
                ev.source = event_source
                ev.circuit = circuit
                ev.circuit_raw = raw.circuit_raw
                ev.event_date = raw.event_date
                ev.booking_url = raw.booking_url
                ev.title = raw.title
                ev.vehicle_type = raw.vehicle_type or "car"
                ev.group_level = raw.group_level
                native_price = parse_price(raw.price_text or "")
                ev.price_native = native_price
                ev.currency = (raw.currency or "GBP").upper()
                ev.price_gbp = to_gbp(native_price, ev.currency)
                ev.noise_limit_db = (parse_noise(raw.noise_text or "")
                                     or CIRCUIT_STATIC_NOISE_DB.get(circuit))
                ev.sold_out = raw.sold_out
                ev.spaces_left = raw.spaces_left
                ev.stock_status = raw.stock_status
                ev.notes = raw.notes
                # Infer partial-day session from title text when the scraper
                # only said "day" (or didn't say). Lots of MSV / NoLimits /
                # nurburgring_tf events are evenings/twilights/AM-only and
                # were being lumped in with full-day events.
                ev.session = _infer_session(raw.session, raw.title, raw.notes)
                ev.is_package = raw.is_package
                ev.region = raw.region or "UK"
                ev.last_seen = datetime.utcnow()
                s.add(ev)
                s.flush()  # ensure ev.id available for snapshot
                if raw.end_date and raw.end_date > raw.event_date:
                    multi_day[ev.id] = raw.end_date
                # Capture snapshot only when something changed (or first sight).
                curr = (ev.price_gbp, ev.spaces_left, ev.sold_out)
                if prev != curr:
                    s.add(EventSnapshot(
                        event_id=ev.id,
                        price_gbp=ev.price_gbp,
                        spaces_left=ev.spaces_left,
                        sold_out=ev.sold_out,
                    ))
                n += 1
            s.commit()
        run.ok = True
        # Delta-prune: anything we didn't re-emit this run (last_seen older
        # than this run's start time) has been removed from the source and
        # should drop from our display. Guarded by MIN_EVENTS_TO_PRUNE so a
        # partial scrape doesn't wipe legit rows. Walks every distinct
        # source we emitted to handle virtual sources (rsr_nurburg →
        # nurburgring_tf). Also keep _prune_stale as a 14-day backstop.
        if n >= MIN_EVENTS_TO_PRUNE:
            for ev_src in (emitted_sources or {slug}):
                _delta_prune(ev_src, run_start)
        # The 14-day backstop runs whatever the count. It used to sit behind
        # the same guard, which quietly meant a source could never drop a
        # stale row at all: the count gate exists so a partial scrape cannot
        # wipe live listings, but fourteen days of absence is itself that
        # protection, and the gate turned "small source" into "exempt for
        # ever". Eight sources were in that state — the ones that legitimately
        # list one or two days, plus any that had run out. Open Pitlane kept
        # advertising a 5 November trackday the organiser deleted on 27
        # September, and would have done so until the date passed, because
        # their calendar is empty and an empty scrape can never reach a gate
        # that wants three events.
        for ev_src in (emitted_sources or {slug}):
            _prune_stale(ev_src)
        # A day this source lists itself no longer needs its gap-filler copy.
        for ev_src in emitted_sources:
            _yield_gap_fillers(ev_src, multi_day)
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
        run.error = err
    finally:
        run.n_events = n
        run.finished_at = datetime.utcnow()
        with session() as s:
            s.add(run)
            s.commit()
    # After the run is recorded: previous run in history is the true
    # predecessor, so the zero-events edge detection sees the right pair.
    try:
        _check_source_health(slug, n, err)
    except Exception:
        pass
    return n, err


# Virtual sources are emitted by a parent scraper via raw.source overrides —
# map them back so a watched virtual source re-runs the right module.
VIRTUAL_SOURCE_PARENT = {
    "nurburgring_tf": "rsr_nurburg",
    "destination_nurburgring": "rsr_nurburg",
}

ADMIN_ALERT_EMAIL = os.environ.get("TDF_ADMIN_EMAIL", "youmissedone@trackdayfinder.co.uk")


def _check_source_health(slug: str, n: int, err: str | None) -> bool:
    """Zero-events watchdog. A scrape that 'succeeds' with nothing to parse,
    while the DB still holds upcoming events for the source, almost always
    means a site redesign broke the parser — the No Limits incident ran a
    month like that, silently serving stale rows with dead booking links.

    Alerts once, on the transition from a working run to an empty one (the
    previous completed run had events); /admin/health shows the persistent
    state. Returns True when an alert email was sent."""
    if n > 0 or err is not None:
        return False
    today = _date.today()
    slugs = [slug] + [v for v, p in VIRTUAL_SOURCE_PARENT.items() if p == slug]
    with session() as s:
        upcoming = s.exec(select(Event).where(
            Event.source.in_(slugs), Event.event_date >= today).limit(1)).first()
        if upcoming is None:
            return False
        # runs[0] is the run we are in, which we already know returned 0.
        # Alert on the SECOND consecutive empty run, not the first: watched
        # sources are scraped hourly and a single empty parse is usually the
        # site being slow or mid-deploy rather than broken. Castle Combe
        # returned 0 once, sent an email, and was back to its usual 4 an hour
        # later. The failure this watchdog exists for — a redesign that
        # quietly breaks a parser — does not fix itself in an hour, so the
        # only cost is an hour's delay on a real one.
        #
        # So the shape that alerts is: a working run, then empty, then empty.
        # Requiring the run before last to have found events is also what
        # keeps this to one email per outage rather than one per hour.
        runs = s.exec(select(ScrapeRun).where(ScrapeRun.source == slug)
                      .order_by(ScrapeRun.started_at.desc()).limit(3)).all()
        prev = runs[1] if len(runs) > 1 else None
        before = runs[2] if len(runs) > 2 else None
        if prev is None or (prev.n_events or 0) != 0:
            return False   # not yet two empty runs in a row
        if before is None or (before.n_events or 0) == 0:
            return False   # already alerted on this outage, or no history
        n_upcoming = len(s.exec(select(Event).where(
            Event.source.in_(slugs), Event.event_date >= today)).all())
    try:
        from .alerts import send_mail
        send_mail(
            ADMIN_ALERT_EMAIL,
            f"[TrackdayFinder] scraper '{slug}' returned 0 events",
            f"""
            <p><strong>{slug}</strong> just scraped 0 events, but the database
            still holds {n_upcoming} upcoming events for it — from here they go
            stale and their booking links may be dead.</p>
            <p>The last run that found anything ({before.started_at:%Y-%m-%d %H:%M})
            returned {before.n_events} events, and the two runs since have
            found none.</p>
            <p>Usually that is a site restructure that broke the parser — but
            check the organiser's calendar before assuming it, because a
            source that has simply run out of dates looks identical from
            here, and the fix then is nothing at all.</p>
            <p>Ongoing state: /admin/health</p>
            """,
        )
        return True
    except Exception:
        return False


async def refresh_watched() -> dict[str, tuple[int, str | None]]:
    """Targeted refresh for alerts: re-scrape only the sources that have an
    upcoming event some confirmed user watches, then send urgent-only
    digests (availability + price — "new event" alerts stay on the daily
    digest). No-op when nobody watches anything, so scheduling this hourly
    costs nothing until the alert list has users."""
    from .alerts import watched_sources, run_digests
    slugs = {VIRTUAL_SOURCE_PARENT.get(s, s) for s in watched_sources()}
    results: dict[str, tuple[int, str | None]] = {}
    for slug in sorted(slugs):
        if slug in SCRAPERS:
            results[slug] = await run_one(slug)
    if results:
        run_digests(kinds={"price_drop", "reopened", "low_stock"})
    return results


async def run_all() -> dict[str, tuple[int, str | None]]:
    init_db()
    results: dict[str, tuple[int, str | None]] = {}
    for slug in SCRAPERS:
        results[slug] = await run_one(slug)
    return results


def run_all_sync() -> dict[str, tuple[int, str | None]]:
    return asyncio.run(run_all())
