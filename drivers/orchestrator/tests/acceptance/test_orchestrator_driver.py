"""REQUIREMENTS.md › Plugins › orchestrator › Delegation service (ORC-76, ORC-295, ORC-297..ORC-300) and
SECURITY.md › Plugins › orchestrator (ORC-302): the delegation service (layer 3: the orchestrator runs'
sockets, the shape of what comes on them) and the orchestrator driver (drivers/orchestrator: what the
tools do, the events' delivery) as two processes, each started as its unit starts it, stopped, killed
and started again under an orchestrator's open requests. Requests are sent on the run's socket as
anything in its container may send them (acceptance/services.py's Wire)."""
import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest
from support.harness import REPO, load

from acceptance.delegation_service import (DRIVER_UNIT, Delegating, OrchestratorDriver, needs_split, run_env, split)
from acceptance.services import ADDRESSES, SANDBOX, Wire, host_environment, needs_services, prepare, service_daemon
from acceptance.services import until as waiting
from interfaces.driver.host import sessions

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

STUB = REPO / "tests/stubs/chat_run.py"
triggering = load("drivers/orchestrator/tests/acceptance/triggering.py")
WORK, HOME = "abc123", "def456"  # an orchestrator's run of group work (role lead), one of group home (boss)


def orchestrating(*groups):
    return {"groupSettings": {g: {"orchestrates": True} for g in groups}}


class Asked(threading.Thread):
    """One request on a run's socket, on a connection of its own, after hello: `.answer()` waits for its
    answer; `.took` the seconds until it came. `beside`: what the request says beside its op and args."""

    def __init__(self, directory: str, op: str, beside: dict | None = None, **args):
        super().__init__(daemon=True)
        self.op, self.args, self.beside, self.said, self.took = op, args, beside or {}, None, None
        [sock] = [p for p in Path(directory).iterdir() if p.is_socket()]
        self.wire = Wire(sock, timeout=90)
        hello = self.wire.call("hello")
        assert isinstance(hello, dict) and "ok" in hello, f"SVC-15: hello on the run's socket answered {hello}"
        self.start()

    def run(self):
        began = time.monotonic()
        try:
            self.said = self.wire.call(self.op, self.args, **self.beside)
        except (OSError, ValueError) as e:
            self.said = f"{type(e).__name__}: {e}"
        self.took = time.monotonic() - began
        self.wire.close()

    def answer(self, within: float = 30):
        self.join(within)
        assert not self.is_alive(), f"{self.op}: no answer within {within} s"
        return self.said

    def failed(self, within: float = 30) -> str:
        """Its answer is an error of the kind `failed`: its message."""
        said = self.answer(within)
        assert isinstance(said, dict) and isinstance(said.get("error"), dict), f"{self.op} answered {said}"
        assert said["error"].get("kind") == "failed", f"{self.op}: not the kind failed: {said}"
        return said["error"]["message"]


class OneProcess:
    """`apart` in a checkout where the two are one process still: a test's first use of it fails saying so."""

    def __getattr__(self, name):
        needs_split()


@pytest.fixture
def apart(tmp_path, short_tmp, monkeypatch, request, docker_env):
    """`apart.service` and `apart.orchestrator`, neither started; `apart.open(run, group, role)` a run
    opened on the service and its socket served: its directory; `apart.held` the sessions."""
    needs_services()
    if not split():
        return OneProcess()
    settings = tmp_path / "settings"
    (settings / "projects").mkdir(parents=True)
    (settings / "groups").mkdir()
    for name, group in (("app", "work"), ("blog", "home")):
        (settings / f"projects/{name}.json").write_text(json.dumps({"group": group}))
        (settings / f"groups/{group}.json").write_text("{}")
    (settings / "settings.json").write_text(json.dumps({"groups": ["work", "home"]}))
    (settings / "roles.json").write_text(json.dumps(
        {"lead": orchestrating("work"), "boss": orchestrating("home"), "coder": {}}))
    home = short_tmp / "home"  # short: a run's socket under it (ORC-59)
    monkeypatch.setenv("HOME", str(home))
    for name, value in docker_env.items():  # the services' Docker, in whose containers the runs' processes are (SBX-32)
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(settings))
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    host_environment(home, os.environ)
    prepare(home, dict(os.environ))
    daemon = service_daemon(home, SANDBOX, {**os.environ, "STUB_BOOT": "0.01", "STUB_DIR": str(tmp_path)})  # what the stand-in run goes by is in its container's environment
    both = Delegating(home, command=[sys.executable, str(STUB)], begin=False)
    both.held = sessions.connect()
    env = {**os.environ, "STUB_BOOT": "0.01", "STUB_DIR": str(tmp_path)}
    both.open = lambda run=WORK, group="work", role="lead": both.driver.open(run, run_env(env, group, role))

    def cleanup():
        both.stop()
        for s in both.held.list():
            both.held.remove(s["id"])
        if daemon is not None:
            daemon.stop()
    request.addfinalizer(cleanup)
    return both


