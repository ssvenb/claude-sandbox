"""Layer 5, the driver interface, on YOUR machine: the one thing a driver (the command line in
drivers/cli, the web UI's server in drivers/web) uses, and where a run is put together.

    config.py   a project's file (~/.config/claude-sandbox/projects/<name>.json), and the settings it layers
    scopes.py   the files a setting is made in: the system's, a group's, a role's, the project's
    auth.py     the named authentications (~/.config/claude-sandbox/auth.json) plugins and agents take
    kernel.json the sandbox's own settings, declared as plugins declare theirs
    runs.py     a run: its arguments, the run itself, and what a driver may ask without starting one
    delegation.py the contract an orchestrator's driver serves its run's agent: the group's projects
                and roles, and the sessions it starts on them
    installer.py the drivers' manifests (drivers/*/driver.json) as install.sh and install-host.sh take
                them, and what they install of each (run on its own, with the system's python3 -I)
    records.py  the runs' records on this machine (runs/<RUN_ID>.json): a run's project, branch, role,
                parent; a run's deletion, for good or kept while an open item is on its branch, and
                the sweep of the kept runs (sweep_deleted_runs: run.sh --sweep-runs)
    sessions.py the runs held on this machine, whoever started them: a run as a session of the session daemon
    terminal.py a terminal attached to a session that runs in one
    views.py    the projects' views, as the polling service keeps them, and the jobs it runs on the plugins
    stages.py   the host stages of a run, in order, in the run's own process (no shell)

It uses the plugin and agent interfaces (layer 4) to learn which plugins and which agent there
are, and the sandbox service (layer 3) to hold the host stage, build the image and start the
container; it uses neither layer 2 nor the broker, and a driver never reaches past it.
"""
import re

# What a driver writes with (REQUIREMENTS.md › Logging): its user output and its diagnostics.
from common.host import (SANDBOX, Die, Repeated, bare_url, failed_command, get_logger, ok, refusal, refuse,  # noqa: F401
                         say, step, warn)

# A branch `run.sh --branch` takes: a git branch's name, never one that git or a shell would read
# as more (an option, a range, a path out of refs/heads).
BRANCH = re.compile(r"(?!-)(?!.*\.\.)(?!.*//)(?!.*\.lock$)[A-Za-z0-9._/-]{1,200}(?<![./])")
# A run's id: 6 lowercase hex chars, DNS-safe.
RUN_ID = re.compile(r"[0-9a-f]{6}")
