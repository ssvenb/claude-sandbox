"""Acceptance tests of a run held open on a service by a connection (REQUIREMENTS.md › Services › Runs on a service: SVC-34,
SVC-37, SVC-76, SVC-77, SVC-78, SVC-79), through the service interface's `open_run`, `hold_run` and `close_run`, on the
plugin data service and, for what a close removes, the credentials service: every service has them of the same interface.

The limits are measured so that a slow machine breaks none: what is asserted of a lower bound is the time from before the
event to after what was seen, which can only be longer than the service's own; an upper bound leaves the machine 15 s."""
import os
import shutil
import subprocess
import threading
import time

import pytest

from acceptance.services import DATA, SANDBOX, Executor, Hold, Wire, address_of, ask, close_run, let_go, open_run, token, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

HELD, NEVER, AGAIN = "0a1b2c-1a2b3c4d", "0d1e2f-5e6f7a8b", "0f0f0f-00000000"
CREDENTIALS = "credentials"
SLOW = 15  # seconds a slow machine has beyond a limit


def told(home, op: str, args: dict, identity: str, name: str) -> dict:
    """What a caller of a run is answered. As a run closes the service ends its callers' connections (SVC-35), also one that was just made and has no answer yet: then it is asked once more, on a
    connection of its own, which no close is left to end."""
    for _ in range(3):
        try:
            with Wire(address_of(home, name), token(home, identity)) as w:
                if "ok" in (w.call("hello") or {}) and (said := w.call(op, args)) is not None:
                    return said
        except OSError:
            pass
    raise AssertionError(f"SVC-31: {identity}'s {op} is not answered: its connection ends each time")


def is_open(home, run, name=DATA) -> bool:
    """Whether the run is open: its plugin's request is refused where it is not (SVC-31); the sandbox service says it of the plugins the run started with (WEB-305)."""
    if name == SANDBOX[1]:
        said = ask(home, "run_plugins", {"run": run}, name=name)
        assert "ok" in said, said
        return said["ok"] is not None
    said = told(home, "list", {"scope": "run"}, f"plugin:p@{run}", name)
    assert "ok" in said or said["error"]["kind"] == "refused", said
    return "ok" in said


class Watched(threading.Thread):
    """When the run `run` was last seen open (the request's start), and first seen closed (its end)."""

    def __init__(self, home, run, within: float, name=DATA):
        super().__init__(daemon=True)
        self.home, self.of, self.name, self.within, self.last_open, self.closed = home, run, name, within, None, None
        self.start()

    def run(self):
        end = time.monotonic() + self.within
        while time.monotonic() < end:
            asked = time.monotonic()
            if not is_open(self.home, self.of, self.name):
                self.closed = time.monotonic()
                return
            self.last_open = asked
            time.sleep(0.1)


def opened(home, run, hold=True, name=DATA):
    more = {"agent": "mine", "plugins": []} if name == SANDBOX[1] else {}
    said = open_run(home, run, {"HOME": str(home), "RUN_ID": run[:6], "ENABLED_PLUGINS": "p"}, name, hold=hold, **more)
    assert "ok" in said, f"open_run {run}: {said}"


# --- SVC-76, SVC-78, SVC-27 ----------------------------------------------------------------------------------

def test_SVC_76_SVC_82_hold_run_is_a_stream_of_the_drivers_and_open_run_takes_no_process(data):
    """SVC-76, SVC-27: `hold_run` takes the run's id, streams, and is the driver's alone; SVC-82: open_run takes no
    process ID: one handed is an arg it does not take (SVC-19)."""
    with data.wire() as w:
        ops = w.call("hello")["ok"]["ops"]
    assert ops.get("hold_run") == {"args": {"run": {"type": "string", "required": True}}, "stream": True, "tunnel": False, "callers": ["driver"]}, \
        f"SVC-76: {ops.get('hold_run')}"
    assert "pid" not in ops["open_run"]["args"], f"SVC-82: {ops['open_run']}"
    said = ask(data.home, "open_run", {"run": HELD, "pid": os.getpid(), "env": {}}, name=DATA)
    assert said.get("error", {}).get("kind") == "bad_request" and "pid" in said["error"]["message"], said


