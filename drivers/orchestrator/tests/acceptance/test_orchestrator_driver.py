"""REQUIREMENTS.md › Plugins › orchestrator › Delegation service (ORC-76, ORC-295, ORC-297..ORC-300) and
SECURITY.md › Plugins › orchestrator (ORC-302): the delegation service (layer 3: the orchestrator runs'
requests, taken by the key of each run's container, and their shape) and the orchestrator driver (drivers/orchestrator: what the
tools do, the events' delivery) as two processes, each started as its container starts it, stopped, killed
and started again under an orchestrator's open requests. Requests are sent with the key of the run's
container as anything in it may send them (acceptance/delegation_service.py's Asked)."""
import json
import os
import shutil
import sys
import time

import pytest
from support.harness import REPO, load

from acceptance.delegation_service import (DRIVER_UNIT, Asked, Delegating, OrchestratorDriver, needs_split, run_env, split)
from acceptance.planning import Opened, of_the_agents
from acceptance.services import ADDRESSES, SANDBOX, host_environment, needs_services, prepare, service_daemon
from acceptance.services import until as waiting
from interfaces.driver.host import sessions

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

STUB = REPO / "tests/stubs/chat_run.py"
triggering = load("drivers/orchestrator/tests/acceptance/triggering.py")
WORK, HOME = "abc123", "def456"  # an orchestrator's run of group work (role lead), one of group home (boss)


def orchestrating(*groups):
    return {"groupSettings": {g: {"orchestrates": True} for g in groups}}


class OneProcess:
    """`apart` in a checkout where the two are one process still: a test's first use of it fails saying so."""

    def __getattr__(self, name):
        needs_split()


@pytest.fixture
def apart(tmp_path, short_tmp, monkeypatch, request, docker_env):
    """`apart.service` and `apart.orchestrator`, neither started; `apart.open(run, group, role)` a run
    opened on the service and its requests taken: its container; `apart.held` the sessions."""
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
    home = short_tmp / "home"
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
    """ORC-295: a tool the run's container asks for is answered with what the orchestrator driver answers: its
    result (`group`), or its error's kind and message (a project of another group: refused, naming it;
    a session it did not start: not_found)."""
    apart.service.start()
    apart.orchestrator.start()
    container = apart.open()
    group = Asked(container, "group").answer()
    assert isinstance(group, dict) and group.get("ok", {}).get("group") == "work", f"ORC-295: {group}"
    refused = Asked(container, "start_session", project="blog", role="coder", task="x").answer()
    assert refused.get("error", {}).get("kind") == "refused" and "blog" in refused["error"]["message"], f"ORC-295: {refused}"
    unknown = Asked(container, "read_session", id="nosuch").answer()
    assert unknown.get("error", {}).get("kind") == "not_found", f"ORC-295: {unknown}"


def test_ORC_297_ORC_159_without_a_driver_a_request_fails_after_10_s_naming_where_its_lines_are(apart):
    """ORC-297: no orchestrator driver connected: each request that is to be handed over (list_sessions,
    start_session, a wait_sessions of timeout 0, whatever ORC-96 says of it) is answered `failed` 10 s
    after it came, naming the command that shows the driver's lines; ORC-159: one of a bad shape, never handed
    to a driver, is refused at once all the same."""
    apart.service.start()
    container = apart.open()
    asked = [Asked(container, "list_sessions"), Asked(container, "start_session", project="app", role="coder", task="x"),
             Asked(container, "wait_sessions", timeout=0)]
    bad = Asked(container, "start_session", project="app", role="coder")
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
    container = apart.open()
    assert "ok" in Asked(container, "group").answer()  # the driver is connected
    asked = Asked(container, "wait_sessions", timeout=60)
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
    asked = Asked(o.container, "create_branch", project="app")
    assert waiting(lambda: len(o.forge_calls()) == 1 or asked.said is not None, 30), "the provider was never asked"
    assert asked.said is None, asked.said
    o.service.orchestrator.kill()
    assert carried_out(asked.failed(10)), f"ORC-298: {asked.said}"
    o.service.orchestrator.start()
    assert "ok" in Asked(o.container, "group").answer(), "the driver started again takes no request"
    time.sleep(3)
    assert len(o.forge_calls()) == 1, f"ORC-298: the request was handed out again: {o.forge_calls()}"


# --- ORC-299: one driver at a time -------------------------------------------------------------------

