"""Acceptance tests of what a plugin or the agent of a run may mount in a container it starts (REQUIREMENTS.md › Services › The sandbox
service, SBX-42; › Plugins › The plugin interface, PLG-71's `sibling_pass`): only what it was handed. Asked on the service's own
address as a plugin and as the agent (runtime.py's Port, over a stand-in docker, whose containers' binds say what was mounted), and in runs end
to end (conftest.py's `cred`), whose hooks and page server ask through the helpers."""
import json
import os
import signal
import subprocess
import sys

import pytest

from support.harness import FakeDocker, load

from acceptance.services import SANDBOX, Hold, ask, until

rt = load("src/services/tests/acceptance/runtime.py")

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

RUN_ID, OTHER_ID = "0a1b2c", "0d1e2f"
OTHER = f"{OTHER_ID}-1a2b3c4d"
STATE, SHARE = ".local/state/claude-sandbox", ".local/share/claude-sandbox"
PLACES = {  # what lies there without having been handed to anybody: a volume's or a secret's place on the host (ARCHITECTURE.md)
    "another run's home": f"{STATE}/agent/homes/mine/{OTHER_ID}",
    "another agent's home": f"{STATE}/agent/homes/claude/{RUN_ID}",
    "another project's data": f"{SHARE}/data/other",
    "the credentials of its own run": f"{STATE}/credentials/runs/{rt.RUN}/credentials",
    "the credentials of another run": f"{STATE}/credentials/runs/{OTHER}/credentials",
    "a secret of the agent service": f"{STATE}/agent/secrets/login",
    "a secret of the sandbox service": f"{STATE}/sessions/secrets/plan",
}
NOT_HANDED = {
    "another plugin's volume": {"volume": f"plugin/q/{RUN_ID}/data"},
    "a path in another plugin's volume": {"volume": f"plugin/q/{RUN_ID}/data", "path": "sub"},
    "its own volume of another run": {"volume": f"plugin/p/{OTHER_ID}/data"},
    "another run's mirror": {"volume": f"workspace/{OTHER_ID}"},
    "the run's mirror, which it did not ask for": {"volume": f"workspace/{RUN_ID}"},
    "another run's home": {"volume": f"home/mine/{OTHER_ID}"},
    "another agent's home": {"volume": f"home/claude/{RUN_ID}"},
    "another project's data": {"volume": "data/other"},
    "a volume never made": {"volume": f"plugin/p/{RUN_ID}/never"},
    "the credentials of its own run": {"secret": f"credentials/{rt.RUN}"},
    "a key of the credentials of its own run": {"secret": f"credentials/{rt.RUN}", "keys": ["k"]},
    "the credentials of another run": {"secret": f"credentials/{OTHER}"},
    "a secret of the agent service": {"secret": "agent/login"},
    "a secret of the sandbox service": {"secret": "sandbox/plan"},
}


@pytest.fixture
def port(tmp_path):
    made = rt.Port(tmp_path, open_=False)
    yield made
    made.close()


def container(name: str, *mounts: dict) -> dict:
    return {"name": name, "image": "claude-agent:x", "mounts": list(mounts)}


def mount(source: dict, target="/m", readonly=False) -> dict:
    return {"source": source, "target": target, "readonly": readonly}


def started(port, via: str, spec: dict, who: str = "plugin:p"):
    """A container asked for by `register_container` or by runtime("workload.run"): the service's answer."""
    return port.call("register_container", {"spec": spec}, who) if via == "register_container" else port.call("runtime", {"op": "workload.run", "args": spec}, who)


def binds(body: dict) -> dict:
    """{target: (source on the host, whether read-only)} of a container Docker was asked for."""
    return {b.split(":")[1]: (b.split(":")[0], b.split(":")[2:] == ["ro"]) for b in body["HostConfig"].get("Binds") or []}