def test_SVC_78_taking_hold_of_a_run_that_is_not_open_is_answered_not_found(data):
    """SVC-78: hold_run of a run never opened here, or closed since: the kind `not_found`, naming the run."""
    for when in ("never opened", "closed"):
        if when == "closed":
            opened(data.home, HELD)
            assert "ok" in close_run(data.home, HELD, DATA)
        first = Hold(data.home, HELD, DATA).first
        assert first.get("error", {}).get("kind") == "not_found" and HELD in first["error"]["message"], f"SVC-78: {when}: {first}"


# --- SVC-34 --------------------------------------------------------------------------------------------------

def test_SVC_34_a_run_no_connection_holds_is_closed_between_8_and_10_s_later_and_one_held_again_is_not(data):
    """SVC-34, side by side: a run whose last hold ended, and one that none ever held, are closed 8 to 10 s after (the
    hold's end, open_run); one held by two connections, the first of which ended, and one held again 4 s after its hold
    ended, are open all the while."""
    home = data.home
    twice = "0e0e0e-11111111"
    for run in (HELD, AGAIN, twice):
        opened(home, run)
    second = Hold(home, twice, DATA).ok()
    before_open = time.monotonic()
    opened(home, NEVER, hold=False)
    after_open = time.monotonic()
    before_end = time.monotonic()
    for run in (HELD, AGAIN, twice):
        let_go(home, run, DATA)
    after_end = time.monotonic()
    watching = {run: Watched(home, run, 10 + SLOW) for run in (HELD, NEVER)}
    time.sleep(4)
    held_again = Hold(home, AGAIN, DATA)
    assert "ok" in held_again.first, f"SVC-34: 4 s after its hold ended the run is gone: {held_again.first}"
    try:
        for run, before, after in ((HELD, before_end, after_end), (NEVER, before_open, after_open)):
            w = watching[run]
            w.join()
            assert w.closed is not None, f"SVC-34: {run} still open {10 + SLOW} s after nothing held it"
            assert w.closed - before >= 8, f"SVC-34: {run} closed after {w.closed - before:.1f} s, before its 8 s"
            assert w.last_open is None or w.last_open - after <= 10 + SLOW, f"SVC-34: {run}: {w.last_open - after:.1f} s"
        time.sleep(3)  # past 10 s for the others too
        assert is_open(home, AGAIN), "SVC-34: the run held again was closed"
        assert is_open(home, twice), "SVC-34: a run another connection held was closed"
    finally:
        held_again.let_go()
        second.let_go()


# --- SVC-77 --------------------------------------------------------------------------------------------------

def test_SVC_77_a_run_held_is_not_opened_again_and_one_nobody_holds_is_closed_and_opened_anew(daemon):
    """SVC-77: open_run of a run a connection holds: the kind `conflict`, the open run as it was (its credential there);
    once nothing holds it, open_run closes it (SVC-35: its credentials go) and opens it anew."""
    home, plugin = daemon.home, f"plugin:p@{HELD}"
    said = open_run(home, HELD, {})
    folder = said["ok"]["credentials"]
    assert "ok" in ask(home, "put", {"name": "kept", "data": "k-1"}, plugin, CREDENTIALS)
    again = ask(home, "open_run", {"run": HELD, "env": {}}, name=CREDENTIALS)
    assert again.get("error", {}).get("kind") == "conflict" and HELD in again["error"]["message"], f"SVC-77: {again}"
    with open(os.path.join(folder, "kept")) as f:
        assert f.read() == "k-1", "SVC-77: the open run was touched"
    let_go(home, HELD)
    # The service hears of the connection's end in its own time: refused until then, opened anew after.
    assert until(lambda: "ok" in ask(home, "open_run", {"run": HELD, "env": {}}, name=CREDENTIALS), 5, 0.05), "SVC-77: not opened anew"
    assert not os.path.exists(os.path.join(folder, "kept")), "SVC-35, SVC-77: the run before was not closed"
    assert "ok" in ask(home, "put", {"name": "kept", "data": "k-2"}, plugin, CREDENTIALS)


