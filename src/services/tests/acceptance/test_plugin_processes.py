"""REQUIREMENTS.md › Services › The sandbox service, SBX-14, SBX-16, SBX-38, SBX-39 (with SVC-34; SECURITY.md: SVC-32, SEC-116): the processes that several plugins of one run start (`run.start_process`), in runs end to end (conftest.py's `cred`) over a stand-in Docker that runs each such container's
program as a process of this machine (acceptance/plugin_containers.py). What a real Docker does with them, the time each has to end and what waits for it: tests/acceptance/test_stack_plugin_processes.py."""
import json
import os
import re
import signal

import pytest

from support.harness import FakeDocker

from acceptance.plugin_containers import PluginContainers
from acceptance.services import agents_container, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

PLUGIN = '''
import json, os, time

def log(**what):
    with open(os.environ["LOG"], "a") as f:
        f.write(json.dumps({"time": time.time(), **what}) + "\\n")

def register(api):
    api.on_start(start)
    api.on_exit(tidy)

def start(run):
    more = {"serves": 7001} if run.name == "first" else {}
    log(what="answered", who=run.name, name=run.start_process("work", ["./work.py", run.name, "an argument"], **more))

def tidy(run):
    log(what="exit", who=run.name)
    kinds = {}
    for name in ("late", "work"):
        try:
            kinds[name] = run.start_process(name, ["./work.py", "late", "x"])
        except Exception as e:
            kinds[name] = getattr(e, "kind", None)
    log(what="late", who=run.name, kinds=kinds)
'''
WORK = '''#!/usr/bin/env python3
import json, os, signal, sys, time

def log(**what):
    with open(os.environ["LOG"], "a") as f:
        f.write(json.dumps({"time": time.time(), **what}) + "\\n")

def told(*_):
    log(what="told", who=sys.argv[1])
    sys.exit(0)
signal.signal(signal.SIGTERM, told)
log(what="works", who=sys.argv[1], argv=sys.argv[1:], program=os.path.realpath(__file__))
while True:
    time.sleep(60)
'''
BOTH = ("first", "second")


@pytest.fixture
def run(cred):
    """`run()`: a run up whose two plugins have each started a process, its process; `run.let_go()` its agent ends; `run.containers`."""
    containers = PluginContainers(cred.sb)
    for n, name in enumerate(BOTH):
        folder = cred.plugin(name, PLUGIN, priority=10 + n)
        (folder / "work.py").write_text(WORK)
        (folder / "work.py").chmod(0o755)
    hold, started = cred.sb.tmp / "hold", []

    def go():
        proc = cred(*BOTH, popen=True, HOLD=str(hold))
        started.append(proc)
        up = until(lambda: (cred.sb.tmp / "up").exists() or proc.poll() is not None, 90)
        if not up or proc.poll() is not None:
            hold.touch()
            os.killpg(proc.pid, signal.SIGKILL) if proc.poll() is None else None
            raise AssertionError("SBX-38: the run did not come up:\n" + "\n".join(proc.communicate(timeout=30)))
        assert until(lambda: {e["who"] for e in logged(cred, "works")} == set(BOTH), 60), f"SBX-38: not each plugin's process works: {cred.log()}"
        return proc
    go.let_go, go.containers = hold.touch, containers
    yield go
    hold.touch()
    for proc in started:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate(timeout=30)


def logged(cred, what: str) -> list[dict]:
    return [e for e in cred.log() if e["what"] == what]


def one(cred, what: str, who: str) -> dict:
    found = [e for e in logged(cred, what) if e["who"] == who]
    assert len(found) == 1, f"{what} of {who}: {cred.log()}"
    return found[0]


