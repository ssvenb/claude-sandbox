"""src/services/sandbox/host/daemon.py's start_process: the containers of the plugins' processes (SBX-38, SBX-39), what each is handed, how it ends and what waits for that (SBX-14..SBX-16,
SBX-26, NET-07), over a runtime of the test's (support/runtime.py). Such a container's first program, process.py: the driver interface's tests. On a real Docker: tests/real/acceptance/stack/test_stack_plugin_processes.py."""
import base64
import json
import sys
import threading
import types

import pytest
from support.poll import until

from acceptance.services import Executor, address_of, greeted, token
from interfaces.service.host.client import Error
from interfaces.service.host.sandbox import RunSandbox
from services.interface import server, wire
from services.sandbox.host import contained, daemon as sandbox_daemon, planned

RUN = "0a1b2c-1a2b3c4d"
TOKEN = f"{planned.FURTHER}/g/token"
PLAN = {"files": [{"path": p, "data": base64.b64encode(t).decode()} for p, t in (("settings/g/credential", b"c"), (TOKEN, b"first"), ("host/OTHER", b"o"))], "paths": {}, "user": {},
        "follow": [{"entry": "g", "path": TOKEN, "version": 1}]}


@pytest.fixture
def sb(home, env, serve, monkeypatch):
    """The sandbox service with the run open: `.p` as its plugin p, `.of(who)` as another caller; `.fake` the runtime; `.close()` the run closed, `.executor` its executor, whose job `.job` is over once `.over()`;
    `.secret(name)` what the container of that name is handed."""
    monkeypatch.setattr(sandbox_daemon, "UNTIE", 0.2)
    monkeypatch.setattr(contained, "ENDS", 30.0)
    s = types.SimpleNamespace(home=home, env=env, driver=RunSandbox(None, env), fake=None, started=[])

    def start():
        s.svc = sandbox_daemon.Sandbox()
        serve(s.svc, fake=s.fake)
        s.fake = s.svc.fake

    def open_(**more):
        s.sid = s.driver.hand_plan(PLAN)
        s.driver.open_run(RUN, {**env, "RUN_ID": RUN[:6], "OF_THE_RUN": "1", "BASH_FUNC_x%%": "() { :; }", **more}, plugins=[{"name": n} for n in ("p", "q")], agent="a", executor=["/executor"], session=s.sid)

    def of(who):
        return RunSandbox(token(home, f"{who}@{RUN}"), env)

    def secret(name):
        [mount] = s.fake.workloads[name]["asked"]["mounts"]
        assert mount["target"] == wire.AT and mount["readonly"] is True
        at = home / wire.STATE / "sessions/secrets" / mount["source"]["secret"].removeprefix("sandbox/")
        return {f.name: f.read_text() for f in at.iterdir()}

    def close():
        s.executor = s.executor if s.executor is not None else Executor(home, "sandbox", f"executor@{RUN}").ok()
        s.job = s.executor.job()
        asking = threading.Thread(target=s.driver.close_run, args=(RUN,), daemon=True)
        asking.start()
        until(lambda: RUN in s.svc.ending)
        return asking
    s.executor = None
    s.start, s.open, s.of, s.secret, s.close = start, open_, of, secret, close
    s.over = lambda: s.executor.tell(s.job, exit=0, last=True)
    s.left = lambda: [p.name for p in (home / wire.STATE / "sessions/secrets").glob("*")]
    s.name = lambda plugin, name: f"claude-sandbox-plugin-{s.sid}-{plugin}-{name}"
    start()
    open_()
    s.p = of("plugin:p")
    until(lambda: f"claude-sandbox-executor-{s.sid}" in s.fake.workloads)
    yield s
    if s.executor is not None:
        s.executor.close()


def refuse_all():
    raise Error("failed", "the service is gone")


def refused(call, kind) -> str:
    with pytest.raises(Error) as e:
        call()
    assert e.value.kind == kind, e.value.message
    return e.value.message


# --- what it is, and is handed ----------------------------------------------------------------------------------------------------

