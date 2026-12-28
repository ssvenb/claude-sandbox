#!/usr/bin/env python3
"""Stands in for the driver interface's polling jobs (views.py job …) under the web UI's browser
tests: the project's view is web.json from next to it, as one source of one plugin (its `lister`, else the first of its
`plugins`, every second), the other plugins of its `plugins` declaring what it says of them (commands,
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


if kind == "worker":  # the source's job worker (POLL-10): ready, then each call a line, its "ok" the view's parts
    out = os.fdopen(os.dup(1), "w")
    out.write(json.dumps({"ready": True}) + "\n")
    out.flush()
    for _ in sys.stdin:
        said = json.loads(WEB.read_text()) if WEB.exists() else None
        answer = {"error": "no web.json yet"} if said is None else \
            {"ok": {k: v for k, v in said.items() if k not in ("agent", "plugins", "lister", "repo", "commands", "servers", "on_status")}}
        out.write(json.dumps(answer) + "\n")
        out.flush()
    sys.exit(0)
sys.path.insert(0, str(HERE / "src"))  # the checkout it lies in, whose user-files worker watches it
from interfaces.driver.host.versions import version  # noqa: E402
sign = version(WEB)  # before it is read (USR-09)
said = json.loads(WEB.read_text()) if kind == "catalog" and WEB.exists() else {}
DECLARED = ("commands", "servers", "on_status")
if kind == "paths":
    settings = Path(os.environ.get("SANDBOX_SETTINGS_DIR") or home / ".config/claude-sandbox")
    out = {"ok": {"projects_dir": str((settings / "projects").resolve()), "settings_dir": str(settings.resolve())}}
elif kind == "catalog":
    names = said.get("plugins") or ["a-plugin"]
    lister = said.get("lister") or names[0]
    out = {"ok": {"agent": said.get("agent", "an-agent"), "repo": said.get("repo", ""),
                  "notes": [], "files": {str(WEB): sign},
                  "plugins": [{"name": n, "filters": [], "notes": [], "actions": ["close-pr"] if n == lister else [],
                               "declarations": {k: {n: said[k][n]} for k in DECLARED if n in (said.get(k) or {})}} for n in names],
                  "sources": [{"plugin": lister, "name": "its-view", "seconds": 1, "timeout": 10}]}}
else:  # an action
    with open(HERE / "actions", "a") as f:
        f.write(" ".join(args[1:4]) + "\n")
    out = {"ok": {}}
print(json.dumps(out))
