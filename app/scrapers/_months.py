"""Month names for the continental sources: French, Dutch, German, Italian,
English, written in full or cut short ("Fév", "MRT", "Sept.").

One place, because every circuit site spells its dates in its own language
and each scraper growing its own table is how "août" ends up missing from
one of them.
"""
from __future__ import annotations
import re
import unicodedata
from datetime import date
from typing import Optional

_NAMES = {
    1: ("january", "janvier", "januari", "januar", "gennaio", "jan", "janv", "gen"),
    2: ("february", "fevrier", "februari", "februar", "febbraio", "feb", "fev", "fevr"),
    3: ("march", "mars", "maart", "marz", "maerz", "marzo", "mar", "mrt"),
    4: ("april", "avril", "aprile", "apr", "avr"),
    5: ("may", "mai", "mei", "maggio", "mag"),
    6: ("june", "juin", "juni", "giugno", "jun", "giu"),
    7: ("july", "juillet", "juli", "luglio", "jul", "juil", "lug"),
    8: ("august", "aout", "augustus", "agosto", "aug", "ago"),
    9: ("september", "septembre", "settembre", "sep", "sept", "set"),
    10: ("october", "octobre", "oktober", "ottobre", "oct", "okt", "ott"),
    11: ("november", "novembre", "nov"),
    12: ("december", "decembre", "dezember", "dicembre", "dec", "dez", "dic"),
}
_LOOKUP = {name: num for num, names in _NAMES.items() for name in names}


def _plain(word: str) -> str:
    """'Février' / 'AOÛT.' -> 'fevrier' / 'aout'."""
    s = unicodedata.normalize("NFKD", word or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^a-z]", "", s.lower())


def month_number(word: str) -> Optional[int]:
    return _LOOKUP.get(_plain(word))


def make_date(day, month_word: str, year) -> Optional[date]:
    """date(…) from loose parts, or None when any part does not make sense."""
    m = month_number(month_word)
    if not m:
        return None
    try:
        return date(int(year), m, int(day))
    except (TypeError, ValueError):
        return None


# "Samedi 13 Février 2027", "9 JUNE 2027", "6 maart 2027"
DAY_MONTH_YEAR_RE = re.compile(r"(\d{1,2})(?:er|e|\.)?\s+([^\W\d_]{3,10})\.?\s+(20\d\d)")


def find_date(text: str) -> Optional[date]:
    m = DAY_MONTH_YEAR_RE.search(text or "")
    return make_date(m.group(1), m.group(2), m.group(3)) if m else None
