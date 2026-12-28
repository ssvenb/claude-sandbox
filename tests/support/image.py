"""The real image, booted: what the image's tests (tests/e2e) and those of the plugins and agents in it (their tests/image/cases.py) share.

An image built from the Dockerfile with every plugin installed (ENABLED_PLUGINS empty) is named by SANDBOX_E2E_IMAGE; SANDBOX_E2E_AGENT says which agent it was built for. A test
layer (tests/e2e/Dockerfile) adds a stand-in agent that reports how it was launched and then runs a probe as the agent user, and what a plugin's tests/image has for it: `bin/` ahead of
the real programs, `plugins/` beside the image's, `fixtures/*.sh` run as it is built. A component's cases.py has its `test_*` functions and TOOLS, the programs that it brings; an agent's
too TERMINAL (whether it has a terminal interface), EFFORT (its variable for the effort) and, with a terminal, `started(briefing)`, its arguments, `briefing(argv)`, and `told(role)`, a role's briefing
as it is told it."""
import json
import os
import subprocess

import pytest

from support.harness import REPO, load
from support.standins import default_agent

BASE = os.environ.get("SANDBOX_E2E_IMAGE")
AGENT = os.environ.get("SANDBOX_E2E_AGENT") or default_agent()
MANIFEST = json.loads((REPO / "agents" / AGENT / "agent.json").read_text())
MANAGED, PREFIX = MANIFEST.get("managedSettings"), MANIFEST["git"]["branchPrefix"]  # no policy file: None
ITS = load(f"agents/{AGENT}/tests/image/cases.py")
TERMINAL = ITS.TERMINAL
ROLE_BRIEFING = "## Coding agent\n\nEvery change comes with tests."  # what a role of roles.json says


class Boot:
    def __init__(self, stdout, stderr, code):
        self.code = code
        before, marker, after = stdout.partition("E2E-REPORT ")
        assert marker, f"the agent never started (exit {code}):\n{stdout}\n{stderr}"
        line, _, self.out = after.partition("\n")
        self.log = before + stderr
        report = json.loads(line)
        self.argv, self.env, self.uid = report["argv"], report["env"], report["uid"]
        self.groups, self.cwd = report["groups"], report["cwd"]

    @property
    def briefing(self) -> str:
        return ITS.briefing(self.argv)


def run_args(plugins, probe, env):
    """The container's environment: the core's (the run's branch among it, RUN_BRANCH: the run's own
    unless `env` names another, SET-80), the plugins' and `env`."""
    env = {"ENABLED_PLUGINS": plugins, "AGENT_LAUNCH_CMD": "fake-agent", "AGENT": AGENT,
           "RUN_ID": "abc123", "RUN_DATE": "20260102", "RESUME": "0", "E2E_PROBE": probe,
           "RUN_BRANCH": f"{PREFIX}/20260102-{env.get('RUN_ID', 'abc123')}", **env}
    return [arg for k, v in env.items() for arg in ("-e", f"{k}={v}")]


def boot(image, plugins="", probe="", before=None, mounts=(), **env) -> Boot:
    """One sandbox boot, start to finish. `before` runs as root ahead of the entrypoint."""
    if not TERMINAL:
        pytest.skip(f"{AGENT} runs only as a web chat")
    cmd = ["docker", "run", "--rm", *run_args(plugins, probe, env), *(a for m in mounts for a in ("-v", m))]
    if before:
        cmd += ["--entrypoint", "sh", image, "-c", f"{before}\nexec /usr/local/lib/sandbox/orchestration/container/entrypoint.sh"]
    else:
        cmd.append(image)
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    return Boot(done.stdout, done.stderr, done.returncode)


def cases() -> dict:
    """{plugin or agent: its cases.py} of each plugin, and of the agent that the image is of."""
    return {**{file.parts[-4]: load(str(file.relative_to(REPO))) for file in sorted(REPO.glob("plugins/*/tests/image/cases.py"))}, AGENT: ITS}
