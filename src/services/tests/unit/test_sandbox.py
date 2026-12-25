"""src/services/sandbox/host/sandbox.py: a run's image, and its container carried to who asks for it, around a stand-in for the daemon and its runtime
port. What goes over the wire, and a real Docker, are the acceptance tests'."""
import base64
import os
import queue
import re
import signal
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from support.harness import REPO

from common.host import Die, get_logger
from orchestration.host import Failed, NotFound, Refused
from services.interface.wire import Error
from services.sandbox.host import planned, sandbox
from services.sandbox.host.spec import Spec

ENV = {"AGENT": "claude", "AGENT_VERSION": "1.2", "ENABLED_PLUGINS": "demo", "PROJECT_CONFIG_FILE": "/settings/projects/app.json", "RUN_ID": "0a1b2c",
       "RUN_DATE": "20260102", "RESUME": "0", "SECRET": "never handed on"}
ARGS = ["--build-arg", "AGENT=claude", "--build-arg", "AGENT_VERSION=1.2", "--build-arg", "ENABLED_PLUGINS=demo"]
TAG = sandbox.image_tag("claude", "project", "app")


class Attachment:
    """What workload.attach answers: iterated to the exit that `.over()` or the test puts, sent to (`.sent`)."""

    def __init__(self, start):
        self.start, self.said, self.sent = start, queue.Queue(), []

    def __iter__(self):
        while (said := self.said.get()) is not None:
            if isinstance(said, Exception):
                raise said
            yield said
            if "exit" in said:
                return

    def send(self, what):
        if self.start.get("refuses"):
            raise Failed("gone")
        self.sent.append(what)

    def close(self):
        self.said.put(None)


class Service:
    """The daemon as a Carried has it: .calls, each operation of the port ((its name's end, fields)), `built` those of the old images. The image under the
    run's tag has the inputs .label; .old the images the sandbox's run built; .fails {operation: an exception, or a build's status}; .there the
    container, as workload.inspect has it, None for none."""
    known = {"projects": ["app"], "groups": ["team"], "projects_dir": "/settings/projects"}
    log = get_logger("sandbox service")
    own = NS(network=lambda run, name: f"net-of-{name}")
    run_id_of = staticmethod(lambda run: "0a1b2c")

    def __init__(self):
        self.calls, self.label, self.old, self.fails, self.there, self.attachments = [], "", [], {}, None, []
        self.stages, self.saved = threading.Event(), []
        self.stages.set()

    def staged_within(self, run, wait):
        return self.stages.wait(wait)

    def save(self, run):
        self.saved.append(run.state.get("container"))

    def start_agents(self, run, workload):
        self._ask(None, "workload.run", workload)

    def _ask(self, env, op, args, said=None, gone=None):
        name = "built" if args.get("built") else op.split(".")[1]
        self.calls.append((name, args))
        fails = self.fails.get(op)
        if isinstance(fails, Exception):
            raise Error(fails.kind, str(fails))
        if op == "image.list":
            return self.old if args.get("built") else [{"id": "i", "names": [args["name"]], "labels": {sandbox.INPUTS_LABEL: self.label}}] if self.label else []
        if op == "image.build":
            said("err", b"step 1\n")
            return {"exit": fails or 0, "output": ""}
        if op == "workload.inspect":
            if self.there is None:
                raise Error("not_found", "no such container")
            return {"state": self.there}
        if op == "workload.run":
            self.there = "running"
        if op == "workload.remove":
            self.there = None
        if op == "workload.attach":
            self.attachments.append(Attachment(args["start"]))
            return self.attachments[-1]
        return args.get("ids")

    def names(self):
        return [c[0] for c in self.calls]

    def of(self, name):
        return next(args for called, args in self.calls if called == name)


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setattr(sandbox, "Runtime", lambda env: NS(describe=lambda: "a stand-in"))
    monkeypatch.setattr(sandbox, "AGAIN", 0.01)
    return Service()


def a_run(env=None, spec=(), build=()):
    run = NS(id="0a1b2c-1a2b3c4d", args={"env": {**ENV, **(env or {})}}, state={}, lock=threading.RLock())
    made = Spec()
    made.entries += spec
    made.build += build
    run.spec = made
    return run


