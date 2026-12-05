"""Where things are: this checkout, what it runs (a run), what it reads (the example
config, the built pages), and where this server keeps what it knows between restarts. What the sandbox ships (plugins, agents, its
own manifest) is the driver interface's to say (catalog).
"""
import os
from pathlib import Path

from interfaces.driver.host import runs

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent  # the checkout
# Beside the sessions' own folders (the session daemon's): what this server keeps of its own (offers.json).
STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "claude-sandbox/sessions"
# A run as a process of its own (the driver interface's): its argv, before the run's arguments.
RUN = runs.command()
EXAMPLE = ROOT / ".claude-sandbox.example.json"  # what each plugin's section may hold
# The pages are one React app (web), built by `npm run build` into web/dist: its index.html
# for each of them (it picks the page by its path), and the scripts and styles that loads, under
# their own paths. Read on every request, so a new build shows on reload.
DIST = ROOT / "web/dist"
