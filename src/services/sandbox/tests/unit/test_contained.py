"""The runs' own containers (SBX-32 to SBX-35, SBX-49, NET-01, NET-04, NET-06, NET-07): src/services/sandbox/host/contained.py and what the daemon does by them, in this process, over a
runtime of the test's (support/runtime.py); the holders and the executors are the test's too. What the containers are on a real Docker: tests/acceptance/test_stack_runs*.py."""
import base64
import json
import os
import sys
import types

import pytest
from support.poll import until
from support.runtime import Fake

from acceptance.services import Executor, Hold, address_of, greeted, token
from interfaces.service.host.client import Error
from interfaces.service.host.sandbox import Client, RunSandbox
from services.interface import wire
from orchestration.host import Failed
from orchestration.host.image import REPOSITORY
from services.sandbox.host import contained, daemon as sandbox_daemon

RID, KEY = "0a1b2c", "p/0a1b2c"
RUN = sandbox_daemon.held.run_of(KEY, RID)
ARGV = ["/opt/venv/bin/python", "/opt/claude-sandbox/run.py", "--chat"]


def b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


PLAN = {"run": {"id": RUN}, "paths": {"S": "settings"}, "files": [{"path": "settings/auth.json", "data": b64("hunter2")}], "user": {}, "follow": []}


@pytest.fixture
def sb(home, env, serve, monkeypatch):
    """`.start()` a daemon (the next one, on the same runtime); `.session(…)` one started, its container there; `.hold(s)` its holder connected; `.open(s)` its run opened, with an executor;
    `.fake` the runtime; `.own(s)`, `.executor(s)` the names of its containers."""
    monkeypatch.setattr(sandbox_daemon, "WORD", 0.1)
    monkeypatch.setattr(sandbox_daemon, "UNTIE", 0.1)
    monkeypatch.setattr(contained, "AGAIN", 0.05)
    s, wires = types.SimpleNamespace(home=home, env=env, client=Client(env), driver=RunSandbox(None, env), fake=None), []

    def start(answers=True, **more):
        service = sandbox_daemon.Sandbox()
        if s.fake is not None:
            s.svc.stop()
        s.svc = service
        real = Fake.__init__

        def init(self, service_):
            real(self, service_)
            None if answers else self.up.clear()
        monkeypatch.setattr(Fake, "__init__", init)
        serve(service, fake=s.fake, **more)
        s.fake = service.fake
        return service

    def session(ui="chat", argv=ARGV, up=True, plan=None, **more):
        what = {"argv": argv, "ui": ui, "key": KEY}
        if plan is not None:  # a run's: what the stack's executor answers of it, which test_work_out.py asks for (USR-02)
            answer = {**what, "plan": plan, "meta": {}, "locks": {}, "model": None, "effort": None}
            monkeypatch.setattr(s.svc.jobs, "run", lambda kind, args, **_: answer)
            what = {"args": ["--run-id", RID], "env": {}}
        sid = s.client.start(run_id=RID, **what, **more)["session"]["id"]
        until(lambda: not up or s.own(sid) in s.fake.workloads)
        return sid

    def hold(sid, end=0):
        wires.append(greeted(address_of(home, "sandbox"), token(home, f"holder@{sid}")))
        assert "ok" in wires[-1].call("hold_session", {"session": sid, "end": end})
        return wires[-1]

    def open_(sid, **more):
        s.driver.open_run(RUN, {"RUN_ID": RID}, plugins=[], agent="a", executor=["/executor"], session=sid, **more)
        wires.append(Hold(home, RUN, "sandbox").ok())
        wires[-1].close = wires[-1].let_go
        return wires[-1]

    def executor(running=None):
        wires.append(Executor(home, "sandbox", f"executor@{RUN}", running).ok())
        return wires[-1]
    s.start, s.session, s.hold, s.open, s.executes = start, session, hold, open_, executor
    s.own, s.executor = (lambda sid: f"claude-sandbox-run-{sid}"), (lambda sid: f"claude-sandbox-executor-{sid}")
    s.get = lambda sid: s.client.get(sid)
    s.said = lambda sid: "\n".join(e["text"] for e in s.client.snapshot(sid)["events"] if e["type"] == "boot")
    s.over = lambda sid: until(lambda: s.get(sid)["exit"] is not None)
    s.secrets = lambda: sorted(p.name for p in (home / wire.STATE / "sessions/secrets").glob("*"))
    start()
    yield s
    for one in wires:
        one.close()


# --- what each is, and is handed ---------------------------------------------------------------------------------

