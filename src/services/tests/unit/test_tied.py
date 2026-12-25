"""src/services/sandbox/host/daemon.py: the containers tied to a run's session (SBX-13..SBX-16) and what a
closing run may still ask, the runtime port a stand-in; the service in this process, in a HOME of its own."""
import json
import threading
import time

import pytest

from acceptance.services import Executor, token
from interfaces.service.host.client import Error
from interfaces.service.host.sandbox import RunSandbox
from orchestration.host import Failed, NotFound, Overflow
from services.sandbox.host import daemon as sandbox_daemon

RUN = "abc123-0f0f0f0f"


class Runtime:
    """The runtime port: `.there` the containers, `.asked` every operation but the lists of volumes and networks the service
    tidies by (there are none) and its look at a container; `.on` {operation: fn(args)} in place of what it does."""

    def __init__(self):
        self.there, self.asked, self.on, self.how = set(), [], {}, {}

    def __call__(self, env=None):
        return self

    def ask(self, op, args, **how):
        if op in ("volume.list", "network.list"):
            return []
        if op == "workload.inspect":  # as a run opens (INST-147)
            if args["name"] not in self.there:
                raise NotFound("none")
            return {"state": "running"}
        self.asked.append((op, args.get("name")))
        self.how = how
        if op in self.on:
            return self.on[op](args)
        if op == "workload.run":
            self.there.add(args["name"])
            return args["name"]
        if op == "workload.remove":
            gone = args["name"] in self.there
            self.there.discard(args["name"])
            return gone
        return op


@pytest.fixture
def runtime(monkeypatch):
    found = Runtime()
    monkeypatch.setattr(sandbox_daemon, "Runtime", found)
    monkeypatch.setattr(sandbox_daemon, "UNTIE", 0.5)
    return found


class Daemon:
    def __init__(self, home, env, serve):
        self.home, self.env = home, env
        self.svc = serve(sandbox_daemon.Sandbox())
        self.driver = RunSandbox(None, env)

    def open(self, run=RUN, **more):
        self.driver.open_run(run, self.env, plugins=[], agent="a", **more)
        return self.plugin("p", run)

    def plugin(self, name, run=RUN):
        return RunSandbox(token(self.home, f"plugin:{name}@{run}"), self.env)

    def tied(self):
        """What the service keeps of the containers tied to the run's session, None for nothing."""
        found = self.svc.store.ask("record.get", {"collection": "tied", "key": [RUN]})
        return found and found["value"]


@pytest.fixture
def daemon(home, env, serve, runtime):
    return Daemon(home, env, serve)


def until(test, within=5):
    end = time.monotonic() + within
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.02)
    return False


SPEC = {"name": "demo", "image": "claude-agent:x"}


def refused(call, kind="refused"):
    with pytest.raises(Error) as raised:
        call()
    assert raised.value.kind == kind, raised.value
    return raised.value.message


def test_a_container_is_tied_before_it_starts_and_untied_where_it_does_not(daemon, runtime):
    """A daemon that goes while it starts one still finds it (SBX-15)."""
    p = daemon.open()
    held = []

    def failing(args):
        held.append(daemon.tied())
        raise Failed("no space")
    runtime.on["workload.run"] = failing
    assert refused(lambda: p.register_container(SPEC), "failed") == "no space"
    assert held == [{"demo": f"plugin:p@{RUN}"}] and daemon.tied() == {}


def test_a_name_another_plugin_of_the_run_registered_is_refused(daemon, runtime):
    daemon.open().register_container(SPEC)
    assert "plugin:p@" in refused(lambda: daemon.plugin("q").register_container(SPEC))
    assert runtime.asked == [("workload.run", "demo")]


def test_a_spec_that_is_no_workload_is_refused_asking_nothing(daemon, runtime):
    p = daemon.open()
    assert "remove" in refused(lambda: p.register_container({**SPEC, "remove": True}))
    assert runtime.asked == []