def test_SBX_38_NET_01_NET_04_SEC_110_a_process_has_a_container_like_the_executors_with_the_environment_of_the_job(sb):
    name = sb.p.start_process("work", ["/p/work.py", "an argument"])
    assert name == sb.name("p", "work")
    asked, executor = sb.fake.workloads[name]["asked"], sb.fake.workloads[f"claude-sandbox-executor-{sb.sid}"]["asked"]
    assert [asked["command"], *asked["args"]] == [sys.executable, "-I", str(contained.PROGRAM), "/p/work.py", "an argument"]
    assert {k: asked[k] for k in ("image", "user", "unprivileged", "reaper", "networks", "host_services")} == {k: executor[k] for k in ("image", "user", "unprivileged", "reaper", "networks", "host_services")}
    assert (asked["labels"][contained.KIND], asked["labels"][contained.SESSION], asked["labels"][contained.OF]) == ("plugin", sb.sid, RUN)
    assert asked["env"]["OF_THE_RUN"] == "1" and asked["env"]["PATH"] == sb.env["PATH"] and asked["env"][wire.ADDRESSES] == wire.named() and asked["env"][wire.HANDED] == wire.AT
    assert "BASH_FUNC_x%%" not in asked["env"]  # a shell's exported function: the port takes no such name
    assert set(sb.secret(name)) == {"token", "plan"} and sb.secret(name)["token"] == token(sb.home, f"plugin:p@{RUN}") and sb.secret(name)["token"] not in json.dumps(asked)


def test_SBX_43_it_is_the_runs_own_to_ask_for_and_the_agent_may_have_one_too(sb):
    name = sb.p.start_process("work", ["/p/work.py"])
    sb.fake.log[name] = "one\ntwo\nthree"
    assert sb.of("plugin:q").runtime("workload.inspect", {"name": name})["state"] == "running" and sb.p.runtime("workload.log", {"name": name, "tail": 1}) == "three"
    assert sb.of("agent:a").start_process("work", ["/a/work.py"]) == sb.name("a", "work")


def test_SBX_39_NET_02_one_that_serves_the_agent_is_on_its_network_by_the_plugins_name_and_the_two_have_a_secret(sb):
    name, quiet = sb.p.start_process("work", ["/p/work.py"], serves=7001), sb.of("plugin:q").start_process("work", ["/q/work.py"])
    asked = sb.fake.workloads[name]["asked"]
    assert asked["networks"][-1] == {"name": f"{sb.sid}-agent", "aliases": ["p"]} and len(sb.fake.workloads[quiet]["asked"]["networks"]) == 2
    secret = sb.secret(name)["secret"]
    assert len(bytes.fromhex(secret)) == 32 and secret not in json.dumps(asked) and "secret" not in sb.secret(quiet)
    agents = sb.svc.contained.agents(sb.sid, RUN, sb.svc.runs[RUN].args["env"])
    assert agents["network"]["name"] == f"{sb.sid}-agent" and sb.fake.networks[f"{sb.sid}-agent"]["labels"][contained.ON] == "credproxy"
    at = sb.home / wire.STATE / "sessions/secrets" / f"{sb.sid}-agent"
    assert {f.name for f in at.iterdir()} == {"token", "plugin-p"} and (at / "plugin-p").read_text() == secret


def test_SEC_16_NET_03_one_beside_the_agent_that_takes_routes_has_its_own_token_alone_and_nothing_of_the_process(sb, monkeypatch):
    """Tunnels and plugins' processes in one run: three networks and three secrets, the agent's of both."""
    monkeypatch.setattr(sb.svc.own, "mounts", lambda *args: True)
    process_, demo = sb.p.start_process("work", ["/p/work.py"], serves=7001), "demo"
    sb.p.register_container({"name": demo, "image": "x", "mounts": [{"source": {"secret": "sandbox/of-p"}, "target": "/run/credential-proxy/up", "readonly": True}]})
    agents = sb.svc.contained.agents(sb.sid, RUN, sb.svc.runs[RUN].args["env"])
    secrets = {n: {f.name for f in (sb.home / wire.STATE / "sessions/secrets" / f"{sb.sid}-{n}").iterdir()} for n in ("agent", "sibling")}
    assert secrets == {"agent": {"token", "plugin-p"}, "sibling": {"token"}}
    [own] = [n["name"] for n in sb.fake.workloads[demo]["asked"]["networks"]]
    assert own not in {n["name"] for n in (*sb.fake.workloads[process_]["asked"]["networks"], agents["network"])}
    assert sb.fake.networks[own]["labels"][contained.ON] == sb.fake.networks[agents["network"]["name"]]["labels"][contained.ON] == "credproxy"