def test_SBX_32_a_session_starts_a_container_of_its_own_whose_program_is_its_holder(sb):
    sid = sb.session(ui="terminal", size=[30, 100], plan=PLAN)
    asked = sb.fake.workloads[sb.own(sid)]["asked"]
    assert [asked["command"], *asked["args"]] == [sys.executable, str(contained.HOLDER), sid, "--pty", "30x100", "--", *ARGV] and contained.HOLDER.is_file() and contained.PROGRAM.is_file()
    assert (asked["user"], asked["unprivileged"], asked["reaper"], asked["host_services"]) == (f"{os.getuid()}:{os.getgid()}", True, True, False) and "features" not in asked
    assert asked["mounts"] == [{"source": {"secret": f"sandbox/{sid}-run"}, "target": "/run/claude-sandbox", "readonly": True}]
    assert asked["env"] == {"HOME": str(sb.home), wire.ADDRESSES: wire.named(), "SANDBOX_HANDED": "/run/claude-sandbox", "SANDBOX_SESSION": sid}
    assert (asked["labels"]["claude-sandbox.kind"], asked["labels"]["claude-sandbox.session"], asked["labels"]["claude-sandbox.run"]) == ("run", sid, RUN)
    assert asked["networks"] == [{"name": f"{sid}-own"}] and sb.fake.networks[f"{sid}-own"]["outbound"] is False


def test_SEC_116_SEC_117_what_each_is_handed_is_in_its_secret_and_in_no_request(sb):
    sid = sb.session(plan=PLAN)
    sb.open(sid)
    at = sb.home / wire.STATE / "sessions/secrets"
    run, executor = ({f.name: f.read_text() for f in (at / f"{sid}-{kind}").iterdir()} for kind in ("run", "executor"))
    assert set(run) == {"driver", "holder", "plan"} and (run["driver"], run["holder"]) == (token(sb.home, "driver"), token(sb.home, f"holder@{sid}"))
    assert set(executor) == {"token", "plan", "file-0"} and (executor["token"], executor["file-0"]) == (token(sb.home, f"executor@{RUN}"), "hunter2")
    asked = json.dumps(sb.fake.of("workload.run"))
    assert "hunter2" not in "".join(run.values()) + asked and not [t for t in (*run.values(), executor["token"]) if t in asked]


def test_NET_04_SEC_111_the_executor_has_a_way_out_besides_and_nothing_of_the_host(sb):
    sid = sb.session()
    sb.open(sid)
    asked = sb.fake.workloads[sb.executor(sid)]["asked"]
    assert asked["networks"] == [{"name": f"{sid}-own"}, {"name": f"{sid}-own-out"}] and asked["host_services"] is True and sb.fake.networks[f"{sid}-own-out"]["outbound"] is True
    assert [m["target"] for m in asked["mounts"]] == ["/run/claude-sandbox"]


def test_SBX_32_both_are_of_the_runs_image_and_not_of_this_services(sb):
    sid = sb.session(plan=PLAN)
    sb.open(sid)
    assert {sb.fake.workloads[name]["asked"]["image"] for name in (sb.own(sid), sb.executor(sid))} == {"claude-sandbox-runs"}


@pytest.mark.parametrize("plan", [{"files": [{"path": "../x", "data": ""}]}, {"files": "x"}])
def test_a_plan_that_is_none_starts_nothing(sb, plan):
    with pytest.raises(ValueError, match="plan"):
        sb.session(plan=plan)
    assert sb.client.list() == [] and sb.fake.of("workload.run") == [] and sb.secrets() == []


def test_open_run_names_a_session_that_runs_or_none(sb):
    with pytest.raises(Error, match="has no session deadbeef that runs") as e:
        sb.open("deadbeef")
    assert e.value.kind == "refused" and RUN not in sb.svc.runs
    sb.driver.open_run(RUN, {"RUN_ID": RID}, plugins=[], agent="a")  # a process of its own: an id is made for it
    assert len(sb.svc.runs[RUN].state["session"]) == 8


# --- the services on the runs' networks (NET-01, NET-06) ----------------------------------------------------------------

def service(sb, name, n=1, **more):
    return sb.fake.add(f"claude-sandbox-{name}-{n}", labels={**contained.SERVICES, contained.SERVICE: name}, **more)


def test_NET_01_NET_06_each_service_is_on_a_runs_network_under_its_name_now_or_as_it_starts(sb):
    there = service(sb, "poll")
    sid = sb.session()
    until(lambda: f"{sid}-own" in there["networks"])
    assert {"network": f"{sid}-own", "name": "claude-sandbox-poll-1", "aliases": ["poll"]} in sb.fake.of("network.connect")
    sb.fake.workload_remove("claude-sandbox-poll-1")
    anew = None
    with sb.fake.lock:  # as Docker tells of it: with its labels
        sb.fake.workload_run("claude-sandbox-poll-1", image="x", labels={**contained.SERVICES, contained.SERVICE: "poll"})
        anew = sb.fake.workloads["claude-sandbox-poll-1"]
    until(lambda: f"{sid}-own" in anew["networks"])
    assert f"{sid}-own-out" not in anew["networks"] and len(anew["networks"]) == 1


