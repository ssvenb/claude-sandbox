"""src/services/sandbox/host/own.py and the daemon's ops on it: what a run has of the runtime port beside its containers. Volumes and
secrets are the port's own (its Docker adapter's folders, in this test's HOME); networks and containers a stand-in's."""
import os
import threading
import time

import pytest
from support.runtime import Quiet

from acceptance.services import token
from interfaces.service.host.client import Error
from interfaces.service.host.sandbox import RunSandbox
from orchestration.host import Failed, NotFound, docker, runtime as port
from services.sandbox.host import daemon as sandbox_daemon

RUN, RID = "0a1b2c-0f0f0f0f", "0a1b2c"


class Docker:
    """Networks and containers the port was asked for; `.fails` {operation: its error}; `.there` {name: the state of the container of that name},
    `.removed` the names of those removed."""

    def __init__(self):
        self.networks, self.ran, self.fails, self.there, self.removed, self.labels = {}, [], {}, {}, [], {}

    def __call__(self, env=None):
        return Port(self, env)


class Ended(list):
    def close(self):
        pass


class Port:
    def __init__(self, of, env):
        self.of, self.real = of, port.Runtime(env)

    def describe(self):
        return "a stand-in"

    def one(self, name):
        return {"id": name, "name": name, "state": self.of.there[name], "labels": self.of.labels.get(name, {}), "networks": {}, "exit": None}

    def ask(self, op, args=None, **how):
        given, of = port.check(op, args or {}), self.of
        if op.startswith("workload.") and given.get("name", "").startswith(("claude-sandbox-run-", "claude-sandbox-executor-")):  # a run's own (test_contained.py)
            return False
        if op in of.fails:
            raise of.fails[op]
        if op == "network.create":
            of.networks[given["name"]] = given
        elif op == "network.list":
            return [{**n, "members": []} for n in of.networks.values() if given["labels"].items() <= n["labels"].items()]
        elif op == "network.remove":
            return of.networks.pop(given["name"], None) is not None
        elif op == "workload.run":
            if given["name"] in of.there:
                raise Failed(f"the name {given['name']} is in use")
            of.ran.append(given)
            of.there[given["name"]] = "running"
            of.labels[given["name"]] = given.get("labels") or {}
            return given["name"]
        elif op == "workload.remove":
            of.removed.append(given["name"])
            return of.there.pop(given["name"], None) is not None
        elif op == "workload.watch":
            return Quiet([self.one(n) for n in of.there])
        elif op == "workload.inspect":
            if given["name"] not in of.there:
                raise NotFound(f"no container {given['name']}")
            return self.one(given["name"])
        elif op == "workload.list":
            return [self.one(n) for n in of.there if (given.get("labels") or {}).items() <= of.labels.get(n, {}).items()]
        elif op == "image.list":
            return []
        elif op == "image.build":
            return {"exit": 0, "output": ""}
        elif op == "workload.attach":  # the agent's, which has ended by then
            return Ended([{"exit": 0}])
        elif op.startswith(("volume.", "secret.")):
            return self.real.ask(op, args)


@pytest.fixture
def world(home, env, serve, monkeypatch):
    fake = Docker()
    monkeypatch.setattr(sandbox_daemon, "Runtime", fake)
    monkeypatch.setattr(sandbox_daemon, "UNTIE", 0.2)
    monkeypatch.setattr(docker.Adapter, "_cleared", lambda self, folder: (_ for _ in ()).throw(Failed("there is no image")))
    return World(home, env, serve, fake)


class World:
    def __init__(self, home, env, serve, docker_):
        self.home, self.env, self.serve, self.docker = home, env, serve, docker_
        self.driver = RunSandbox(None, env)
        self.start()

    def start(self):
        self.svc = self.serve(sandbox_daemon.Sandbox())

    def open(self, run=RUN, **more):
        env = {**self.env, "RUN_ID": run.partition("-")[0], "RUN_DATE": "20260102", "REPO_URL": "https://x/widget.git", **more}
        self.driver.open_run(run, env, plugins=[{"name": "p", "sibling": True}, {"name": "q", "sibling": False}], agent="a")
        assert self.svc.swept[run].wait(10)
        return self.of(f"plugin:p@{run}")

    def of(self, identity):
        return RunSandbox(token(self.home, identity), self.env)

    def mirror(self, name):
        folder = self.home / ".agent-workspaces" / name
        folder.mkdir(parents=True)
        (folder / "f").write_text("x")
        return folder


