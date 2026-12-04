"""Where things are: this checkout, what it runs (a run, the holder), what it reads (plugins, agents,
the built pages), and where sessions are kept.
"""
import os
from pathlib import Path

from interfaces.driver.host import config, runs

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent  # the checkout
HOLDER = HERE / "holder.py"
# A session's holder's socket and output, and what this server knew of it when it stopped.
STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "claude-sandbox/sessions"
# A run as a process of its own (the driver interface's): its argv, before the run's arguments.
RUN = runs.command()
PLUGINS = ROOT / "plugins"
AGENTS = ROOT / "agents"
KERNEL = config.KERNEL  # the settings of the sandbox itself, as plugins declare theirs
EXAMPLE = ROOT / ".claude-sandbox.example.json"  # what each plugin's section may hold
# The pages are one React app (web), built by `npm run build` into web/dist: its index.html
# for each of them (it picks the page by its path), and the scripts and styles that loads, under
# their own paths. Read on every request, so a new build shows on reload.
DIST = ROOT / "web/dist"
