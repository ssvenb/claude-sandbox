"""The plugin data service's shared part (SVC-89): its ops, each with its arguments, by which whoever is built on the service asks it. What each does and
who may ask it is daemon.py's, beside this file; what every service has besides is the service interface's (SVC-15, SVC-35, SVC-36)."""
from __future__ import annotations

# Each op's arguments: name → its JSON type, or (type, False) where it may be left out.
OPS = {
    "put": {"scope": "string", "key": "string", "run": ("string", False), "data": "string"},
    "get": {"scope": "string", "key": "string", "run": ("string", False)},
    "list": {"scope": "string", "prefix": ("string", False), "run": ("string", False)},
    "remove": {"scope": "string", "key": "string", "run": ("string", False)},
    "append": {"scope": "string", "key": "string", "run": ("string", False), "line": "string"},
    "runs": {},
}


def declared(op: str) -> dict:
    """An op's arguments as the service interface declares them (Service.op)."""
    return OPS[op]
