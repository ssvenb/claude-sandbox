"""REQUIREMENTS.md › Services › The sandbox service, SBX-43 (with SBX-11, SBX-13): through `runtime` a plugin or the agent of a run reaches its own run's agent container and
the containers tied to its session, and no other of the user's: a service's (STK-01), which holds the service key, another run's, one tied to nothing. Any other is answered
as one that is not there. Asked at the service's address (runtime.py's Port) over a stand-in docker, whose calls say what was done to which container; on a real Docker, with
the services' own containers: tests/acceptance/test_stack.py."""
import json
import os
import threading

import pytest

from support.harness import load

from acceptance.services import SANDBOX, address_of, greeted, token, until

rt = load("src/services/tests/acceptance/runtime.py")

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

OTHER = "0d1e2f-1a2b3c4d"
IMAGE = "claude-sandbox-probe"
LABELS = {"claude-sandbox.probe": "x"}  # on each container there is, the run's own and the others
SERVICES = {"claude-sandbox.probe-service": "agent"}  # on the service's alone (the port asks for labels of the sandbox's own alone)
AGENTS, DEMO, OF_Q = "sandbox-0a1b2c", "sandbox-demo-0a1b2c", "claude-sandbox-q-0a1b2c"  # the run's own: its agent's, one its plugin p registered, one q did
# Whose else the user's containers are: their names, and none of these ever was one.
OTHERS = {"a service's": "claude-sandbox-agent-1", "another run's agent's": "sandbox-0d1e2f", "one another run registered": "sandbox-demo-0d1e2f",
          "one started with workload.run": "claude-sandbox-loose"}
NEVER = "claude-sandbox-never-1"
ASKED = {"workload.exec": {"command": ["cat", "/service.key"]}, "workload.exec as root": {"command": ["cat"], "user": "0", "input": "x"}, "workload.inspect": {},
         "workload.log": {}, "workload.log's tail": {"tail": 1}, "workload.remove": {}}
WHO = ["plugin:p", "agent:mine"]


def entry(port, name: str) -> dict | None:
    """The container of that name as Docker has it."""
    file = port.docker.dir / "containers.json"
    return next((c for c in json.loads(file.read_text()) if c["Name"] == f"/{name}"), None) if file.exists() else None


def raw(port, who: str, op: str, args: dict, run: str = rt.RUN) -> bytes:
    """The line the service answers `who` with, as it is."""
    with greeted(address_of(port.sb.home, SANDBOX[1]), token(port.sb.home, f"{who}@{run}")) as w:
        w.send(w.request(op, args))
        return w.recv_raw()


def asked(port, who: str, what: str, name: str) -> bytes:
    """The answer to ASKED[what] of the container `name`, that name itself taken out of it."""
    return raw(port, who, "runtime", {"op": what.split()[0].removesuffix("'s"), "args": {"name": name, **ASKED[what]}}).replace(name.encode(), b"<name>")


def told_of(calls: list, container: dict) -> list:
    """Those of docker's calls that name the container, by its name or its id."""
    named = {container["Name"].lstrip("/"), container["Name"], container["Id"]}
    return [c for c in calls if named & {a for a in c if isinstance(a, str)}]


def not_there(answer: bytes, what: str) -> bool:
    said = json.loads(answer)
    return said == {"ok": False} if what == "workload.remove" else said.get("error", {}).get("kind") == "not_found"


@pytest.fixture
def make(tmp_path):
    made = []

    def go(**how):
        made.append(rt.Port(tmp_path, open_=False, **how))
        return made[-1]
    yield go
    for port in made:
        port.close()


