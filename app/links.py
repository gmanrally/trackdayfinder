"""Signed, expiring links for everything an emailed link can open.

Why (security review 2026-12-13, A3): `User.token` is permanent and it had
leaked into analytics and the server log, where it opened the subscriber's
manage page (their email address), their Spaces sign-in and their 2FA
settings. From now on the permanent token ONLY unsubscribes - which shows
nothing and must keep working from every email ever sent (PECR). Everything
that shows the address or controls the account uses a link signed with
TDF_SECRET that expires:

    manage    7 days   alert emails' "manage your watches"
    confirm   7 days   the sign-up confirmation email
    security  1 day    reached from a manage page or the signed-in board
    session   1 day    the Spaces sign-in email
    2fa       15 min   carries "who" through the authenticator challenge
    listing   until 7 days after the event (seller's manage link)
    buyer     90 days  the Spaces cookie (a signed value, never the token)
    admin     12 hours the admin cookie, bound to the current ADMIN_TOKEN

Format: ``<purpose>.<id>.<expires>.<sig>``; sig = first 32 hex of
HMAC-SHA256(TDF_SECRET, "tdf-link-v1|purpose|id|expires").
"""
from __future__ import annotations

import hashlib
import hmac
import time
from typing import Iterable, Optional

from .twofa import _SECRET

CANONICAL_HOST = "https://trackdayfinder.co.uk"

TTL = {
    "manage": 7 * 86400,
    "confirm": 7 * 86400,
    "security": 86400,
    "session": 86400,
    "2fa": 900,
    "buyer": 90 * 86400,
    "admin": 12 * 3600,
}


def _sig(purpose: str, ident: int, expires: int) -> str:
    msg = f"tdf-link-v1|{purpose}|{ident}|{expires}".encode()
    return hmac.new(_SECRET.encode(), msg, hashlib.sha256).hexdigest()[:32]


def sign(purpose: str, ident: int, *, ttl: Optional[int] = None,
         expires: Optional[int] = None) -> str:
    if expires is None:
        expires = int(time.time()) + (ttl if ttl is not None else TTL[purpose])
    return f"{purpose}.{int(ident)}.{int(expires)}.{_sig(purpose, int(ident), int(expires))}"


def verify(value: str, purposes: Iterable[str]) -> Optional[int]:
    """The id inside a valid, unexpired value of one of `purposes`, else None."""
    parts = (value or "").split(".")
    if len(parts) != 4:
        return None
    purpose, ident, expires, sig = parts
    if purpose not in purposes or not ident.isdigit() or not expires.isdigit():
        return None
    if int(expires) < time.time():
        return None
    if not hmac.compare_digest(_sig(purpose, int(ident), int(expires)), sig):
        return None
    return int(ident)


def looks_signed(value: str) -> bool:
    """A value in the signed shape (so not a legacy permanent token, which
    never contains a dot: token_urlsafe uses A-Z a-z 0-9 - _)."""
    return (value or "").count(".") == 3


# ---- paths (relative) and absolute URLs for emails -------------------------

def manage_path(user_id: int, ttl: Optional[int] = None) -> str:
    return f"/alerts/manage/{sign('manage', user_id, ttl=ttl)}"


def confirm_path(user_id: int) -> str:
    return f"/alerts/confirm/{sign('confirm', user_id)}"


def security_path(user_id: int) -> str:
    return f"/account/security/{sign('security', user_id)}"


def session_path(user_id: int) -> str:
    return f"/spaces/session/{sign('session', user_id)}"


def listing_path(listing) -> str:
    """Seller's manage link: valid until 7 days after the event."""
    from datetime import datetime, time as dtime, timezone
    end = datetime.combine(listing.event_date, dtime(23, 59), tzinfo=timezone.utc)
    expires = max(int(end.timestamp()) + 7 * 86400, int(time.time()) + 86400)
    return f"/spaces/manage/{sign('listing', listing.id, expires=expires)}"


def twofa_path(user_id: int, next_path: str) -> str:
    from urllib.parse import quote
    return f"/2fa?t={sign('2fa', user_id)}&next={quote(next_path, safe='/')}"


def absolute(path: str) -> str:
    return f"{CANONICAL_HOST}{path}"


# ---- admin cookie ----------------------------------------------------------

def _admin_ident(admin_token: str) -> int:
    """Binds the admin cookie to the current ADMIN_TOKEN: rotating the token
    signs every admin out."""
    return int(hashlib.sha256(admin_token.encode()).hexdigest()[:12], 16)


def admin_cookie(admin_token: str) -> str:
    return sign("admin", _admin_ident(admin_token))


def admin_cookie_ok(value: str, admin_token: str) -> bool:
    return bool(admin_token) and verify(value, ("admin",)) == _admin_ident(admin_token)
