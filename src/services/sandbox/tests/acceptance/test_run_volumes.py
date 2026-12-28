"""Acceptance tests of what a run's hooks hand its containers as files and volumes (REQUIREMENTS.md › Plugins › The plugin interface: PLG-70,
PLG-71; › Services › The sandbox service: SBX-37; › Runtime port: RTM-13), in a run end to end (conftest.py's `cred`) whose
plugins are the test's own; what the containers get is read off what Docker was asked for (the binds of each container made) and off what
lay there while the run's container ran.

    run.pass_files(container_dir, files)                    `files` {name: text or bytes}
    run.pass_volume(volume, container_dir, read_only=False) `volume` as a service answered it: its name, a text
                                                            (ARCHITECTURE.md › Volumes and secrets on Docker)
    run.plugin_volume(name)                                 → `plugin/<plugin>/<RUN_ID>/<name>`"""
import base64
import contextlib
import hashlib
import json
import os
import signal
import stat
import sys
from pathlib import Path

import pytest

from acceptance.services import ADDRESSES, RUNNING, SANDBOX, ask, open_run, strays, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

PLUGINS = ".local/share/claude-sandbox/plugins"  # RTM-13: <plugin>/<RUN_ID>/<name>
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
'''
# What docker's stand-in does as the run's container starts: every bind of every container there is, what lies there now, into $FOUND.
LOOK = r'''
import base64, json, os, stat
found = []
for c in json.load(open(os.path.join(os.environ["FAKE_DOCKER"], "containers.json"))):
    for b in (c["create"]["HostConfig"]["Binds"] if isinstance(c.get("create"), dict) else []):
        source, target, *mode = b.split(":")
        files = {f: {"data": base64.b64encode(open(os.path.join(source, f), "rb").read()).decode(),
                     "mode": stat.S_IMODE(os.stat(os.path.join(source, f)).st_mode)}
                 for f in os.listdir(source) if os.path.isfile(os.path.join(source, f))} if os.path.isdir(source) and not source.startswith("/usr") else None
        found.append({"container": c["Name"].lstrip("/"), "source": source, "target": target, "ro": mode == ["ro"], "files": files})
json.dump(found, open(os.environ["FOUND"], "w"))
'''


@pytest.fixture
def looked(cred):
    """`looked(*plugins, **env)`: the run done, `.found` each bind there was as its container started, `.at(target, container=None)`
    those at `target`."""
    tmp = cred.sb.tmp
    (tmp / "look.py").write_text(LOOK)
    (tmp / "fake-docker/on-start").write_text(f'exec "{sys.executable}" -I "{tmp / "look.py"}"\n')
    cred.sb.env["FOUND"] = str(tmp / "found.json")

    def go(*names, **how):
        (tmp / "found.json").unlink(missing_ok=True)
        done = cred(*names, **how)
        file = tmp / "found.json"
        done.found = json.loads(file.read_text()) if file.exists() else []
        done.at = lambda target, container=f"sandbox-{cred.sb.env['RUN_ID']}": [b for b in done.found if b["target"] == target and b["container"] == container]
        return done
    go.cred, go.sb = cred, cred.sb
    return go


def service_run(sb) -> str:
    """The run's id on the services: its RUN_ID and a digest of the directory it was started in (INST-01)."""
    return f"{sb.env['RUN_ID']}-{hashlib.sha256(os.path.realpath(sb.cwd).encode()).hexdigest()[:8]}"


def logged(done, what: str) -> dict:
    found = [e for e in done.log if e.get("what") == what]
    assert len(found) == 1, f"{what}: {done.log}\n{done.said}"
    return found[0]


def text(bind: dict) -> dict:
    return {n: base64.b64decode(f["data"]) for n, f in bind["files"].items()}


# --- PLG-70: files -------------------------------------------------------------------------------------------------

FILER = COMMON + '''
def register(api):
    api.on_start(start)

def start(run):
    run.pass_files("/etc/probe", {"a.pem": "a text\\n", "raw_1-b": bytes(range(256))})
    run.pass_files("/etc/other", {"a.pem": "another"})
    run.sibling_pass("pass_files", "/etc/for-siblings", {"s.pem": "the sibling's"})
