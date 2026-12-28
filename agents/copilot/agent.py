"""The copilot agent's host side (the agent interface: register(api)).

Its home (on_home, before the plugins' host stages; COPILOT_HOME_MOUNT, default on): the agent gets a
copy of your Copilot CLI config directory, without its credentials: the login `copilot login` stored
in config.json is taken out of the copy, and stays on this machine, where the credential proxy adds
it to Copilot's requests (start). A copy, not the directory itself: whatever the agent wrote into
your own ~/.copilot (an MCP server, a hook) would run on this machine the next time Copilot starts
here. The copy is the run's own, so a resumed run finds its session in it again (session-state/);
nothing of it comes back to yours. The agent service removes it once the run is deleted (AGS-05).

Its host stage (on_start, after the plugins', so that one bringing its own credentials, the agent
service's agent_auth_provided, has had its say): Copilot CLI's GitHub token stays on this machine.
The core credential proxy (credential_proxy_serve) gets two routes (host/routes.py): GitHub's
/copilot_internal API and the Copilot API, each adding the copilot-token COPILOT_AUTH names, else the
login `copilot login` stored in your config.json. The container gets COPILOT_DEBUG_GITHUB_API_URL and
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

from common.host import say, warn
from interfaces.service.host.client import Error

HERE = Path(__file__).resolve().parent
# GitHub's API on this loopback port in the container, the Copilot API on the next.
PROXY_PORT = 47930
ON, OFF = ("1", "true", "yes", "on"), ("0", "false", "no", "off")
KEPT_OUT = ("session-state", "config.json")  # of your config: never copied whole


def register(api):
    api.on_home(home)
    api.on_start(start)


def _home_mount(run) -> bool:
    """Whether the run takes your Copilot config (COPILOT_HOME_MOUNT, on by default)."""
    value = run.env.get("COPILOT_HOME_MOUNT") or "1"
    if value in ON:
        return True
    if value in OFF:
        return False
    run.die(f"COPILOT_HOME_MOUNT must be 0 or 1 (got: {value})")


def _config_dir(env) -> Path:
    """Where your config is: a name for the services, which have it read (AGS-03, AGS-13); nothing here opens it."""
    home = env.get("HOME", "")
    configured = env.get("COPILOT_HOME_DIR") or f"{home}/.copilot"
    return Path(home, configured[2:]) if configured.startswith("~/") else Path(configured)


def _ran(run, script: str, *args):
    """A program of host/ done, the run's agent's token on a descriptor its last argument names: by it your files are asked for (AGS-13)."""
    fd = run.token_fd()
    try:
        return subprocess.run([sys.executable, str(HERE / "host" / script), *args, str(fd)], env=run.env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, check=False, pass_fds=(fd,))
    finally:
        os.close(fd)


def home(run):
    if not _home_mount(run):
        return
    source = _config_dir(run.env)
    # The run's copy is the agent service's (AGS-02, AGT-38): it makes it, and writes in it, through no link.
    copy = run.agent_home()
    run.agent_home_prune(["session-state"])  # all but the run's own sessions: the rest copied afresh (AGT-39)
    try:
        run.agent_home_copy(source, ".", KEPT_OUT)
    except Error as e:
        if e.kind != "not_found":
            raise
        run.die(f"there is no Copilot config directory at {source} (COPILOT_HOME_DIR), or turn COPILOT_HOME_MOUNT off: {e.message}")
    # Your settings, without the tokens a plain-text login keeps in them. One that cannot be read as
    # JSON is left out rather than copied whole.
    config = source / "config.json"
    done = _ran(run, "strip-config.py", str(config), "-")
    if done.returncode == 0:
        run.agent_home_put("config.json", done.stdout)
    elif done.returncode == 1:
        warn("copilot", f"{config} is not JSON this can read; the run starts without your settings.")
    elif done.returncode != 3:  # there is none
        run.die(_said(done, "strip-config.py"))

    run.pass_volume(copy, "/home/node/.copilot")
    run.on_exit(lambda: run.agent_home_prune(["session-state"]))


def start(run):
    env = run.env
    if env.get("COPILOT_AUTH"):
        args = ["--token", env["COPILOT_AUTH"]]
    elif _home_mount(run):  # Copilot runs with your login, through the proxy
        args = ["--login", str(_config_dir(env) / "config.json")]
    elif run.agent_auth_provided():
        return
    else:
        run.die("Copilot needs credentials: pick a copilot-token authentication (a fine-grained PAT with the "
                "'Copilot Requests' permission) for the copilot agent's profile (its auth), or switch its homeMount "
                "(Mount ~/.copilot) on")
    done = _ran(run, "routes.py", "--first-port", str(PROXY_PORT), *args, "--token-fd")
    if done.returncode:
        run.die(_said(done, "routes.py"))
    if done.stderr:  # its warnings (⚠️  …), passed on as they are
        say(done.stderr.rstrip("\n"), file=sys.stderr)
    run.credential_proxy_serve("copilot", json.loads(done.stdout))


def _said(done, script: str) -> str:
    """The refusal (❌ copilot: …) of a program of host/, said once: the stage names the agent (AGT-80)."""
    return done.stderr.strip().removeprefix("❌").strip().removeprefix("copilot:").strip() or f"host/{script} failed (exit status {done.returncode})"
