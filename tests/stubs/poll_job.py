#!/usr/bin/env python3
"""Stands in for the driver interface's polling jobs (views.py job …) under the web UI's browser
tests: the project's view is web.json from next to it, as one source of one plugin ("github",
every second), the other plugins of its `plugins` declaring what it says of them (commands,
servers), its catalog made again each time web.json changes (POLL-05), its source's calls in a job
worker (POLL-10); an action is logged to `actions` next to it and done. Any other kind of job (a page command, say) is the
driver interface's own, of the checkout it lies in."""
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
_, kind, *args = sys.argv[1:] if sys.argv[1:2] == ["job"] else ["job", *sys.argv[1:]]
if kind not in ("paths", "catalog", "worker", "action"):
    os.execv(sys.executable, [sys.executable, "-I", str(HERE / "src/interfaces/driver/host/views.py"), "job", kind, *args])
home = Path(os.environ.get("HOME") or Path.home())
WEB = HERE / "web.json"


def signature(path):  # as the polling service tells a file changed (daemon.signature)
    try:
        st = os.stat(path)
    except OSError:
        return None
    return [st.st_ino, st.st_size, st.st_mtime_ns]


if kind == "worker":  # the source's job worker (POLL-10): ready, then each call a line, answered as `source` is
    out = os.fdopen(os.dup(1), "w")
    out.write(json.dumps({"ready": True}) + "\n")
    out.flush()
    for _ in sys.stdin:
        said = json.loads(WEB.read_text()) if WEB.exists() else None
        answer = {"error": "no web.json yet"} if said is None else \
            {"ok": {k: v for k, v in said.items() if k not in ("agent", "plugins", "checkout", "repo", "commands", "servers", "on_status")}}
        out.write(json.dumps(answer) + "\n")
        out.flush()
    sys.exit(0)
sign = signature(WEB)
said = json.loads(WEB.read_text()) if kind in ("catalog", "source") and WEB.exists() else {}
DECLARED = ("commands", "servers", "on_status")
if kind == "paths":
    settings = Path(os.environ.get("SANDBOX_SETTINGS_DIR") or home / ".config/claude-sandbox")
    out = {"ok": {"projects_dir": str((settings / "projects").resolve()), "settings_dir": str(settings.resolve())}}
elif kind == "catalog":
    names = said.get("plugins") or ["github"]
    out = {"ok": {"agent": said.get("agent", "claude"), "repo": said.get("repo", ""), "checkout": said.get("checkout", ""),
                  "notes": [], "files": {str(WEB): sign},
                  "plugins": [{"name": n, "filters": [], "notes": [], "actions": ["close-pr"] if n == "github" else [],
                               "declarations": {k: {n: said[k][n]} for k in DECLARED if n in (said.get(k) or {})}} for n in names],
                  "sources": [{"plugin": "github", "name": "web", "seconds": 1, "timeout": 10}]}}
elif kind == "source" and not WEB.exists():
    out = {"error": "no web.json yet"}
elif kind == "source":
    out = {"ok": {k: v for k, v in said.items() if k not in ("agent", "plugins", "checkout", "repo", *DECLARED)}}
elif kind == "action":
    with open(HERE / "actions", "a") as f:
        f.write(" ".join(args[1:4]) + "\n")
    out = {"ok": {}}
else:
    out = {"error": f"no such job: {kind}"}
print(json.dumps(out))
