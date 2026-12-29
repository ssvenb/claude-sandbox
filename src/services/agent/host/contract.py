"""The agent service's shared part (SVC-89): its ops, each with its arguments, by which whoever is built on the service asks it. What each does and
who may ask it is daemon.py's, beside this file; what every service has besides is the service interface's (SVC-15, SVC-35, SVC-36)."""
from __future__ import annotations

# Each op's arguments: name → its JSON type, or (type, False) where it may be left out.
OPS = {
    "jobs": {"running": ("array", False)},
    "job": {"id": "string", "out": ("string", False), "err": ("string", False), "exit": ("integer", False), "error": ("object", False), "last": ("boolean", False)},
    "agent_auth_provide": {},
    "agent_auth_provided": {},
    "agent_home_handed": {"entries": "array"},
    "agent_home_spec": {},
    "agent_home": {},
    "agent_home_put": {"path": "string", "data": "string"},
    "agent_home_remove": {"path": "string"},
    "agent_home_prune": {"keep": "array"},
    "agent_login": {},
    "login_lock": {},
    "agent_login_put": {"login": "string"},
    "login_changes": {"names": "array"},
    "signed_in": {"agent": "string"},
    "sign_in": {"agent": "string"},
    "sign_in_code": {"agent": "string", "code": "string"},
    "suggest": {"agent": "string"},
    "models": {"agent": "string", "group": "string"},
}


def declared(op: str) -> dict:
    """An op's arguments as the service interface declares them (Service.op)."""
    return OPS[op]
