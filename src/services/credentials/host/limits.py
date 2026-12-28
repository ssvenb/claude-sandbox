"""Layer 3, the credentials service: what a credential and a timed credential's declaration may be
(CRED-04, CRED-07), which its daemon checks, and its callers before they ask."""
from __future__ import annotations

import re

NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}")  # CRED-04: 1 to 64 of these, not starting with . or -
DATA_MAX = 64 * 1024  # bytes of a credential's data, at most (CRED-04)
INTERVAL, TIMEOUT = (60, 86400), (1, 120)  # a timed credential's, whole seconds (CRED-07)
DEFAULT_TIMEOUT = 30


def whole(value, low: int, high: int) -> bool:
    """Whether `value` is a whole number from low to high (60 or 60.0; not True, not 60.5, not "60")."""
    return not isinstance(value, bool) and isinstance(value, (int, float)) and float(value).is_integer() and low <= value <= high


def name_ok(name) -> bool:
    return isinstance(name, str) and name.isascii() and NAME.fullmatch(name) is not None


def wrong_declaration(name, interval, timeout) -> str | None:
    """What is wrong with a timed credential's declaration (CRED-07), None where nothing is."""
    if not name_ok(name):
        return f"timed credential {name!r}: its name is 1 to 64 letters, digits, '_', '.' and '-', not starting with '.' or '-'"
    for what, value, (low, high) in (("interval", interval, INTERVAL), ("timeout", timeout, TIMEOUT)):
        if not whole(value, low, high):
            return f"timed credential '{name}': its {what} is {value!r}, not a whole number of seconds from {low} to {high}"
    return None
