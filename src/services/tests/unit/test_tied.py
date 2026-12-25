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
    """The runtime port: `.there` the containers, {name: its labels}, each known by its name and by its id (its name after "id-"), `.asked` every operation but the lists of volumes and networks the service
    tidies by (there are none) and its look at a container; `.on` {operation: fn(args)} in place of what it does."""

    def __init__(self):
        self.there, self.asked, self.on, self.how = {}, [], {}, {}

    def __call__(self, env=None):
        return self

    def ask(self, op, args, **how):
        if op in ("volume.list", "network.list"):
            return []
        if op == "workload.inspect":  # as a run opens (INST-147), and before a container is touched (SBX-43)
            if args["name"].removeprefix("id-") not in self.there:
                raise NotFound(f"no such container: {args['name']}")
            return self.one(args["name"].removeprefix("id-"))
        self.asked.append((op, args.get("name")))
        self.how = how
        if op in self.on:
            return self.on[op](args)
        if op == "workload.run":
            if args["name"] in self.there:
                raise Failed(f"the name {args['name']} is in use")
            self.there[args["name"]] = args.get("labels") or {}
            return args["name"]
        if op == "workload.remove":
            return self.there.pop(args["name"].removeprefix("id-"), None) is not None
        if op == "workload.list":
            return [self.one(name) for name in self.there]
        return op

    def one(self, name):
        return {"id": f"id-{name}", "name": name, "state": "running", "labels": self.there[name]}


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
    assert held == [{"demo": {"by": f"plugin:p@{RUN}"}}] and daemon.tied() == {}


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
        runtime.there[args["name"]] = args["labels"]
        return args["name"]
    runtime.on["workload.run"] = slow
    said = []
    asking = threading.Thread(target=lambda: said.append(refused(lambda: p.register_container(SPEC))))
    asking.start()
    assert starting.wait(5)
    daemon.driver.close_run(RUN)
    go.set()
    asking.join(5)
    assert "has ended" in said[0] and runtime.there == {}


def test_a_removal_that_fails_is_tried_again_and_its_run_is_closed_meanwhile(daemon, runtime):
    """SBX-14: close_run answers after UNTIE seconds at most; the container is still removed."""
    daemon.open().register_container(SPEC)
    fails = [Failed("no daemon")] * 2

    def flaky(args):
        if fails:
            raise fails.pop()
        return runtime.there.pop(args["name"].removeprefix("id-"), None) is not None
    runtime.on["workload.remove"] = flaky
    began = time.monotonic()
    daemon.driver.close_run(RUN)
    assert time.monotonic() - began < 2 and set(runtime.there) == {"demo"}
    assert daemon.tied() == {"demo": {"by": f"plugin:p@{RUN}"}}  # till it is gone: what a daemon started meanwhile goes by
    assert until(lambda: runtime.there == {} and not daemon.svc.run_dir(RUN).exists())


def test_SBX_15_what_a_daemon_left_as_it_went_while_removing_is_removed_by_the_next(home, env, serve, runtime):
    folder = home / ".local/state/claude-sandbox/sessions/runs" / RUN
    folder.mkdir(parents=True, mode=0o700)
    folder.parent.parent.chmod(0o700)
    (folder / "tied.json").write_text(json.dumps({"demo": f"plugin:p@{RUN}"}))
    runtime.there["demo"] = {}  # and it was one of before part 4.3a: its record a text, its container without a label
    Daemon(home, env, serve)
    assert until(lambda: runtime.there == {} and not folder.exists())


def test_a_run_whose_job_still_ends_may_ask_the_runtime_but_register_nothing(daemon, runtime):
    """MIR-04: an exit hook removes the run's mirror in a container; SBX-16."""
    p = daemon.open(executor=["true"])  # the test plays it: its job has not ended until it says so
    executor = Executor(daemon.home, "sandbox", f"executor@{RUN}").ok()
    job = executor.job()
    closing = threading.Thread(target=daemon.driver.close_run, args=(RUN,))
    closing.start()
    assert until(lambda: RUN not in daemon.svc.runs and RUN in daemon.svc.ending)
    assert p.runtime("workload.list") == []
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
    p = daemon.open()
    p.register_container({**SPEC, "name": "x"})
    refused(lambda: p.runtime("workload.exec", {"name": "x", "command": ["y"]}), kind)
    assert runtime.how["limit"] == 64 << 20 and callable(runtime.how["gone"])


def test_the_driver_asks_whether_the_runtime_answers_and_removes_a_container(daemon, runtime):
    assert daemon.driver.runtime_ready() is True
    runtime.there["sandbox-abc123"] = {}
    assert daemon.driver.remove_container("sandbox-abc123") is True and daemon.driver.remove_container("sandbox-abc123") is False

    def failing(args):
        raise Failed("no daemon")
    runtime.on["runtime.info"] = failing
    assert daemon.driver.runtime_ready() is False
    daemon.open()
    refused(lambda: daemon.plugin("p").runtime_ready())


# --- SBX-43: a run's code reaches its run's own containers alone -------------------------------------------------------------

ASKS = [("workload.exec", {"command": ["cat", "/key"]}), ("workload.inspect", {}), ("workload.log", {}), ("workload.remove", {})]