# --- ORC-295, ORC-297: a request handed to the driver, or to none ------------------------------------

def test_ORC_295_a_request_is_answered_with_the_drivers_result_or_its_errors_kind_and_message(apart):
    """ORC-295: a tool on the run's socket is answered with what the orchestrator driver answers: its
    result (`group`), or its error's kind and message (a project of another group: refused, naming it;
    a session it did not start: not_found)."""
    apart.service.start()
    apart.orchestrator.start()
    directory = apart.open()
    group = Asked(directory, "group").answer()
    assert isinstance(group, dict) and group.get("ok", {}).get("group") == "work", f"ORC-295: {group}"
    refused = Asked(directory, "start_session", project="blog", role="coder", task="x").answer()
    assert refused.get("error", {}).get("kind") == "refused" and "blog" in refused["error"]["message"], f"ORC-295: {refused}"
    unknown = Asked(directory, "read_session", id="nosuch").answer()
    assert unknown.get("error", {}).get("kind") == "not_found", f"ORC-295: {unknown}"


def test_ORC_297_ORC_159_without_a_driver_a_request_fails_after_10_s_naming_its_unit(apart):
    """ORC-297: no orchestrator driver connected: each request that is to be handed over (list_sessions,
    start_session, a wait_sessions of timeout 0, whatever ORC-96 says of it) is answered `failed` 10 s
    after it came, naming claude-sandbox-orchestrator.service; ORC-159: one of a bad shape, never handed
    to a driver, is refused at once all the same."""
    apart.service.start()
    directory = apart.open()
    asked = [Asked(directory, "list_sessions"), Asked(directory, "start_session", project="app", role="coder", task="x"),
             Asked(directory, "wait_sessions", timeout=0)]
    bad = Asked(directory, "start_session", project="app", role="coder")
    assert bad.answer(5).get("error", {}).get("kind") == "bad_request", f"ORC-159: {bad.said}"
    for a in asked:
        message = a.failed(25)
        assert DRIVER_UNIT in message, f"ORC-297: {a.op}: the message names no {DRIVER_UNIT}: {message}"
        assert 9 <= a.took <= 15, f"ORC-297: {a.op} answered after {a.took:.1f} s, not 10 s"
    assert apart.held.list() == [], "ORC-297: a session was started without a driver"


def test_ORC_295_ORC_297_a_request_waits_for_a_driver_that_connects_within_10_s(apart):
    """ORC-297, ORC-295: a request that came before the driver connected is handed to the one that
    connects within 10 s, and answered with its result."""
    apart.service.start()
    asked = Asked(apart.open(), "group")
    time.sleep(1)
    assert asked.said is None, f"ORC-297: answered at once, without waiting for a driver: {asked.said}"
    apart.orchestrator.start()
    said = asked.answer(15)
    assert isinstance(said, dict) and said.get("ok", {}).get("group") == "work", f"ORC-295: {said}"


# --- ORC-298: the driver gone before it answered -------------------------------------------------------

def carried_out(message: str) -> bool:
    return "may have been carried out" in message


def test_ORC_298_a_request_whose_driver_is_gone_fails_at_once_saying_it_may_have_been_carried_out(apart):
    """ORC-298: the driver killed while a wait_sessions of 60 s is open with it: answered `failed` at
    once (not at its timeout, nor after ORC-297's 10 s), saying that it may have been carried out."""
    apart.service.start()
    apart.orchestrator.start()
    directory = apart.open()
    assert "ok" in Asked(directory, "group").answer()  # the driver is connected
    asked = Asked(directory, "wait_sessions", timeout=60)
    time.sleep(2)
    assert asked.said is None, f"the wait did not stay open: {asked.said}"
    killed = time.monotonic()
    apart.orchestrator.kill()
    message = asked.failed(20)
    assert time.monotonic() - killed < 5, f"ORC-298: answered {time.monotonic() - killed:.1f} s after the driver went"
    assert carried_out(message), f"ORC-298: not said that it may have been carried out: {message}"