def carried(world) -> list:
    """The run's own container asked for as its process does (SBX-03): what came of it, to its end."""
    said = list(world.driver.run_container(RUN, False))
    return [m["event"] for m in said if "event" in m and "build" not in m["event"]]


def refused(fn, *args, **named) -> str:
    with pytest.raises(Error) as e:
        fn(*args, **named)
    assert e.value.kind == "refused", e.value
    return e.value.message


def until(test, within=10):
    end = time.monotonic() + within
    while not test():
        assert time.monotonic() < end, "it did not come to that"
        time.sleep(0.01)


# --- the mirror ---------------------------------------------------------------------------------------------------

def test_the_runs_mirror_is_one_for_all_who_ask_and_goes_with_the_run(world):
    p, q = world.open(), world.of(f"plugin:q@{RUN}")
    assert p.workspace_mirror() == q.workspace_mirror() == p.workspace_mirror() == f"workspace/{RID}"
    folder = world.home / ".agent-workspaces/widget-20260102-0a1b2c"
    assert folder.is_dir() and world.svc.specs[RUN].entries == [f"volume:rw:/workspace:workspace/{RID}"]
    (folder / "f").write_text("not pushed")
    world.driver.close_run(RUN)
    assert not folder.exists()


def test_MIR_03_one_there_is_emptied_where_it_is_and_MIR_10_stops_the_run_where_it_cannot(world):
    folder = world.mirror("old-20200101-0a1b2c")
    p = world.open()
    assert p.workspace_mirror() == f"workspace/{RID}" and os.listdir(folder.parent) == [folder.name] and os.listdir(folder) == []
    world.driver.close_run(RUN)
    folder = world.mirror("old-20200101-0a1b2c")
    folder.chmod(0o500)
    p = world.open()
    try:
        with pytest.raises(Error, match=f"{folder} has to be empty for the run to start.*sudo rm -rf '{folder}'"):
            p.workspace_mirror()
        assert world.svc.specs[RUN].entries == []
    finally:
        folder.chmod(0o700)


def test_MIR_11_opening_a_run_removes_the_mirrors_of_those_that_are_over_and_no_others(world, monkeypatch):
    world.open("111111-00000000")
    monkeypatch.setattr(world.svc.sessions, "list", lambda: [{"run_id": "222222", "exit": None}, {"run_id": "333333", "exit": 0}])
    folders = {n: world.mirror(f"w-20200101-{n}") for n in ("111111", "222222", "333333", "444444", RID)}
    theirs = world.mirror("the-users-own")
    world.open()
    assert {n for n, f in folders.items() if f.exists()} == {"111111", "222222", RID} and theirs.exists()


def test_the_jobs_hooks_wait_for_the_mirrors_of_before_to_be_gone(world, monkeypatch):
    go, sweep = threading.Event(), world.svc.own.sweep
    monkeypatch.setattr(world.svc.own, "sweep", lambda *args: (go.wait(10), sweep(*args)))
    world.driver.open_run(RUN, {**world.env, "RUN_ID": RID}, plugins=[], agent="a")
    agent = world.of(f"agent:a@{RUN}")
    world.driver.go(RUN)
    assert agent.go_wait(0) is False
    go.set()
    assert agent.go_wait(10) is True


def test_a_mirror_a_run_that_was_ending_left_is_removed_by_the_next_daemon(world, monkeypatch):
    p = world.open()
    p.workspace_mirror()
    p.pass_files("/x", {"k": "dg=="})
    [folder] = (world.home / ".agent-workspaces").iterdir()
    [secret] = (world.home / ".local/state/claude-sandbox/sessions/secrets").iterdir()
    over = threading.Event()
    monkeypatch.setattr(world.svc.own, "clear", lambda run, said: over.wait(60))  # it is killed there
    threading.Thread(target=world.driver.close_run, args=(RUN,), daemon=True).start()
    until(lambda: RUN in world.svc.ending and not world.svc.runs)
    world.svc.stop()
    assert folder.exists() and secret.exists()
    world.start()
    until(lambda: not folder.exists() and not secret.exists() and world.svc.store.ask("record.list", {"collection": "runs"}) == [])
    over.set()


