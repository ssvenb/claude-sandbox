"""Acceptance tests of REQUIREMENTS.md › Installation and running › Sessions: where the session daemon
is (INST-141) and that it is the sandbox service's daemon, in its container of the services' stack (STK-01), which no process of
the sandbox starts (INST-142, SBX-07, SVC-08).

Through the processes that reach it: run.sh itself (`run.sh --list`), and a process of its own that
asks the driver interface for this user's session daemon (`sessions.connect()`, what the web UI
server and the orchestrator driver ask), each with its own environment. Each test has a HOME of its
own (never yours) and sets XDG_STATE_HOME to folders of its own: the session daemon must follow HOME
alone. The session daemon is started as its container starts it (src/services/sandbox/service.json's
command, acceptance/services.py's Daemon), where the checkout declares it; a checkout without it
yet has its clients start it, as before part 3 of the services' redesign."""
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from support.harness import REPO, Sandbox

from acceptance.token_broker import TokenBroker
from acceptance.services import (ADDRESSES, SANDBOX, Daemon, addresses, drop_block, manifest, new_block, prepare, shown, strays, until, where_to_look)

FOLDER = ".local/state/claude-sandbox/sessions"

# A process of the user's that needs the session daemon: the driver interface's, as a driver asks it.
ASK = r"""
import inspect, json, sys
sys.path.insert(0, sys.argv[1])
from interfaces.driver.host import sessions
op = sys.argv[2]
held = sessions.connect()
if op == "hello":
    got = held.call("hello")
elif op == "start":
    cwd, run_id = sys.argv[3], sys.argv[4]
    where = {"cwd": cwd} if "cwd" in inspect.signature(held.start).parameters else {}
    got = held.start(argv=[sys.executable, "-c", "import time; time.sleep(120)"], **where, ui="chat", run_id=run_id,
                     key=f"{cwd}/{run_id}", meta={"project": "", "role": "coder"})["session"]
else:
    got = held.list()
print(json.dumps(got))
"""


@pytest.fixture
def user(short_tmp):
    """`user.env(xdg)`: the environment of a process of one user, HOME `user.home` (a short path of
    the test's own), XDG_STATE_HOME `xdg` (None: unset); `user.ask(op, *args, xdg=)`: what the driver
    interface's session daemon answers such a process; `user.run_sh(*args, xdg=)`: run.sh so;
    `user.serve(xdg=)`: the sandbox service's daemon started as its container would (with XDG_STATE_HOME
    `xdg`), where the checkout declares it. Every session daemon a test started, and what it left, is stopped at the end."""
    block = new_block()
    home = short_tmp / "h"
    home.mkdir()
    base = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "SANDBOX_")) and k != "INVOCATION_ID"}
    (short_tmp / "stand-in").mkdir()
    stand_in = Sandbox(short_tmp / "stand-in")  # the Docker in whose containers its sessions' processes run (SBX-32)
    stand_in.docker()
    base.update(HOME=str(home), LANG="C.UTF-8", **{n: stand_in.env[n] for n in ("PATH", "FAKE_DOCKER", "DOCKER_HOST", "CLAUDE_SANDBOX_BROKER", "CLAUDE_SANDBOX_NETWORK_RANGE")})
    prepare(home, base)
    gives = TokenBroker(home)  # run.sh its token (SEC-125)
    base.update(gives.env)

    class User:
        pass
    u = User()
    u.home, u.tmp, u.folder = home, short_tmp, home / FOLDER

    def env(xdg=None):
        return {**base, **({"XDG_STATE_HOME": str(xdg)} if xdg is not None else {})}

    def asked(op, *args, xdg=None):
        return subprocess.run([sys.executable, "-c", ASK, str(REPO / "src"), op, *map(str, args)], env=env(xdg),
                              cwd=home, capture_output=True, text=True, timeout=90)

    def ask(op, *args, xdg=None):
        done = asked(op, *args, xdg=xdg)
        assert done.returncode == 0, done.stderr[-3000:]
        return json.loads(done.stdout.strip().splitlines()[-1])

    daemons = []

    def serve(xdg=None):
        if manifest(SANDBOX[0]) is None:
            return None
        d = Daemon(home, env(xdg), name=SANDBOX[1], folder=SANDBOX[0])
        daemons.append(d)
        return d.start()

    def run_sh(*args, xdg=None):
        return subprocess.run([str(REPO / "run.sh"), *args], env=env(xdg), cwd=home, capture_output=True, text=True,
                              timeout=90, stdin=subprocess.DEVNULL)
    u.env, u.ask, u.asked, u.run_sh, u.serve = env, ask, asked, run_sh, serve
    yield u
    for d in daemons:
        d.stop()
    drop_block(block)  # and what the test left running: its sessions' holders
    stand_in.close()
    gives.close()


def elsewhere(user, name):
    path = user.tmp / name
    path.mkdir(exist_ok=True)
    return path


# --- INST-141 --------------------------------------------------------------------------------------