@pytest.mark.parametrize("orchestrates, there", [("1", ["credproxy", "delegation"]), ("0", ["credproxy"]), (None, ["credproxy"])])
def test_NET_02_NET_06_SBX_36_the_agents_container_is_on_a_network_of_its_own_with_the_services_it_may_call_alone(sb, orchestrates, there):
    """Each now or as it starts anew; their addresses are the ones it is handed, beside its token, which goes with the session."""
    every = {n: service(sb, n) for n in wire.SERVICES}
    sid = sb.session()
    own = sb.svc.contained.agents(sid, RUN, {"ORCHESTRATES": orchestrates} if orchestrates else {})
    net = f"{sid}-agent"
    assert own["network"] == {"name": net} and sb.fake.networks[net]["outbound"] is False
    assert [n for n, c in every.items() if net in c["networks"]] == there
    assert own["env"] == {wire.ADDRESSES: ",".join(f"{n}={n}:{wire.default(n).port}" for n in there)}
    assert own["mount"] == {"source": {"secret": f"sandbox/{sid}-agent"}, "target": "/run/claude-sandbox", "readonly": True}
    folder = sb.home / wire.STATE / f"sessions/secrets/{sid}-agent"
    assert {f.name: f.read_text() for f in folder.iterdir()} == {"token": token(sb.home, f"container@{RUN}")}
    for name in wire.SERVICES:
        sb.fake.workload_remove(f"claude-sandbox-{name}-1")
        with sb.fake.lock:
            sb.fake.workload_run(f"claude-sandbox-{name}-1", image="x", labels={**contained.SERVICES, contained.SERVICE: name})
    now = {n: sb.fake.workloads[f"claude-sandbox-{n}-1"] for n in wire.SERVICES}
    until(lambda: all(f"{sid}-own" in c["networks"] for c in now.values()) and [n for n, c in now.items() if net in c["networks"]] == there)
    sb.svc.contained.clear(sid)
    assert net not in sb.fake.networks and not folder.exists()


ROUTES = [{"source": {"secret": "sandbox/of-the-plugins"}, "target": "/run/credential-proxy/up", "readonly": True}]


def registers(sb, monkeypatch, name="demo", mounts=(), **spec) -> str:
    """A container of the plugin p's, registered with these mounts, whoever handed it those."""
    monkeypatch.setattr(sb.svc.own, "mounts", lambda *args: True)
    return RunSandbox(token(sb.home, f"plugin:p@{RUN}"), sb.env).register_container({"name": name, "image": f"{REPOSITORY}:x", "mounts": list(mounts), **spec})


def test_NET_03_SBX_36_one_beside_the_agents_that_takes_routes_has_a_network_with_the_credential_proxy_alone_and_a_token(sb, monkeypatch):
    """Two of them, each a network of its own, one with a way out besides; and one that takes none, which has neither."""
    every = {n: service(sb, n) for n in wire.SERVICES}
    sid = sb.session()
    sb.open(sid)
    asked = {}
    for name, more in (("demo", {"mounts": ROUTES, "outbound": True, "env": {"A": "b"}}), ("other", {"mounts": ROUTES}), ("plain", {"outbound": True}), ("alone", {})):
        registers(sb, monkeypatch, name, **more)
        asked[name] = sb.fake.workloads[name]["asked"]
    nets = {name: [n["name"] for n in a.get("networks", [])] for name, a in asked.items()}
    out, own = nets["demo"]
    [others] = nets["other"]
    assert [len(nets[n]) for n in ("plain", "alone")] == [1, 0] and len({out, own, others, *nets["plain"]}) == 4
    assert [sb.fake.networks[n]["outbound"] for n in (out, own, others)] == [True, False, False]
    for net in (own, others):
        assert [n for n, c in every.items() if net in c["networks"]] == ["credproxy"] and sb.fake.networks[net]["labels"]["claude-sandbox.session"] == sid
    handed = {"source": {"secret": f"sandbox/{sid}-sibling"}, "target": "/run/claude-sandbox", "readonly": True}
    assert asked["demo"]["mounts"] == asked["other"]["mounts"] == [*ROUTES, handed]
    assert asked["demo"]["env"] == {"A": "b", wire.ADDRESSES: f"credproxy=credproxy:{wire.default('credproxy').port}"}
    assert "env" not in asked["plain"] and asked["plain"]["mounts"] == []
    folder = sb.home / wire.STATE / f"sessions/secrets/{sid}-sibling"
    assert {f.name: f.read_text() for f in folder.iterdir()} == {"token": token(sb.home, f"sibling@{RUN}")}
    sb.svc.contained.clear(sid)
    assert not folder.exists() and not {out, own, others} & set(sb.fake.networks)


