"""The polling service as a process of its own (daemon.py's main, started by its client) with a job
command of the test's own: what a job leaves behind is killed, and a client of newer code has an
older service make way."""
import os
import time

import pytest
from support.poll import World, until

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
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    with open(f"/proc/{pid}/stat") as f:
        return f.read().rsplit(")", 1)[1].split()[0] == "Z"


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