def test_INST_141_run_sh_reaches_the_session_daemon_at_its_address_whatever_XDG_STATE_HOME_says(user):
    """INST-141, SVC-71: run.sh with XDG_STATE_HOME set elsewhere reaches the session daemon at the sandbox service's
    address; $HOME/.local/state/claude-sandbox/sessions is its folder (mode 0700, no socket of its own in it), and
    nothing of the session daemon's is under XDG_STATE_HOME."""
    xdg = elsewhere(user, "xdg")
    user.serve(xdg=xdg)
    done = user.run_sh("--list", xdg=xdg)
    assert done.returncode == 0, done.stderr[-3000:]
    assert stat.S_IMODE(user.folder.stat().st_mode) == 0o700
    assert not list(user.tmp.rglob("daemon.sock")), "SVC-12: a daemon.sock"
    assert not (xdg / "claude-sandbox/sessions").exists()


def test_INST_141_a_held_sessions_folder_is_under_HOME_whatever_XDG_STATE_HOME_says(user):
    """INST-141: a session started by a process of the driver interface (as the web UI server or the
    orchestrator driver starts one) with XDG_STATE_HOME set elsewhere is kept in a folder of its own
    under $HOME/.local/state/claude-sandbox/sessions."""
    xdg = elsewhere(user, "xdg")
    user.serve(xdg=xdg)
    s = user.ask("start", user.home, "0a1b2c", xdg=xdg)
    assert (user.folder / s["id"]).is_dir(), f"no folder of session {s['id']} in {user.folder}"
    assert not (xdg / "claude-sandbox/sessions").exists()


# --- INST-142 --------------------------------------------------------------------------------------

def named(said: str) -> None:
    """SVC-08: the error names the sandbox service, its address and the two commands that say more, as of any service."""
    assert all(command in said for command in where_to_look("sandbox")) and "systemctl --user" not in said, f"SVC-08: the error does not say where to look:\n{said}"
    where = shown(addresses(os.environ[ADDRESSES])["sandbox"])
    assert where in said, f"SVC-08: the error does not name the address {where}:\n{said}"


def session_daemons(user) -> list[int]:
    """Every process of the test's that is a session daemon: of the sandbox service's command."""
    found = []
    for pid in strays(os.environ[ADDRESSES]):
        try:
            argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if any(a.endswith(b"services/sandbox/host/daemon.py") for a in argv):
            found.append(pid)
    return found


def test_INST_142_SVC_08_without_the_sandbox_services_daemon_run_sh_fails_saying_where_to_look_and_starts_none(user):
    """INST-142, SVC-08: no session daemon answers for HOME: `run.sh --list` fails, with an error
    message naming the sandbox service and where to look, within 10 s of its
    first try (and a little time), and no session daemon has been started, then or a little later."""
    import time
    began = time.monotonic()
    done = user.run_sh("--list")
    took = time.monotonic() - began
    said = done.stdout + done.stderr
    assert done.returncode != 0, f"INST-142: run.sh --list answered without the sandbox service:\n{said}"
    named(said)
    assert took < 30, f"SVC-08: run.sh took {took:.0f} s to give up"
    time.sleep(2)
    assert session_daemons(user) == [], f"INST-142: a session daemon was started: {session_daemons(user)}"


def test_INST_142_SVC_08_a_driver_process_without_the_sandbox_services_daemon_fails_and_starts_none(user):
    """INST-142, SVC-08: a process of the user's that needs the session daemon (the driver interface's
    sessions, as the web UI server asks it) with none answering: it fails saying where to look and starts
    no session daemon."""
    import time
    done = user.asked("list")
    said = done.stdout + done.stderr
    assert done.returncode != 0, f"INST-142: the driver interface was answered without the sandbox service:\n{said}"
    named(said)
    time.sleep(2)
    assert session_daemons(user) == [], f"INST-142: a session daemon was started: {session_daemons(user)}"


def test_INST_142_processes_of_one_HOME_with_different_XDG_STATE_HOME_reach_the_one_session_daemon(user):
    """INST-142: with the sandbox service's daemon answering for HOME, processes with other
    XDG_STATE_HOMEs (and one with none) use that one: a session one of them started is listed by the
    others, and no second session daemon runs."""
    user.serve()
    s = user.ask("start", user.home, "0a1b2c", xdg=elsewhere(user, "xdg-a"))
    for xdg in (elsewhere(user, "xdg-b"), None):
        assert s["id"] in [it["id"] for it in user.ask("list", xdg=xdg)], f"INST-142: not listed with XDG_STATE_HOME {xdg}"
    # A process the daemon has just forked has its command line until it execs: a second daemon would stay.
    assert until(lambda: len(session_daemons(user)) == 1, 5), session_daemons(user)


def test_INST_142_a_session_started_with_one_XDG_STATE_HOME_is_listed_by_run_sh_with_another(user):
    """INST-142: a session the web UI server's kind of process started (XDG_STATE_HOME one folder) is
    in what `run.sh --list` says with XDG_STATE_HOME another: the same session daemon holds it."""
    user.serve()
    s = user.ask("start", user.home, "0a1b2c", xdg=elsewhere(user, "xdg-a"))
    done = user.run_sh("--list", xdg=elsewhere(user, "xdg-b"))
    assert done.returncode == 0, done.stderr[-3000:]
    rows = [line.split() for line in done.stdout.splitlines()[1:]]
    assert any(row[:1] == [s["id"]] for row in rows), done.stdout
