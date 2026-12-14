"""The copilot agent's host side (the agent interface: register(api)).

Its home (on_home, before the plugins' host stages; COPILOT_HOME_MOUNT, default on): the agent gets a
copy of your Copilot CLI config directory, without its credentials: the login `copilot login` stored
in config.json is taken out of the copy, and stays on this machine, where the credential proxy adds
it to Copilot's requests (start). A copy, not the directory itself: whatever the agent wrote into
your own ~/.copilot (an MCP server, a hook) would run on this machine the next time Copilot starts
here. The copy is the run's own, so a resumed run finds its session in it again (session-state/);
nothing of it comes back to yours. It goes once the run is deleted (forget_run).

Its host stage (on_start, after the plugins', so that one bringing its own credentials, the agent
service's agent_auth_provided, has had its say): Copilot CLI's GitHub token stays on this machine.
The core credential proxy (credential_proxy_serve) gets two routes (host/routes.py): GitHub's
/copilot_internal API and the Copilot API, each adding the copilot-token COPILOT_AUTH names, else the
login `copilot login` stored in your config.json. The container gets COPILOT_DEBUG_GITHUB_API_URL and
COPILOT_API_URL pointed at them, and COPILOT_GITHUB_TOKEN set to the placeholder. The token is a
fine-grained PAT with "Copilot Requests" or a Copilot/gh OAuth token; the installation tokens
token-auth mints are NOT accepted, hence its own authentication.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# GitHub's API on this loopback port in the container, the Copilot API on the next.
PROXY_PORT = 47930
ON, OFF = ("1", "true", "yes", "on"), ("0", "false", "no", "off")
KEPT_OUT = ("session-state", "config.json")  # of your config: never copied whole


def register(api):
    api.on_home(home)
    api.on_start(start)
    api.forget_run(forget)


def _home_mount(run) -> bool:
    """Whether the run takes your Copilot config (COPILOT_HOME_MOUNT, on by default)."""
    value = run.env.get("COPILOT_HOME_MOUNT") or "1"
    if value in ON:
        return True
    if value in OFF:
        return False
    run.die(f"COPILOT_HOME_MOUNT must be 0 or 1 (got: {value})")


def _config_dir(env) -> Path:
    return Path(env.get("COPILOT_HOME_DIR") or f"{env.get('HOME', '')}/.copilot")


def _copies(env) -> Path:
    """Where every run's copy of your Copilot config is on this machine."""
    return Path(env.get("XDG_STATE_HOME") or f"{env.get('HOME', '')}/.local/state") / "claude-sandbox/copilot-home"


def home(run):
    if not _home_mount(run):
        return
    source = _config_dir(run.env)
    if not source.is_dir():
        run.die(f"there is no Copilot config directory at {source} (COPILOT_HOME_DIR), or turn COPILOT_HOME_MOUNT off.")
    copy = _copies(run.env) / run.env["RUN_ID"]

    copy.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # A real directory, whatever a previous container of the run left there.
    if copy.is_symlink() or (copy.exists() and not copy.is_dir()):
        copy.unlink()
    copy.mkdir(mode=0o700, parents=True, exist_ok=True)
    _prune(copy)
    try:
        for entry in sorted(source.iterdir()):
            if entry.name not in KEPT_OUT:
                _copy(entry, copy / entry.name)
    except OSError:
        run.die(f"could not copy {source} to {copy}")
    # Your settings, without the tokens a plain-text login keeps in them. One that cannot be read as
    # JSON is left out rather than copied whole.
    config = source / "config.json"
    if config.is_file():
        done = subprocess.run([sys.executable, str(HERE / "host/strip-config.py"), str(config), str(copy / "config.json")],
                              env=run.env, stdin=subprocess.DEVNULL, check=False)
        if done.returncode:
            print(f"⚠️  copilot: {config} is not JSON this can read; the run starts without your settings.",
                  file=sys.stderr, flush=True)

    run.pass_mount(copy, "/home/node/.copilot")
    run.on_exit(lambda: _prune(copy))


def _prune(copy: Path) -> None:
    """All but the run's own sessions goes, so the next start copies it afresh."""
    for entry in copy.iterdir():
        if entry.name != "session-state":
            _remove(entry)


def _remove(path: Path) -> None:
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def _copy(source: Path, target: Path) -> None:
    """As `cp -a`: a link as a link, a directory with all it holds, each with its modes and times."""
    if source.is_symlink():
        os.symlink(os.readlink(source), target)
    elif source.is_dir():
        shutil.copytree(source, target, symlinks=True)
    else:
        shutil.copy2(source, target, follow_symlinks=False)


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
    done = subprocess.run([sys.executable, str(HERE / "host/routes.py"), "--port", str(PROXY_PORT), *args], env=env,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
    if done.returncode:
        # Its refusal (❌ copilot: …) said once, the agent named by the stage (AGT-80).
        run.die(done.stderr.strip().removeprefix("❌").strip().removeprefix("copilot:").strip()
                or f"host/routes.py failed (exit status {done.returncode})")
    if done.stderr:
        print(done.stderr, end="", file=sys.stderr, flush=True)
    run.credential_proxy_serve("copilot", json.loads(done.stdout))


def forget(run_id):
    """The run is gone for good: its copy of your Copilot config, with its sessions, goes too.
    Nothing else keeps it, and it would pile up run after run."""
    _remove(_copies(os.environ) / run_id)