def test_ORC_299_a_second_driver_stops_with_status_1_leaving_the_first(apart):
    """ORC-299: another orchestrator driver connected already: the second stops with an error message and
    exit status 1; the first runs on and answers the runs' requests."""
    apart.service.start()
    apart.orchestrator.start()
    container = apart.open()
    assert "ok" in Asked(container, "group").answer()  # the first is connected
    second = OrchestratorDriver(apart.driver.home, apart.orchestrator.env)
    second.start()
    try:
        assert second.ended() == 1, f"ORC-299: the second driver's exit status is {second.proc.poll()}:\n{second.said()}"
        assert second.said().strip(), "ORC-299: it stopped without an error message"
    finally:
        second.stop()
    assert apart.orchestrator.running(), f"ORC-299: the first driver stopped too:\n{apart.orchestrator.said()}"
    assert Asked(container, "group").answer().get("ok", {}).get("group") == "work"


# --- ORC-76, ORC-300: the driver connects, and again ----------------------------------------------------

def test_ORC_76_ORC_300_a_driver_started_first_serves_no_address_and_connects_once_the_service_answers(apart):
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
    again within about 2 s, and a request of the run's container, whose requests are taken again, is answered."""
    apart.service.start()
    apart.orchestrator.start()
    container = apart.open()
    assert "ok" in Asked(container, "group").answer()
    apart.service.stop()
    time.sleep(3)
    assert apart.orchestrator.running(), f"ORC-300: the driver stopped with the service:\n{apart.orchestrator.said()}"
    apart.service.start()
    asked = Asked(container, "group")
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
    """ORC-301, INST-90, USR-19: started with a SANDBOX_SETTINGS_DIR of its own, the driver goes by the environment
    file's, or, where the file has none, the default (~/.config/claude-sandbox), as the user's executor does, which takes its
    environment from the same file (JOB-04) and reads the settings for it: a session's triggers,
    kept in its run's record (ORC-270), are that directory's roles.json's. (INST-91, INST-94, a missing
    or unsafe file: tests/real/acceptance/repository/test_environment.py.)"""
    needs_split()
    default = hub.home / ".config/claude-sandbox"
    inherited = hub.settings.parent / "inherited"
    for folder, message in ((hub.settings, "from the file"), (default, "from the default"), (inherited, "inherited")):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "roles.json").write_text(json.dumps({"coder": {"triggers": [triggering.trig(triggering.PASSED, message)]}}))
    if not named:
        (default / "environment").write_text(f"PATH={os.environ['PATH']}\n{ADDRESSES}={os.environ[ADDRESSES]}\n")
        for of in ("settings.json", "projects", "groups"):  # what the run's plan needs there
            (shutil.copytree if (hub.settings / of).is_dir() else shutil.copy)(hub.settings / of, default / of)
        hub.env.pop("SANDBOX_SETTINGS_DIR")  # the run's starter's, which may name no other (USR-24)
        hub.executed({k: v for k, v in os.environ.items() if k != "SANDBOX_SETTINGS_DIR"})
    hub.service.orchestrator.stop()
    hub.service.orchestrator.start(SANDBOX_SETTINGS_DIR=str(inherited))
    hub.start("a1a1a1")
    record = hub.record_file("a1a1a1")
    assert hub.until(lambda: "triggers" in json.loads(record.read_text()), 20), f"ORC-270: {record.read_text()}"
    kept = json.dumps(json.loads(record.read_text())["triggers"])
    assert ("from the file" if named else "from the default") in kept, f"ORC-301: the triggers taken: {kept}"


# --- USR-01, USR-19: where it has the settings from (stage 5, step 5.5) -------------------------------------

def read_by_the_driver(opened, settings, home) -> list[str]:
    """What of the user's own files the driver's own process opened or listed, but for the environment file it starts from (INST-90)."""
    return [path for path in opened.below(settings, home / ".config/claude-sandbox", *of_the_agents(home)) if path != str(home / ".config/claude-sandbox/environment")]


def test_USR_01_USR_19_the_driver_opens_none_of_the_users_files_for_an_orchestrators_tools(apart, tmp_path):
    """USR-01, USR-19: which projects the group has, which roles there are and which of them orchestrate it, and a project's repo, the driver asks the sandbox service for, which has the user's executor read them: each tool is
    answered by what the files say as it is called, and the driver's own process opened and listed nothing in the settings directory."""
    settings, opened = tmp_path / "settings", Opened(tmp_path / "heard")
    apart.service.start()
    apart.orchestrator.start(**opened.env)
    container = apart.driver.open(WORK, run_env(os.environ, "work", "lead", RUN_ID=WORK, RUN_BRANCH=f"an-agent/20261227-{WORK}"))  # its own branch, for create_branch (ORC-180)
    group = Asked(container, "group").answer()
    assert "app" in json.dumps(group.get("ok")) and "coder" in json.dumps(group.get("ok")) and "blog" not in json.dumps(group.get("ok")), f"ORC-55: {group}"
    refused = Asked(container, "start_session", project="app", role="lead", task="x").answer()
    assert refused.get("error", {}).get("kind") == "refused", f"ORC-65: {refused}"
    (settings / "projects/later.json").write_text(json.dumps({"group": "work"}))
    (settings / "roles.json").write_text(json.dumps({"lead": orchestrating("work"), "boss": orchestrating("home"), "coder": {}, "added": {}}))
    group = json.dumps(Asked(container, "group").answer().get("ok"))
    assert "later" in group and "added" in group, f"USR-19: not as the files are now: {group}"
    branch = Asked(container, "create_branch", project="later").answer()
    assert "later" in branch.get("error", {}).get("message", ""), f"ORC-184: a project without a repo: {branch}"
    started = Asked(container, "start_session", project="later", role="added", task="x").answer()
    assert "ok" in started, f"ORC-65: {started}"
    found = read_by_the_driver(opened, settings, apart.orchestrator.home)
    assert not found, f"USR-01: the orchestrator driver itself opened the user's own files: {found}"