class Asked:
    """An asking under way: .events as they came; .first(what) the first of that name's value; .over() all of them, once it is over."""

    def __init__(self, service, run, tty=False, size=None, start=None, before=None):
        self.gone = threading.Event()
        self.carried = sandbox.Carried(service, run, run.spec, tty, size, start or {}, self.gone.is_set, before)
        self.events = []
        self.thread = threading.Thread(target=lambda: self.events.extend(e for e in self._events()), daemon=True)
        self.thread.start()

    def _events(self):
        for event in self.carried.events():
            self.events.append(event)
        return ()

    def until(self, test, within=10):
        end = time.monotonic() + within
        while not test():
            assert time.monotonic() < end, self.events
            time.sleep(0.005)
        return self

    def first(self, what):
        self.until(lambda: any(what in e for e in self.events))
        return next(e[what] for e in self.events if what in e)

    def over(self):
        self.thread.join(10)
        assert not self.thread.is_alive(), self.events
        return self.events

    def text(self, what="build"):
        return b"".join(base64.b64decode(e[what]) for e in self.events if what in e).decode()


def ended(service, run, status=0, **how):
    """The run's container asked for, and ended with that status as soon as it is attached to."""
    asked = Asked(service, run, **how)
    asked.until(lambda: service.attachments or not asked.thread.is_alive())
    if service.attachments:
        service.attachments[-1].said.put({"exit": status})
    asked.over()
    return asked


# --- the image ------------------------------------------------------------------------------------------------

def test_the_image_is_built_and_the_container_started_from_it_detached(service):
    asked = ended(service, a_run(spec=["env:FROM_STAGE=1", "feature:tun", "secret:/x:sandbox/s"], build=["--build-arg", "MORE=1"]), tty=True)
    assert service.names() == ["inspect", "list", "build", "built", "run", "attach", "built"]
    args = [*ARGS, "--build-arg", "MORE=1"]
    # INST-133: on the newest base images; labelled whose it is (INST-138).
    assert service.of("build") == {
        "name": TAG, "context": str(REPO), "newest_bases": True, "args": {"AGENT": "claude", "AGENT_VERSION": "1.2", "ENABLED_PLUGINS": "demo", "MORE": "1"},
        "labels": {sandbox.INPUTS_LABEL: sandbox.image_inputs(REPO, args), sandbox.AGENT_LABEL: "claude", sandbox.KIND_LABEL: "project",
                   sandbox.NAME_LABEL: "app", sandbox.FILE_LABEL: "/settings/projects/app.json", sandbox.arg_label("AGENT_VERSION"): "1.2"}}
    assert service.of("run") == {
        "name": "sandbox-0a1b2c", "image": TAG, "features": ["tun"], "ports": [], "networks": [{"name": "net-of-sandbox-0a1b2c"}], "input": True,
        "terminal": True, "host_services": True, "reaper": True,  # AGT-89: an init process as PID 1
        "env": {"HOST_UID": str(os.getuid()), "AGENT": "claude", "ENABLED_PLUGINS": "demo", "RUN_ID": "0a1b2c", "RUN_DATE": "20260102", "RESUME": "0", "FROM_STAGE": "1"},
        "mounts": [{"source": {"secret": "sandbox/s"}, "target": "/x", "readonly": True},
                   {"source": {"secret": "credentials/0a1b2c-1a2b3c4d"}, "target": "/run/credentials", "readonly": True}]}
    assert [next(iter(e)) for e in asked.events if "build" not in e] == ["started", "exit"]


def test_what_the_stage_hands_over_wins_over_the_cores_own_environment(service):
    ended(service, a_run({"AGENT_UI": "chat"}, spec=["env:AGENT_UI=terminal"]))
    assert service.of("run")["env"]["AGENT_UI"] == "terminal" and service.of("run")["terminal"] is False


def test_an_image_built_from_the_same_inputs_is_not_built_again(service):
    service.label = sandbox.image_inputs(REPO, ARGS)
    asked = ended(service, a_run())
    assert "build" not in service.names() and service.names().count("built") == 2  # old images looked for all the same
    assert f"🧱 Image up to date: {TAG}" in asked.text() and "🐳 Docker: a stand-in" in asked.text()