def relaying(sb):
    """The web UI's container, which is no service's."""
    return sb.fake.add("claude-sandbox-a-driver-1", labels={**contained.RELAYS, contained.SERVICE: contained.RELAY})


@pytest.mark.parametrize("routes, on", [(True, {"credproxy", "relay"}), (False, {"relay"})])
def test_NET_03_one_that_is_served_has_one_network_that_leads_nowhere_with_the_web_ui_and_where_it_takes_routes_the_credential_proxy(sb, monkeypatch, routes, on):
    there = {"credproxy": service(sb, "credproxy"), "poll": service(sb, "poll"), "relay": relaying(sb)}
    sid = sb.session()
    sb.open(sid)
    registers(sb, monkeypatch, served=True, outbound=True, **({"mounts": ROUTES} if routes else {}))
    out, own = [n["name"] for n in sb.fake.workloads["demo"]["asked"]["networks"]]
    assert [sb.fake.networks[n]["outbound"] for n in (out, own)] == [True, False]
    assert {name for name, c in there.items() if own in c["networks"]} == on and not [c for c in there.values() if out in c["networks"]]
    assert "served" not in sb.fake.workloads["demo"]["asked"] and ("env" in sb.fake.workloads["demo"]["asked"]) is routes


def test_NET_06_NET_10_the_web_ui_made_anew_is_on_the_networks_of_what_it_serves_again_and_on_no_other(sb, monkeypatch):
    service(sb, "credproxy")
    sid = sb.session()
    sb.open(sid)
    registers(sb, monkeypatch, served=True)
    [own] = [n["name"] for n in sb.fake.workloads["demo"]["asked"]["networks"]]
    now = relaying(sb)  # started since
    sb.svc.contained._relays_there([{**now, "labels": now["labels"], "state": "running"}])
    until(lambda: own in now["networks"])
    assert set(now["networks"]) & set(sb.fake.networks) == {own}


@pytest.mark.parametrize("target, takes", [("/run/credential-proxy/up", True), ("/run//credential-proxy/./up/", True), ("/run/credential-proxy", False), ("/run/credential-proxy-of-mine/up", False), ("/srv", False)])
def test_UPX_10_a_container_takes_routes_that_has_a_route_sets_file(target, takes):
    assert sandbox_daemon.routed({"mounts": [{"target": "/x"}, {"target": target}]}) is takes and not sandbox_daemon.routed({})


@pytest.mark.parametrize("fails", ["network.create", "network.connect", "workload.run"])
def test_NET_03_of_one_that_does_not_start_no_network_is_left(sb, monkeypatch, fails):
    """The credential proxy that cannot be put on it among the reasons; and once nothing fails any more the plugin has it."""
    service(sb, "credproxy")
    sid = sb.session()
    sb.open(sid)
    before = set(sb.fake.networks)
    sb.fake.fails[fails] = "no room"
    with pytest.raises(Error, match="no room"):
        registers(sb, monkeypatch, mounts=ROUTES, outbound=True)
    del sb.fake.fails[fails]
    assert set(sb.fake.networks) == before and "demo" not in sb.fake.workloads
    assert registers(sb, monkeypatch, mounts=ROUTES, outbound=True) == "demo"


def test_SBX_33_a_container_asked_for_as_its_run_ends_has_no_token_left_behind(sb, monkeypatch):
    """Regression guard: the session is tidied while the container's network is still to be made: nothing is made of it afterwards."""
    sid = sb.session()
    hold = sb.open(sid)
    run, name = sb.svc.runs[RUN], sb.svc._name

    def closes(*args):
        name(*args)
        run.closed.set()
    monkeypatch.setattr(sb.svc, "_name", closes)
    before = (set(sb.fake.networks), sb.secrets())
    with pytest.raises(Error, match="has ended") as e:
        registers(sb, monkeypatch, mounts=ROUTES)
    assert e.value.kind == "refused" and (set(sb.fake.networks), sb.secrets()) == before
    run.closed.clear()
    hold.let_go()


