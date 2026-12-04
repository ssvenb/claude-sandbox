"""An agent's CLI signed in on this machine: the link its sign-in prints, the code that page ends on."""
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

from domain import errors, projects
from infra import paths

signing_in = {}  # agent → its sign-in command under way, waiting for its code
sign_in_lock = threading.Lock()


def _agent_command(agent, key, what):
    """The command an agent declares under `key` in its agent.json, its program found on this server."""
    meta = projects._manifest(paths.AGENTS / agent / "agent.json") if re.fullmatch(r"[\w-]+", agent or "") else None
    command = (meta or {}).get(key)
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
    if (after := paths.AGENTS / agent / "after-sign-in.sh").is_file():
        try:  # signed in all the same, whatever comes of it
            subprocess.run(["sh", str(after)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=60, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass
