"""src/services/sandbox/host/daemon.py: the containers tied to a run's session (SBX-13..SBX-16) and what a
closing run may still ask, the runtime port a stand-in; the service in this process, in a HOME of its own."""
import json
import os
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
        self.there, self.asked, self.on, self.how, self.lists, self.looked = {}, [], {}, {}, [], []

    def __call__(self, env=None):
        return self

    def ask(self, op, args, **how):
        if op in ("volume.list", "network.list", "image.list") and op not in self.on:
            return []
        if op == "workload.list":
            self.lists.append(args.get("labels") or {})
            return [self.one(name) for name, labels in self.there.items() if (args.get("labels") or {}).items() <= labels.items()]
        if op == "workload.inspect":  # as a run opens (INST-147)
            self.looked.append(args["name"])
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
        if op in ("workload.exec", "workload.log") and args["name"].removeprefix("id-") not in self.there:
            raise NotFound(f"no such container: {args['name']}")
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
    assert held[0]["demo"].keys() == {"by", "mark"} and daemon.tied() == {}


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
    assert daemon.tied() == {"demo": {"by": f"plugin:p@{RUN}", "id": "id-demo"}}  # till it is gone: what a daemon started meanwhile goes by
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


def told(run, name) -> list:
    """What each of ASKS answers of that name: the kind, or the answer."""
    found = []
    for op, more in ASKS:
        try:
            found.append(run.runtime(op, {"name": name, **more}))
        except Error as e:
            assert e.message == f"no such container: {name}"
            found.append(e.kind)
    return found


NOWHERE = ["not_found"] * 3 + [False]


def test_SBX_43_a_run_reaches_the_containers_tied_to_it_by_their_names(daemon, runtime):
    p, q = daemon.open(), daemon.plugin("q")
    p.register_container(SPEC)
    assert q.runtime("workload.exec", {"name": "demo", "command": ["x"]}) == "workload.exec" and runtime.asked[-1] == ("workload.exec", "id-demo")
    assert q.runtime("workload.inspect", {"name": "demo"})["id"] == "id-demo"  # whichever of its plugins started it
    assert [c["name"] for c in q.runtime("workload.list")] == ["demo"]
    assert q.runtime("workload.remove", {"name": "demo"}) is True and runtime.there == {} and told(q, "demo") == NOWHERE


@pytest.mark.parametrize("name", ["stack-agent-1", "theirs", "untied", "nothing", "id-demo", "id-theirs"])
def test_SBX_43_any_other_container_is_answered_as_one_that_is_not_there_and_asked_nothing_of(daemon, runtime, name):
    p, other = daemon.open(), daemon.open("ffffff-00000000")
    p.register_container(SPEC)
    other.register_container({**SPEC, "name": "theirs"})
    p.runtime("workload.run", {**SPEC, "name": "untied", "labels": {"claude-sandbox.probe": "x"}})
    runtime.there["stack-agent-1"] = {"claude-sandbox.log": ""}
    before, asked, looked = dict(runtime.there), len(runtime.asked), len(runtime.looked)
    assert told(p, name) == NOWHERE
    assert runtime.there == before and len(runtime.asked) == asked and len(runtime.looked) == looked
    assert [c["name"] for c in p.runtime("workload.list")] == ["demo"]


def test_SBX_46_a_name_is_free_again_where_its_network_could_not_be_made(daemon, runtime):
    """It was the run's from the asking on: with no container of it, another run may have it."""
    p, other = daemon.open(), daemon.open("ffffff-00000000")

    def none(args):
        raise Failed("no address left")
    runtime.on["network.create"] = none
    assert refused(lambda: p.register_container({**SPEC, "outbound": True}), "failed") == "no address left" and daemon.tied() == {}
    assert other.register_container(SPEC) == "demo"


def test_SBX_46_a_container_started_by_runtime_waits_for_the_name_of_a_run_that_has_closed(daemon, runtime, monkeypatch):
    p, other = daemon.open(), daemon.open("ffffff-00000000")
    other.register_container(SPEC)
    going, gone = threading.Event(), threading.Event()

    def slow(args):
        going.set()
        assert gone.wait(10)
        return runtime.there.pop(args["name"].removeprefix("id-"), None) is not None
    runtime.on["workload.remove"] = slow
    threading.Thread(target=daemon.driver.close_run, args=("ffffff-00000000",), daemon=True).start()
    assert going.wait(10)
    said = []
    asking = threading.Thread(target=lambda: said.append(p.runtime("workload.run", SPEC)), daemon=True)
    asking.start()
    asking.join(0.5)
    assert asking.is_alive() and said == []
    gone.set()
    asking.join(10)
    assert said == ["demo"]


def socket_of(daemon, p):
    """A directory of the run's sockets, and a link to elsewhere to put in its place."""
    folder = p.pass_socket("s", "/run/s")["dir"]
    elsewhere = daemon.home / "elsewhere"
    elsewhere.mkdir()

    def swap():
        os.rmdir(folder)
        os.symlink(elsewhere, folder)
    return folder, swap


