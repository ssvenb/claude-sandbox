"""The polling service as a process of its own (daemon.py's main, as its unit starts it) with a job
command of the test's own: what a job worker leaves behind is killed with it, and a filter's jq
with the service."""
import builtins
import os
import signal
import subprocess

import pytest
from support.poll import Served, endless, jq_of, pushed, until


@pytest.fixture
def started(short_tmp, monkeypatch):
    """`started()`: a client of a service of its own process (support.poll.Served: started as its
    unit starts it) over a world (`.world`), whose daemon is `.served.daemon`."""
    served = Served(short_tmp, monkeypatch)

    def make():
        return served.client()
    make.world, make.served = served.world, served
    yield make
    served.stop()


def pid_of(started) -> int:
    return started.served.daemon.proc.pid


def gone(pid) -> bool:
    """Whether a process is gone, or a zombie no one reaped. Reaped before the open: no such file;
    after it, before the read: ESRCH (#333)."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] == "Z"
    except (FileNotFoundError, ProcessLookupError):
        return True


def test_a_process_reaped_between_gone_opening_its_stat_and_reading_it_is_gone(monkeypatch):
    """#333: /proc/PID/stat opened while the process lives and read once it is reaped fails with
    ESRCH (ProcessLookupError), not FileNotFoundError: that, too, is a process gone."""
    child = subprocess.Popen(["sleep", "60"])

    def opened_then_reaped(path, *args, **kwargs):
        f = builtins.open(path, *args, **kwargs)
        child.kill()
        child.wait()
        return f
    monkeypatch.setitem(globals(), "open", opened_then_reaped)
    try:
        assert gone(child.pid)
    finally:
        child.kill()
        child.wait()


def test_what_a_call_left_behind_of_another_session_is_killed_with_its_worker(started):
    """POLL-36, POLL-37, SEC-30: a process a source's call started in a session of its own and left
    running goes once the source's job worker ends (no want names the source), killed with it."""
    world = started.world
    world.project()
    escaped = world.tmp / "escaped"
    world.data["source"]["p/lister/pulls"] = {"ok": {"lists": []}, "escape": str(escaped)}
    world.save()
    c = started()
    c.refresh("p")
    pid = int(escaped.read_text())
    until(lambda: gone(pid), timeout=10)
    assert c.get("p")["described"] is True  # the service, for all that, serves on


def jq_running(pid) -> list[int]:
    return [j for j in jq_of(pid) if not gone(j)]


def test_a_worker_ending_spares_another_running_call_and_the_services_own_jq(started):
    """POLL-11, POLL-36: a job worker that left a process behind ends while another source's call
    runs and a filter's jq runs: the process left is killed, the running call answers, the jq runs
    on to its own timeout."""
    world = started.world
    endless(world, "p")
    world.project("q", sources=(("x", "esc", 3600), ("x", "slow", 3600)))
    escaped = world.tmp / "escaped"
    world.data["source"]["q/x/esc"] = {"ok": {"lists": []}, "escape": str(escaped)}
    world.data["source"]["q/x/slow"]["sleep"] = 1  # within its timeout (2 s)
    world.save()
    c = started()
    held = c.hold()
    held.subscribe("p")
    service = pid_of(started)
    until(lambda: jq_running(service), timeout=10)
    view = c.refresh("q")  # its esc's worker ends (no want names it) while its slow runs
    assert gone(int(escaped.read_text())) or until(lambda: gone(int(escaped.read_text())))
    assert view["notes"] == [] and view["lists"] == [{"title": "slow", "items": [{"title": "x/slow", "url": "u"}]}]
    view = pushed(held, lambda v: v["described"], within=15)
    assert view is not None and view["notes"] == ["b's map filter failed: it ran longer than 5 s"]  # not killed with the worker
    held.close()


def test_a_filters_jq_does_not_outlive_the_service(started):
    """However the service leaves (SIGTERM, as systemd stops it), the jq of a filter that never ends
    is killed with it."""
    world = started.world
    endless(world)
    c = started()
    held = c.hold()
    held.want("p")
    service = pid_of(started)
    [jq] = until(lambda: jq_running(service), timeout=10)
    held.close()
    os.kill(service, signal.SIGTERM)
    until(lambda: gone(service), timeout=10)
    try:
        until(lambda: gone(jq), timeout=2)  # well before its 5 s: nothing holds it to them any more
    except AssertionError:
        os.kill(jq, signal.SIGKILL)
        raise
