"""Where things are: this checkout, what it runs (run.sh, the holder), what it reads (plugins, agents,
the built pages), and where sessions are kept.
"""
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent  # the checkout
HOLDER = HERE / "holder.py"
# A session's holder's socket and output, and what this server knew of it when it stopped.
STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "claude-sandbox/sessions"
RUN_SH = ROOT / "run.sh"
PLUGINS = ROOT / "plugins"
AGENTS = ROOT / "agents"
KERNEL = ROOT / "src/orchestrator/kernel.json"  # the settings of the sandbox itself, as plugins declare theirs
EXAMPLE = ROOT / ".claude-sandbox.example.json"  # what each plugin's section may hold
# The pages are one React app (web), built by `npm run build` into web/dist: its index.html
# for each of them (it picks the page by its path), and the scripts and styles that loads, under
# their own paths. Read on every request, so a new build shows on reload.
DIST = ROOT / "web/dist"
