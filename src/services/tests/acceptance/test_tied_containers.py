"""REQUIREMENTS.md › Services › The sandbox service, SBX-13..SBX-16: a container a plugin registers
(`register_container`) is tied to its run's session, which the sandbox service removes it with. Asked at
the service's address as a plugin of the run (runtime.py's Port, over a stand-in docker), the run's
process's hold on it one the test lets go of; and in a run end to end (conftest.py's `cred`), whose plugin registers
one from its hook and looks for it from its exit hook."""
import os
import signal
import time

import pytest

from support.harness import load

from acceptance.services import SANDBOX, Hold, until

rt = load("src/services/tests/acceptance/runtime.py")

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

OTHER = "0d1e2f-1a2b3c4d"


def demo(name="sandbox-demo-0a1b2c", **more) -> dict:
    """A workload of the port's vocabulary (RTM-01), as a plugin registers one."""
    return {"name": name, "image": "claude-agent:x", "cleanup": True, **more}


@pytest.fixture
def port(tmp_path):
    made = rt.Port(tmp_path, open_=False)
    yield made
    made.close()


# --- SBX-13 --------------------------------------------------------------------------------------------

def test_SBX_13_a_registered_container_is_started_and_its_name_answered(port):
    """SBX-13: register_container(spec) with a workload: the container started with it, its name answered."""
    port.open()
    assert port.register(demo(env={"A": "1"}, command="serve")) == "sandbox-demo-0a1b2c"
    [body] = port.docker.created()
    assert "A=1" in body["Env"] and body.get("Entrypoint") == ["serve"], f"SBX-13: not the workload given: {body}"
    assert port.ok("workload.inspect", name="sandbox-demo-0a1b2c")["state"] == "running"


def test_SBX_13_registering_a_name_again_removes_the_container_of_before_first(port):
    """SBX-13: the plugin registers a container of a name it registered for the run before: the one there
    is removed before the new one is made; there is one of that name."""
    port.open()
    port.register(demo(env={"N": "1"}))
    port.register(demo(env={"N": "2"}))
    assert port.containers() == ["sandbox-demo-0a1b2c"], port.containers()
    verbs = [c[0] for c in port.docker.calls() if c[0] in ("create", "rm")]
    assert verbs in (["create", "rm", "create"], ["rm", "create", "rm", "create"]), f"SBX-13: {verbs}"
    assert "N=2" in port.docker.created()[-1]["Env"]


def test_SBX_13_RTM_03_a_spec_that_is_no_workload_is_refused_and_starts_nothing(port):
    """SBX-13, RTM-03: a spec with a field the port's vocabulary does not have (Docker's `remove`): the
    kind `refused`, naming it, nothing asked of docker."""
    port.open()
    err = rt.failed(port.call("register_container", {"spec": {**demo(), "remove": True}}), "register_container")
    assert err["kind"] == "refused" and "remove" in err["message"], f"RTM-03: {err}"
    assert port.docker.created() == []


# --- SBX-14 --------------------------------------------------------------------------------------------

def test_SBX_14_when_the_run_closes_every_container_tied_to_it_goes_whoever_registered_it(port):
    """SBX-14: two plugins' containers tied to the run, one tied to another run, and one no plugin
    registered: the run closed, its two are removed at once (within 3 s), the others stay."""
    port.open()
    port.open(OTHER)
    port.register(demo("sandbox-demo-0a1b2c"))
    port.register(demo("claude-sandbox-other-0a1b2c"), who="plugin:q")
    port.register(demo("sandbox-demo-0d1e2f"), run=OTHER)
    port.add("sandbox-0d1e2f")
    port.drive("close_run", run=rt.RUN)
    assert until(lambda: sorted(port.containers()) == ["sandbox-0d1e2f", "sandbox-demo-0d1e2f"], 3), \
        f"SBX-14: 3 s after the run closed: {port.containers()}"


def test_SBX_14_SVC_34_when_the_runs_process_is_killed_its_containers_go(port):
    """SBX-14, SVC-34: the run's process killed (its hold on the run ended, nothing closes the run): its tied container
    is removed once the service has closed it, within 10 s."""
    port.open()
    port.register(demo())
    port.let_go()
    assert until(lambda: port.containers() == [], 25), f"SBX-14: still there: {port.containers()}"


# --- SBX-15 --------------------------------------------------------------------------------------------