def test_SVC_35_a_process_keeps_its_connection_here_until_it_is_gone(sb, monkeypatch):
    """Its run has closed and its job has ended, and it may still ask what it needs to end (SBX-38)."""
    ending = threading.Event()
    monkeypatch.setattr(sb.svc.contained, "end", lambda cid: ending.wait(30))
    monkeypatch.setattr(server, "ASKING", 0.0)
    sb.p.start_process("work", ["/p/work.py"])
    with greeted(address_of(sb.home, "sandbox"), token(sb.home, f"plugin:p@{RUN}")) as its:
        asking = sb.close()
        sb.over()
        asking.join(30)  # who closes the run does not wait for it
        assert its.call("runtime", {"op": "workload.list"}).keys() == {"ok"} and its.call("ping") == {"ok": "pong"}
        ending.set()
        its.sock.settimeout(30)
        try:
            assert its.recv() is None
        except ConnectionError:
            pass


def test_a_second_process_of_a_name_and_a_second_that_serves_the_agent_are_refused_while_there_is_one(sb):
    name = sb.p.start_process("work", ["/p/work.py"], serves=7001)
    assert "runs already" in refused(lambda: sb.p.start_process("work", ["/p/work.py"]), "conflict")
    assert "serves the agent already" in refused(lambda: sb.p.start_process("more", ["/p/more.py"], serves=7002), "conflict")
    first = sb.fake.workloads[name]["id"]
    sb.fake.ends(name, 3)
    assert sb.p.start_process("work", ["/p/work.py"], serves=7001) == name and sb.fake.workloads[name]["id"] != first


def test_one_that_served_the_agent_and_has_ended_keeps_no_other_from_it(sb):
    """Regression: its entry alone counted, which stays until the run closes."""
    first = sb.p.start_process("a", ["/p/a.py"], serves=7001)
    sb.fake.ends(first, 1)
    second = sb.p.start_process("b", ["/p/b.py"], serves=7001)
    assert (sb.home / wire.STATE / "sessions/secrets" / f"{sb.sid}-agent" / "plugin-p").read_text() == sb.secret(second)["secret"]
    assert "serves the agent already" in refused(lambda: sb.p.start_process("a", ["/p/a.py"], serves=7001), "conflict")


@pytest.mark.parametrize("args, says", [(("../x", ["/w"]), "no process's name"), (("w", []), "command is"), (("w", ["/w", 7]), "command is"), (("w", ["/w"], None, 0), "is no port"),
                                        (("w", ["/w"], {"../x": b""}), "files holds"), (("w", ["/w"], {"/etc/x": b""}), "files holds")])
def test_what_is_no_request_for_one_is_refused_and_starts_nothing(sb, args, says):
    before = set(sb.fake.workloads)
    assert says in refused(lambda: sb.p.start_process(*args), "bad_request")
    assert set(sb.fake.workloads) == before and sb.left() == [f"{sb.sid}-executor"]


def test_one_whose_container_does_not_start_leaves_nothing(sb):
    sb.fake.fails["workload.run"] = "no space left"
    assert "no space left" in refused(lambda: sb.p.start_process("work", ["/p/work.py"]), "failed")
    assert sb.left() == [f"{sb.sid}-executor"] and sb.svc._tied(RUN) == {}


def test_SBX_15_SBX_38_the_secret_of_one_that_does_not_start_goes_before_the_record_of_it(sb, monkeypatch):
    """Regression: the record went first, so that a service that was killed in between left the secret for good."""
    real, seen = sb.svc._ask, []

    def ask(op, args, **how):
        if op == "secret.remove":
            seen.append(list(sb.svc._tied(RUN)))
        return real(op, args, **how)
    monkeypatch.setattr(sb.svc, "_ask", ask)
    sb.fake.fails["workload.run"] = "no space left"
    assert "no space left" in refused(lambda: sb.p.start_process("work", ["/p/work.py"]), "failed")
    assert seen and all(names for names in seen), f"tied to nothing as its secret is removed: {seen}"
    assert sb.svc._tied(RUN) == {}


def test_SBX_15_SBX_38_a_secret_that_cannot_be_removed_then_goes_with_the_session(sb, monkeypatch):
    """Regression: nobody tried again, since the record had the process no more."""
    real, fails = sb.svc._ask, [True]

    def ask(op, args, **how):
        if op == "secret.remove" and fails:
            raise Error("failed", "Docker goes down")
        return real(op, args, **how)
    monkeypatch.setattr(sb.svc, "_ask", ask)
    sb.fake.fails["workload.run"] = "no space left"
    assert "no space left" in refused(lambda: sb.p.start_process("work", ["/p/work.py"]), "failed")
    assert [name for name in sb.left() if "work" in name] and len(sb.svc._tied(RUN)) == 1
    fails.clear()
    sb.close()
    assert until(lambda: not [name for name in sb.left() if "work" in name], 20), f"left for good: {sb.left()}"