# --- volumes: whose (PLG-71, SBX-37, SBX-42) -----------------------------------------------------------------------------

def test_a_volume_is_passed_by_who_was_handed_it_alone(world):
    p, q, agent = world.open(), world.of(f"plugin:q@{RUN}"), world.of(f"agent:a@{RUN}")
    own = p.plugin_volume("data")
    assert own == f"plugin/p/{RID}/data"
    p.pass_volume(own, "/d", True)
    for who, volume in ((q, own), (p, f"plugin/p/{RID}/none"), (p, f"workspace/{RID}"), (p, f"home/a/{RID}"), (agent, f"home/a/{RID}"),
                        (agent, "home/a/ffffff"), (p, "/etc"), (p, "data/x")):
        assert f"'{volume}' is no volume it was handed" in refused(who.pass_volume, volume, "/x")
    (world.home / f".local/state/claude-sandbox/agent/homes/a/{RID}").mkdir(parents=True)  # the agent service made it
    agent.pass_volume(f"home/a/{RID}", "/home/node/.a")
    assert world.svc.specs[RUN].entries == [f"volume:ro:/d:{own}", f"volume:rw:/home/node/.a:home/a/{RID}"]


def test_a_container_of_a_plugins_mounts_what_it_was_handed_writable_only_where_it_is_there(world):
    p, q, agent = world.open(), world.of(f"plugin:q@{RUN}"), world.of(f"agent:a@{RUN}")

    def runs(who, *mounts, **more):
        spec = {"name": "sandbox-x", "image": "claude-agent:x", "mounts": [
            {"source": {kind: name}, "target": f"/m{n}", "readonly": ro} for n, (kind, name, ro) in enumerate(mounts)], **more}
        return who.register_container(spec)
    agent.turn("p", "Plugin 'p'")
    q_own = q.plugin_volume("d")
    p.pass_data_dir("/data")
    secret = p.sibling_pass("pass_files", ["/s", {"k": "dg=="}])
    agent.turn()
    data = "data/widget"
    for mount in (("secret", secret, True), ("volume", data, True), ("volume", q_own, False), ("volume", f"workspace/{RID}", False)):
        assert "mounts" in refused(runs, p, mount) and mount[1] in refused(runs, p, mount)  # nothing of it was answered it yet
    assert q.plugin_spec(["p"]) == [f"secret:/s:{secret}", f"volume:ro:/data:{data}"]
    runs(q, ("secret", secret, False), ("volume", data, True), ("volume", q_own, False), ("volume", f"home/a/{RID}", False))
    assert "to write to" in refused(runs, q, ("volume", data, False))
    for volume in (f"plugin/p/{RID}/d", "home/a/ffffff", f"home/b/{RID}", "data/other"):
        assert f"was not handed '{volume}'" in refused(runs, q, ("volume", volume, True))
    assert f"credentials/{RUN}" in refused(runs, q, ("secret", f"credentials/{RUN}", True))
    assert len(world.docker.ran) == 1  # of those refused none
    world.svc.stop()
    world.start()  # what was handed whom is kept with the run
    runs(q, ("secret", secret, True), ("volume", q_own, False))


def test_SBX_40_SBX_41_a_plugin_asks_the_port_for_no_network_volume_secret_or_stream(world):
    p = world.open()
    for op, args in (("network.create", {"name": "n"}), ("network.list", {}), ("volume.path", {"name": f"workspace/{RID}"}), ("volume.remove", {"name": "data/x"}),
                     ("secret.remove", {"name": "sandbox/x"}), ("workload.watch", {}), ("workload.attach", {"name": "x"})):
        assert f"may not call runtime for {op}" in refused(p.runtime, op, args)
    assert "no field 'subnet'" in refused(p.runtime, "network.create", {"name": "n", "subnet": "x"})  # what is wrong with it first (RTM-03)
    for ask in (lambda **s: p.runtime("workload.run", s), lambda **s: p.register_container(s)):
        assert "networks" in refused(ask, name="x", image="claude-agent:x", networks=[{"name": "n"}])
    assert world.docker.ran == []


