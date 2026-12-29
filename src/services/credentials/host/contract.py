"""The credentials service's shared part (SVC-89): its ops, each with its arguments, by which whoever is built on the service asks it. What each does and
who may ask it is daemon.py's, beside this file; what every service has besides is the service interface's (SVC-15, SVC-35, SVC-36)."""
from __future__ import annotations

# Each op's arguments: name → its JSON type, or (type, False) where it may be left out.
OPS = {
    "jobs": {"running": ("array", False)},
    "job": {"id": "string", "out": ("string", False), "err": ("string", False), "exit": ("integer", False), "error": ("object", False), "last": ("boolean", False)},
    "mint": {"run": "string"},
    "put": {"name": "string", "data": "string"},
    "remove": {"name": "string"},
    "token": {"type": "string", "which": ("string", False), "project": ("string", False)},
    "has_token": {"type": "string"},
    "settings": {"read": ("string", False), "save": ("string", False), "value": ("object", False), "remove": ("string", False), "file": ("array", False), "data": ("string", False)},
    "google": {"provider": ("string", False), "new_key": ("boolean", False), "check": ("string", False), "go_over": ("string", False)},
    "entered": {},
    "authentication": {"name": "string", "mint": ("boolean", False)},
    "changes": {"names": "array"},
}


def declared(op: str) -> dict:
    """An op's arguments as the service interface declares them (Service.op)."""
    return OPS[op]