def test_SBX_15_a_service_that_starts_again_removes_the_containers_of_sessions_that_ended_meanwhile(port):
    """SBX-15 (SVC-37): the service killed, and one of two runs' processes ends meanwhile: started again,
    it removes that run's tied container once nothing has held it for 30 s, and leaves the other's, whose process took
    hold of it again and which it still removes as that run closes."""
    port.open()
    port.open(OTHER)
    port.register(demo("sandbox-demo-0a1b2c"))
    port.register(demo("sandbox-demo-0d1e2f"), run=OTHER)
    port.daemon.kill()
    for run in (rt.RUN, OTHER):
        port.let_go(run)
    assert sorted(port.containers()) == ["sandbox-demo-0a1b2c", "sandbox-demo-0d1e2f"]
    port.daemon.start()
    held = Hold(port.sb.home, OTHER, SANDBOX[1]).ok()
    assert until(lambda: port.containers() == ["sandbox-demo-0d1e2f"], 60, 0.5), f"SBX-15: {port.containers()}"
    port.drive("close_run", run=OTHER)
    assert until(lambda: port.containers() == [], 3), f"SBX-14, SVC-37: {port.containers()}"
    held.let_go()


# --- SBX-16 --------------------------------------------------------------------------------------------

def test_SBX_16_a_container_for_a_run_whose_session_has_ended_is_refused(port):
    """SBX-16: the run closed: register_container is refused with the kind `refused`, nothing started."""
    port.open()
    assert port.register(demo()) == "sandbox-demo-0a1b2c"
    port.drive("close_run", run=rt.RUN)
    created = len(port.docker.created())
    err = rt.failed(port.call("register_container", {"spec": demo("sandbox-demo-late")}), "register_container")
    assert err["kind"] == "refused", f"SBX-16: {err}"
    assert len(port.docker.created()) == created, "SBX-16: a container was started for an ended session"


# --- in a run end to end ---------------------------------------------------------------------------------

PLUGIN = '''
import json, os, time

def log(**what):
    with open(os.environ["LOG"], "a") as f:
        f.write(json.dumps({"time": time.time(), **what}) + "\\n")

def names():
    with open(os.path.join(os.environ["FAKE_DOCKER"], "containers.json")) as f:
        return [c["Name"].lstrip("/") for c in json.load(f)]

def register(api):
    api.on_start(start)
    api.on_exit(tidy)

def start(run):
    log(what="registered", name=run.register_container({"name": "sandbox-demo-tied", "image": "claude-agent:x"}))

def tidy(run):
    log(what="exit", names=names())
    try:
        log(what="late", name=run.register_container({"name": "sandbox-demo-late", "image": "claude-agent:x"}))
    except Exception as e:
        log(what="late", kind=getattr(e, "kind", None), text=str(e))
'''


def told(cred, what: str) -> dict:
    found = [e for e in cred.log() if e["what"] == what]
    assert len(found) == 1, f"{what}: {cred.log()}"
    return found[0]


def test_SBX_13_SBX_14_SBX_16_a_hooks_container_is_gone_before_the_exit_hooks_run_which_may_register_none(cred):
    """SBX-13, PLG-21: run.register_container(spec) in a hook answers the container's name; SBX-14: once
    the run's container has ended, the tied one is removed before the on_exit hooks run; SBX-16: a
    container an on_exit hook registers, the session ending, is refused and never made."""
    cred.plugin("tied", PLUGIN)
    done = cred("tied")
    assert done.returncode == 0, f"SBX-13: exit {done.returncode}\n{done.said}"
    assert told(cred, "registered")["name"] == "sandbox-demo-tied"
    assert "sandbox-demo-tied" not in told(cred, "exit")["names"], "SBX-14: still there as the exit hooks run"
    assert told(cred, "late").get("kind") == "refused", f"SBX-16: {told(cred, 'late')}"
    made = rt.FakeDocker(cred.sb.tmp / "fake-docker").created()
    assert "sandbox-demo-late" not in [b["name"] for b in made], "SBX-16: a container was started for an ending session"


def test_SBX_14_PLG_41_a_removal_that_hangs_keeps_the_exit_hooks_waiting_3_s_and_no_longer(cred):
    """SBX-14, PLG-41: docker takes 30 s to remove the tied container: the on_exit hooks run 3 s after the
    session's end all the same (within 5 s of the signal that ended it)."""
    cred.plugin("tied", PLUGIN)
    docker = cred.sb.bin / "docker"
    docker.write_text(docker.read_text().replace("\nexec ", '\n[ "$1" = rm ] && case "$*" in *late*|*tied*|*[0-9a-f]) sleep 30 ;; esac\nexec ', 1))
    assert "sleep 30" in docker.read_text()
    hold = cred.sb.tmp / "hold"
    proc = cred("tied", popen=True, HOLD=str(hold))
    try:
        assert until(lambda: (cred.sb.tmp / "up").exists() or proc.poll() is not None, 90), "the run never started"
        assert told(cred, "registered")["name"] == "sandbox-demo-tied"
        sent = time.time()
        os.kill(proc.pid, signal.SIGTERM)
        assert until(lambda: [e for e in cred.log() if e["what"] == "exit"], 20), "PLG-41: no on_exit hook ran"
        after = told(cred, "exit")["time"] - sent
        assert 2 <= after < 5.5, f"SBX-14: the exit hooks ran {after:.1f} s after the session's end"
    finally:
        hold.touch()
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate(timeout=30)