def others_things(port) -> None:
    """Everything of NOT_HANDED that can be there is there: what another plugin and another run were handed, and PLACES."""
    port.open()
    port.open(OTHER)
    home = port.sb.home
    assert port.have("plugin_volume", {"name": "data"}, "plugin:q") == f"plugin/q/{RUN_ID}/data"
    (home / f"{SHARE}/plugins/q/{RUN_ID}/data/sub").mkdir()
    assert port.have("plugin_volume", {"name": "data"}, "plugin:p", OTHER) == f"plugin/p/{OTHER_ID}/data"
    assert port.have("workspace_mirror", {}, "plugin:q") == f"workspace/{RUN_ID}"
    assert port.have("workspace_mirror", {}, "plugin:p", OTHER) == f"workspace/{OTHER_ID}"
    for place in PLACES.values():
        (home / place).mkdir(parents=True, mode=0o700)
        (home / place / "k").write_text("theirs")


def refusals(port, via: str, sources: dict, who: str = "plugin:p", beside: dict | None = None) -> dict:
    """Which of `sources`, each asked for alone (and beside a mount the caller may have), are not refused as SBX-42 says."""
    wrong = {}
    for what, source in sources.items():
        for more in ([], [beside] if beside else None):
            if more is None:
                continue
            said = started(port, via, container("sandbox-earlier", *more, mount(source)), who)
            err = said.get("error") or {}
            if err.get("kind") != "refused" or "mounts" not in err.get("message", "") or (source.get("volume") or source.get("secret")) not in err["message"]:
                wrong[f"{what}{', beside its own' if more else ''}"] = said
    return wrong


# --- SBX-42: refused -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("via", ["register_container", "workload.run"])
def test_SBX_42_a_plugin_mounts_nothing_it_was_not_handed_and_loses_nothing_by_asking(port, via):
    """SBX-42: another plugin's volume, another run's volume, mirror and home, the mirror it did not ask for, another project's data, a volume
    never made, its own run's credentials and another's, two services' secrets, each there but for the one never made: `refused`, naming
    `mounts` and the volume or secret, alone and beside a volume of its own. Docker is asked nothing, so nothing starts, and the
    container of that name the plugin registered before is still the one that runs (SBX-13 would have removed it first)."""
    others_things(port)
    own = mount({"volume": port.have("plugin_volume", {"name": "mine"})}, "/own")
    assert port.register(container("sandbox-earlier", own)) == "sandbox-earlier"
    earlier = port.ok("workload.inspect", name="sandbox-earlier")
    before = port.asked()
    wrong = refusals(port, via, NOT_HANDED, beside=own)
    assert not wrong, f"SBX-42: not refused as it should be: {wrong}"
    assert port.docker.calls()[before:] == [], f"SBX-42: docker was asked {port.docker.calls()[before:]}"
    now = port.ok("workload.inspect", name="sandbox-earlier")
    assert (now["id"], now["state"]) == (earlier["id"], "running"), f"SBX-42: the earlier container is not there as it was: {now}"


def test_SBX_42_the_agent_mounts_nothing_it_was_not_handed(port):
    """SBX-42: the same of the run's agent, by both ways: plugins' volumes, the mirror it did not ask for, and the rest."""
    others_things(port)
    port.have("plugin_volume", {"name": "data"}, "plugin:p")
    sources = {**NOT_HANDED, "a plugin's volume": {"volume": f"plugin/p/{RUN_ID}/data"}}
    before = port.asked()
    wrong = {via: found for via in ("register_container", "workload.run") if (found := refusals(port, via, sources, "agent:mine"))}
    assert not wrong, f"SBX-42: not refused as it should be: {wrong}"
    assert port.docker.calls()[before:] == [], f"SBX-42: docker was asked {port.docker.calls()[before:]}"


# --- SBX-42: allowed -----------------------------------------------------------------------------------------------------

