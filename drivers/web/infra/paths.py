"""Where things are: this checkout, and what it reads (the example config, the built pages). What the sandbox
ships (plugins, agents, its own manifest) is the driver interface's to say (catalog), and what this server
knows between restarts the driver interface's to keep (kept).
"""
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent  # the checkout
EXAMPLE = ROOT / ".claude-sandbox.example.json"  # what each plugin's section may hold
# The pages are one React app (web), built by `npm run build` into web/dist: its index.html
# for each of them (it picks the page by its path), and the scripts and styles that loads, under
# their own paths. Read on every request, so a new build shows on reload.
DIST = ROOT / "web/dist"
POLICY = HERE.parent / "server/page-policy.txt"  # the content policy of /page, the web server's too