def test_SBX_37_a_plugins_volumes_go_as_the_run_is_forgotten_and_no_other_runs(world):
    p = world.open()
    theirs = world.open("ffffff-00000000", RUN_ID="ffffff")
    folder = world.home / ".local/share/claude-sandbox/plugins/p"
    for who in (p, theirs):
        who.plugin_volume("a")
        who.plugin_volume("b")
    world.driver.close_run(RUN)
    assert sorted(os.listdir(folder / RID)) == ["a", "b"]
    (folder / RID / "a/locked").mkdir()
    (folder / RID / "a/locked/f").write_text("x")
    (folder / RID / "a/locked").chmod(0o500)
    with pytest.raises(Error, match="could not remove everything"):
        world.driver.forget_run(RUN)
    assert os.listdir(folder / RID) == ["a"]  # the other went
    (folder / RID / "a/locked").chmod(0o700)
    world.driver.forget_run(RUN)
    assert os.listdir(folder) == ["ffffff"] and sorted(os.listdir(folder / "ffffff")) == ["a", "b"]


# --- files ------------------------------------------------------------------------------------------------------------------

def test_PLG_70_files_are_a_secret_of_their_own_which_goes_with_the_run(world):
    p = world.open()
    one, two = p.pass_files("/x", {"k": "dg=="}), p.pass_files("/x2", {"k": "dzI="})
    folder = world.home / ".local/state/claude-sandbox/sessions/secrets"
    assert one != two and {(folder / s.partition("/")[2] / "k").read_bytes() for s in (one, two)} == {b"v", b"w2"}
    assert world.svc.specs[RUN].entries == [f"secret:/x:{one}", f"secret:/x2:{two}"]
    for files in ({"../k": "dg=="}, {"k": "not base64!"}, {"k": 1}, {}):
        with pytest.raises(Error) as e:
            p.pass_files("/x", files)
        assert e.value.kind == "bad_request"
    world.driver.close_run(RUN)
    assert os.listdir(folder) == []


# --- one run id, one agent container (INST-147) -----------------------------------------------------------------------------------

OTHER, NAME = f"{RID}-1e1e1e1e", f"sandbox-{RID}"  # another run of the same run id: of another project, say
TAKEN = f"the container {NAME} runs already: it is another run's"


def started(world, run=RUN):
    """The run opened and its container started: it runs until the test takes it from world.docker.there."""
    world.open(run)
    world.of(f"agent:a@{run}").staged()
    stream = world.driver.run_container(run, False)
    until(lambda: NAME in world.docker.there)
    return stream


@pytest.fixture
def runs_on(monkeypatch):
    """A container's attachment lasts until the test ends."""
    over = threading.Event()

    class Lasting(Ended):
        def __iter__(self):
            over.wait(30)
            return iter([{"exit": 0}])
    monkeypatch.setitem(globals(), "Ended", Lasting)
    yield
    over.set()


def test_INST_147_a_run_is_refused_while_another_runs_container_has_the_name_and_leaves_that_alone(world, runs_on):
    """Before its job starts; and regression: its end removed the container of the other, which it had been tied to."""
    started(world)
    before = list(world.docker.ran)
    with pytest.raises(Error) as refused_:
        world.driver.open_run(OTHER, {**world.env, "RUN_ID": RID}, plugins=[], agent="a", executor=["/nowhere/no-executor"])
    assert refused_.value.message == TAKEN and OTHER not in world.svc.runs
    assert OTHER not in world.svc.stages
    time.sleep(0.3)  # what its end would remove
    assert world.docker.there == {NAME: "running"} and world.docker.removed == [] and world.docker.ran == before
    world.driver.close_run(RUN)
    until(lambda: NAME not in world.docker.there)
    world.open(OTHER)  # once the first has ended