'''
BESIDE = COMMON + '''
from interfaces.service.host.helpers import workload

def register(api):
    api.on_start(start)

def start(run):
    handed = workload(run.plugin_spec("filer"))
    run.register_container({"name": "sandbox-beside", "image": "claude-agent:x", **handed})
'''


def test_PLG_70_files_a_hook_passes_are_in_the_container_read_only_as_they_were_given(looked):
    """PLG-70: two calls, texts and bytes: files of those names in each `container_dir` of the run's container, and
    nothing beside them, byte for byte, mounted read-only, readable by the user alone (RTM-14); the plugin wrote
    nothing itself."""
    looked.cred.plugin("filer", FILER)
    done = looked.cred.ok(looked("filer"))
    for target, files in {"/etc/probe": {"a.pem": b"a text\n", "raw_1-b": bytes(range(256))}, "/etc/other": {"a.pem": b"another"}}.items():
        [bind] = done.at(target) or [None]
        assert bind, f"PLG-70: nothing is mounted at {target}: {done.found}"
        assert bind["ro"], f"PLG-70: {target} is not read-only"
        assert text(bind) == files, f"PLG-70: {target}: {text(bind)}"
        assert all(f["mode"] & 0o077 == 0 for f in bind["files"].values()), f"RTM-14: {bind['files']}"
    assert not done.at("/etc/for-siblings"), "PLG-70: what was for the siblings alone is in the run's container"


def test_PLG_70_files_passed_with_sibling_pass_are_in_the_containers_beside_it(looked):
    """PLG-70: `sibling_pass("pass_files", dir, files)`: in the container beside the sandbox that takes the plugin's
    spec (`plugin_spec`), read-only, and none of what the plugin handed the sandbox alone."""
    looked.cred.plugin("filer", FILER, priority=10)
    looked.cred.plugin("beside", BESIDE, priority=60)
    done = looked.cred.ok(looked("filer", "beside"))
    [bind] = done.at("/etc/for-siblings", "sandbox-beside") or [None]
    assert bind and bind["ro"] and text(bind) == {"s.pem": b"the sibling's"}, f"PLG-70: {done.found}"
    assert not done.at("/etc/probe", "sandbox-beside")


REFUSED = {"a name with a slash": '{"a/b": "x"}', "a hidden name": '{".hidden": "x"}', "no name": '{"": "x"}', "a name of 65": '{"a" * 65: "x"}',
           "more than 640 KiB together": '{"a": "x" * (400 * 1024), "b": b"x" * (240 * 1024 + 1)}', "a number": '{"a": 1}'}


@pytest.mark.parametrize("which", REFUSED)
def test_PLG_70_files_of_a_bad_name_or_too_large_stop_the_run_before_its_container(looked, which):
    """PLG-70, CRED-04: a name that is none, and more than 640 KiB together: the hook's call fails and the run stops,
    naming the plugin."""
    looked.cred.plugin("filer", f"def register(api):\n    api.on_start(lambda run: run.pass_files('/etc/probe', {REFUSED[which]}))\n")
    done = looked("filer")
    assert done.returncode != 0 and not done.created, f"PLG-70: the run went on with {which}:\n{done.said}"
    assert "filer" in done.said and "has no attribute" not in done.said, done.said


def test_PLG_70_exactly_640_KiB_are_taken(looked):
    """PLG-70: 640 KiB together, at the limit."""
    looked.cred.plugin("filer", "def register(api):\n    api.on_start(lambda run: run.pass_files('/etc/probe', {'a': 'x' * (400 * 1024), 'b': b'y' * (240 * 1024)}))\n")
    done = looked.cred.ok(looked("filer"))
    [bind] = done.at("/etc/probe")
    assert {n: len(d) for n, d in text(bind).items()} == {"a": 400 * 1024, "b": 240 * 1024}


# --- SBX-37, PLG-71, RTM-13: volumes --------------------------------------------------------------------------------

KEEPER = COMMON + '''
def register(api):
    api.on_start(start)