def test_what_the_build_prints_is_handed_on_and_how_long_it_took(service):
    """LOG-04, LOG-26."""
    said = ended(service, a_run()).text()
    assert re.search(rf"🔨 Building the image {re.escape(TAG)}\nstep 1\n🧱 Image built in \d+ s: {re.escape(TAG)}\n", said), said


def test_a_kept_build_arg_left_empty_takes_the_value_the_image_was_built_with():
    """SET-72: no version named (the registry unreachable): the image under its tag records the one it was built with; without one, none."""
    args = ["--build-arg", "AGENT=claude", "--build-arg", "AGENT_VERSION="]
    assert sandbox.kept(args, sandbox.KEPT, [{"labels": {sandbox.arg_label("AGENT_VERSION"): "9.9.9"}}]) == [*args[:3], "AGENT_VERSION=9.9.9"]
    assert sandbox.kept(args, sandbox.KEPT, []) == args


@pytest.mark.parametrize("env, owner", [
    ({}, ("claude", "project", "app", "/settings/projects/app.json")),
    ({"PROJECT_CONFIG_FILE": "", "SANDBOX_GROUP": "team"}, ("claude", "group", "team", "")),
    ({"SANDBOX_PROJECT": "app", "SANDBOX_GROUP": "team"}, ("claude", "project", "app", "/settings/projects/app.json")),  # ORC-231
])
def test_whose_image_a_run_has_is_read_off_its_environment(env, owner):
    assert sandbox.owner_of({**ENV, **env}) == owner


def image(tags, agent="claude", kind="project", name="app", **labels):
    """An image the sandbox's run built, as image.list answers it."""
    owner = {sandbox.AGENT_LABEL: agent, sandbox.KIND_LABEL: kind, sandbox.NAME_LABEL: name} if agent else {}
    return {"id": f"sha256:{len(tags)}{agent}{kind}{name}{len(labels)}", "names": tags, "labels": {sandbox.INPUTS_LABEL: "d", **owner, **labels}}


def test_old_images_are_removed_and_no_other(service):
    """INST-136, INST-138: untagged, or of a project or group no longer there; not the current tag's image of a project that is, nor another user's."""
    service.old = [
        image([TAG]), untagged := image([]), image([sandbox.image_tag("claude", "group", "team")], kind="group", name="team"),
        deleted := image([sandbox.image_tag("copilot", "project", "old")], agent="copilot", name="old"),
        image([], name="theirs", **{sandbox.OWNER: str(os.getuid() + 1)}), mine := image([], name="mine", **{sandbox.OWNER: str(os.getuid())})]
    ended(service, a_run())
    assert [args["ids"] for name, args in service.calls if name == "remove"] == [[i["id"] for i in (untagged, deleted, mine)]] * 2


@pytest.mark.parametrize("known, there", [
    ({}, True), ({"projects": ["other"]}, False), ({"projects": ["p"]}, True), ({"projects": None}, True),
    ({"projects": ["p"], "projects_dir": "/s/projects", "files": {"/else/p.json": False}}, False),  # the one elsewhere, not that of the name
    ({"projects": [], "projects_dir": "/s/projects", "files": {}}, True),  # nobody can say
])
def test_a_project_s_file_elsewhere_is_there_as_long_as_nobody_says_it_is_not(known, there):
    assert sandbox.still_there(known, "project", "p", "/else/p.json") is there


def test_a_group_is_there_where_the_groups_cannot_be_read():
    assert sandbox.still_there({"groups": None}, "group", "g") and not sandbox.still_there({"groups": ["h"]}, "group", "g")


def test_old_images_left_in_place_do_not_stop_the_run(service):
    service.old, service.fails = [image([])], {"image.remove": Failed("no daemon")}
    asked = ended(service, a_run())
    assert asked.events[-1] == {"exit": 0} and "⚠️  sandbox: old sandbox images not removed: no daemon" in asked.text()


def test_a_failed_build_is_the_exit_status_and_starts_nothing(service):
    """INST-130, INST-46: and old images go all the same."""
    service.fails = {"image.build": 5}
    assert ended(service, a_run()).events[-1] == {"exit": 5}
    assert service.names() == ["inspect", "list", "build", "built"]