def test_SVC_35_the_connections_of_a_closed_runs_callers_end_here_once_its_job_has_and_not_before(sb):
    """Its exit hooks ask this service while it closes (SBX-04)."""
    sid = sb.session()
    sb.open(sid)
    job = (e := sb.executes()).job()
    plugins = greeted(address_of(sb.home, "sandbox"), token(sb.home, f"plugin:p@{RUN}"))
    closing = sandbox_daemon.threading.Thread(target=sb.driver.close_run, args=(RUN,), daemon=True)
    closing.start()
    until(lambda: RUN in sb.svc.ending)
    assert plugins.call("runtime", {"op": "workload.list"}) == {"ok": []}
    e.tell(job, exit=0, last=True)
    closing.join(30)
    plugins.sock.settimeout(30)
    try:
        assert plugins.recv() is None
    except ConnectionError:
        pass


def test_NET_06_a_service_that_starts_again_is_on_the_runs_networks_before_anything_is_missed(sb):
    """What is held against a session, a run and a job for want of a connection counts from then on (SBX-28, SVC-37, JOB-12)."""
    sid = sb.session()
    sb.hold(sid), sb.open(sid)
    sb.start(answers=False)
    s, run = sb.svc.sessions.get(sid), sb.svc.runs[RUN]
    assert s.until == run.lapse == sb.svc.jobs.away[f"executor@{RUN}"] == float("inf")
    mine = service(sb, "sandbox")
    sb.fake.up.set()
    until(lambda: s.until != float("inf") and run.lapse != float("inf"))
    assert f"{sid}-own" in mine["networks"] and sb.svc.jobs.away[f"executor@{RUN}"] != float("inf") and sb.get(sid)["exit"] is None


# --- one that ends, or does not come up (SBX-34, SBX-35) -------------------------------------------------------------------

def test_SBX_34_a_run_whose_container_ends_is_lost_with_the_status(sb):
    sid = sb.session()
    sb.hold(sid)
    sb.fake.ends(sb.own(sid), 137)
    sb.over(sid)
    assert (sb.get(sid)["exit"], sb.get(sid)["lost"]) == (137, True) and f"{sb.own(sid)} ended with exit status 137" in sb.said(sid)


def test_SBX_34_a_holder_that_says_how_its_process_ended_is_believed(sb):
    sid = sb.session()
    h = sb.hold(sid)
    h.send({"exit": 0})
    sb.over(sid)
    if sb.own(sid) in sb.fake.workloads:
        sb.fake.ends(sb.own(sid), 0)
    assert (sb.get(sid)["exit"], sb.get(sid)["lost"], sb.said(sid)) == (0, False, "")


@pytest.mark.parametrize("how", ["ends", "never connects", "does not start"])
def test_SBX_35_a_run_whose_own_container_does_not_come_up_says_so_with_its_last_lines(sb, how):
    if how == "does not start":
        sb.fake.fails["workload.run"] = "no space left"
    sid = sb.session(up=how != "does not start")
    if how != "does not start":
        sb.fake.log[sb.own(sid)] = "\n".join(f"line {n}." for n in range(30))
        s = sb.svc.sessions.get(sid)
        until(lambda: 25 < s.until - sandbox_daemon.time.monotonic() <= 30)
        if how == "ends":
            sb.fake.ends(sb.own(sid), 3)
        else:
            s.until = 0
    sb.over(sid)
    assert sb.get(sid)["lost"] is False and sb.get(sid)["exit"] and sb.own(sid) in sb.said(sid), sb.said(sid)
    assert how == "does not start" and "no space left" in sb.said(sid) or "line 29." in sb.said(sid) and "line 10." in sb.said(sid) and "line 9." not in sb.said(sid)
    until(lambda: not sb.fake.workloads and not sb.fake.networks and not sb.secrets())  # SBX-33


@pytest.mark.parametrize("how", ["ends", "never connects", "is killed later"])
def test_SBX_34_SBX_35_a_run_whose_executor_is_not_there_has_no_job(sb, how):
    sid = sb.session()
    sb.hold(sid), sb.open(sid)
    sb.fake.log[sb.executor(sid)] = "\n".join(f"line {n}." for n in range(30))
    if how == "is killed later":
        sb.executes().job()
    if how == "never connects":
        until(lambda: RUN in sb.svc.coming)
        sb.svc.coming[RUN] = 0
    else:
        sb.fake.ends(sb.executor(sid), 137)
    with pytest.raises(Error, match="the run's job ended before its host stages were done") as e:
        sb.driver.host_stages(RUN, wait=20)
    assert sb.executor(sid) in e.value.message and "line 29." in e.value.message and "line 9." not in e.value.message
    assert ("137" in e.value.message) == (how != "never connects")
    sb.driver.close_run(RUN)  # nobody waits for a job that is gone


# --- what is left of one that is over (SBX-33, NET-07) -----------------------------------------------------------------------