def test_ORC_298_a_request_its_driver_took_is_handed_to_no_driver_again(orchestrator):
    """ORC-298: the driver killed while its create_branch is with the forge's provider (which answers
    late): the request fails saying it may have been carried out, and a driver that connects then asks
    the provider nothing again, though it does what is asked of it after."""
    needs_split()
    o = orchestrator
    o.provider("forger")
    o.forge_answer("forge.create-branch", {"seconds": 6, "created": True, "message": "made it"})
    asked = Asked(o.dir, "create_branch", project="app")
    assert waiting(lambda: len(o.forge_calls()) == 1 or asked.said is not None, 30), "the provider was never asked"
    assert asked.said is None, asked.said
    o.service.orchestrator.kill()
    assert carried_out(asked.failed(10)), f"ORC-298: {asked.said}"
    o.service.orchestrator.start()
    assert "ok" in Asked(o.dir, "group").answer(), "the driver started again takes no request"
    time.sleep(3)
    assert len(o.forge_calls()) == 1, f"ORC-298: the request was handed out again: {o.forge_calls()}"


# --- ORC-299: one driver at a time -------------------------------------------------------------------

def test_ORC_299_a_second_driver_stops_with_status_1_leaving_the_first(apart):
    """ORC-299: another orchestrator driver connected already: the second stops with an error message and
    exit status 1; the first runs on and answers the runs' requests."""
    apart.service.start()
    apart.orchestrator.start()
    directory = apart.open()
    assert "ok" in Asked(directory, "group").answer()  # the first is connected
    second = OrchestratorDriver(apart.driver.home, apart.orchestrator.env)
    second.start()
    try:
        assert second.ended() == 1, f"ORC-299: the second driver's exit status is {second.proc.poll()}:\n{second.said()}"
        assert second.said().strip(), "ORC-299: it stopped without an error message"
    finally:
        second.stop()
    assert apart.orchestrator.running(), f"ORC-299: the first driver stopped too:\n{apart.orchestrator.said()}"
    assert Asked(directory, "group").answer().get("ok", {}).get("group") == "work"


# --- ORC-76, ORC-300: the driver connects, and again ----------------------------------------------------

def test_ORC_76_ORC_300_a_driver_started_first_serves_no_socket_and_connects_once_the_service_answers(apart):
    """ORC-300: started while no delegation service answers, the driver goes on trying (past the 10 s a
    client gives a service, SVC-08) and is connected within about 2 s of the service's start; ORC-76: it
    serves the delegation service's address itself at no time."""
    apart.orchestrator.start()
    assert not waiting(lambda: apart.driver.answers() or not apart.orchestrator.running(), 13, 0.5), \
        f"ORC-76, ORC-300: the driver stopped, or serves the delegation service's address itself:\n{apart.orchestrator.said()}"
    apart.service.start()
    asked = Asked(apart.open(), "group")
    assert asked.answer(15).get("ok", {}).get("group") == "work", f"ORC-300: {asked.said}"
    assert asked.took < 5, f"ORC-300: the driver connected only after {asked.took:.1f} s"


def test_ORC_300_ORC_64_the_driver_connects_again_after_the_service_restarted(apart):
    """ORC-300, ORC-64: the delegation service stopped and started again: the driver runs on, connects
    again within about 2 s, and a request on the run's socket, opened again, is answered."""
    apart.service.start()
    apart.orchestrator.start()
    directory = apart.open()
    assert "ok" in Asked(directory, "group").answer()
    apart.service.stop()
    time.sleep(3)
    assert apart.orchestrator.running(), f"ORC-300: the driver stopped with the service:\n{apart.orchestrator.said()}"
    apart.service.start()
    asked = Asked(directory, "group")
    assert asked.answer(15).get("ok", {}).get("group") == "work", f"ORC-300: {asked.said}"
    assert asked.took < 5, f"ORC-300: the driver connected again only after {asked.took:.1f} s"


hub = triggering.hub  # the fixture, by name


def test_ORC_300_no_event_is_delivered_while_the_driver_is_not_connected(hub):
    """ORC-300, ORC-272: an event that comes while the delegation service is down reaches no session;
    one that comes once the driver is connected again does."""
    needs_split()
    passed, event, has = triggering.PASSED, triggering.event, triggering.has
    hub.roles({"coder": {"triggers": [triggering.trig(passed, "Heron {head}")]}})
    s = hub.start("a1a1a1")
    assert hub.fire([event(head="0001")], lambda: has(hub.sent(s["id"]), "0001")), \
        f"ORC-272: not delivered while connected: {hub.sent(s['id'])}"
    hub.service.service.stop()
    time.sleep(3)  # the driver sees its connection end
    hub.fire([event(head="0002")])
    time.sleep(2)
    assert not has(hub.sent(s["id"]), "0002"), f"ORC-300: delivered while not connected: {hub.sent(s['id'])}"
    hub.service.service.start()
    assert hub.fire([event(head="0003")], lambda: has(hub.sent(s["id"]), "0003")), \
        f"ORC-300: nothing delivered once connected again: {hub.sent(s['id'])}"


