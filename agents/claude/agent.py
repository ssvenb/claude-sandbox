"""The claude agent's host side (the agent interface: register(api)).

Its home (on_home, before the plugins' host stages): ~/.claude is the run's home copy, which the agent
service keeps (AGS-02: the volume home/claude/<RUN_ID>), so that a resumed run finds its conversation
and its settings in it again, and removes once the run is deleted for good (AGS-05). Nothing of your
own ~/.claude is in it, and nothing of it comes back to yours (AGT-94).

Its host stage (on_start, after the plugins', so that one bringing its own credentials, the agent
service's agent_auth_provided, has had its say): Claude Code's credentials stay out of the container.
The core credential proxy (credential_proxy_serve) gets a route to Anthropic's API, which adds the
claude-token CLAUDE_AUTH names, else the login of the dashboard's sign-in (refreshed there); the
container gets ANTHROPIC_BASE_URL pointed at it and CLAUDE_CODE_OAUTH_TOKEN set to the placeholder.
And one to claude.ai's MCP proxy for the connectors that the "mcp" setting allows (a role's, per
project group; none by default), with that login. The run's config gets only those
(CLAUDE_MCP_SERVERS, agent-init.sh). host/routes.py works them out.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from common.host import say

HERE = Path(__file__).resolve().parent
# Anthropic's route on this loopback port in the container; the connectors' on the next.
PROXY_PORT = 47920
EFFORTS = ("low", "medium", "high", "xhigh", "max")
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
CREDENTIAL_VARIABLES = ("ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")
SANDBOX_VARIABLES = ("DISABLE_AUTOUPDATER", "ENABLE_CLAUDEAI_MCP_SERVERS")


def register(api):
    api.on_home(home)
    api.on_start(start)


def home(run):
    run.pass_volume(run.agent_home(), "/home/node/.claude")


def start(run):
    env = run.env
    args = ["--port", str(PROXY_PORT), "--mcp", env.get("CLAUDE_MCP") or ""]
    if env.get("CLAUDE_AUTH"):
        args += ["--token", env["CLAUDE_AUTH"]]
    if run.agent_auth_provided():
        args += ["--provided"]
    plan = json.loads(_routes(run, args))
    if plan["routes"]:
        run.credential_proxy_serve("claude", plan["routes"])
    if plan["mcpServers"]:
        run.pass_value("CLAUDE_MCP_SERVERS", _compact(plan["mcpServers"]))

    # The role's reasoning effort and model for the run's project group (the sandbox's AGENT_EFFORT
    # and AGENT_MODEL), as launch.sh and chat.mjs read them: unset, medium and claude-opus-5-5. An
    # orchestrator's start_session effort reaches the chat bridge over its stdin instead, and wins.
    effort = env.get("AGENT_EFFORT") or ""
    if effort and effort not in EFFORTS:
        run.die(f"The claude agent's reasoning effort must be one of: {', '.join(EFFORTS)} (got: {effort})")
    if effort:
        run.pass_value("CLAUDE_EFFORT", effort)
    if env.get("AGENT_MODEL"):
        run.pass_value("CLAUDE_MODEL", env["AGENT_MODEL"])

    # Environment variables of the profile's (SET-55), for agent-init.sh to put in Claude Code's
    # settings: never one that carries its credentials, or their way (the proxy's), nor one the
    # sandbox sets itself (agent-init.sh: no self-update, SEC-22; the host's claude.ai connectors alone).
    if env.get("CLAUDE_ENV"):
        try:
            variables = json.loads(env["CLAUDE_ENV"])
        except ValueError:
            variables = None
        if not isinstance(variables, dict):
            run.die(f"The claude agent's environment variables must be an object of names and values (got: {env['CLAUDE_ENV']})")
        for name in sorted(variables):
            if not NAME.fullmatch(name):
                run.die(f"The claude agent's environment variable '{name}' is not a variable's name (letters, digits and _)")
            if name in CREDENTIAL_VARIABLES:
                run.die(f"The claude agent's environment variable {name} is the sandbox's own: Claude Code's credentials "
                        "stay on this machine (pick its OAuth token in the profile)")
            if name in SANDBOX_VARIABLES:
                run.die(f"The claude agent's environment variable {name} is the sandbox's own: it sets it for every run")
        run.pass_value("CLAUDE_ENV", _compact({k: v if isinstance(v, str) else _compact(v) for k, v in variables.items()}))


def _routes(run, args) -> str:
    """What host/routes.py prints for `args`; what it says on the way, said too; where it fails, the
    run stops with what it said."""
    fd = run.token_fd()  # it asks the agent service for the login: AGS-08
    try:
        done = subprocess.run([sys.executable, str(HERE / "host/routes.py"), *args, "--token-fd", str(fd)], env=run.env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, check=False, pass_fds=(fd,))
    finally:
        os.close(fd)
    if done.returncode:
        # Its refusal (❌ claude: …) said once, the agent named by the stage (AGT-80).
        run.die(done.stderr.strip().removeprefix("❌").strip().removeprefix("claude:").strip()
                or f"host/routes.py failed (exit status {done.returncode})")
    if done.stderr:  # its warnings (⚠️  …), passed on as they are
        say(done.stderr.rstrip("\n"), file=sys.stderr)
    return done.stdout


def _compact(value) -> str:
    """As jq -c writes it."""
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)
