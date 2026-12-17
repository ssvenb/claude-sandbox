"""The claude agent's host side (the agent interface: register(api)).

Its home (on_home, before the plugins' host stages; CLAUDE_HOME_MOUNT, default on): the agent gets
a copy of your Claude config directory, without its credentials: your login (and the OAuth tokens
of your MCP servers, mcpOAuth) stays in .credentials.json on this machine, where the credential proxy
adds it to Claude Code's requests and refreshes it (start). A copy, not the directory itself: the
agent may write anything into what it is given, and hooks, plugins or settings it left in your own
~/.claude would run on this machine the next time Claude starts here, and in every later sandbox.
The copy is the run's own, so a resumed run finds its conversation in it again; nothing else of
what the agent changed comes back to yours. The agent service keeps it (AGS-02: its homes/claude/<RUN_ID>),
and removes it once the run is deleted for good (AGS-05); one this agent kept itself before
(claude-sandbox/claude-home/<RUN_ID>) the service moves to its place (AGS-07), and forget_run
removes one it never got to.

Its host stage (on_start, after the plugins', so that one bringing its own credentials, the agent
service's agent_auth_provided, has had its say): Claude Code's credentials stay on this machine. The
core credential proxy (credential_proxy_serve) gets a route to Anthropic's API, which adds the
claude-token CLAUDE_AUTH names, else your login (refreshed here); the container gets
ANTHROPIC_BASE_URL pointed at it and CLAUDE_CODE_OAUTH_TOKEN set to the placeholder. And a route per
MCP endpoint the "mcp" setting allows (a role's, per project group; none by default): claude.ai's
MCP proxy for the connectors, and each remote MCP server of your Claude config, their OAuth tokens
added on this machine. The run's config gets only those (CLAUDE_MCP_SERVERS, agent-init.sh), each
pointed at its route. host/routes.py works them out.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Anthropic's route on this loopback port in the container; the connectors' on the next, the servers' after.
PROXY_PORT = 47920
ON, OFF = ("1", "true", "yes", "on"), ("0", "false", "no", "off")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
KEPT_OUT = ("projects", ".credentials.json", ".claude.json")  # of your config: never copied whole
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
CREDENTIAL_VARIABLES = ("ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")
SANDBOX_VARIABLES = ("DISABLE_AUTOUPDATER", "ENABLE_CLAUDEAI_MCP_SERVERS")


def register(api):
    api.on_home(home)
    api.on_start(start)
    api.forget_run(forget)


def _home_mount(run) -> bool:
    """Whether the run takes your Claude config (CLAUDE_HOME_MOUNT, on by default)."""
    value = run.env.get("CLAUDE_HOME_MOUNT") or "1"
    if value in ON:
        return True
    if value in OFF:
        return False
    run.die(f"CLAUDE_HOME_MOUNT must be 0 or 1 (got: {value})")


def _config_dir(env) -> Path:
    return Path(env.get("CLAUDE_HOME_DIR") or f"{env.get('HOME', '')}/.claude")


def _copies(env) -> Path:
    """Where every run's copy of your Claude config was on this machine before the agent service kept them."""
    return Path(env.get("XDG_STATE_HOME") or f"{env.get('HOME', '')}/.local/state") / "claude-sandbox/claude-home"


def home(run):
    if not _home_mount(run):
        return
    source = _config_dir(run.env)
    if not source.is_dir():
        run.die(f"there is no Claude config directory at {source} (CLAUDE_HOME_DIR), or turn CLAUDE_HOME_MOUNT off.")
    # The run's copy is the agent service's (AGS-02): it makes it, and writes in it, through no link.
    copy = Path(run.agent_home())

    # Every start: your current settings, none of what a previous container of this run left beside
    # its conversations. Your credentials stay out, and so do your other projects' conversations; the
    # memory of /workspace comes in, and what the agent writes to it stays in the copy.
    run.agent_home_prune(["projects"])
    for entry in sorted(source.iterdir()):
        if entry.name not in KEPT_OUT:
            run.agent_home_copy(entry, entry.name)
    # A directory that is really one: whatever else the agent left there (a link out of the copy, say)
    # goes first; the service writes through no link anyway (AGS-10).
    for path in ("projects", "projects/-workspace"):
        if os.path.islink(copy / path) or (os.path.lexists(copy / path) and not (copy / path).is_dir()):
            run.agent_home_remove(path)
    run.agent_home_remove("projects/-workspace/memory")
    memory = source / "projects/-workspace/memory"
    if memory.is_dir():
        run.agent_home_copy(memory, "projects/-workspace/memory")

    run.pass_mount(copy, "/home/node/.claude")
    # Once the container is gone, the copy shrinks to the run's conversations.
    run.on_exit(lambda: run.agent_home_prune(["projects"]))


def start(run):
    env = run.env
    args = ["--port", str(PROXY_PORT), "--dir", str(_config_dir(env)), "--home", env.get("HOME", ""),
            "--mcp", env.get("CLAUDE_MCP") or ""]
    if env.get("CLAUDE_AUTH"):
        args += ["--token", env["CLAUDE_AUTH"]]
    elif _home_mount(run):  # Claude Code runs with your login, through the proxy
        args += ["--login"]
    elif not run.agent_auth_provided():
        run.die("Claude Code needs credentials: pick a claude-token authentication (from 'claude setup-token') "
                "for the claude agent's profile (its auth), or switch its homeMount (Mount ~/.claude) on")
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
    done = subprocess.run([sys.executable, str(HERE / "host/routes.py"), *args], env=run.env, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, check=False)
    if done.returncode:
        # Its refusal (❌ claude: …) said once, the agent named by the stage (AGT-80).
        run.die(done.stderr.strip().removeprefix("❌").strip().removeprefix("claude:").strip()
                or f"host/routes.py failed (exit status {done.returncode})")
    if done.stderr:
        print(done.stderr, end="", file=sys.stderr, flush=True)
    return done.stdout


def _compact(value) -> str:
    """As jq -c writes it."""
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def forget(run_id):
    """The run is gone for good: the agent service removes its copy (AGS-05); one this agent kept
    itself before the service did, never moved there (the run not resumed since), goes too."""
    old = _copies(os.environ) / run_id
    if old.is_symlink() or (old.exists() and not old.is_dir()):
        old.unlink()
    elif old.exists():
        shutil.rmtree(old)