def test_USR_01_USR_19_ORC_270_the_driver_opens_none_of_the_users_files_for_a_sessions_triggers(hub, tmp_path):
    """USR-01, USR-19, ORC-270: the triggers that a session's role has in roles.json as it starts are kept in its run's record, and the driver's own process opened and listed nothing in the settings directory."""
    needs_split()
    opened = Opened(tmp_path / "heard")
    hub.roles({"coder": {"triggers": [triggering.trig(triggering.PASSED, "as it starts")]}})
    hub.service.orchestrator.stop()
    hub.service.orchestrator.start(**opened.env)
    hub.start("a1a1a1")
    record = hub.record_file("a1a1a1")
    assert hub.until(lambda: "as it starts" in json.dumps(json.loads(record.read_text()).get("triggers")), 60), f"ORC-270: {record.read_text()}"
    found = read_by_the_driver(opened, hub.settings, hub.home)
    assert not found, f"USR-01: the orchestrator driver itself opened the user's own files: {found}"


# --- ORC-302: who asks, and who may answer ------------------------------------------------------------

def test_ORC_302_the_requests_and_their_answers_are_ops_of_the_driver_alone(apart):
    """ORC-302, SVC-27: `requests` (the stream the driver takes the requests from) and `answer` are ops
    the driver alone may call; a run's container and a run's plugin, each by its key, are
    refused both."""
    apart.service.start()
    container = apart.open()
    with apart.service.wire() as w:
        ops = w.call("hello")["ok"]["ops"]
    assert {"requests", "answer"} <= set(ops), f"ORC-302: no ops requests and answer: {sorted(ops)}"
    assert ops["requests"]["stream"] is True, ops["requests"]
    for op in ("requests", "answer"):
        assert ops[op]["callers"] == ["driver"], f"ORC-302: {op} callable by {ops[op]['callers']}"
        said = Asked(container, op).answer(5)
        assert said.get("error", {}).get("kind") == "refused", f"ORC-302: {op} by the run's container: {said}"
        with apart.service.wire(apart.service.token(f"plugin:orchestrator@{WORK}")) as w:
            w.call("hello")
            said = w.call(op)
        assert said.get("error", {}).get("kind") == "refused", f"ORC-302: {op} by the run's plugin: {said}"


def test_ORC_302_ORC_56_a_request_is_the_runs_whose_key_its_connection_was_made_with_whatever_it_says(apart):
    """ORC-302, ORC-56, SVC-25: two orchestrator runs, of groups work and home. A request by the key of the first's container
    is the first's: `group` answers work, and a session it starts is the first run's (its parent); one that carries a token, the
    other run's, is no request of the wire's (SVC-14, SVC-19), and is refused, never taken as the other run's; an argument naming the other run is refused (ORC-159)."""
    apart.service.start()
    apart.orchestrator.start()
    mine, theirs = apart.open(), apart.open(HOME, "home", "boss")
    forged = apart.service.token(f"container@{HOME}")
    assert Asked(theirs, "group").answer().get("ok", {}).get("group") == "home"
    assert Asked(mine, "group").answer().get("ok", {}).get("group") == "work"
    said = Asked(mine, "group", beside={"token": forged}).answer()
    assert said.get("error", {}).get("kind") == "bad_request", f"SVC-19: a request with a token in it: {said}"
    started = Asked(mine, "start_session", project="app", role="coder", task="look around").answer()
    assert "ok" in started, f"ORC-302: {started}"
    [s] = apart.held.list()
    assert s["meta"]["parent"] == WORK, f"ORC-302: the session is run {s['meta']['parent']}'s"
    named = Asked(mine, "group", run=HOME).answer()
    assert named.get("error", {}).get("kind") in ("bad_request", "refused"), f"ORC-159: {named}"