# --- the files of the plan (USR-12, USR-13, SEC-117) ---------------------------------------------------------------------------------

def of_plan(sb, name: str) -> dict:
    """{path in the plan: what it holds} in the container of that name."""
    handed = sb.secret(name)
    return {f["path"]: handed[f["key"]] for f in json.loads(handed["plan"])["files"]}


def test_USR_13_a_token_signed_anew_is_put_in_the_processes_that_were_handed_it_and_in_no_other(sb):
    files = {"settings/g/credential": b"c", TOKEN: b"first"}
    has, other = sb.p.start_process("has", ["/w"], files), sb.p.start_process("other", ["/w"], {"host/OTHER": b"o"})
    assert of_plan(sb, has) == {p: t.decode() for p, t in files.items()} and of_plan(sb, other) == {"host/OTHER": "o"}
    run = sb.svc.runs[RUN]
    with run.lock:
        sb.svc.renew(run, run.state["follow"][0]["key"], b"second")
    assert of_plan(sb, has) == {"settings/g/credential": "c", TOKEN: "second"} and of_plan(sb, other) == {"host/OTHER": "o"}
    assert "second" in [f.read_text() for f in (sb.home / wire.STATE / "sessions/secrets" / f"{sb.sid}-executor").iterdir()]


def test_USR_13_what_is_renewed_as_a_process_is_started_is_looked_at_once_more(sb):
    """Its caller read the files before: they may have been put anew in between, which nobody tells of again."""
    asked = []
    sb.svc.renewing.again = asked.append
    sb.p.start_process("none", ["/w"], {"host/OTHER": b"o"})
    assert asked == []
    sb.p.start_process("has", ["/w"], {TOKEN: b"first"})
    assert [run.id for run in asked] == [RUN]


# --- its end ------------------------------------------------------------------------------------------------------------------------------

def test_SBX_14_SBX_38_as_the_run_closes_each_is_told_to_end_and_goes_with_its_secret_and_then_the_networks(sb):
    names = [sb.p.start_process("work", ["/w"], serves=7001), sb.of("plugin:q").start_process("work", ["/w"])]
    asking = sb.close()
    assert until(lambda: not [n for n in names if n in sb.fake.workloads], 5)
    assert sorted(sb.fake.signalled) == sorted((n, 15) for n in names)
    assert sb.of("agent:a").exit_wait(5) is True and sb.fake.networks
    sb.over()
    asking.join(10)
    assert until(lambda: not sb.fake.workloads and not sb.fake.networks and not sb.left(), 5) and sb.svc._tied(RUN) == {}


def test_SBX_38_SBX_26_NET_07_one_that_does_not_end_holds_up_no_hook_but_the_networks_and_a_run_opened_again(sb):
    """The exit hooks run, the job ends and close_run answers all the same; the process has its time, the networks stay till it is gone, and the next run's job waits for that."""
    name = sb.p.start_process("work", ["/w"])
    sb.fake.deaf.add(name)
    asking, first = sb.close(), sb.sid
    assert sb.of("agent:a").exit_wait(5) is True and name in sb.fake.workloads
    sb.over()
    asking.join(10)
    assert not asking.is_alive() and {f"{first}-own", f"{first}-own-out"} <= set(sb.fake.networks)
    sb.open()
    assert sb.sid != first
    until(lambda: "before" in sb.svc.runs[RUN].state)
    assert "runs" not in str(sb.svc.runs[RUN].state["job"]) and sb.svc.runs[RUN].state["job"] is None  # its executor is not started
    assert name in sb.fake.workloads and f"claude-sandbox-executor-{sb.sid}" not in sb.fake.workloads
    sb.fake.ends(name, 137)
    assert until(lambda: f"claude-sandbox-executor-{sb.sid}" in sb.fake.workloads and name not in sb.fake.workloads, 10)
    assert until(lambda: not [n for n in sb.fake.networks if n.startswith(first)], 10) and f"{sb.sid}-own" in sb.fake.networks
    assert sb.fake.signalled == [(name, 15)]