def start(run):
    vol = run.plugin_volume("data")
    log(what="volume", name=vol, again=run.plugin_volume("data"), other=run.plugin_volume("other"))
    run.pass_volume(vol, "/kept", False)
    run.pass_volume(vol, "/read", read_only=True)
    log(what="registered", name=run.register_container({"name": "sandbox-works", "image": "claude-agent:x",
        "mounts": [{"source": {"volume": vol}, "target": "/work", "readonly": False}]}))
'''


def test_SBX_37_PLG_71_RTM_13_a_plugins_volume_is_its_own_for_the_run_and_mounts_where_it_says(looked):
    """SBX-37: `run.plugin_volume("data")` answers the plugin's volume of that name for the run, the same again,
    another for another name, empty at first; RTM-13: at the place ARCHITECTURE.md gives; PLG-71: mounted at
    `container_dir` in the run's container, read-only where it says so; and in a container the plugin registers."""
    looked.cred.plugin("keeper", KEEPER)
    done = looked.cred.ok(looked("keeper"))
    run_id, home = looked.sb.env["RUN_ID"], looked.sb.home
    said = logged(done, "volume")
    assert said["name"] == said["again"] == f"plugin/keeper/{run_id}/data" and said["other"] == f"plugin/keeper/{run_id}/other", f"SBX-37: {said}"
    place = home / PLUGINS / "keeper" / run_id / "data"
    [kept], [read], [work] = done.at("/kept"), done.at("/read"), done.at("/work", "sandbox-works")
    assert {kept["source"], read["source"], work["source"]} == {str(place)}, f"RTM-13: {kept}, {read}, {work}"
    assert (kept["ro"], read["ro"], work["ro"]) == (False, True, False), "PLG-71: read_only"
    assert kept["files"] == {}, f"SBX-37: not empty: {kept['files']}"
    assert place.is_dir() and stat.S_IMODE(place.stat().st_mode) & 0o077 == 0, "SBX-37: open to other users of this machine"


def test_SBX_37_a_plugins_volume_is_kept_for_a_resumed_run_until_the_run_is_deleted_for_good(looked):
    """SBX-37, SVC-36: what was written there is there in the run resumed; `forget_run`, the run deleted for good,
    removes every volume of its plugins, and no other run's."""
    looked.cred.plugin("keeper", KEEPER)
    run_id, home = looked.sb.env["RUN_ID"], looked.sb.home
    done = looked.cred.ok(looked("keeper"))
    place = home / PLUGINS / "keeper" / run_id
    assert (place / "data").is_dir(), f"SBX-37: removed with the session:\n{done.said}"
    (place / "data/settings.json").write_text("mine")
    looked.sb.env["RUN_ID"] = "0d1e2f"
    looked.cred.ok(looked("keeper"))
    other = home / PLUGINS / "keeper/0d1e2f/data"
    (other / "theirs").write_text("x")
    looked.sb.env["RUN_ID"] = run_id
    done = looked.cred.ok(looked("keeper"))
    assert text(done.at("/kept")[0]) == {"settings.json": b"mine"}, "SBX-37: what was kept is gone as the run is resumed"
    assert "ok" in ask(home, "forget_run", {"run": service_run(looked.sb)}, name=SANDBOX[1])
    assert not place.exists() or list(place.iterdir()) == [], f"SBX-37: left after the run was deleted: {list(place.rglob('*'))}"
    assert (other / "theirs").exists(), "SBX-37: another run's went too"


@pytest.mark.parametrize("name", ["", "a/b", "..", ".hidden", "-x", "a" * 65])
def test_SBX_37_a_volume_of_a_name_that_is_none_is_refused(looked, name):
    """SBX-37, CRED-04: a name that is none of a credential's: refused, and nothing made."""
    looked.cred.plugin("keeper", COMMON + f"\ndef register(api):\n    api.on_start(lambda run: log(what='volume', **tried(lambda: run.plugin_volume({name!r}))))\n")
    done = looked("keeper")
    assert logged(done, "volume").get("kind") in ("bad_request", "refused"), f"SBX-37: {logged(done, 'volume')}"
    assert not (looked.sb.home / PLUGINS).exists() or not [p for p in (looked.sb.home / PLUGINS).rglob("*") if p.name != "keeper" and p.name != looked.sb.env["RUN_ID"]]


def test_PLG_71_the_agents_home_copy_and_the_runs_mirror_are_volumes_a_hook_passes(looked, mine):
    """PLG-71, AGS-02, MIR-08, RTM-13: `run.agent_home()` and `run.workspace_mirror()` answer volumes (`home/<agent>/<RUN_ID>`,
    `workspace/<RUN_ID>`), which pass_volume mounts from where the sandbox kept those files before."""
    mine(COMMON + '''