def test_SBX_43_a_run_reaches_the_containers_tied_to_it_by_their_names(daemon, runtime):
    p, q = daemon.open(), daemon.plugin("q")
    p.register_container(SPEC)
    for op, more in ASKS[:3]:
        said = q.runtime(op, {"name": "demo", **more})  # whichever of its plugins started it
        assert said["name"] == "demo" if op == "workload.inspect" else said == op and runtime.asked[-1] == (op, "id-demo")
    assert [c["name"] for c in q.runtime("workload.list")] == ["demo"]
    assert q.runtime("workload.remove", {"name": "demo"}) is True and runtime.there == {}
    assert refused(lambda: q.runtime("workload.inspect", {"name": "demo"}), "not_found") == "no such container: demo"  # it is gone


@pytest.mark.parametrize("whose", ["a service's", "another run's", "started with workload.run", "none's", "one's own by its id"])
def test_SBX_43_any_other_container_is_answered_as_one_that_is_not_there_and_left_alone(daemon, runtime, whose):
    p, other = daemon.open(), daemon.open("ffffff-00000000")
    p.register_container(SPEC)
    other.register_container({**SPEC, "name": "theirs"})
    p.runtime("workload.run", {**SPEC, "name": "untied", "labels": {"claude-sandbox.tied": RUN}})  # whatever a plugin labels it with
    runtime.there["stack-agent-1"] = {"claude-sandbox.log": ""}
    name = {"a service's": "stack-agent-1", "another run's": "theirs", "started with workload.run": "untied", "none's": "nothing", "one's own by its id": "id-demo"}[whose]
    before, asked = dict(runtime.there), len(runtime.asked)
    for op, more in ASKS[:3]:
        assert refused(lambda: p.runtime(op, {"name": name, **more}), "not_found") == f"no such container: {name}"
    assert p.runtime("workload.remove", {"name": name}) is False
    assert [c["name"] for c in p.runtime("workload.list")] == ["demo"]
    assert runtime.there == before and [a for a in runtime.asked[asked:] if a[0] != "workload.list"] == []


def test_SBX_43_the_words_are_the_ports_own_for_one_that_is_not_there():
    from orchestration.host import docker
    from sandbox_api import NoSuchContainer
    with pytest.raises(NotFound) as e, docker._errors():
        raise NoSuchContainer("no such container: x")
    assert sandbox_daemon.nowhere("x").message == str(e.value)


def test_SBX_43_a_name_that_is_a_services_is_not_had_by_registering_it(daemon, runtime):
    """Regression: the name was tied before the container started, so that the service's was the run's meanwhile, and removed with it."""
    p = daemon.open()
    runtime.there["stack-agent-1"] = {"claude-sandbox.log": ""}
    seen, start = [], runtime.ask

    def meanwhile(args):
        for op, more in ASKS:
            try:
                seen.append(p.runtime(op, {"name": "stack-agent-1", **more}))
            except Error as e:
                seen.append(e.kind)
        raise Failed("the name stack-agent-1 is in use")
    runtime.on["workload.run"] = meanwhile
    assert refused(lambda: p.register_container({**SPEC, "name": "stack-agent-1"}), "failed") == "the name stack-agent-1 is in use"
    assert seen == ["not_found"] * 3 + [False] and daemon.tied() == {} and start is not None
    daemon.driver.close_run(RUN)
    time.sleep(0.2)
    assert set(runtime.there) == {"stack-agent-1"} and "workload.remove" not in [op for op, _ in runtime.asked]


def test_SBX_43_a_daemon_that_went_as_it_started_one_leaves_what_has_the_name_to_whoever_it_is(home, env, serve, runtime):
    folder = home / ".local/state/claude-sandbox/sessions/runs" / RUN
    folder.mkdir(parents=True, mode=0o700)
    folder.parent.parent.chmod(0o700)
    (folder / "tied.json").write_text(json.dumps({"stack-agent-1": {"by": f"plugin:p@{RUN}"}, "stack-poll-1": f"plugin:p@{RUN}", "demo": {"by": f"plugin:p@{RUN}"}}))
    runtime.there.update({"stack-agent-1": {"claude-sandbox.log": ""}, "stack-poll-1": {"claude-sandbox.log": ""}, "demo": {"claude-sandbox.tied": RUN}})
    Daemon(home, env, serve)
    assert until(lambda: not folder.exists()) and set(runtime.there) == {"stack-agent-1", "stack-poll-1"}


def test_SBX_43_two_calls_at_once_for_one_name_leave_the_container_of_the_last_tied(daemon, runtime):
    p, starting = daemon.open(), threading.Barrier(2, timeout=0.3)

    def slow(args):
        try:
            starting.wait()  # the other is not here too
            both.append(1)
        except threading.BrokenBarrierError:
            pass
        if args["name"] in runtime.there:
            raise Failed("the name is in use")
        runtime.there[args["name"]] = args["labels"]
        return args["name"]
    both, said = [], []
    runtime.on["workload.run"] = slow
    asking = [threading.Thread(target=lambda: said.append(p.register_container(SPEC))) for _ in range(2)]
    for one in asking:
        one.start()
    for one in asking:
        one.join(10)
    assert said == ["demo", "demo"] and not both and daemon.tied() == {"demo": {"by": f"plugin:p@{RUN}"}} and set(runtime.there) == {"demo"}
    daemon.driver.close_run(RUN)
    assert until(lambda: runtime.there == {})
