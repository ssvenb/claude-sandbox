"""Acceptance tests of REQUIREMENTS.md › Installation and running › Sessions: where the session daemon
is (INST-141) and that a HOME has one (INST-142).

Through the processes that reach it: run.sh itself (`run.sh --list`), and a process of its own that
asks the driver interface for this user's session daemon (`sessions.connect()`, what the web UI
server, the delegation service and a run's host stages ask), each with its own environment. Each
test has a HOME of its own (never yours) and sets XDG_STATE_HOME to folders of its own: the session
daemon must follow HOME alone."""
import json
import os
import stat
import subprocess
import sys

import pytest
from support.harness import REPO, host_environment

SOCKET = ".local/state/claude-sandbox/sessions"

# A process of the user's that needs the session daemon: the driver interface's, as a driver asks it.
ASK = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from interfaces.driver.host import sessions
op = sys.argv[2]
held = sessions.connect()
if op == "hello":
    got = held.call("hello")
elif op == "start":
    cwd, run_id = sys.argv[3], sys.argv[4]
    got = held.start(argv=[sys.executable, "-c", "import time; time.sleep(120)"], cwd=cwd, ui="chat", run_id=run_id,
                     key=f"{cwd}/{run_id}", meta={"project": "", "role": "coder"})["session"]
else:
    got = held.list()
print(json.dumps(got))
"""


@pytest.fixture
def user(short_tmp):
    """`user.env(xdg)`: the environment of a process of one user, HOME `user.home` (a short path of
    the test's own), XDG_STATE_HOME `xdg` (None: unset); `user.ask(op, *args, xdg=)`: what the driver
    interface's session daemon answers such a process; `user.run_sh(*args, xdg=)`: run.sh so. Every
    session daemon a test may have started (under HOME, or under a test's XDG_STATE_HOME) is
    stopped at the end."""
    home = short_tmp / "h"
    home.mkdir()
    base = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "SANDBOX_")) and k != "INVOCATION_ID"}
    base.update(HOME=str(home), CLAUDE_SANDBOX_BROKER="", SANDBOX_SESSIONS_IDLE="30", LANG="C.UTF-8")
    host_environment(home, base)

    class User:
        pass
    u = User()
    u.home, u.tmp, u.folder = home, short_tmp, home / SOCKET

    def env(xdg=None):
        return {**base, **({"XDG_STATE_HOME": str(xdg)} if xdg is not None else {})}

    def ask(op, *args, xdg=None):
        done = subprocess.run([sys.executable, "-c", ASK, str(REPO / "src"), op, *map(str, args)], env=env(xdg),
                              cwd=home, capture_output=True, text=True, timeout=90)
        assert done.returncode == 0, done.stderr[-3000:]
        return json.loads(done.stdout.strip().splitlines()[-1])

    def run_sh(*args, xdg=None):
        return subprocess.run([str(REPO / "run.sh"), *args], env=env(xdg), cwd=home, capture_output=True, text=True,
                              timeout=90, stdin=subprocess.DEVNULL)
    u.env, u.ask, u.run_sh = env, ask, run_sh
    yield u
    stop = ("import sys; sys.path.insert(0, sys.argv[1])\n"
            "from interfaces.driver.host import sessions\n"
            "held = sessions.connect(sys.argv[2]); held.spawn = False\n"
            "try:\n    [held.remove(s['id']) for s in held.list()]\nexcept Exception: pass\n"
            "try:\n    held.shutdown()\nexcept Exception: pass\n")
    for sock in [*short_tmp.rglob("daemon.sock")]:
        if sock.parent.name == "sessions":
            subprocess.run([sys.executable, "-c", stop, str(REPO / "src"), str(sock.parent)], env=env(),
                           capture_output=True, timeout=60, check=False)


def elsewhere(user, name):
    path = user.tmp / name
    path.mkdir(exist_ok=True)
    return path


# --- INST-141 --------------------------------------------------------------------------------------

def test_INST_141_run_sh_reaches_the_session_daemon_under_HOME_whatever_XDG_STATE_HOME_says(user):
    """INST-141: run.sh with XDG_STATE_HOME set elsewhere: the session daemon's socket is
    $HOME/.local/state/claude-sandbox/sessions/daemon.sock, that folder mode 0700, and nothing of
    the session daemon's is under XDG_STATE_HOME."""
    xdg = elsewhere(user, "xdg")
    done = user.run_sh("--list", xdg=xdg)
    assert done.returncode == 0, done.stderr[-3000:]
    sock = user.folder / "daemon.sock"
    assert sock.is_socket(), (f"no session daemon socket at {sock}; under XDG_STATE_HOME: "
                              f"{sorted(str(p.relative_to(xdg)) for p in xdg.rglob('*'))}")
    assert stat.S_IMODE(user.folder.stat().st_mode) == 0o700
    assert not (xdg / "claude-sandbox/sessions").exists()


def test_INST_141_a_held_sessions_folder_is_under_HOME_whatever_XDG_STATE_HOME_says(user):
    """INST-141: a session started by a process of the driver interface (as the web UI server or the
    delegation service starts one) with XDG_STATE_HOME set elsewhere is kept in a folder of its own
    under $HOME/.local/state/claude-sandbox/sessions."""
    xdg = elsewhere(user, "xdg")
    s = user.ask("start", user.home, "0a1b2c", xdg=xdg)
    assert (user.folder / "daemon.sock").is_socket(), f"no session daemon socket under {user.folder}"
    assert (user.folder / s["id"]).is_dir(), f"no folder of session {s['id']} in {user.folder}"
    assert not (xdg / "claude-sandbox/sessions").exists()


# --- INST-142 --------------------------------------------------------------------------------------

def test_INST_142_processes_of_one_HOME_with_different_XDG_STATE_HOME_reach_one_session_daemon(user):
    """INST-142: while a session daemon answers for HOME, processes with other XDG_STATE_HOMEs (and
    one with none) use that one: each is answered by the same process, and no second session
    daemon's socket appears anywhere."""
    first = user.ask("hello", xdg=elsewhere(user, "xdg-a"))
    others = [user.ask("hello", xdg=elsewhere(user, "xdg-b"))["pid"], user.ask("hello")["pid"]]
    assert others == [first["pid"]] * 2, f"answered by session daemons {first['pid']} and {others}"
    socks = sorted(str(p.relative_to(user.tmp)) for p in user.tmp.rglob("daemon.sock") if p.parent.name == "sessions")
    assert socks == [f"h/{SOCKET}/daemon.sock"], socks


def test_INST_142_a_session_started_with_one_XDG_STATE_HOME_is_listed_by_run_sh_with_another(user):
    """INST-142: a session the web UI server's kind of process started (XDG_STATE_HOME one folder) is
    in what `run.sh --list` says with XDG_STATE_HOME another: the same session daemon holds it."""
    s = user.ask("start", user.home, "0a1b2c", xdg=elsewhere(user, "xdg-a"))
    done = user.run_sh("--list", xdg=elsewhere(user, "xdg-b"))
    assert done.returncode == 0, done.stderr[-3000:]
    rows = [line.split() for line in done.stdout.splitlines()[1:]]
    assert any(row[:1] == [s["id"]] for row in rows), done.stdout
