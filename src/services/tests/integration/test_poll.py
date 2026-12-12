"""The polling service as a process of its own (daemon.py's main, started by its client) with a job
command of the test's own: what a job leaves behind is killed, and a client of newer code has an
older service make way."""
import builtins
import os
import signal
import subprocess

import pytest
from support.poll import World, endless, jq_of, pushed, until

from services.poll.host import client as poll_client
from services.poll.host import daemon


@pytest.fixture
def started(short_tmp, monkeypatch):
    """`started()`: a client of a service of its own process (started on first use) over a world."""
    world = World.made(short_tmp, monkeypatch)
    monkeypatch.setenv("SANDBOX_POLL_IDLE", "30")
    clients = []

    def make():
        c = poll_client.Client(short_tmp / "poll", job=world.job, hello=world.data["paths"])
        clients.append(c)
        return c
    make.world = world
    yield make
    for c in clients[-1:]:
        c.spawn = False
        try:
            c.shutdown()
        except poll_client.Failed:
            pass


def pid_of(c) -> int:
    conn = c._dial()
    try:
        return c._greet(conn)[1]["pid"]
    finally:
        conn.close()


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


def test_what_a_job_left_behind_of_another_session_is_killed(started):
    """SEC-30: the service is the subreaper of its jobs; a process a job started in a session of its
    own and left running becomes the service's, which kills it."""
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


def test_a_client_of_newer_code_has_an_older_service_make_way(started, monkeypatch):
    """As with the session daemon: other code's stamp, and the service there leaves for a new one,
    which knows no view (POLL-20)."""
    world = started.world
    world.project()
    c = started()
    c.refresh("p")
    old = pid_of(c)
    monkeypatch.setattr(daemon, "stamp", lambda: "newer")
    newer = started()
    assert newer.get("p")["described"] is False
    assert pid_of(newer) != old
    until(lambda: gone(old), timeout=10)


def jq_running(pid) -> list[int]:
    return [j for j in jq_of(pid) if not gone(j)]


def test_the_sweep_spares_a_running_job_and_the_services_own_jq(started):
    """SEC-30: a job that leaves a process behind ends while another job runs and a filter's jq
    runs: the process left is killed, the running job answers, the jq runs on to its own timeout."""
    world = started.world
    endless(world, "p")
    world.project("q", sources=(("x", "esc", 3600), ("x", "slow", 3600)))
    escaped = world.tmp / "escaped"
    world.data["source"]["q/x/esc"] = {"ok": {"lists": []}, "escape": str(escaped)}
    world.data["source"]["q/x/slow"]["sleep"] = 2
    world.save()
    c = started()
    held = c.hold()
    held.subscribe("p")
    service = pid_of(c)
    until(lambda: jq_running(service), timeout=10)
    view = c.refresh("q")  # its esc ends (and the sweep runs) while its slow runs
    assert gone(int(escaped.read_text())) or until(lambda: gone(int(escaped.read_text())))
    assert view["notes"] == [] and view["lists"] == [{"title": "slow", "items": [{"title": "x/slow", "url": "u"}]}]
    view = pushed(held, lambda v: v["described"], within=15)
    assert view is not None and view["notes"] == ["b's map filter failed: it ran longer than 5 s"]  # not killed by the sweep
    held.close()


@pytest.mark.parametrize("leave", ["shutdown", "sigterm", "idle"])
def test_a_filters_jq_does_not_outlive_the_service(started, monkeypatch, leave):
    """However the service leaves, the jq of a filter that never ends is killed with it."""
    world = started.world
    endless(world)
    if leave == "idle":
        monkeypatch.setenv("SANDBOX_POLL_IDLE", "1")
    c = started()
    held = c.hold()  # a client connected while its jq starts: the idle time counts from its going
    held.want("p")
    service = pid_of(c)
    [jq] = until(lambda: jq_running(service), timeout=10)
    held.close()
    if leave == "shutdown":
        c.shutdown()
    elif leave == "sigterm":
        os.kill(service, signal.SIGTERM)
    until(lambda: gone(service), timeout=10)
    try:
        until(lambda: gone(jq), timeout=2)  # well before its 5 s: nothing holds it to them any more
    except AssertionError:
        os.kill(jq, signal.SIGKILL)
        raise