def test_SBX_33_NET_07_a_sessions_containers_networks_and_secrets_go_once_it_has_ended_and_its_run_is_over(sb):
    sid = sb.session(plan=PLAN)
    h, hold = sb.hold(sid), sb.open(sid)
    job = (e := sb.executes()).job()
    h.send({"exit": 0})
    sb.over(sid)
    assert set(sb.fake.workloads) == {sb.own(sid), sb.executor(sid)} and len(sb.secrets()) == 2  # its run is open, and its job has its exit hooks to run
    asking = sandbox_daemon.threading.Thread(target=sb.driver.close_run, args=(RUN,), daemon=True)
    asking.start()
    e.said()
    e.tell(job, exit=0, last=True)
    asking.join(10)
    until(lambda: not sb.fake.workloads and not sb.fake.networks and not sb.secrets())
    hold.let_go()


def test_SBX_32_SBX_33_the_end_of_a_session_takes_nothing_of_the_one_its_run_was_resumed_in(sb):
    first = sb.session()
    sb.hold(first).send({"exit": 0})
    sb.over(first)
    second = sb.session()
    until(lambda: sb.own(first) not in sb.fake.workloads and f"{first}-own" not in sb.fake.networks)
    assert second != first and set(sb.fake.workloads) == {sb.own(second)} and set(sb.fake.networks) == {f"{second}-own"} and sb.secrets() == [f"{second}-executor", f"{second}-run"][1:]


def test_SBX_33_a_removal_the_runtime_does_not_do_is_tried_again(sb):
    sid = sb.session()
    sb.fake.fails["workload.remove"] = "Docker is busy"
    sb.hold(sid).send({"exit": 0})
    until(lambda: len(sb.fake.of("workload.remove")) > 2)
    del sb.fake.fails["workload.remove"]
    until(lambda: not sb.fake.workloads)


def test_JOB_11_the_executors_container_is_removed_once_it_has_ended_by_itself(sb, monkeypatch):
    """Regression: it was removed as soon as the run's job had ended, and with it what the job had left, which has 5 s after its SIGTERM."""
    monkeypatch.setattr(contained, "LEAVES", 60.0)
    sid = sb.session()
    h, hold = sb.hold(sid), sb.open(sid)
    job = (e := sb.executes()).job()
    closing = sandbox_daemon.threading.Thread(target=sb.driver.close_run, args=(RUN,), daemon=True)
    closing.start()
    e.said()
    e.tell(job, exit=0, last=True)
    closing.join(10)
    h.send({"exit": 0})
    sb.over(sid)
    until(lambda: len([a for a in sb.fake.of("workload.inspect") if a["name"] == sb.executor(sid)]) > 3)
    assert set(sb.fake.workloads) == {sb.own(sid), sb.executor(sid)} and not sb.fake.of("workload.remove") and not closing.is_alive()
    sb.fake.ends(sb.executor(sid), 0)
    until(lambda: not sb.fake.workloads and not sb.fake.networks and not sb.secrets())
    hold.let_go()


def test_a_session_deleted_while_its_container_is_being_started_leaves_none(sb):
    going, go = sandbox_daemon.threading.Event(), sandbox_daemon.threading.Event()
    sb.fake.fails["network.create"] = lambda args: (going.set(), go.wait(10), None)[-1]
    sid = sb.session(up=False)
    assert going.wait(10)
    sb.client.remove(sid)
    go.set()
    until(lambda: sb.fake.of("workload.remove") and not sb.fake.workloads and not sb.fake.networks and not sb.secrets())


def test_a_plan_whose_run_is_never_opened_goes(sb):
    sid = sb.driver.hand_plan(PLAN)
    assert sb.secrets() == [f"{sid}-executor"]
    sb.svc.plans[sid] = (sb.svc.plans[sid][0], 0)
    until(lambda: not sb.secrets() and sid not in sb.svc.plans)


def test_NET_07_a_run_of_no_session_leaves_nothing_as_it_is_closed(sb):
    """Regression: what was handed for it counted as wanted for a minute, its networks with it."""
    sid = sb.driver.hand_plan(PLAN)
    hold = sb.open(sid)
    job = (e := sb.executes()).job()
    e.tell(job, exit=0, last=True)
    sb.driver.close_run(RUN)
    until(lambda: not sb.fake.workloads and not sb.fake.networks and not sb.secrets())
    hold.let_go()


# --- the logs of a run's own containers (SBX-60) -------------------------------------------------------------------------------

def logs(sb, sid) -> dict:
    return {c["container"]: c["log"] for c in sb.client.log(sid)}