def test_SBX_42_what_a_plugin_was_handed_it_mounts_as_it_says_also_after_the_service_started_again(port):
    """SBX-42, SBX-37, MIR-08, AGS-02: its own volume (whole, and a path in it), the mirror it asked for and the run's home copy, each writable and
    read-only as it says, by both ways; the agent too the home copy and a mirror it asked for. The service killed and started again keeps what it handed to whom: the
    same are mounted, and what was not handed is refused as before."""
    others_things(port)
    home = port.sb.home
    (home / f"{STATE}/agent/homes/mine/{RUN_ID}").mkdir(parents=True)
    vol, mirror = port.have("plugin_volume", {"name": "mine"}), port.have("workspace_mirror", {})
    assert port.have("workspace_mirror", {}, "agent:mine") == mirror == f"workspace/{RUN_ID}"
    own = home / f"{SHARE}/plugins/p/{RUN_ID}/mine"
    (own / "part").mkdir()
    [workspace] = (home / ".agent-workspaces").glob(f"*-{RUN_ID}")
    copy = home / f"{STATE}/agent/homes/mine/{RUN_ID}"
    want = {"/own": (vol, own, False), "/own-ro": (vol, own, True), "/mirror": (mirror, workspace, False), "/mirror-ro": (mirror, workspace, True),
            "/home": (f"home/mine/{RUN_ID}", copy, False), "/home-ro": (f"home/mine/{RUN_ID}", copy, True)}
    whose = {"plugin:p": want, "agent:mine": {t: w for t, w in want.items() if "own" not in t}}

    def all_there(when):
        for who, theirs in whose.items():
            mounts = [mount({"volume": name}, target, readonly) for target, (name, _, readonly) in theirs.items()]
            expected = {target: (str(place), readonly) for target, (_, place, readonly) in theirs.items()}
            if who == "plugin:p":
                mounts.append(mount({"volume": vol, "path": "part"}, "/part"))
                expected["/part"] = (str(own / "part"), False)
            for n, via in enumerate(("register_container", "workload.run")):
                name = f"sandbox-{when}-{who.split(':')[0]}-{n}"
                said = started(port, via, container(name, *mounts), who)
                assert said == {"ok": name}, f"SBX-42: {who}, {via}, {when} the restart: {said}"
                [body] = [b for b in port.docker.created() if b["name"] == name]
                assert binds(body) == expected, f"SBX-42: {who}, {via}: {binds(body)}"
    all_there("before")
    port.daemon.kill()
    for run in (rt.RUN, OTHER):
        port.let_go(run)
    port.daemon.start()
    held = [Hold(home, run, SANDBOX[1]).ok() for run in (rt.RUN, OTHER)]
    all_there("after")
    wrong = refusals(port, "register_container", {k: v for k, v in NOT_HANDED.items() if "did not ask" not in k})
    assert not wrong, f"SBX-42: after the restart, not refused as it should be: {wrong}"
    for h in held:
        h.let_go()


# --- in a run end to end: plugin_spec, the page server, sibling_pass ---------------------------------------------------------

COMMON = '''
import json, os

def log(**what):
    with open(os.environ["LOG"], "a") as f:
        f.write(json.dumps(what) + "\\n")

def tried(fn):
    try:
        return {"ok": fn()}
    except Exception as e:
        return {"kind": getattr(e, "kind", None), "text": f"{type(e).__name__}: {e}"}

def attempt(run, what, mounts):
    """A container with these mounts asked for both ways, and what came of it."""
    spec = {"image": "claude-agent:x", "mounts": mounts}
    name = "sandbox-" + what.replace(" ", "-")
    log(what=what, mounts=mounts, registered=tried(lambda: run.register_container({**spec, "name": name + "-r"})),
        ran=tried(lambda: run.runtime("workload.run", {**spec, "name": name + "-w"})))
'''
GIVER = COMMON + '''
def register(api):
    api.on_start(start)

def start(run):
    run.sibling_pass("pass_volume", run.plugin_volume("open"), "/open")
    run.sibling_pass("pass_volume", run.plugin_volume("fixed"), "/fixed", True)
    run.sibling_pass("pass_files", "/etc/given", {"a": "x"})
    run.plugin_volume("kept")
    run.pass_data_dir("/data", False)
'''
TAKER = COMMON + '''
from interfaces.service.host.helpers import workload

def register(api):
    api.on_start(start)
    api.server(["./serve.py"])

def start(run):
    run_id = run.env["RUN_ID"]
    at = lambda name, **more: [{"source": {"volume": name}, "target": "/x", "readonly": True}]
    attempt(run, "before it was handed", at(f"plugin/giver/{run_id}/open"))
    given = {m["target"]: m for m in workload(run.plugin_spec("giver"))["mounts"]}
    log(what="given", mounts=given)
    attempt(run, "as given", list(given.values()))
    attempt(run, "narrowed", [{**given["/open"], "readonly": True}])
    attempt(run, "fixed made writable", [{**given["/fixed"], "readonly": False}])
    attempt(run, "data made writable", [{**given["/data"], "readonly": False}])
    attempt(run, "data that says nothing of read-only", [{k: v for k, v in given["/data"].items() if k != "readonly"}])
    attempt(run, "not passed on", at(f"plugin/giver/{run_id}/kept"))
    own = [{"source": {"volume": run.plugin_volume("own")}, "target": "/own", "readonly": False},
           {"source": {"volume": run.workspace_mirror()}, "target": "/workspace", "readonly": False}]
    with open(os.environ["LOG"] + ".handed", "w") as f:
        json.dump({"given": given, "own": own}, f)
'''
SERVE = "#!" + sys.executable + '''
import os, socket, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "../../src"))
from interfaces.service.host.sandbox import RunSandbox
''' + COMMON + '''
run = RunSandbox.own()
handed = json.load(open(os.environ["LOG"] + ".handed"))
attempt(run, "server own", handed["own"])
attempt(run, "server given", list(handed["given"].values()))
attempt(run, "server data made writable", [{**handed["given"]["/data"], "readonly": False}])
attempt(run, "server not passed on", [{"source": {"volume": f"plugin/giver/{os.environ['WEB_RUN_ID']}/kept"}, "target": "/x", "readonly": True}])
port = json.load(sys.stdin)["port"]
here = "127.%d.%d.%d" % (128 + (os.getpid() >> 16 & 63), os.getpid() >> 8 & 255, os.getpid() & 255)  # a loopback address of its own, whichever port it is given
s = socket.create_server((here, port))
print(json.dumps({"host": here, "port": port}), flush=True)
while True:
    s.accept()[0].close()
'''