def test_SBX_16_a_session_that_ends_while_its_container_starts_leaves_none(daemon, runtime):
    p, starting, go = daemon.open(), threading.Event(), threading.Event()

    def slow(args):
        starting.set()
        go.wait(5)
        runtime.there.add(args["name"])
        return args["name"]
    runtime.on["workload.run"] = slow
    said = []
    asking = threading.Thread(target=lambda: said.append(refused(lambda: p.register_container(SPEC))))
    asking.start()
    assert starting.wait(5)
    daemon.driver.close_run(RUN)
    go.set()
    asking.join(5)
    assert "has ended" in said[0] and runtime.there == set()


def test_a_removal_that_fails_is_tried_again_and_its_run_is_closed_meanwhile(daemon, runtime):
    """SBX-14: close_run answers after UNTIE seconds at most; the container is still removed."""
    daemon.open().register_container(SPEC)
    fails = [Failed("no daemon")] * 2

    def flaky(args):
        if fails:
            raise fails.pop()
        runtime.there.discard(args["name"])
        return True
    runtime.on["workload.remove"] = flaky
    began = time.monotonic()
    daemon.driver.close_run(RUN)
    assert time.monotonic() - began < 2 and runtime.there == {"demo"}
    assert daemon.tied() == {"demo": f"plugin:p@{RUN}"}  # till it is gone: what a daemon started meanwhile goes by
    assert until(lambda: runtime.there == set() and not daemon.svc.run_dir(RUN).exists())


def test_SBX_15_what_a_daemon_left_as_it_went_while_removing_is_removed_by_the_next(home, env, serve, runtime):
    folder = home / ".local/state/claude-sandbox/sessions/runs" / RUN
    folder.mkdir(parents=True, mode=0o700)
    folder.parent.parent.chmod(0o700)
    (folder / "tied.json").write_text(json.dumps({"demo": f"plugin:p@{RUN}"}))
    runtime.there.add("demo")
    Daemon(home, env, serve)
    assert until(lambda: runtime.there == set() and not folder.exists())


def test_a_run_whose_job_still_ends_may_ask_the_runtime_but_register_nothing(daemon, runtime):
    """MIR-04: an exit hook removes the run's mirror in a container; SBX-16."""
    p = daemon.open(executor=["true"])  # the test plays it: its job has not ended until it says so
    executor = Executor(daemon.home, "sandbox", f"executor@{RUN}").ok()
    job = executor.job()
    closing = threading.Thread(target=daemon.driver.close_run, args=(RUN,))
    closing.start()
    assert until(lambda: RUN not in daemon.svc.runs and RUN in daemon.svc.ending)
    assert p.runtime("workload.list") == "workload.list"
    assert "has ended" in refused(lambda: p.register_container(SPEC))
    refused(lambda: p.pass_value("X", "1"))
    assert closing.is_alive()
    executor.tell(job, exit=0, last=True)
    closing.join(10)
    assert not closing.is_alive()
    refused(lambda: p.runtime("workload.list"))
    executor.close()


@pytest.mark.parametrize("raised, kind", [(NotFound("x"), "not_found"), (Failed("x"), "failed"), (Overflow(), "too_large")])
def test_the_ports_errors_are_the_wires(daemon, runtime, raised, kind):
    def failing(args):
        raise raised
    runtime.on["workload.exec"] = failing
    refused(lambda: daemon.open().runtime("workload.exec", {"name": "x", "command": ["y"]}), kind)
    assert runtime.how["limit"] == 64 << 20 and callable(runtime.how["gone"])


def test_the_driver_asks_whether_the_runtime_answers_and_removes_a_container(daemon, runtime):
    assert daemon.driver.runtime_ready() is True
    runtime.there.add("sandbox-abc123")
    assert daemon.driver.remove_container("sandbox-abc123") is True and daemon.driver.remove_container("sandbox-abc123") is False

    def failing(args):
        raise Failed("no daemon")
    runtime.on["runtime.info"] = failing
    assert daemon.driver.runtime_ready() is False
    daemon.open()
    refused(lambda: daemon.plugin("p").runtime_ready())