def test_images_are_built_one_at_a_time_and_who_waits_is_told(service):
    """INST-32; one who goes as it waits waits no more, and INST-137: a container's end waits for nobody's build."""
    with sandbox.BUILDING:
        waits, goes = Asked(service, a_run()), Asked(service, a_run())
        waits.until(lambda: "Waiting for another session" in waits.text() and "Waiting for another session" in goes.text())
        goes.gone.set()
        goes.over()
        assert "list" not in service.names()
    waits.until(lambda: service.attachments)
    with sandbox.BUILDING:
        looked = service.names().count("built")
        service.attachments[-1].said.put({"exit": 0})
        assert waits.over()[-1] == {"exit": 0} and service.names().count("built") == looked
    assert not sandbox.BUILDING.locked()


# --- the container -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("op, failure", [("image.list", Refused("nothing more")), ("workload.run", Failed("no daemon"))])
def test_why_there_is_no_container_is_the_last_that_is_said(service, op, failure):
    service.fails = {op: failure}
    assert ended(service, a_run()).events[-1] == {"failed": {"kind": failure.kind, "message": str(failure)}}


def test_the_host_stages_are_waited_for(service):
    service.stages.clear()
    asked = Asked(service, a_run())
    time.sleep(0.05)
    assert service.calls == []
    service.stages.set()
    asked.until(lambda: service.attachments)
    asked.gone.set()


@pytest.mark.parametrize("state, there, does", [
    ("starting", None, ["inspect", "list", "build", "built", "run", "attach"]),  # the daemon went before it was made
    ("starting", "waiting", ["inspect", "remove", "list", "build", "built", "run", "attach"]),  # or before it was started
    ("starting", "running", ["inspect", "attach"]), ("started", "running", ["inspect", "attach"]), ("started", "ended", ["inspect", "attach"]),
    (None, "ended", ["inspect", "remove", "list", "build", "built", "run", "attach"]),  # one of a run of its id before
])
def test_SBX_31_asked_for_again_there_is_one_container(service, state, there, does):
    run = a_run()
    run.state["container"], service.there = state, there
    asked = Asked(service, run, start={"out": 7, "err": 2})
    asked.until(lambda: service.attachments)
    assert service.names() == does and run.state["container"] == "started" and service.attachments[0].start == {"out": 7, "err": 2}
    asked.gone.set()


def test_a_running_container_of_the_name_is_another_runs_and_left_alone(service):
    """Whether there can be a second one of a name is the runtime's to say, and is said."""
    service.there, service.fails = "running", {"workload.run": Failed("the name sandbox-0a1b2c is taken")}
    assert "is taken" in ended(service, a_run()).events[-1]["failed"]["message"] and "remove" not in service.names()


def test_a_container_that_was_removed_has_ended_as_one_that_is_killed(service):
    run = a_run()
    run.state["container"] = "started"
    assert ended(service, run).events == [{"exit": 137}]


@pytest.mark.parametrize("code, status", [(3, 3), (-signal.SIGKILL, 128 + signal.SIGKILL)])
def test_the_exit_status_is_the_containers_and_a_signals_is_128_more(service, code, status):
    assert ended(service, a_run(), code).events[-1] == {"exit": status}


def test_RTM_16_a_runtime_that_goes_is_attached_to_again_from_the_byte_each_output_had_reached(service):
    asked = Asked(service, a_run(), start={"out": 10})
    asked.until(lambda: service.attachments)
    for said in ({"out": b"abc"}, {"err": b"x"}, Failed("the broker went")):
        service.attachments[0].said.put(said)
    asked.until(lambda: len(service.attachments) == 2)
    assert service.attachments[1].start == {"out": 13, "err": 1}
    service.attachments[1].said.put(NotFound("gone"))
    assert asked.over()[-1] == {"exit": 137} and asked.text("out") == "abc" and asked.text("err") == "x"