# --- ORC-301: its environment ---------------------------------------------------------------------------

@pytest.mark.parametrize("named", [True, False], ids=["the file names it", "the file lacks it"])
def test_ORC_301_INST_90_the_driver_takes_its_settings_directory_from_the_environment_file(hub, named):
    """ORC-301, INST-90: started with a SANDBOX_SETTINGS_DIR of its own, the driver takes the environment
    file's, or, where the file has none, the default (~/.config/claude-sandbox): a session's triggers,
    kept in its run's record (ORC-270), are that directory's roles.json's. (INST-91, INST-94, a missing
    or unsafe file: tests/acceptance/test_environment.py.)"""
    needs_split()
    default = hub.home / ".config/claude-sandbox"
    inherited = hub.settings.parent / "inherited"
    for folder, message in ((hub.settings, "from the file"), (default, "from the default"), (inherited, "inherited")):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "roles.json").write_text(json.dumps({"coder": {"triggers": [triggering.trig(triggering.PASSED, message)]}}))
    if not named:
        (default / "environment").write_text(f"PATH={os.environ['PATH']}\n{ADDRESSES}={os.environ[ADDRESSES]}\n")
    hub.service.orchestrator.stop()
    hub.service.orchestrator.start(SANDBOX_SETTINGS_DIR=str(inherited))
    hub.start("a1a1a1")
    record = hub.record_file("a1a1a1")
    assert hub.until(lambda: "triggers" in json.loads(record.read_text()), 20), f"ORC-270: {record.read_text()}"
    kept = json.dumps(json.loads(record.read_text())["triggers"])
    assert ("from the file" if named else "from the default") in kept, f"ORC-301: the triggers taken: {kept}"


# --- ORC-302: who asks, and who may answer ------------------------------------------------------------

def test_ORC_302_the_requests_and_their_answers_are_ops_of_the_driver_alone(apart):
    """ORC-302, SVC-27: `requests` (the stream the driver takes the requests from) and `answer` are ops
    the driver alone may call; a run's container on its socket and a run's plugin by its token are
    refused both."""
    apart.service.start()
    directory = apart.open()
    with apart.service.wire() as w:
        ops = w.call("hello")["ok"]["ops"]
    assert {"requests", "answer"} <= set(ops), f"ORC-302: no ops requests and answer: {sorted(ops)}"
    assert ops["requests"]["stream"] is True, ops["requests"]
    for op in ("requests", "answer"):
        assert ops[op]["callers"] == ["driver"], f"ORC-302: {op} callable by {ops[op]['callers']}"
        said = Asked(directory, op).answer(5)
        assert said.get("error", {}).get("kind") == "refused", f"ORC-302: {op} on the run's socket: {said}"
        with apart.service.wire(apart.service.token(f"plugin:orchestrator@{WORK}")) as w:
            w.call("hello")
            said = w.call(op)
        assert said.get("error", {}).get("kind") == "refused", f"ORC-302: {op} by the run's plugin: {said}"


def test_ORC_302_a_request_is_the_runs_whose_socket_it_came_on_whatever_it_says(apart):
    """ORC-302, SVC-26: two orchestrator runs, of groups work and home. A request on the first's socket
    is the first's: `group` answers work, and a session it starts is the first run's (its parent); one that carries a token, the
    other run's, is no request of the wire's (SVC-14, SVC-19), and is refused, never taken as the other run's; an argument naming the other run is refused (ORC-159)."""
    apart.service.start()
    apart.orchestrator.start()
    mine, theirs = apart.open(), apart.open(HOME, "home", "boss")
    forged = apart.service.token(f"container@{HOME}")
    assert Asked(theirs, "group").answer().get("ok", {}).get("group") == "home"
    assert Asked(mine, "group").answer().get("ok", {}).get("group") == "work"
    said = Asked(mine, "group", beside={"token": forged}).answer()
    assert said.get("error", {}).get("kind") == "bad_request", f"SVC-19: a request with a token on the run's socket: {said}"
    started = Asked(mine, "start_session", project="app", role="coder", task="look around").answer()
    assert "ok" in started, f"ORC-302: {started}"
    [s] = apart.held.list()
    assert s["meta"]["parent"] == WORK, f"ORC-302: the session is run {s['meta']['parent']}'s"
    named = Asked(mine, "group", run=HOME).answer()
    assert named.get("error", {}).get("kind") in ("bad_request", "refused"), f"ORC-159: {named}"