def test_INST_147_a_refused_runs_session_that_is_stopped_or_deleted_meanwhile_leaves_the_others_container(world, runs_on, monkeypatch):
    """Regression: a session that was stopped removed the container named after its run id, whoever's that was."""
    started(world)
    refusing, go, claim = threading.Event(), threading.Event(), world.svc._claim
    monkeypatch.setattr(world.svc, "_claim", lambda run: (refusing.set(), go.wait(10), claim(run))[-1])
    session, _ = world.svc.sessions.start(argv=["run"], run_id=RID, key=f"elsewhere/{RID}")
    said = []
    opening = threading.Thread(target=lambda: said.append(refused(lambda: world.driver.open_run(OTHER, {**world.env, "RUN_ID": RID}, plugins=[], agent="a"))))
    opening.start()
    assert refusing.wait(10)
    session.stop()  # while the service is still at it
    go.set()
    opening.join(10)
    world.svc.sessions.remove(session)
    time.sleep(0.3)
    assert said == [TAKEN] and world.docker.there == {NAME: "running"} and world.docker.removed == []


def test_INST_147_a_run_that_asks_for_its_container_while_anothers_has_the_name_leaves_that_one(world, runs_on):
    """Regression: the second was tied to the name before the runtime refused it, and its end took the first's container along. Two such runs do not
    open any more (test_sandbox_runs.py); here they do, their claim to the run id forgotten."""
    world.open(OTHER)
    world.of(f"agent:a@{OTHER}").staged()
    world.svc.claims.clear()
    started(world)
    said = [m["event"] for m in world.driver.run_container(OTHER, False) if "event" in m]
    assert said == [{"failed": {"kind": "refused", "message": TAKEN}}] and world.svc._tied(OTHER) == {}
    world.driver.close_run(OTHER)
    time.sleep(0.3)
    assert world.docker.there == {NAME: "running"} and world.docker.removed == []


def test_a_run_opens_whatever_its_run_id_is_as_long_as_it_asks_for_nothing_named_after_it(world):
    """Regression: the look for another run's container (INST-147) refused one that is not 6 hex characters."""
    world.open("old111-0f0f0f0f")
    assert "old111-0f0f0f0f" in world.svc.runs


def test_a_running_container_of_the_name_that_is_no_runs_here_is_left_alone_too(world):
    """Whose it is nobody can say: the run opens, and is refused as it asks for its container, none asked of the runtime."""
    world.docker.there[NAME] = "running"
    world.open()
    world.of(f"agent:a@{RUN}").staged()
    assert carried(world) == [{"failed": {"kind": "refused", "message": TAKEN}}]
    world.driver.close_run(RUN)
    time.sleep(0.3)
    assert world.docker.there == {NAME: "running"} and world.docker.removed == [] and world.docker.ran == []


def test_a_container_that_does_not_start_is_tied_to_its_run_no_more(world):
    world.open()
    world.of(f"agent:a@{RUN}").staged()
    world.docker.fails["workload.run"] = Failed("no such image")
    [failed] = carried(world)
    assert "no such image" in failed["failed"]["message"] and world.svc._tied(RUN) == {}


def test_the_container_of_a_run_that_has_closed_is_waited_for(world, monkeypatch):
    """Its removal goes by the name: the next run's would be taken with it."""
    world.open()
    world.of(f"agent:a@{RUN}").staged()
    carried(world)
    world.docker.fails["workload.remove"] = Failed("Docker is busy")
    world.driver.close_run(RUN)
    world.docker.there[NAME] = "ended"
    world.open(OTHER)
    world.of(f"agent:a@{OTHER}").staged()
    said = []
    asking = threading.Thread(target=lambda: said.extend(m for m in world.driver.run_container(OTHER, False)), daemon=True)
    asking.start()
    asking.join(0.5)
    assert asking.is_alive() and len(world.docker.ran) == 1
    del world.docker.fails["workload.remove"]
    asking.join(10)
    assert not asking.is_alive() and len(world.docker.ran) == 2 and {"event": {"exit": 0}} in said


# --- networks ---------------------------------------------------------------------------------------------------------------------