@pytest.fixture
def port(make):
    """Two runs open, the containers of OTHERS there, and the open run's own three."""
    port = make(on_exec="echo reached\n")
    port.add(OTHERS["a service's"], labels={**SERVICES, **LABELS})
    port.add(OTHERS["another run's agent's"], labels=LABELS)
    port.add(AGENTS, labels=LABELS)
    port.open()
    port.open(OTHER)
    port.register({"name": OTHERS["one another run registered"], "image": IMAGE, "labels": LABELS}, run=OTHER)
    port.ok("workload.run", name=OTHERS["one started with workload.run"], image=IMAGE, labels=LABELS)
    port.register({"name": DEMO, "image": IMAGE, "labels": LABELS})
    port.register({"name": OF_Q, "image": IMAGE, "labels": LABELS}, who="plugin:q")
    return port


@pytest.mark.parametrize("who", WHO)
def test_SBX_43_a_container_that_is_not_the_runs_is_answered_as_one_that_never_was_and_left_alone(port, who):
    """SBX-43: workload.exec, workload.inspect, workload.log and workload.remove of a service's container, of another run's two and of one started with workload.run, each by its name
    and by its ID: the answer is, byte for byte, that for a name that never was (`not_found`; `false` for workload.remove); docker is asked nothing about the container,
    which is there as it was."""
    there = {whose: entry(port, name) for whose, name in OTHERS.items()}
    assert all(c and c["State"].get("Running") for c in there.values()), f"the check itself: {there}"
    before, wrong = port.asked(), {}
    for what in ASKED:
        never = asked(port, who, what, NEVER)
        assert not_there(never, what), f"RTM-04: {what} of a container that never was: {never}"
        for whose, container in there.items():
            for by, ref in (("name", container["Name"].lstrip("/")), ("id", container["Id"])):
                if (said := asked(port, who, what, ref)) != never:
                    wrong[f"{what} of {whose}, by its {by}"] = said[:300]
    assert not wrong, f"SBX-43: {who} is answered otherwise than of a container that never was ({never}): {wrong}"
    calls = port.docker.calls()[before:]
    assert not [c for container in there.values() for c in told_of(calls, container)], f"SBX-43: docker was asked about them: {calls}"
    assert {whose: entry(port, name) for whose, name in OTHERS.items()} == there, "SBX-43: one of them is not as it was"


@pytest.mark.parametrize("who", [*WHO, "plugin:q"])
def test_SBX_43_SBX_11_the_runs_own_containers_are_reached_whichever_plugin_registered_them(port, who):
    """SBX-43, SBX-11: the run's agent container, and each one tied to its session, whoever registered it: a command runs in it, its state and output are answered."""
    for name in (AGENTS, DEMO, OF_Q):
        said = json.loads(asked(port, who, "workload.exec", name))
        assert said == {"ok": {"exit": 0, "stdout": "reached\n", "stderr": ""}}, f"SBX-11: {name}: {said}"
        assert json.loads(asked(port, who, "workload.inspect", name))["ok"]["state"] == "running"
        assert json.loads(asked(port, who, "workload.log", name))["ok"].split() == ["one", "two", "three"]


@pytest.mark.parametrize("who", WHO)
def test_SBX_43_the_list_has_the_runs_own_containers_alone_with_labels_and_without(port, who):
    """SBX-43: workload.list, without labels, with ones that every container has, and with a service's own: the run's agent container and those tied to its session, and
    nothing of any other; the other run has its own two."""
    def listed(args: dict, run: str = rt.RUN) -> list:
        said = json.loads(raw(port, who, "runtime", {"op": "workload.list", "args": args}, run))
        assert "ok" in said, f"SBX-11: workload.list {args}: {said}"
        return sorted(w["name"] for w in said["ok"])
    said = {what: listed(args) for what, args in (("without labels", {}), ("with theirs", {"labels": LABELS}), ("with a service's", {"labels": SERVICES}))}
    own = sorted([AGENTS, DEMO, OF_Q])
    assert said == {"without labels": own, "with theirs": own, "with a service's": []}, f"SBX-43: {said}"
    assert listed({}, OTHER) == sorted([OTHERS["another run's agent's"], OTHERS["one another run registered"]])