def test_what_comes_for_it_is_handed_on_and_each_piece_of_input_said_to_be_taken(service):
    asked = Asked(service, a_run(), tty=True, size=[30, 100])
    asked.until(lambda: service.attachments)
    for message in ({"in": base64.b64encode(b"ls\r").decode()}, {"size": [40, 120]}, {"signal": 2}, {"nothing": 1}, "junk"):
        asked.carried.heard(message)
    assert asked.first("took") == 1
    assert service.attachments[0].sent == [{"size": [30, 100]}, {"in": b"ls\r"}, {"size": [40, 120]}, {"signal": 2}]
    asked.gone.set()


def test_one_who_asks_while_another_does_goes_on_once_that_one_is_over(service):
    run = a_run()
    first = Asked(service, run)
    first.until(lambda: service.attachments)
    second = Asked(service, run, before=first.carried)
    time.sleep(0.05)
    assert len(service.attachments) == 1
    first.carried.end()
    first.over()
    second.until(lambda: len(service.attachments) == 2)
    assert service.names().count("run") == 1
    second.gone.set()


def test_a_runs_container_is_named_by_its_run_id_and_removed_by_it(monkeypatch):
    removed = []

    class Removing:
        def ask(self, op, args):
            removed.append((op, args["name"]))
            if args["name"] == "sandbox-bad000":
                raise Refused("no")
            return args["name"] != "sandbox-gone00"
    monkeypatch.setattr(sandbox, "Runtime", Removing)
    assert sandbox.container_name("0a1b2c") == "sandbox-0a1b2c"
    assert sandbox.remove("0a1b2c") is True and sandbox.remove("gone00") is False  # whether there was one
    with pytest.raises(Die, match="no"):
        sandbox.remove("bad000")
    assert removed == [("workload.remove", f"sandbox-{r}") for r in ("0a1b2c", "gone00", "bad000")]


# --- a run's plan's files (planned.py) -----------------------------------------------------------------------------------

def test_USR_03_a_plan_s_files_are_laid_out_for_the_user_alone(tmp_path):
    data = base64.b64encode(b"\x00secret").decode()
    where, env = planned.lay(tmp_path, {"files": [{"path": "settings/auth.json", "data": data}, {"path": "host/D/a/b", "data": data}],
                                        "paths": {"SANDBOX_SETTINGS_DIR": "settings", "D": "host/D", "EMPTY": "host/EMPTY"}})
    assert where == str(tmp_path / "plan") and env == {n: f"{where}/{p}" for n, p in (("SANDBOX_SETTINGS_DIR", "settings"), ("D", "host/D"), ("EMPTY", "host/EMPTY"))}
    assert (Path(where) / "host/D/a/b").read_bytes() == b"\x00secret" and Path(env["EMPTY"]).is_dir()
    assert {p.stat().st_mode & 0o777 for p in Path(where).rglob("*") if p.is_file()} == {0o600}
    assert {p.stat().st_mode & 0o777 for p in [Path(where), *Path(where).rglob("*")] if p.is_dir()} == {0o700}


@pytest.mark.parametrize("plan", [
    {"files": [{"path": "../x", "data": ""}]}, {"files": [{"path": "/etc/x", "data": ""}]}, {"paths": {"A": "a/../../b"}}, {"files": [{"path": "a", "data": "hunter2!"}]},
    {"files": [{"path": "a", "data": ""}, {"path": "a", "data": ""}]}, {"files": ["x"]}])
def test_a_plan_that_is_none_is_refused_leaving_nothing_and_saying_no_content(tmp_path, plan):
    with pytest.raises(Error) as refused:
        planned.lay(tmp_path, plan)
    assert list(tmp_path.iterdir()) == [] and "hunter2" not in refused.value.message


def test_SBX_26_a_plan_waits_for_that_of_the_run_before_to_go(tmp_path):
    run = tmp_path / "one"
    run.mkdir()
    planned.lay(run, {"files": [{"path": "old", "data": ""}]})
    where, _ = planned.lay(run, {"files": [{"path": "new", "data": ""}]}, waits=True)
    assert [p.name for p in Path(where).iterdir()] == ["old"]
    planned.drop(run)
    planned.take(run)
    assert [p.name for p in Path(where).iterdir()] == ["new"] and planned.left(tmp_path) == ["one"]