def register(api):
    api.on_home(home)

def home(run):
    vol = run.agent_home()
    log(what="home", name=vol)
    run.pass_volume(vol, "/home/node/.mine")
''')
    looked.cred.plugin("mirrors", COMMON + '''
def register(api):
    api.on_start(start)

def start(run):
    vol = run.workspace_mirror()
    log(what="mirror", name=vol)
    run.pass_volume(vol, "/second", True)
''')
    done = looked.cred.ok(looked("mirrors", config=mine.config))
    run_id, home = looked.sb.env["RUN_ID"], looked.sb.home
    assert logged(done, "home")["name"] == f"home/mine/{run_id}", logged(done, "home")
    assert logged(done, "mirror")["name"] == f"workspace/{run_id}", logged(done, "mirror")
    [own] = done.at("/home/node/.mine")
    assert own["source"] == str(home / f".local/state/claude-sandbox/agent/homes/mine/{run_id}") and not own["ro"], f"RTM-13: {own}"
    [first], [second] = done.at("/workspace"), done.at("/second")
    assert first["source"] == second["source"] and first["source"].startswith(f"{home}/.agent-workspaces/") and first["source"].endswith(f"-{run_id}"), \
        f"RTM-13, MIR-01: {first}, {second}"
    assert (first["ro"], second["ro"]) == (False, True)


NOT_ITS_OWN = {"another plugin's": "f'plugin/keeper/{run_id}/data'", "another run's": "'plugin/taker/ffffff/data'", "another run's home": "'home/an-agent/ffffff'",
               "another project's data": "'data/other'", "a volume not made": "f'plugin/taker/{run_id}/none'", "a path": "'/etc'", "a path out": "'plugin/../../..'"}


@pytest.mark.parametrize("whose", NOT_ITS_OWN)
def test_PLG_71_a_volume_the_hook_was_not_handed_stops_it_naming_the_volume(looked, whose):
    """PLG-71: pass_volume of another plugin's volume of this run, another run's, another project's data, one nobody
    made, and a path of the host: the hook stops with an error message naming it, and the run before its container."""
    home = looked.sb.home
    for place in (f"{PLUGINS}/taker/ffffff/data", ".local/state/claude-sandbox/agent/homes/an-agent/ffffff", ".local/share/claude-sandbox/data/other"):
        (home / place).mkdir(parents=True)
    looked.cred.plugin("keeper", KEEPER, priority=10)
    looked.cred.plugin("taker", COMMON + f'''
def register(api):
    api.on_start(start)

def start(run):
    run_id = run.env["RUN_ID"]
    vol = {NOT_ITS_OWN[whose]}
    log(what="named", name=vol)
    run.pass_volume(vol, "/stolen")
''', priority=20)
    done = looked("keeper", "taker")
    named = logged(done, "named")["name"]
    assert done.returncode != 0 and not done.found, f"PLG-71: the run went on with {whose} volume:\n{done.said}"
    assert "taker" in done.said and named in done.said and "has no attribute" not in done.said, f"PLG-71: {done.said[-1500:]}"


def test_RTM_13_an_installations_files_are_used_where_they_lie(looked, mine):
    """RTM-13, AGS-06: a home copy and a project's data directory as a sandbox before stage 4 left them: the run
    resumed mounts those directories, with what is in them; nothing is moved, and nothing new is made beside them."""
    run_id, home = looked.sb.env["RUN_ID"], looked.sb.home
    old = home / f".local/state/claude-sandbox/agent/homes/mine/{run_id}"
    data = home / ".local/share/claude-sandbox/data/project"
    for place in (old, data):
        place.mkdir(parents=True, mode=0o700)
        (place / "from-before").write_text("kept")
    (home / ".local/state/claude-sandbox/agent").chmod(0o700)
    mine(COMMON + '''