def tries(cred, what: str) -> dict:
    found = [e for e in cred.log() if e.get("what") == what]
    assert len(found) == 1, f"{what}: {cred.log()}"
    return found[0]


def outcome(cred, what: str) -> list[dict]:
    said = tries(cred, what)
    return [said["registered"], said["ran"]]


def is_refused(cred, what: str) -> None:
    [asked] = tries(cred, what)["mounts"]
    for said in outcome(cred, what):
        assert said.get("kind") == "refused" and "mounts" in said["text"] and asked["source"]["volume"] in said["text"], f"SBX-42: {what}: {said}"
    made = [b["name"] for b in FakeDocker(cred.sb.tmp / "fake-docker").created()]
    assert not [n for n in made if n.startswith("sandbox-" + what.replace(" ", "-") + "-")], f"SBX-42: {what}: started all the same: {made}"


def is_started(cred, what: str) -> dict:
    """Both were started: the binds of the one registered."""
    name = "sandbox-" + what.replace(" ", "-")
    assert outcome(cred, what) == [{"ok": f"{name}-r"}, {"ok": f"{name}-w"}], f"SBX-42: {what}: {outcome(cred, what)}"
    bodies = {b["name"]: binds(b) for b in FakeDocker(cred.sb.tmp / "fake-docker").created()}
    assert bodies[f"{name}-r"] == bodies[f"{name}-w"], f"SBX-42: {what}: {bodies}"
    return bodies[f"{name}-r"]