def test_SBX_26_a_run_opened_again_that_closes_meanwhile_leaves_the_process_of_the_session_before_alone(sb):
    """It has its time, is told once, and its networks wait for it, whatever becomes of the run opened again."""
    name = sb.p.start_process("work", ["/w"])
    sb.fake.deaf.add(name)
    asking, first = sb.close(), sb.sid
    sb.over()
    asking.join(10)
    sb.open()
    sb.driver.close_run(RUN)
    assert until(lambda: sb.svc.claims.get(RUN[:6]) == [sb.svc.ending[RUN]], 5)  # the second is over, and the first still ends
    assert until(lambda: len([t for t in threading.enumerate() if t.name == f"untie {RUN}"]) == 1, 5)  # nor does the second look after it
    assert sb.fake.signalled == [(name, 15)] and name in sb.fake.workloads and name in sb.svc._tied(RUN) and f"{first}-own" in sb.fake.networks
    sb.fake.ends(name, 0)
    assert until(lambda: not sb.fake.workloads and not sb.fake.networks and not sb.left(), 10) and sb.svc._tied(RUN) == {} and sb.fake.signalled == [(name, 15)]


def test_SBX_46_a_containers_name_is_free_once_it_is_gone_though_a_process_beside_it_still_ends(sb):
    """Regression: another run that asked for the name waited for the closed run's slowest process, and was refused after 30 s."""
    name = sb.p.start_process("work", ["/w"])
    sb.fake.deaf.add(name)
    spec = {"name": "demo", "image": "claude-sandbox-runs-not", "command": "x"}
    assert sb.p.register_container(spec) == "demo"
    sb.close()
    assert until(lambda: "demo" not in sb.fake.workloads, 5) and name in sb.fake.workloads
    assert until(lambda: set(sb.svc._tied(RUN)) == {name}, 5)
    other = "0d1e2f-5e6f7a8b"
    sb.driver.open_run(other, {**sb.env, "RUN_ID": other[:6]}, plugins=[{"name": "p"}], agent="a")
    assert RunSandbox(token(sb.home, f"plugin:p@{other}"), sb.env).register_container(spec) == "demo" and name in sb.fake.workloads


def test_SBX_38_one_that_does_not_end_is_removed_once_its_time_is_over(sb, monkeypatch):
    monkeypatch.setattr(contained, "ENDS", 0.5)
    name = sb.p.start_process("work", ["/w"])
    sb.fake.deaf.add(name)
    sb.close()
    assert until(lambda: name not in sb.fake.workloads, 10) and sb.fake.signalled == [(name, 15)]


def test_SBX_16_none_is_started_once_the_run_has_closed(sb):
    sb.close()
    before = set(sb.fake.workloads)
    assert "its run's session has ended" in refused(lambda: sb.p.start_process("late", ["/w"]), "refused")
    assert set(sb.fake.workloads) == before


@pytest.mark.parametrize("ended", [False, True], ids=["the earlier one still ends", "the earlier one has ended by itself"])
def test_SBX_16_nor_by_a_name_or_as_a_server_that_the_closed_run_has_already(sb, ended):
    """Regression: a conflict was answered, and the container of one that had ended removed, before the run was looked at."""
    name = sb.p.start_process("work", ["/w"], serves=7001)
    sb.fake.deaf.add(name)
    sb.svc._untie = lambda run_id, done, gone, **_: done.set()  # its container is there yet, as while the service gets to it
    if ended:
        sb.fake.ends(name, 3)
    sb.close()
    for args in (("work", ["/w"]), ("work", ["/w"], None, 7001), ("more", ["/w"], None, 7001)):
        assert "its run's session has ended" in refused(lambda: sb.p.start_process(*args), "refused")  # noqa: B023
    assert name in sb.fake.workloads


def test_SBX_16_nor_one_whose_run_closes_as_it_starts(sb):
    going, go = threading.Event(), threading.Event()
    sb.fake.fails["workload.run"] = lambda args: (going.set(), go.wait(10), None)[-1]
    said = []
    asking = threading.Thread(target=lambda: said.append(refused(lambda: sb.p.start_process("late", ["/w"]), "refused")), daemon=True)
    asking.start()
    assert going.wait(10)
    sb.close()
    go.set()
    asking.join(10)
    assert "its run's session has ended" in said[0] and sb.name("p", "late") not in sb.fake.workloads and f"{sb.sid}-p-late-plugin" not in sb.left()