def register(api):
    api.on_home(lambda run: run.pass_volume(run.agent_home(), "/home/node/.mine"))
''')
    looked.cred.plugin("keeps", 'def register(api):\n    api.on_start(lambda run: run.pass_data_dir("/data"))\n')
    done = looked.cred.ok(looked("keeps", config=mine.config))
    [own], [bind] = done.at("/home/node/.mine"), done.at("/data")
    assert (own["source"], bind["source"]) == (str(old), str(data)), f"RTM-13: {own}, {bind}"
    assert text(own) == text(bind) == {"from-before": b"kept"}


# --- MIR-04, MIR-11: the mirrors are the sandbox service's to remove -------------------------------------------------

def test_MIR_11_opening_a_run_removes_the_mirrors_of_runs_with_no_session(sandbox):
    """MIR-11: a run opened on the sandbox service, by the driver's open_run alone: the mirrors of runs that have no
    running session are gone, what lies there beside them (no run's by its name) stays."""
    workspaces = sandbox.home / ".agent-workspaces"
    orphans = [workspaces / "widget-20200101-0f0f0f", workspaces / "repo-20200102-1e1e1e"]
    for place in (*orphans, workspaces / "the-users-own"):
        (place / "src").mkdir(parents=True)
        (place / "src/file").write_text("x")
    assert "ok" in open_run(sandbox.home, "0a1b2c-1a2b3c4d", {"HOME": str(sandbox.home), "RUN_ID": "0a1b2c", "PATH": os.environ["PATH"]}, SANDBOX[1],
                            agent="mine", plugins=[])
    assert until(lambda: not [o for o in orphans if o.exists()], 10), f"MIR-11: left: {[o for o in orphans if o.exists()]}"
    assert (workspaces / "the-users-own/src/file").exists(), "MIR-11: what is no run's mirror was removed"


def test_MIR_04_the_mirror_goes_though_the_runs_process_and_its_job_were_killed(cred):
    """MIR-04: the run's process, its executor and its job killed (SIGKILL) while its container ran, so that no hook
    of theirs is left to tidy: the sandbox service, which sees that nothing holds the run any more, removes its
    mirror."""
    cred.plugin("mirrors", COMMON + "\ndef register(api):\n    api.on_start(lambda run: log(what='mirror', name=run.workspace_mirror(), pids=[os.getpid(), os.getppid()]))\n")
    hold = cred.sb.tmp / "hold"
    proc = cred("mirrors", popen=True, HOLD=str(hold))
    run_id = cred.sb.env["RUN_ID"]
    try:
        assert until(lambda: (cred.sb.tmp / "up").exists() or proc.poll() is not None, 90) and proc.poll() is None, "the run never started"
        [mirror] = (cred.sb.home / ".agent-workspaces").glob(f"*-{run_id}")
        (mirror / "left").write_text("not pushed")
        [job] = [e["pids"] for e in cred.log() if e["what"] == "mirror"]
        mine = {proc.pid, *of_the_run(service_run(cred.sb)), *job}  # the job's supervisor among them, or the executor itself
        for pid in mine:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        assert until(lambda: not mirror.exists(), 90), "MIR-04: the mirror of a run whose processes were killed is left"
    finally:
        hold.touch()
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate(timeout=30)


def of_the_run(run: str) -> list[int]:
    """The processes that have a token of a caller of the run in their environment, and the run's executor, whose token is in a secret (SBX-32): one of this test's own block of ports, as each other test's run has the same RUN_ID and may run beside it."""
    found = []
    mine = [pid for pid in strays(os.environ[ADDRESSES]) if pid not in [e.proc.pid for e in RUNNING if e.proc is not None]]
    for file in Path("/proc").glob("[0-9]*/environ"):
        with contextlib.suppress(OSError):
            pid = int(file.parent.name)
            if f"@{run}.".encode() in file.read_bytes() or pid in mine and b"/executor.py" in (file.parent / "cmdline").read_bytes():
                found.append(pid)
    return found