def test_SBX_60_the_end_of_each_containers_log_is_answered_while_it_runs_and_once_it_is_gone_and_goes_with_the_session(sb):
    sid = sb.session(plan=PLAN)
    h, hold = sb.hold(sid), sb.open(sid)
    job = (e := sb.executes()).job()
    work = RunSandbox(token(sb.home, f"agent:a@{RUN}"), sb.env).start_process("work", ["/w"])
    another = sb.client.start(run_id="0d1e2f", argv=ARGV, ui="chat", key="p/0d1e2f")["session"]["id"]
    until(lambda: sb.own(another) in sb.fake.workloads)
    sb.fake.log.update({sb.own(sid): "the run's", sb.executor(sid): "the executor's\nté", work: "x" * contained.LOG + "end", sb.own(another): "another's"})
    wanted = {sb.own(sid): "the run's", sb.executor(sid): "the executor's\nté", work: "x" * (contained.LOG - 3) + "end"}
    assert logs(sb, sid) == wanted and sb.client.log(another) == [{"container": sb.own(another), "log": "another's"}]
    e.tell(job, exit=0, last=True)
    sb.driver.close_run(RUN)
    h.send({"exit": 0})
    sb.over(sid)
    until(lambda: set(sb.fake.workloads) == {sb.own(another)})
    assert logs(sb, sid) == wanted
    sb.start()  # and by the next service
    assert logs(sb, sid) == wanted and set(logs(sb, another)) == {sb.own(another)}
    at = sb.home / wire.STATE / "sessions" / sid
    assert len(list(at.glob("*.log"))) == 3 and {p.stat().st_mode & 0o077 for p in at.glob("*.log")} == {0}
    sb.client.remove(sid)
    until(lambda: not at.exists())
    with pytest.raises(sandbox_daemon.held.NotFound):
        sb.client.log(sid)
    hold.let_go()


def test_SBX_60_SBX_16_the_log_of_a_plugins_process_whose_run_closes_as_it_starts_is_kept(sb):
    """Regression: its container was removed by who had started it, and its log with it."""
    sid, going, go, said = sb.session(plan=PLAN), sandbox_daemon.threading.Event(), sandbox_daemon.threading.Event(), []
    sb.hold(sid), sb.open(sid)
    job = (e := sb.executes()).job()
    p, name = RunSandbox(token(sb.home, f"agent:a@{RUN}"), sb.env), f"claude-sandbox-plugin-{sid}-a-late"
    sb.fake.log[name] = "its last words"

    def starts(args):
        if args["name"] == name:
            going.set(), go.wait(10)
    sb.fake.fails["workload.run"] = starts

    def asks():
        with pytest.raises(Error, match="its run's session has ended") as no:
            p.start_process("late", ["/w"])
        said.append(no.value.kind)
    asking = sandbox_daemon.threading.Thread(target=asks, daemon=True)
    asking.start()
    assert going.wait(10)
    e.tell(job, exit=0, last=True)
    sb.driver.close_run(RUN)
    go.set()
    asking.join(10)
    assert said == ["refused"] and name not in sb.fake.workloads and logs(sb, sid).get(name) == "its last words"


@pytest.mark.parametrize("op", ["workload.log", "log.put"])
def test_SBX_60_a_log_that_cannot_be_had_or_kept_is_said_and_holds_up_no_removal(sb, monkeypatch, op):
    sid, said, real = sb.session(), [], sb.svc.sessions.store.ask
    monkeypatch.setattr(sb.svc.log, "warning", lambda text, *args: said.append(text))

    def ask(asked, args, **how):
        if asked == op:
            raise Failed("no space left")
        return real(asked, args, **how)
    monkeypatch.setattr(sb.svc.sessions.store, "ask", ask)
    sb.fake.fails[op] = "no space left"
    sb.hold(sid).send({"exit": 0})
    sb.over(sid)
    until(lambda: not sb.fake.workloads and not sb.fake.networks)
    assert [text for text in said if sb.own(sid) in text and "no space left" in text]


def test_SBX_60_what_is_kept_of_a_session_that_is_no_more_goes_as_the_service_starts(sb):
    ask = sb.svc.sessions.store.ask
    ask("log.put", {"collection": "containers", "key": ["0badc0de", "1"], "data": b"{}\nx"})
    sid = sb.session()
    sb.fake.log[sb.own(sid)] = "mine"
    sb.hold(sid).send({"exit": 0})
    until(lambda: not sb.fake.workloads)
    sb.start()
    assert [key[0] for key in ask("log.list", {"collection": "containers"})] == [sid] and logs(sb, sid) == {sb.own(sid): "mine"}


# --- what a service finds as it starts (SBX-33, SBX-34, SBX-49) ----------------------------------------------------------------