# --- SVC-37 --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, wait", [(DATA, 90), (SANDBOX[1], 30)], ids=["the plugin data service", "the sandbox service"])
def test_SVC_37_a_daemon_that_starts_again_waits_for_each_runs_process_to_take_hold(request, name, wait):
    """SVC-37: two runs open as the daemon is killed; started again, it has taken back both; one is taken hold of again
    and stays open, the other is closed, though 10 s without a hold close a run otherwise (SVC-34): 90 s after the start of a service that the run reaches only once the sandbox service has connected it (NET-06), and 30 s after the sandbox service's own; not sooner."""
    d = request.getfixturevalue("sandbox" if name == SANDBOX[1] else "data")
    home = d.home

    def there(run: str) -> bool:
        return is_open(home, run, name)
    for run in (HELD, NEVER):
        opened(home, run, name=name)
    d.kill()
    for run in (HELD, NEVER):
        let_go(home, run, name)
    before = time.monotonic()
    d.start()
    watched = Watched(home, NEVER, wait + SLOW + 5, name)
    held = Hold(home, HELD, name).ok()
    try:
        watched.join()
        assert watched.closed is not None, "SVC-37: a run nothing took hold of is still open"
        assert watched.closed - before >= wait - 0.1, f"SVC-37: closed {watched.closed - before:.1f} s after the start"
        assert there(HELD), "SVC-37: the run held again was closed"
    finally:
        held.let_go()


# --- SVC-79 --------------------------------------------------------------------------------------------------

def firewalled() -> bool:
    return shutil.which("iptables") is not None and shutil.which("sudo") is not None \
        and subprocess.run(["sudo", "-n", "iptables", "-L", "-n"], capture_output=True).returncode == 0


class CutOff:
    """The network between a connection of this process's and its service gone: every packet of its port dropped, both ways."""

    def __init__(self, *socks):
        self.rules = [[side, "-i", "lo", "-p", "tcp", way, str(s.getsockname()[1]), "-j", "DROP"]
                      for s in socks for side, way in (("INPUT", "--sport"), ("INPUT", "--dport"))]

    def __enter__(self):
        for rule in self.rules:
            subprocess.run(["sudo", "-n", "iptables", "-I", *rule], check=True, capture_output=True)
        return self

    def __exit__(self, *_):
        for rule in self.rules:
            subprocess.run(["sudo", "-n", "iptables", "-D", *rule], check=False, capture_output=True)


def test_SVC_79_a_peer_whose_network_is_gone_is_taken_as_gone_within_10_s(home):
    """SVC-79: the packets of a run's hold and of a job executor's connection are dropped, so that neither end hears that
    the other is gone: the service takes each connection as ended within 10 s: another executor of that identity is then
    taken (JOB-10), and the run is closed within 10 s more (SVC-34). Needs iptables and sudo (CI's runner has both)."""
    if not firewalled():
        if os.environ.get("CI"):
            pytest.fail("no iptables with sudo on CI's runner")
        pytest.skip("no iptables with sudo here")
    from acceptance.services import Daemon
    d = Daemon(home)
    try:
        d.start()
        assert "ok" in open_run(home, HELD, {}, hold=False)
        assert "ok" in ask(home, "put", {"name": "x", "data": "y"}, f"plugin:p@{HELD}", CREDENTIALS)
        held, executor = Hold(home, HELD).ok(), Executor(home, CREDENTIALS, f"executor@{HELD}").ok()
        with CutOff(held.wire.sock, executor.wire.sock):
            cut = time.monotonic()

            def taken():
                other = Executor(home, CREDENTIALS, f"executor@{HELD}")
                other.close()
                return "ok" in other.first
            assert until(taken, 10 + SLOW, 0.5), f"SVC-79: the executor's connection still counts {time.monotonic() - cut:.0f} s on"
            assert until(lambda: told(home, "put", {"name": "x", "data": "y"}, f"plugin:p@{HELD}", CREDENTIALS).get("error"), 20 + SLOW, 0.5), \
                "SVC-79, SVC-34: the run whose process is cut off is still open"
    finally:
        d.stop()


def test_SVC_71_the_service_answers_where_the_hold_was_all_along(data):
    """SVC-76: a hold is a connection to the service's address, as every other request's."""
    opened(data.home, HELD)
    from acceptance.services import HOLDS
    held = HOLDS[(str(data.home), DATA, HELD)]
    assert held.wire.sock.getpeername() == address_of(data.home, DATA)
    assert not held.ended.is_set()