@pytest.mark.parametrize("closed", [False, True], ids=["the run closed while no service was there", "the service went as the process ended"])
def test_SBX_15_NET_07_a_service_that_starts_again_ends_the_processes_of_a_run_that_is_over(sb, closed):
    name = sb.p.start_process("work", ["/w"])
    sb.fake.deaf.add(name)
    if closed:
        asking = sb.close()
        sb.over()
        asking.join(10)
        sb.fake.ends(f"claude-sandbox-executor-{sb.sid}", 0)
    sb.svc.stop()
    sb.svc._ask = lambda *args, **how: refuse_all()  # nothing more is heard of it, as of one whose container is gone
    if not closed:  # as a service that went before it had marked the run as closing leaves it
        sb.svc.store.ask("record.remove", {"collection": "runs", "key": [RUN]})
        sb.fake.workload_remove(f"claude-sandbox-executor-{sb.sid}")
    sb.start()
    assert until(lambda: sb.fake.signalled == [(name, 15)], 10) and until(sb.svc.contained.reached.is_set, 5)
    assert until(lambda: not [t for t in threading.enumerate() if t.name == "networks"], 5)
    assert f"{sb.sid}-own" in sb.fake.networks and name in sb.fake.workloads
    sb.fake.ends(name, 0)
    assert until(lambda: not sb.fake.workloads and not sb.fake.networks and not sb.left(), 10)


def test_a_runtime_that_goes_as_one_ends_is_asked_again(sb):
    name = sb.p.start_process("work", ["/w"])
    sb.fake.fails["workload.attach"] = "Docker is busy"
    sb.close()
    assert until(lambda: len(sb.fake.of("workload.attach")) > 2, 10) and name in sb.fake.workloads
    del sb.fake.fails["workload.attach"]
    assert until(lambda: name not in sb.fake.workloads, 10)


# --- a container that it reaches (SBX-13, SBX-62, NET-03) ---------------------------------------------------------------------------

VM = {"name": "vm", "image": "x"}


def test_SBX_13_NET_03_one_that_is_reached_shares_a_network_that_leads_nowhere_with_that_process_alone(sb):
    process_ = sb.p.start_process("work", ["/p/work.py"])
    sb.of("plugin:q").start_process("work", ["/q/work.py"])
    before = set(sb.fake.workloads[process_]["networks"])
    assert sb.p.register_container({**VM, "outbound": True, "reached": "work"}) == "vm"
    [inner] = set(sb.fake.workloads[process_]["networks"]) - before
    asked = [n["name"] for n in sb.fake.workloads["vm"]["asked"]["networks"]]
    assert inner in asked and len(asked) == 2 and sb.fake.networks[inner]["outbound"] is False and contained.ON not in sb.fake.networks[inner]["labels"]
    assert {n: [w for w, its in sb.fake.workloads.items() if n in its["networks"]] for n in asked} == {inner: [process_, "vm"], next(n for n in asked if n != inner): ["vm"]}
    assert "reached" not in sb.fake.workloads["vm"]["asked"]
    sb.p.register_container({**VM, "reached": "work"})  # again under its name: no network more
    assert set(sb.fake.workloads[process_]["networks"]) == {*before, inner}


@pytest.mark.parametrize("what", ["nobody", "another's", "ended"])
def test_SBX_62_reached_that_names_no_process_of_the_callers_that_runs_is_not_found_and_nothing_is_made(sb, what):
    if what == "another's":
        sb.of("plugin:q").start_process("work", ["/q/work.py"])
    if what == "ended":
        sb.fake.ends(sb.p.start_process("work", ["/p/work.py"]), 1)
    networks = set(sb.fake.networks)
    said = refused(lambda: sb.p.register_container({**VM, "reached": "work", "outbound": True}), "not_found")
    assert "reached" in said and "'work'" in said and "vm" not in sb.fake.workloads and set(sb.fake.networks) == networks


@pytest.mark.parametrize("wrong", [True, 1, ["work"], {}])
def test_RTM_03_reached_is_a_name(sb, wrong):
    assert "reached" in refused(lambda: sb.p.register_container({**VM, "reached": wrong}), "refused")


def test_a_process_that_cannot_be_put_on_the_network_starts_nothing_and_leaves_none(sb):
    sb.p.start_process("work", ["/p/work.py"])
    networks = set(sb.fake.networks)
    sb.fake.fails["network.connect"] = "no address"
    assert refused(lambda: sb.p.register_container({**VM, "reached": "work"}), "failed") == "no address"
    assert "vm" not in sb.fake.workloads and set(sb.fake.networks) == networks