def test_SBX_33_NET_07_what_is_of_no_session_it_keeps_goes_as_it_starts_and_nothing_else(sb):
    sid = sb.session()
    sb.hold(sid)
    mine = sb.fake.workloads[sb.own(sid)]["labels"]
    for name, labels in ((sb.own("deadbeef"), {**mine, contained.SESSION: "deadbeef"}), (sb.own("0ddba11"), {**mine, contained.HOME: "another's"}), ("somebodys", {})):
        sb.fake.workload_run(name, image="x", labels=labels)
        sb.fake.network_create(f"{name}-net", labels)
    sb.start()
    sb.hold(sid)
    until(lambda: sb.own("deadbeef") not in sb.fake.workloads and f"{sb.own('deadbeef')}-net" not in sb.fake.networks)
    assert set(sb.fake.workloads) == {sb.own(sid), sb.own("0ddba11"), "somebodys"} and f"{sid}-own" in sb.fake.networks and "somebodys-net" in sb.fake.networks


@pytest.mark.parametrize("what", ["ended", "gone"])
def test_SBX_34_WEB_37_SBX_49_a_session_whose_container_ended_meanwhile_is_lost_and_one_without_any_was_stopped(sb, monkeypatch, what):
    """The second is one whose start was cut short: the web UI resumes it not by itself."""
    sid = sb.session(meta={"project": "p"})
    sb.hold(sid), sb.open(sid)
    sb.executes().job()
    sb.driver.go(RUN)
    agents = sb.fake.add(f"sandbox-{RID}")
    sb.svc.stop()
    for name in (sb.own(sid), sb.executor(sid)):
        sb.fake.ends(name, 255) if what == "ended" else sb.fake.workload_remove(name)
    sb.start()
    sb.over(sid)
    assert (sb.get(sid)["lost"], "255" in sb.said(sid)) == (what == "ended", what == "ended")
    if what == "ended":  # its process may have been away, as at any start of the service (SVC-37): nobody holds it in that time
        assert 25 < sb.svc.runs[RUN].lapse - sandbox_daemon.time.monotonic() <= 30
        sb.svc.runs[RUN].lapse = 0
    until(lambda: RUN not in sb.svc.runs and RUN not in sb.svc.ending)  # its job with it, without its exit hooks
    until(lambda: not [n for n in sb.fake.workloads if n != agents["name"]] and not sb.fake.networks)
    if what == "gone":
        until(lambda: agents["name"] not in sb.fake.workloads)
    with pytest.raises(AssertionError):
        sb.hold(sid)  # refused (SBX-29)


def test_SBX_33_the_agents_container_that_an_ended_session_left_goes_as_the_service_starts_and_that_of_an_open_run_stays(sb):
    """Regression: a session ended while its container, which the service was killed before it removed, ran on."""
    first = sb.session()
    sb.hold(first).send({"exit": 0})
    sb.over(first)
    sb.svc.stop()
    left, others = sb.fake.add(f"sandbox-{RID}"), sb.fake.add("sandbox-ffffff")
    sb.start()
    until(lambda: left["name"] not in sb.fake.workloads)
    assert others["name"] in sb.fake.workloads
    second = sb.session()
    sb.hold(second), sb.open(second)
    sb.svc.stop()
    sb.fake.add(f"sandbox-{RID}")
    sb.start()
    until(lambda: sb.svc.sessions.get(second).until != float("inf"))
    until(lambda: not [t for t in sandbox_daemon.threading.enumerate() if t.name == "left"])  # it has looked
    assert f"sandbox-{RID}" in sb.fake.workloads


def test_SBX_49_no_session_is_taken_as_stopped_until_the_runtime_answers(sb):
    """After a boot every session would look like one whose start was cut short."""
    sid = sb.session()
    sb.hold(sid)
    sb.svc.stop()
    sb.fake.ends(sb.own(sid), 255)
    sb.start(answers=False)
    until(lambda: sb.svc.contained.reached.is_set() is False and sb.get(sid)["exit"] is None)
    sb.fake.up.set()
    sb.over(sid)
    assert sb.get(sid)["lost"] is True


def test_a_look_that_fails_in_a_way_nobody_thought_of_is_not_the_last(sb, monkeypatch):
    """Regression: the thread that hears what becomes of the containers was over with it."""
    sid = sb.session()
    sb.hold(sid)
    monkeypatch.setattr(sb.svc, "container_ended", lambda c: (monkeypatch.undo(), 1 / 0))
    sb.fake.add("claude-sandbox-run-x", labels={**sb.fake.workloads[sb.own(sid)]["labels"]})
    sb.fake.ends("claude-sandbox-run-x")
    until(lambda: len(sb.fake.of("workload.watch")) > 2)
    sb.fake.ends(sb.own(sid), 9)
    sb.over(sid)