def test_SBX_42_what_plugin_spec_answered_is_mounted_no_more_open_than_it_is_there_by_the_hook_and_the_page_server(cred):
    """SBX-42, SBX-09, SVC-67: a plugin that asked for another's spec (`plugin_spec`) mounts what is in it, as it is there: a volume writable, one
    read-only, files (a secret), the project's data; what is writable there also read-only. Refused: any of them before it asked, what
    is read-only there made writable (the data by a mount that says nothing of it, too), and a volume the other did not pass on. Then, the service killed and started
    again while the run goes on, the plugin's page server, which has the plugin's identity: what its hook was handed, its own volume and the mirror among it, and no more."""
    cred.plugin("giver", GIVER, priority=10)
    (cred.plugin("taker", TAKER, priority=60) / "serve.py").write_text(SERVE)
    (cred.copy.plugins / "taker/serve.py").chmod(0o755)
    hold, home, run_id = cred.sb.tmp / "hold", cred.sb.home, cred.sb.env["RUN_ID"]
    proc = cred("giver", "taker", popen=True, HOLD=str(hold))
    try:
        up = until(lambda: (cred.sb.tmp / "up").exists() or proc.poll() is not None, 90)
        assert up and proc.poll() is None, f"the run did not come up: {proc.communicate(timeout=30) if proc.poll() is not None else cred.log()}"
        place = home / f"{SHARE}/plugins/giver/{run_id}"
        given = {"/open": (str(place / "open"), False), "/fixed": (str(place / "fixed"), True), "/data": (str(home / f"{SHARE}/data/project"), True)}

        def as_given(what):
            found = is_started(cred, what)
            files = found.pop("/etc/given", None)
            assert found == given and files and files[1], f"SBX-42: {what}: {found}, the files {files}"
        for what in ("before it was handed", "fixed made writable", "data made writable", "data that says nothing of read-only", "not passed on"):
            is_refused(cred, what)
        as_given("as given")
        assert is_started(cred, "narrowed") == {"/open": (str(place / "open"), True)}

        service = cred.service.sandbox
        service.kill()
        service.start()
        [record] = [d.name for d in (home / f"{STATE}/sessions/runs").iterdir() if d.name.startswith(f"{run_id}-")]

        def served():
            return said if "ok" in (said := ask(home, "page_server", {"run": record, "plugin": "taker"}, None, SANDBOX[1])) else None
        assert until(served, 30, 1), f"SBX-23: {ask(home, 'page_server', {'run': record, 'plugin': 'taker'}, None, SANDBOX[1])}"
        own = is_started(cred, "server own")
        [mirror] = (home / ".agent-workspaces").glob(f"*-{run_id}")
        assert own == {"/own": (str(home / f"{SHARE}/plugins/taker/{run_id}/own"), False), "/workspace": (str(mirror), False)}, f"SBX-42: {own}"
        as_given("server given")
        is_refused(cred, "server data made writable")
        is_refused(cred, "server not passed on")
    finally:
        hold.touch()
        try:
            proc.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate(timeout=30)


NOT_ITS_OWN = {"another plugin's": "plugin/giver/{run}/open", "another run's": "plugin/passer/ffffff/data", "another run's home": "home/claude/ffffff",
               "another project's data": "data/other", "a volume not made": "plugin/passer/{run}/none", "the mirror nobody asked for": "workspace/{run}"}
PASSER = COMMON + '''
def register(api):
    api.on_start(start)

def start(run):
    for whose, name in json.loads(os.environ["WHOSE"]).items():
        log(what=whose, **tried(lambda: run.sibling_pass("pass_volume", name, "/stolen")))
    run.sibling_pass("pass_volume", json.loads(os.environ["WHOSE"])["another plugin's"], "/stolen")
'''


def test_PLG_71_sibling_pass_refuses_a_volume_the_hook_was_not_handed_which_stops_it(cred):
    """PLG-71: `sibling_pass("pass_volume", …)` refuses what `pass_volume` refuses, so that nothing becomes handed by being passed on:
    another plugin's volume, another run's, another run's home, another project's data, one nobody made, a mirror the hook did not ask for: an error naming the volume; one
    that is not caught stops the run before its container, naming the plugin."""
    run_id, home = cred.sb.env["RUN_ID"], cred.sb.home
    for place in (f"{SHARE}/plugins/passer/ffffff/data", f"{STATE}/agent/homes/claude/ffffff", f"{SHARE}/data/other"):
        (home / place).mkdir(parents=True)
    whose = {k: v.format(run=run_id) for k, v in NOT_ITS_OWN.items()}
    cred.plugin("giver", GIVER, priority=10)
    cred.plugin("passer", PASSER, priority=20)
    done = cred("giver", "passer", WHOSE=json.dumps(whose))
    said = {k: tries(cred, k) for k in whose}
    wrong = {k: s for k, s in said.items() if "ok" in s or whose[k] not in s["text"] or "takes a pass_ helper" in s["text"]}
    assert not wrong, f"PLG-71: not refused naming the volume: {wrong}"
    assert done.returncode != 0 and not done.created, f"PLG-71: the run went on:\n{done.said}"
    assert "passer" in done.said and whose["another plugin's"] in done.said, f"PLG-71: {done.said[-1500:]}"
