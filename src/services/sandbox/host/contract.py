"""The sandbox service's shared part (CI-55): its ops, each with its arguments, by which whoever is built on the service asks it. What each does and
who may ask it is daemon.py's, beside this file; what every service has besides is the service interface's (SVC-15, SVC-35, SVC-36)."""
from __future__ import annotations

# Each op's arguments: name → its JSON type, or (type, False) where it may be left out.
OPS = {
    "jobs": {"running": ("array", False)},
    "job": {"id": "string", "out": ("string", False), "err": ("string", False), "exit": ("integer", False), "error": ("object", False), "last": ("boolean", False)},
    "start": {"args": ("array", False), "env": ("object", False), "directory": ("string", False), "argv": ("array", False), "ui": ("string", False), "run_id": ("string", False), "key": ("string", False), "meta": ("object", False), "info": ("object", False), "prompt": ("object", False), "title": ("string", False), "size": ("array", False), "effort": ("string", False), "model": ("string", False), "locks": ("object", False)},
    "list": {},
    "get": {"id": "string"},
    "snapshot": {"id": "string"},
    "prompt": {"id": "string", "text": ("string", False), "images": ("array", False), "files": ("array", False), "nonce": ("string", False)},
    "tell": {"id": "string", "command": "object"},
    "side": {"id": "string", "side": ("string", False), "text": ("string", False), "close": ("boolean", False)},
    "stop": {"id": "string"},
    "remove": {"id": "string"},
    "log": {"id": "string"},
    "attach": {"id": "string", "most": ("integer", False), "since": ("integer", False)},
    "watch": {},
    "hold_session": {"session": "string", "end": "integer"},
    "pass_env": {"values": "object"},
    "pass_value": {"name": "string", "value": "string"},
    "pass_volume": {"volume": "string", "container_dir": "string", "read_only": ("boolean", False)},
    "pass_files": {"container_dir": "string", "files": "object"},
    "plugin_volume": {"name": "string"},
    "pass_feature": {"name": "string"},
    "pass_build_arg": {"name": "string", "value": "string"},
    "pass_data_dir": {"container_dir": "string", "read_only": ("boolean", False)},
    "sibling_pass": {"helper": ("string", False), "args": ("array", False)},
    "plugin_siblings": {},
    "plugin_spec": {"names": "array"},
    "workspace_mirror": {},
    "runtime": {"op": "string", "args": ("object", False)},
    "register_container": {"spec": "object"},
    "start_process": {"name": "string", "command": "array", "files": ("object", False), "serves": ("integer", False)},
    "turn": {"owner": ("string", False), "label": ("string", False), "siblings": ("boolean", False)},
    "declared": {"credentials": ("array", False), "providers": ("array", False), "error": ("string", False)},
    "go_wait": {"wait": "integer"},
    "staged": {"error": ("string", False)},
    "exit_wait": {"wait": "integer"},
    "declarations": {"run": "string", "wait": "integer"},
    "go": {"run": "string"},
    "hand_plan": {"plan": "object"},
    "page_command": {"run": "string", "plugin": "string", "name": "string", "arg": ("string", False)},
    "page_server": {"run": "string", "plugin": "string"},
    "host_stages": {"run": "string", "wait": "integer"},
    "run_container": {"run": "string", "tty": "boolean", "size": ("array", False), "start": ("object", False), "known": ("object", False)},
    "runtime_ready": {},
    "remove_container": {"container": "string"},
    "records": {"op": "string", "args": ("object", False)},
    "settings": {"read": ("string", False), "save": ("string", False), "value": ("object", False), "remove": ("string", False), "file": ("array", False), "data": ("string", False)},
    "sweep": {},
    "sweep_now": {},
    "sweep_requests": {},
    "sweep_said": {"id": "string", "line": ("string", False), "exit": ("integer", False)},
    "agent_command": {"command": "array", "env": ("object", False), "login": "object", "build": ("boolean", False)},
    "run_plugins": {"run": "string"},
}


def declared(op: str) -> dict:
    """An op's arguments as the service interface declares them (Service.op)."""
    return OPS[op]