def test_SBX_50_a_directory_swapped_for_a_link_while_the_name_is_waited_for_is_not_mounted(daemon, runtime, monkeypatch):
    """Looked at once more right before the runtime is asked: what comes in between may take 30 s."""
    p = daemon.open()
    folder, swap = socket_of(daemon, p)
    spec = {**SPEC, "mounts": [{"source": {"host_path": folder}, "target": "/s"}]}
    real = daemon.svc.tied_elsewhere

    def meanwhile(*args):
        swap()
        monkeypatch.setattr(daemon.svc, "tied_elsewhere", real)
        return real(*args)
    monkeypatch.setattr(daemon.svc, "tied_elsewhere", meanwhile)
    assert folder in refused(lambda: p.register_container(spec))
    assert runtime.there == {} and runtime.asked == [] and daemon.tied() == {}


def test_SBX_50_one_the_agents_container_was_handed_is_looked_at_as_that_starts(daemon, runtime):
    """pass_mount is asked minutes before: its hook, or another, may have put a link there since."""
    p = daemon.open()
    folder, swap = socket_of(daemon, p)
    workload = {"name": "sandbox-abc123", "image": "claude-agent:x", "mounts": [{"source": {"host_path": folder}, "target": "/s"}]}
    run = daemon.svc.runs[RUN]
    swap()
    with pytest.raises(sandbox_daemon.Error) as e:
        daemon.svc.start_agents(run, workload)
    assert e.value.kind == "refused" and folder in e.value.message and runtime.there == {} and daemon.tied() == {}


def test_SBX_51_the_image_of_its_runs_agent_is_a_plugins_to_start_by_its_id_though_it_has_no_name_any_more(daemon, runtime):
    """dev-server's demo: another session may have built the image anew since, and its labels are the sandbox's. No other ID of that kind is."""
    p, agents, other = daemon.open(), "sha256:" + "a" * 64, "sha256:" + "b" * 64
    runtime.on["image.list"] = lambda args: [{"id": i, "names": [], "labels": {"claude-sandbox.agent": "claude"}} for i in (agents, other)]
    runtime.there["sandbox-abc123"] = {}
    real = runtime.one
    runtime.one = lambda name: {**real(name), "image": agents}
    assert p.register_container({**SPEC, "image": agents}) == "demo"
    for image in (other, "c" * 64):
        assert image in refused(lambda: p.runtime("workload.run", {**SPEC, "name": "other", "image": image}))


def test_SBX_51_an_image_that_could_not_be_looked_at_or_removed_is_no_answer_that_it_was_built(daemon, runtime):
    """The runtime goes in between: failed, and whoever asks for a container of the image has it looked at then."""
    p, bad = daemon.open(), {"id": "sha256:" + "a" * 64, "names": ["claude-sandbox-x:latest"], "labels": {"claude-sandbox.run": "x"}}
    runtime.on["image.build"], runtime.on["image.remove"] = lambda args: {"exit": 0, "output": ""}, lambda args: []
    runtime.on["image.list"] = lambda args: [bad]
    ask = {"name": "claude-sandbox-x", "recipe": "FROM y\n"}
    assert "could not be removed" in refused(lambda: p.runtime("image.build", ask), "failed")
    assert "claude-sandbox.run" in refused(lambda: p.register_container({**SPEC, "image": "claude-sandbox-x"})) and runtime.there == {}

    def gone(args):
        raise Failed("Cannot connect to the Docker daemon")
    runtime.on["image.list"] = gone
    refused(lambda: p.runtime("image.build", ask), "failed")
    refused(lambda: p.register_container({**SPEC, "image": "claude-sandbox-x"}), "failed")
    assert runtime.there == {} and daemon.tied() == {}


def test_SBX_50_what_plugin_spec_answered_a_run_of_before_is_mounted_still(daemon, runtime):
    """A session that ran through the update to part 4.3b1: what its hooks passed then stays theirs, and nothing beside it."""
    p = daemon.open()
    run = daemon.svc.runs[RUN]
    run.state["answered"] = {f"plugin:p@{RUN}": {json.dumps({"host_path": "/srv/of-before"}): False}}
    spec = {**SPEC, "mounts": [{"source": {"host_path": "/srv/of-before"}, "target": "/s", "readonly": True}]}
    assert p.register_container(spec) == "demo"
    for other in ({**spec["mounts"][0], "readonly": False}, {**spec["mounts"][0], "source": {"host_path": "/srv"}}):
        refused(lambda: p.register_container({**spec, "mounts": [other]}))
    refused(lambda: daemon.plugin("q").runtime("workload.run", {**spec, "name": "other"}))