def test_NET_04_the_agents_container_and_one_that_asks_get_an_outbound_network_each_and_NET_07_they_go(world):
    p, agent = world.open(), world.of(f"agent:a@{RUN}")
    for name, more in (("sandbox-demo", {"outbound": True}), ("sandbox-shut", {}), ("sandbox-too", {"outbound": False})):
        p.register_container({"name": name, "image": "claude-agent:x", **more})
    agent.staged()
    assert carried(world)[-1] == {"exit": 0}
    demo, shut, too, own = world.docker.ran
    [services, mine], [its] = own["networks"], demo["networks"]  # the first: with the services it may call (NET-02)
    assert "networks" not in shut and "networks" not in too and mine != its and set(world.docker.networks) == {services["name"], mine["name"], its["name"]}
    assert all(n["outbound"] is (n["name"] != services["name"]) and n["labels"]["claude-sandbox.run"] == RUN for n in world.docker.networks.values())
    world.driver.close_run(RUN)
    until(lambda: world.docker.networks == {})


def test_NET_08_no_network_to_be_had_starts_no_container_and_says_why(world):
    p, agent = world.open(), world.of(f"agent:a@{RUN}")
    world.docker.fails["network.create"] = Failed("the address range 10.0.0.0/27 has no free /28 left")
    agent.staged()
    with pytest.raises(Error, match="no free /28 left"):
        p.register_container({"name": "sandbox-demo", "image": "claude-agent:x", "outbound": True})
    [failed] = carried(world)
    assert "no free /28 left" in failed["failed"]["message"]
    assert world.docker.ran == [] and world.svc._tied(RUN) == {}


def test_a_container_that_does_not_start_leaves_no_network(world):
    p = world.open()
    world.docker.fails["workload.run"] = Failed("no such image")
    with pytest.raises(Error, match="no such image"):
        p.register_container({"name": "sandbox-demo", "image": "claude-agent:x", "outbound": True})
    assert world.docker.networks == {}


def test_WEB_111_one_that_asks_for_host_access_gets_a_network_of_its_own_of_that_kind(world):
    p = world.open()
    for name in ("sandbox-page", "sandbox-other"):
        p.register_container({"name": name, "image": "claude-agent:x", "host_access": True, "outbound": False})
    [[one], [other]] = [asked["networks"] for asked in world.docker.ran]
    assert one != other and set(world.docker.networks) == {one["name"], other["name"]}
    assert all((n["outbound"], n["host_access"]) == (False, True) and n["labels"]["claude-sandbox.run"] == RUN for n in world.docker.networks.values())
    assert not any("host_access" in asked for asked in world.docker.ran)
    world.docker.fails["workload.run"] = Failed("no such image")
    with pytest.raises(Error, match="no such image"):
        p.register_container({"name": "sandbox-third", "image": "claude-agent:x", "host_access": True})
    assert set(world.docker.networks) == {one["name"], other["name"]}


@pytest.mark.parametrize("way", ["outbound", "host_access"])
def test_a_containers_way_is_true_or_false_and_one_of_the_two_at_most(world, way):
    p = world.open()
    assert way in refused(p.register_container, {"name": "x", "image": "claude-agent:x", way: "yes"})
    assert "one of the two" in refused(p.register_container, {"name": "x", "image": "claude-agent:x", "outbound": True, "host_access": True})
    assert world.docker.ran == [] and world.docker.networks == {}


def test_NET_07_a_daemon_that_starts_removes_the_networks_of_its_own_runs_that_are_over_alone(world):
    world.open()
    world.of(f"agent:a@{RUN}").staged()
    carried(world)
    open_ = {n["name"] for n in world.docker.ran[-1]["networks"]}
    labels = world.docker.networks[max(open_)]["labels"]
    world.docker.networks["over"] = {"name": "over", "labels": {**labels, "claude-sandbox.session": "deadbeef"}, "outbound": True}
    world.docker.networks["of-before"] = {"name": "of-before", "labels": {k: v for k, v in {**labels, "claude-sandbox.run": "ffffff-0"}.items() if k != "claude-sandbox.session"}, "outbound": True}
    world.docker.networks["theirs"] = {"name": "theirs", "labels": {**labels, "claude-sandbox.run": "ffffff-0", "claude-sandbox.home": "other"}, "outbound": True}
    world.svc.stop()
    world.docker.fails["network.list"] = Failed("Cannot connect to the Docker daemon")  # the machine boots
    world.start()
    time.sleep(0.3)
    assert "over" in world.docker.networks
    del world.docker.fails["network.list"]
    until(lambda: not {"over", "of-before"} & set(world.docker.networks))
    assert set(world.docker.networks) == {*open_, "theirs"}
