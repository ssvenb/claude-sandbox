"""Layer 5, the driver interface, on YOUR machine: the one thing a driver (the command line in
drivers/cli, the web UI's server in drivers/web) uses, and where a run is put together.

    config.py   a project's file (~/.config/claude-sandbox/projects/<name>.json), and the settings it layers
    scopes.py   the files a setting is made in: the system's, a group's, a role's, the project's
    auth.py     the named authentications (~/.config/claude-sandbox/auth.json) plugins and agents take
    kernel.json the sandbox's own settings, declared as plugins declare theirs
    runs.py     a run: its arguments, the run itself, and what a driver may ask without starting one
    delegation.py the delegation service, for the driver that does what an orchestrator run's agent asks,
                and the group's projects and roles
    settings.py the settings as a driver shows and saves them: asked of the sandbox service, which has the user's executor read and save them
    offered.py  the settings that the sandbox, its agents and its plugins declare, as a settings form offers them
    installer.py the drivers' manifests (drivers/*/driver.json) as install.sh and install-host.sh take
                them, and what they install of each (run on its own, with the system's python3 -I)
    kept.py     what it keeps on this machine, each a record of the sandbox service: the runs' records, and
                what each project's agent last offered
    records.py  the runs' records: a run's project, branch, role, parent; a run's deletion, for good or kept while an open item is on its branch, and
                the sweep of the kept runs (sweep_deleted_runs, which sweeper.py runs; sweep_now: run.sh --sweep-runs)
    sweeper.py  the program of the sweep's container, hourly and as it is asked
    environment.py  the environment file, which each container and driver that has it reads itself
    mounted.py  what of the user's files the user's executor is to have mounted, for install.sh (run on its own)
    sessions.py the runs held on this machine, whoever started them: a run as a session of the session daemon
    terminal.py a terminal attached to a session that runs in one
    views.py    the projects' views, as the polling service keeps them
    pages.py, agents.py, suggest.py    what a driver asks of a run's plugins' pages, of an agent on this machine, and
                of a plugin for a setting: each a service's to have run
    run_job.py  a run on the sandbox service, as the run's process has it; holds.py: held open on each service
    container.py a run's container, as the run's process has it: asked for of the sandbox service, its output, input and signals carried
    plan.py     what a run is handed of the user's files

Apart from these, which no driver and no run's process imports (SVC-83): what runs plugin and agent code.

    executor.py the job executor, the user's and each run's: it takes the services' jobs and starts each
    jobs.py     the job commands it starts (views.py job KIND ARG…), by their kinds: view_jobs.py, run_jobs.py and
                agent_jobs.py, user_jobs.py (the user's own files, read for the services; versions.py: what tells that one changed), plan_job.py (a run worked
                out from what its driver handed over: its plan, and what its session is known by), settings_job.py (the settings read and saved for a
                driver; checks.py: what is saved, checked), and stages.py, the run's job: its host stages, in order (no shell);
                stage.py that job's exit hooks, once each, a signal waiting for them

It uses the plugin and agent interfaces (layer 4) to learn which plugins and which agent there
are, and their base, the service client, to reach the services (layer 3): it uses no service itself, and
neither layer 2 nor the broker, and a driver never reaches past it.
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
