"""Signed, expiring links (security review 2026-12-13, A3/A11).

Runs against a throwaway database with mail captured, never sent:
    .venv/Scripts/python -m pytest tests/test_signed_links.py -q
or  .venv/Scripts/python tests/test_signed_links.py
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="tdf-links-test-")
os.environ.update({
    "TRACKDAYFINDER_DATA": _TMP,
    "ALERTS_ENABLED": "1",
    "MARKETPLACE_ENABLED": "1",
    "ADMIN_TOKEN": "zztest-admin-token-0123456789abcdef",
    "TDF_SECRET": "zztest-secret-for-signing-links-only",
    "EMAIL_MODE": "log",
    "UMAMI_SRC": "https://analytics.example.invalid/script.js",
    "UMAMI_WEBSITE_ID": "00000000-0000-0000-0000-000000000000",
    "GA_MEASUREMENT_ID": "G-ZZTEST",
})
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import select  # noqa: E402

from app import alerts, links, main, marketplace  # noqa: E402
from app.models import Event, Listing, User, Watch, init_db, session as db_session  # noqa: E402

init_db()
SENT: list[tuple[str, str, str]] = []


def _capture(to, subject, html_body, text_body=None, **kw):
    SENT.append((to, subject, html_body))


alerts.send_mail = _capture
marketplace.send_mail = _capture

C = TestClient(main.app, base_url="https://testserver")
EMAIL = "zztest-subscriber@example.com"
SELLER = "zztest-seller@example.com"
UMAMI = "analytics.example.invalid/script.js"


def _user(email=EMAIL) -> User:
    with db_session() as s:
        return s.exec(select(User).where(User.email == email)).first()


def _path_in(html: str, prefix: str) -> str:
    m = re.search(r"https://trackdayfinder\.co\.uk(" + re.escape(prefix) + r"[^\"'<\s]+)", html)
    assert m, f"no {prefix} link in mail"
    return m.group(1)


def _fresh_client() -> TestClient:
    return TestClient(main.app, base_url="https://testserver")


# ---------------------------------------------------------------------------

def test_signup_mail_carries_signed_links_only():
    SENT.clear()
    with db_session() as s:
        s.add(Event(dedup_key="zztest-1", source="zztest", organiser="ZZTEST Org",
                    circuit="ZZTEST Circuit", circuit_raw="ZZTEST Circuit",
                    event_date=date.today() + timedelta(days=30),
                    booking_url="https://example.com/book"))
        s.commit()
    r = C.post("/alerts", data={"email": EMAIL, "circuit": "ZZTEST Circuit"})
    assert r.status_code == 200
    u = _user()
    (to, _subj, body), = SENT
    assert to == EMAIL
    assert u.token not in body, "permanent token must not be in the confirmation mail"
    assert "/alerts/confirm/confirm." in body and "/alerts/manage/manage." in body


def test_signed_confirm_shows_account_legacy_confirm_shows_nothing():
    u = _user()
    r = C.get(links.confirm_path(u.id))
    assert r.status_code == 200 and EMAIL in r.text and "/alerts/manage/manage." in r.text
    with db_session() as s:
        x = s.exec(select(User).where(User.id == u.id)).first(); x.confirmed = False; s.commit()
    r = C.get(f"/alerts/confirm/{u.token}")
    assert r.status_code == 200
    assert EMAIL not in r.text and "/alerts/manage/" not in r.text
    assert _user().confirmed is True


def test_manage_needs_signed_link():
    u = _user()
    r = C.get(f"/alerts/manage/{u.token}")
    assert r.status_code == 410 and EMAIL not in r.text and "fresh" in r.text
    r = C.get(links.manage_path(u.id))
    assert r.status_code == 200 and EMAIL in r.text
    assert u.token not in r.text, "manage page must not hand out the permanent token"
    assert "/account/security/security." in r.text
    # expired, forged and wrong-purpose values open nothing
    past = links.sign("manage", u.id, expires=int(time.time()) - 5)
    forged = links.sign("manage", u.id)[:-4] + "0000"
    for bad in (past, forged, links.sign("confirm", u.id), links.sign("manage", u.id + 999)):
        r = C.get(f"/alerts/manage/{bad}")
        assert r.status_code in (404, 410) and EMAIL not in r.text, bad


def test_security_page_needs_signed_security_link():
    u = _user()
    for bad in (u.token, links.sign("manage", u.id)):
        r = C.get(f"/account/security/{bad}")
        assert r.status_code == 410 and EMAIL not in r.text
    tok = links.sign("security", u.id)
    r = C.get(f"/account/security/{tok}")
    assert r.status_code == 200 and EMAIL in r.text
    assert f"/account/security/{tok}/enable" in r.text and u.token not in r.text


def test_spaces_session_and_buyer_cookie():
    u = _user()
    r = C.get(f"/spaces/session/{u.token}", follow_redirects=False)
    assert r.status_code == 410
    cl = _fresh_client()
    r = cl.get(links.session_path(u.id), follow_redirects=False)
    assert r.status_code == 302
    cookie = r.cookies.get("tdf_buyer")
    assert cookie and cookie.startswith("buyer.") and cookie != u.token
    r = cl.get("/spaces")
    assert "Signed in as" in r.text and u.token not in r.text
    # a browser still holding the old permanent token is signed out
    old = _fresh_client(); old.cookies.set("tdf_buyer", u.token)
    assert "Signed in as" not in old.get("/spaces").text


def test_listing_verify_once_and_signed_manage():
    SENT.clear()
    l = marketplace.create_listing(circuit="ZZTEST Circuit", event_date=date.today() + timedelta(days=20),
                                   organiser=None, asking_price_gbp=100, original_price_gbp=150,
                                   transferable="yes", seller_email=SELLER, seller_name="ZZTEST",
                                   note=None, alerts_opt_in=False)
    with db_session() as s:
        l = s.exec(select(Listing).where(Listing.id == l.id)).first()
    r = C.get(f"/spaces/verify/{l.verify_token}")
    assert r.status_code == 200 and "/spaces/manage/" not in r.text
    live = [b for (to, subj, b) in SENT if to == SELLER and "live" in b]
    assert live, "seller gets the live mail"
    manage = _path_in(live[-1], "/spaces/manage/")
    assert l.manage_token not in live[-1]
    n = len(SENT)
    C.get(f"/spaces/verify/{l.verify_token}")
    assert len(SENT) == n, "a second verify click must send nothing"
    assert C.get(f"/spaces/manage/{l.manage_token}").status_code == 410
    r = C.get(manage)
    assert r.status_code == 200 and f'action="{manage}"' in r.text
    r = C.post(manage, data={"status": "sold"})
    assert r.status_code == 200 and "Sold" in r.text


def test_recover_mails_short_lived_manage_link():
    SENT.clear()
    r = C.post("/alerts/recover", data={"email": EMAIL})
    assert r.status_code == 200
    (_to, _s, body), = SENT
    p = _path_in(body, "/alerts/manage/")
    exp = int(p.rsplit("/", 1)[1].split(".")[2])
    assert exp - time.time() < 86400 + 60
    assert _user().token not in body
    SENT.clear()
    C.post("/alerts/recover", data={"email": "zztest-nobody@example.com"})
    assert SENT == []


def test_unsubscribe_permanent_token_still_works():
    u = _user()
    alerts.add_watch(u.id, "circuit", "ZZTEST Circuit")
    r = C.get(f"/alerts/unsubscribe/{u.token}")
    assert r.status_code == 200 and EMAIL not in r.text
    with db_session() as s:
        assert s.exec(select(Watch).where(Watch.user_id == u.id)).all() == []
    alerts.add_watch(u.id, "circuit", "ZZTEST Circuit")
    assert C.get(f"/alerts/unsubscribe/{links.sign('manage', u.id)}").status_code == 200


def test_twofa_carries_short_signed_value_not_token():
    u = _user()
    with db_session() as s:
        x = s.exec(select(User).where(User.id == u.id)).first()
        x.totp_secret = "JBSWY3DPEHPK3PXP"; x.totp_enabled = True; s.commit()
    try:
        r = _fresh_client().get(links.manage_path(u.id), follow_redirects=False)
        assert r.status_code == 302
        loc = r.headers["location"]
        assert loc.startswith("/2fa?t=2fa.") and u.token not in loc
        assert "Two-step" in C.get(loc).text
        r = C.get(f"/2fa?t={u.token}&next=/", follow_redirects=False)
        assert r.status_code == 302, "the permanent token must not open the challenge"
    finally:
        with db_session() as s:
            x = s.exec(select(User).where(User.id == u.id)).first()
            x.totp_secret = None; x.totp_enabled = False; s.commit()


def test_admin_token_becomes_cookie():
    tok = os.environ["ADMIN_TOKEN"]
    cl = _fresh_client()
    assert cl.get("/admin/clicks", follow_redirects=False).status_code == 404
    assert cl.get("/admin/clicks?token=wrong", follow_redirects=False).status_code == 404
    r = cl.get(f"/admin/clicks?token={tok}&days=7", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin/clicks?days=7"
    assert "path=/admin" in r.headers["set-cookie"].lower() and "httponly" in r.headers["set-cookie"].lower()
    assert cl.get("/admin/clicks?days=7").status_code == 200
    assert cl.get("/admin/health").status_code == 200
    saved = main.ADMIN_TOKEN
    main.ADMIN_TOKEN = "zztest-rotated-token-fedcba9876543210"
    try:
        assert cl.get("/admin/health").status_code == 404, "rotating the token signs admins out"
    finally:
        main.ADMIN_TOKEN = saved


def test_private_pages_have_no_analytics_and_no_store():
    u = _user()
    r = C.get(links.manage_path(u.id))
    assert UMAMI not in r.text and "G-ZZTEST" not in r.text
    assert r.headers.get("cache-control") == "no-store"
    assert r.headers.get("referrer-policy") == "no-referrer"
    pub = C.get("/privacy")
    assert UMAMI in pub.text and "G-ZZTEST" in pub.text
    assert pub.headers.get("cache-control") != "no-store"


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn(); print("ok  ", name)
            except Exception as e:  # noqa: BLE001
                fails += 1; print("FAIL", name, repr(e))
    print("failed:", fails)
    sys.exit(1 if fails else 0)
