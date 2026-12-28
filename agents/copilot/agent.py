"""The copilot agent's host side (the agent interface: register(api)).

Its home (on_home, before the plugins' host stages): ~/.copilot is the run's home copy, which the
agent service keeps (AGS-02), so that a resumed run finds its session in it again (session-state/),
every other file written afresh at each start (AGT-39), and removes once the run is deleted (AGS-05).
Nothing of your own ~/.copilot is in it, and nothing of it comes back to yours (AGT-95).

Its host stage (on_start, after the plugins', so that one bringing its own credentials, the agent
service's agent_auth_provided, has had its say): Copilot CLI's GitHub token stays out of the container.
The core credential proxy (credential_proxy_serve) gets two routes (host/routes.py): GitHub's
/copilot_internal API and the Copilot API, each adding the copilot-token COPILOT_AUTH names, else the
login of the dashboard's sign-in, which the agent service keeps. The container gets COPILOT_DEBUG_GITHUB_API_URL and
COPILOT_API_URL pointed at them, and COPILOT_GITHUB_TOKEN set to the placeholder. The token is a
fine-grained PAT with "Copilot Requests" or a Copilot/gh OAuth token; a GitHub App's
installation tokens are NOT accepted, hence its own authentication.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from common.host import say

HERE = Path(__file__).resolve().parent
# GitHub's API on this loopback port in the container, the Copilot API on the next.
PROXY_PORT = 47930


def register(api):
    api.on_home(home)
    api.on_start(start)


def home(run):
    run.agent_home_prune(["session-state"])
    run.pass_volume(run.agent_home(), "/home/node/.copilot")
    run.on_exit(lambda: run.agent_home_prune(["session-state"]))


def start(run):
    args = ["--token", run.env["COPILOT_AUTH"]] if run.env.get("COPILOT_AUTH") else []
    if run.agent_auth_provided():
        args += ["--provided"]
    fd = run.token_fd()  # by which the agent service is asked for the login: AGS-08
    try:
        done = subprocess.run([sys.executable, str(HERE / "host/routes.py"), "--port", str(PROXY_PORT), *args, "--token-fd", str(fd)], env=run.env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, check=False, pass_fds=(fd,))
    finally:
        os.close(fd)
    if done.returncode:
        # Its refusal (❌ copilot: …) said once, the agent named by the stage (AGT-80).
        run.die(done.stderr.strip().removeprefix("❌").strip().removeprefix("copilot:").strip() or f"host/routes.py failed (exit status {done.returncode})")
    if done.stderr:  # its warnings (⚠️  …), passed on as they are
        say(done.stderr.rstrip("\n"), file=sys.stderr)
    if routes := json.loads(done.stdout):
        run.credential_proxy_serve("copilot", routes)
