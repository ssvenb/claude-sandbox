"""An agent's CLI signed in on this machine: the link its sign-in prints, the code that page ends on.
And what an agent suggests for its settings, which it may need that login for."""
import json
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

from domain import errors, projects

from interfaces.driver.host import Die, catalog, scopes
from interfaces.driver.host import config as project_config

signing_in = {}  # agent → its sign-in command under way, waiting for its code
sign_in_lock = threading.Lock()


def _agent_command(agent, key, what):
    """The command an agent declares under `key` in its manifest, its program found on this server."""
    found = catalog.agent(agent)
    command = found.manifest.get(key) if found else None
    if not (isinstance(command, list) and command and all(isinstance(c, str) for c in command)):
        raise ValueError(f"agent {agent!r} has no {what}")
    # Installers put CLIs in ~/.local/bin, which a service's PATH may lack.
    exe = shutil.which(command[0]) or shutil.which(command[0], path=str(Path.home() / ".local/bin"))
    if not exe:
        raise ValueError(f"{command[0]} is not installed on the server (not on its PATH, nor in ~/.local/bin)")
    return [exe, *command[1:]]


def signed_in(agent):
    """Whether an agent's CLI on the server is signed in: its `signedIn` command (agent.json) exits 0."""
    command = _agent_command(agent, "signedIn", "sign-in check")
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=60).returncode == 0
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ValueError(f"cannot check the sign-in: {e}")


def sign_in(agent):
    """Starts the sign-in command an agent declares (`signIn` in its agent.json), dropping one of it
    still under way, and gives the link it prints: the page to sign in at, which ends on a code."""
    command = _agent_command(agent, "signIn", "sign-in")
    with sign_in_lock:
        if (old := signing_in.pop(agent, None)) and old.poll() is None:
            old.kill()
        try:
            proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, env={**os.environ, "BROWSER": "true"})
        except OSError as e:
            raise ValueError(f"cannot run {command[0]}: {e}")
        signing_in[agent] = proc
        out = ""
        # shortcut: waits for as long as it prints no link and does not exit; add a timeout if one ever hangs.
        while line := proc.stdout.readline():  # the link may be wrapped in an OSC 8 hyperlink
            out += line
            if m := re.search(r"https?://[^\s\x07\x1b]+", line):
                return m[0]
        proc.wait()
        raise ValueError(f"{' '.join(command)} gave no link:\n{out[-2000:]}")


def sign_in_code(agent, code):
    """Hands an agent's sign-in under way the code its page showed; it signs in with it, or says why not."""
    if not isinstance(code, str) or not code.strip():
        raise ValueError("no code")
    with sign_in_lock:
        proc = signing_in.pop(agent, None)
    if proc is None or proc.poll() is not None:
        raise errors.Conflict("no sign-in under way: start it again")
    try:
        out, _ = proc.communicate(code.strip() + "\n", timeout=60)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise ValueError("the sign-in did not finish")
    if proc.returncode:
        raise ValueError(out.rsplit(">", 1)[-1].strip() or "the sign-in failed")
    # The agent's own follow-up, its after-sign-in.sh, if it has one: e.g. the new login for the sessions running.
    if (found := catalog.agent(agent)) and (after := found.dir / "after-sign-in.sh").is_file():
        try:  # signed in all the same, whatever comes of it
            subprocess.run(["sh", str(after)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=60, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass


def suggestions(agent):
    """What an agent's `suggest` command (agent.json) prints, run in its directory with its system
    settings: {key: [name, ...] or why there are none}, which the settings form offers its lists'
    entries from (an item's `suggest` names the key)."""
    command = _agent_command(agent, "suggest", "suggestions")
    found = catalog.agent(agent)
    try:
        mine = (scopes.load_system(os.environ).get("agents") or {}).get(agent) or {}
    except Die:
        mine = {}
    # Its settings of scope "system" (as the page's form takes them: each with its scope).
    settings = projects._manifest(found.manifest)["settings"]
    env = {**os.environ, **{s["env"]: project_config.env_value(s, mine[s["key"]]) for s in settings
                            if s.get("scope") == "system" and s.get("env") and s.get("key") in mine}}
    try:
        done = subprocess.run(command, cwd=found.dir, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ValueError(f"cannot list suggestions: {e}")
    try:
        found = json.loads(done.stdout) if done.returncode == 0 else None
    except ValueError:
        found = None
    if not isinstance(found, dict) or not all(
            isinstance(v, str) or (isinstance(v, list) and all(isinstance(n, str) for n in v)) for v in found.values()):
        raise ValueError(f"{' '.join(command)} gave no suggestions:\n{(done.stdout + done.stderr)[-2000:]}")
    return found