# --- a name another container has --------------------------------------------------------------------------------------------------------------

class Aside(threading.Thread):
    """`fn()` in a thread of its own: `.said`, its answer once there is one."""

    def __init__(self, fn):
        super().__init__(daemon=True)
        self.fn, self.said = fn, None
        self.start()

    def run(self):
        self.said = self.fn()

    def answer(self):
        self.join(60)
        assert self.said is not None, "it was not answered within 60 s"
        return self.said


@pytest.mark.parametrize("whose, when", [*((whose, "before") for whose in OTHERS), ("a service's", "as it is asked for")])
def test_SBX_43_SBX_13_registering_a_name_another_container_has_fails_and_reaches_it_at_no_moment(make, whose, when):
    """SBX-43, SBX-13 (ARCHITECTURE.md, The runtime port: a name is tied by the container the service started under it, not by the asking): register_container with the name of a container that is a
    service's, another run's or tied to nothing, twice at once, there before or come just as Docker is asked for the new one (a service made anew): both fail. While Docker has not answered the first yet, a
    command, a look and a removal by that name are answered as of a container that never was; so they are afterwards, and the container runs on as it was, also once the run has ended (SBX-14)."""
    name, asking, answer = OTHERS[whose], threading.Event(), threading.Event()
    state = {}

    def creating(asked_for):
        if asked_for == name and state.get("watched"):
            if when != "before" and not asking.is_set():
                port.add(name, labels=LABELS)
                state["there"] = entry(port, name)
            asking.set()
            answer.wait(20)
    port = make(on_exec="echo reached\n", creating=creating)
    if when == "before" and whose in ("a service's", "another run's agent's"):
        port.add(name, labels=LABELS)
    port.open()
    port.open(OTHER)
    if whose == "one another run registered":
        port.register({"name": name, "image": IMAGE, "labels": LABELS}, run=OTHER)
    elif whose == "one started with workload.run":
        port.ok("workload.run", name=name, image=IMAGE, labels=LABELS)
    state["there"] = entry(port, name)
    before, state["watched"] = port.asked(), True
    register = {"spec": {"name": name, "image": IMAGE}}
    try:
        first = Aside(lambda: raw(port, "plugin:p", "register_container", register))
        assert until(lambda: asking.is_set() or first.said is not None, 30, 0.02), "neither Docker was asked for the container nor the call answered"
        looks = {what: Aside(lambda what=what: asked(port, "plugin:p", what, name)) for what in ("workload.exec", "workload.inspect")}
        until(lambda: all(a.said is not None for a in looks.values()), 2, 0.02)  # one that waits for the first call's end is answered then
        second = Aside(lambda: raw(port, "plugin:p", "register_container", register))
        looks["workload.remove"] = Aside(lambda: asked(port, "plugin:p", "workload.remove", name))
        until(lambda: second.said is not None and looks["workload.remove"].said is not None, 2, 0.02)
    finally:
        answer.set()
    for which, call in (("first", first), ("second", second)):
        rt.failed(json.loads(call.answer()), f"SBX-13: the {which} register_container of {name}, which is {whose},")
    container = state["there"]
    during = {what: a.answer() for what, a in looks.items()}
    never = {what: asked(port, "plugin:p", what, NEVER) for what in during}
    assert during == never, "SBX-43: while it was being registered, the container was reached, or answered of otherwise than one that never was"
    assert {what: asked(port, "plugin:p", what, name) for what in never} == never, "SBX-43: it is reached after the failed registration"
    port.drive("close_run", run=rt.RUN)
    port.asked()  # what the run's end had docker do is through
    done = [c for c in told_of(port.docker.calls()[before:], container) if c[0] in ("exec", "logs", "rm", "stop", "kill", "start")]
    assert not done, f"SBX-43: done to the container, which is {whose}: {done}"
    assert entry(port, name) == container, f"SBX-43: the container, which is {whose}, is not as it was: {entry(port, name)}"
