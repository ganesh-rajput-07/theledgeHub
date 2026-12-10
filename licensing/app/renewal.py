"""Renewal keys: what you give a firm after recording its payment, e.g. KH-7Q4MX-9XPA2-RTLH8-WD3KE.

20 random characters from Crockford's base32 alphabet (no I, L, O or U), i.e. 100 random bits: far beyond
guessing, so a plain SHA-256 is enough to store them. Typing is forgiving: case, spaces, dashes and the usual
look-alikes (O for 0, I or L for 1) don't matter.
"""

import hashlib
import re
import secrets

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
LENGTH = 20
PREFIX = "KH"
_LOOK_ALIKES = str.maketrans({"O": "0", "I": "1", "L": "1"})


def new_key() -> str:
    raw = "".join(secrets.choice(ALPHABET) for _ in range(LENGTH))
    return format_key(raw)


def format_key(raw: str) -> str:
    return PREFIX + "-" + "-".join(raw[i : i + 5] for i in range(0, LENGTH, 5))


def normalize(text: str) -> str | None:
    """The 20 key characters, or None if `text` can't be a key."""
    compact = re.sub(r"[\s\-_.]", "", str(text).upper())
    if len(compact) == LENGTH + len(PREFIX) and compact.startswith(PREFIX):
        compact = compact[len(PREFIX) :]
    compact = compact.translate(_LOOK_ALIKES)
    if len(compact) != LENGTH or any(ch not in ALPHABET for ch in compact):
        return None
    return compact


def digest(raw: str) -> str:
    return hashlib.sha256(f"kh-renewal:{raw}".encode()).hexdigest()


def hint(raw: str) -> str:
    return raw[-4:]
