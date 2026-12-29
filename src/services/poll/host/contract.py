"""The polling service's shared part (SVC-89): its ops, each with its arguments, by which whoever is built on the service asks it. What each does and
who may ask it is daemon.py's, beside this file; what every service has besides is the service interface's (SVC-15, SVC-35, SVC-36)."""
from __future__ import annotations

# Each op's arguments: name → its JSON type, or (type, False) where it may be left out.
OPS = {
    "jobs": {"running": ("array", False)},
    "job": {"id": "string", "out": ("string", False), "err": ("string", False), "exit": ("integer", False), "error": ("object", False), "last": ("boolean", False)},
    "get": {"project": "string"},
    "subscribe": {"project": "string"},
    "want": {"project": "string", "plugin": ("string", False), "source": ("string", False), "seconds": ("number", False)},
    "refresh": {"project": "string", "plugin": ("string", False), "source": ("string", False)},
    "action": {"project": "string", "plugin": "string", "name": "string", "arg": ("string", False)},
    "status": {"project": "string", "run_id": "string", "session": "string", "url": "string", "status": ("string", False), "before": ("string", False)},
    "suggest": {"plugin": "string", "group": "string", "value": "string"},
}

# The note of a view that is answered before it was composed anew, by which whoever reads one knows it for that (POLL-17).
STILL_COMPOSING = "Still being composed: this is the view as it was."


def declared(op: str) -> dict:
    """An op's arguments as the service interface declares them (Service.op)."""
    return OPS[op]