def test_a_refused_sibling_pass_changes_nothing_of_what_the_plugin_hands_a_container_beside(daemon):
    """What it handed the sandbox is handed on as long as it never called sibling_pass: one that was refused is none."""
    p, agent = daemon.open(), RunSandbox(token(daemon.home, f"agent:a@{RUN}"), daemon.env)
    agent.client.call("turn", owner="p")
    p.client.call("pass_value", name="A", value="1")
    refused(lambda: p.client.call("sibling_pass", helper="pass_mount", args=["/etc", "/x", "ro"]))
    agent.client.call("turn")
    assert daemon.plugin("q").plugin_spec(["p"]) == ["env:A=1"]


def test_SBX_43_the_words_are_the_ports_own_for_one_that_is_not_there():
    from orchestration.host import docker
    from sandbox_api import NoSuchContainer
    with pytest.raises(NotFound) as e, docker._errors():
        raise NoSuchContainer("no such container: x")
    assert sandbox_daemon.nowhere("x").message == str(e.value)


def test_SBX_43_a_name_that_another_container_has_is_not_had_by_registering_it(daemon, runtime):
    """Regression: the name was tied before the container started, so that the other's was the run's meanwhile, and removed with it."""
    p, seen = daemon.open(), []
    runtime.there["stack-agent-1"] = {"claude-sandbox.log": ""}

    def meanwhile(args):
        seen.append(told(p, "stack-agent-1"))
        raise Failed("the name stack-agent-1 is in use")
    runtime.on["workload.run"] = meanwhile
    assert refused(lambda: p.register_container({**SPEC, "name": "stack-agent-1"}), "failed") == "the name stack-agent-1 is in use"
    assert seen == [NOWHERE] and daemon.tied() == {} and told(p, "stack-agent-1") == NOWHERE
    daemon.driver.close_run(RUN)
    assert set(runtime.there) == {"stack-agent-1"} and [op for op, _ in runtime.asked] == ["workload.run"]


def test_SBX_43_once_a_registered_container_is_gone_a_later_one_of_its_name_is_not_the_runs(daemon, runtime, monkeypatch):
    """A tie is to the container, known by its id, not to the name for good."""
    p = daemon.open()
    p.register_container(SPEC)
    del runtime.there["demo"]  # it ended, and was made to go by itself then
    runtime.there["demo"] = {"claude-sandbox.log": ""}
    monkeypatch.setattr(Runtime, "one", lambda self, name: {"id": f"later-{name}", "name": name, "state": "running", "labels": self.there[name]})
    real = Runtime.ask

    def by_id(self, op, args, **how):  # as Docker has it: the id of before is nobody's
        if args.get("name") == "id-demo":
            raise NotFound("no such container: id-demo")
        return real(self, op, args, **how)
    monkeypatch.setattr(Runtime, "ask", by_id)
    seen = told(p, "demo")
    assert seen[:3] == NOWHERE[:3] and seen[3] in (False, "not_found") and p.runtime("workload.list") == []
    daemon.driver.close_run(RUN)
    time.sleep(0.2)
    assert set(runtime.there) == {"demo"}


def test_SBX_43_a_daemon_killed_as_it_registered_one_has_its_own_removed_and_never_the_one_that_had_the_name(home, env, serve, runtime):
    """And of what a daemon of before part 4.3a left, by its name alone, no container of the stack's."""
    folder = home / ".local/state/claude-sandbox/sessions/runs" / RUN
    folder.mkdir(parents=True, mode=0o700)
    folder.parent.parent.chmod(0o700)
    by = f"plugin:p@{RUN}"
    (folder / "tied.json").write_text(json.dumps({"stack-agent-1": {"by": by, "mark": "m1"}, "half": {"by": by, "mark": "m2"}, "stack-poll-1": by, "of-before": by}))
    runtime.there.update({"stack-agent-1": {"claude-sandbox.log": ""}, "half": {sandbox_daemon.TIED: "m2"}, "stack-poll-1": {"claude-sandbox.log": ""}, "of-before": {}})
    Daemon(home, env, serve)
    assert until(lambda: not folder.exists()) and set(runtime.there) == {"stack-agent-1", "stack-poll-1"}
    assert {name for op, name in runtime.asked} == {"id-half", "id-of-before"}


def test_SBX_43_two_calls_at_once_for_one_name_leave_the_container_of_the_last_tied(daemon, runtime):
    p, starting, both, said = daemon.open(), threading.Barrier(2, timeout=0.3), [], []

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
    runtime.on["workload.run"] = slow
    asking = [threading.Thread(target=lambda: said.append(p.register_container(SPEC))) for _ in range(2)]
    for one in asking:
        one.start()
    for one in asking:
        one.join(10)
    assert said == ["demo", "demo"] and not both and set(runtime.there) == {"demo"} and daemon.tied()["demo"]["id"] == "id-demo"
    daemon.driver.close_run(RUN)
    assert until(lambda: runtime.there == {})