def test_SBX_38_SBX_39_SEC_116_each_plugins_process_is_a_container_of_its_own_with_that_plugins_token(cred, run):
    """SBX-38, SBX-39, SEC-116, SVC-32: two plugins start a process under one name: two containers, each named by the session, its plugin and that name, which start_process answered; each runs the program in its own plugin's directory with its arguments; each is handed its own plugin's token and not the other's. Only the one that serves the agent has a secret,
    64 hexadecimal digits, which the agent's container is handed as `plugin-<plugin>`, and nothing of the other. No token and no secret is in a container's definition."""
    run()
    found = {who: run.containers.one(cred.sb.env["RUN_ID"], f"{who}-work") for who in BOTH}
    for who, c in found.items():
        assert c.name == one(cred, "answered", who)["name"] and c.of == f"{who}-work", f"SBX-38: {c.name}, answered {one(cred, 'answered', who)}"
        works = one(cred, "works", who)
        assert works["argv"] == [who, "an argument"] and works["program"].endswith(f"/plugins/{who}/work.py"), f"SBX-38: {works}"
        held = c.secret()
        assert held["token"].startswith(f"plugin:{who}@{c.run}.") and not [v for v in held.values() if f"plugin:{'second' if who == 'first' else 'first'}@" in v], f"SEC-116: {who} is handed {sorted(held)}"
    assert found["first"].session == found["second"].session
    secret = found["first"].secret().get("secret", "").strip()
    assert re.fullmatch(r"[0-9a-f]{64}", secret) and "secret" not in found["second"].secret(), "SBX-39: the secret of the one that serves the agent, or the other has one"
    created = FakeDocker(cred.sb.tmp / "fake-docker").created()
    [agent] = [b for b in created if b["name"] == agents_container(cred.sb.env["RUN_ID"])]
    [at] = [b.split(":")[0] for b in agent["HostConfig"]["Binds"] if b.split(":")[1:] == ["/run/claude-sandbox", "ro"]]
    with_it = {name: open(os.path.join(at, name)).read().strip() for name in os.listdir(at)}
    assert set(with_it) == {"token", "plugin-first"} and with_it["plugin-first"] == secret, f"SBX-39: the agent's container is handed {sorted(with_it)}"
    text = json.dumps(created)
    digits = [secret, *(c.secret()["token"].strip().rpartition(".")[2] for c in found.values())]
    assert not [d for d in digits if d in text], "SVC-32: a token or the secret is in a container's definition"


def test_SBX_14_SBX_16_whichever_plugin_started_it_a_process_ends_with_the_session_and_none_is_started_after(cred, run):
    """SBX-14, SBX-16: the run's agent ends: both plugins' processes have been told to end, and have, before any plugin's exit hook runs (each ends at once, so well within the 3 s that the hooks wait); a process that an exit hook starts, under a new name or that of the one before, is refused with the kind `refused`, and Docker is asked for none; no container of a process is left."""
    proc = run()
    run.let_go()
    out, err = proc.communicate(timeout=120)
    assert proc.returncode == 0, f"exit {proc.returncode}\n{out}\n{err}"
    for who in BOTH:
        assert one(cred, "told", who)["time"] <= min(e["time"] for e in logged(cred, "exit")), f"SBX-14: {who}'s process was told after an exit hook ran: {cred.log()}"
        assert one(cred, "late", who)["kinds"] == {"late": "refused", "work": "refused"}, f"SBX-16: {one(cred, 'late', who)}"
    assert len(run.containers.started()) == 2 and not [c for c in FakeDocker(cred.sb.tmp / "fake-docker").calls("create") if "late" in c[1]], "SBX-16: a process was started as the session ended"
    assert until(lambda: not [c.name for c in run.containers.started() if c.there()], 60), "SBX-38: a process's container is left"
    assert [c.exit() for c in run.containers.started()] == [0, 0], "SBX-38: a process was killed, and not told to end"


def test_SBX_14_SVC_34_a_run_whose_process_is_killed_has_its_plugins_processes_told_to_end(cred, run):
    """SBX-14, SVC-34, SBX-38: the run's process is killed: once the sandbox service has closed the run, each plugin's process is told to end, ends by itself, and its container goes."""
    proc = run()
    os.kill(proc.pid, signal.SIGKILL)
    assert until(lambda: {e["who"] for e in logged(cred, "told")} == set(BOTH), 90), f"SBX-14: not told to end: {cred.log()}"
    assert until(lambda: not [c.name for c in run.containers.started() if c.there()], 60), "SBX-38: a process's container is left"
    assert [c.exit() for c in run.containers.started()] == [0, 0], "SBX-38: a process was killed, and not told to end"
