"""Layer 3, the plugin data service: what an entry may be (DATA-01, DATA-06, DATA-07)."""
from __future__ import annotations

import re

SERVICE = "plugin-data"  # the service's name, and its directory's (SVC-10)
SCOPES = ("run", "plugin")  # DATA-01
KEY = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,199}")  # DATA-06: 1 to 200 of these, not starting with . - or /
ENTRY_MAX = 16 * 1024 * 1024  # bytes an entry holds, at most (DATA-07)


def key_ok(key) -> bool:
    """DATA-06: 1 to 200 letters, digits, '_', '.', '-' and '/', not starting with '.', '-' or '/',
    holding no '..' and no '//'."""
    return (isinstance(key, str) and key.isascii() and KEY.fullmatch(key) is not None
            and ".." not in key and "//" not in key)
