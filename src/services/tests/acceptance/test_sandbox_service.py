"""Acceptance tests of REQUIREMENTS.md › Services › The sandbox service (SBX-01..SBX-08; SBX-10..SBX-16 in
test_run_container.py, test_runtime_port.py and test_tied_containers.py), PLG-41, PLG-42
and PLG-54, AGT-89 (the run's container with an init process), SECURITY.md's SEC-29, and the
service-wide requirements as they hold of the sandbox service (SVC-02, SVC-10, SVC-15, SVC-27, SVC-37, SVC-38).

Its daemon started as its unit starts it (src/services/sandbox/service.json's command, its directory
`sessions`) and spoken to on its socket as any client would (acceptance/services.py); a session started
through the driver interface's sessions, as the web UI server starts one; and a run end to end (as a
session starts it: conftest.py's `cred`) of a checkout of the test's own, whose plugins and agent
(`mine`) log, from each hook, the process it runs in: its pid, its session, its ancestors, its cgroup,
and the identity of the token `run.token_fd()` hands it (SVC-32). The run's process is the one the
test started (`proc.pid`)."""
import json
import os
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest
from support.harness import REPO

from acceptance.services import SANDBOX, STATE, alive, ask, manifest, manifest_file, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

KINDS = {"bad_request", "unknown_op", "refused", "not_found", "conflict", "too_large", "timeout", "failed"}
RUN = "0a1b2c-1a2b3c4d"
SAMPLE = {"string": "a", "integer": 60, "number": 1, "boolean": False, "object": {}, "array": [], "null": None}
# SBX-08: the helpers of a run's hooks, each an op of the sandbox service.
HELPERS = ("pass_env", "pass_value", "pass_mount", "pass_feature", "pass_port", "pass_build_arg", "pass_socket",
           "sibling_pass", "plugin_siblings", "plugin_spec", "workspace_mirror", "runtime", "register_container")
# SBX-07: the sessions' ops (start, attach, prompt, stop and the rest), the driver's alone.
SESSIONS = ("start", "attach", "prompt", "stop")
MORE_SESSIONS = ("list", "get", "snapshot", "tell", "side", "remove", "watch")


def ok(said, what=""):
    assert isinstance(said, dict) and set(said) == {"ok"}, f"{what}: {said}"
    return said["ok"]


def error(said, kind=None):
    assert isinstance(said, dict) and set(said) == {"error"}, f"not an error answer: {said}"
    err = said["error"]
    assert isinstance(err, dict) and err.get("kind") in KINDS and isinstance(err.get("message"), str), said
    if kind is not None:
        assert err["kind"] == kind, f"expected the kind {kind}: {said}"
    return err


def up(d):
    """The daemon, checked to run (the `sandbox` fixture starts none where service.json is missing)."""
    assert d.proc is not None, f"SBX-07, SVC-02: {manifest_file(SANDBOX[0])} is missing: no sandbox service to ask"
    return d


def hello(d) -> dict:
    with up(d).wire() as w:
        return ok(w.call("hello"), "hello")


def args_for(op: dict) -> dict:
    return {name: SAMPLE[a["type"]] for name, a in (op.get("args") or {}).items() if a.get("required")}


# --- SVC-02, SVC-10, SVC-15, SBX-07, SBX-08: the daemon and its ops -----------------------------------

def test_SVC_02_SBX_07_the_sandbox_service_declares_its_user_unit_in_its_own_service_json():
    """SVC-02, SBX-07: src/services/sandbox/service.json gives the unit's name (one unit, no other
    service's), description and command."""
    found = manifest(SANDBOX[0])
    assert found is not None, f"SVC-02: {manifest_file(SANDBOX[0])} is missing"
    assert isinstance(found.get("name"), str) and found["name"].endswith(".service"), found
    others = {(manifest(f) or {}).get("name") for f in ("credentials", "plugin_data", "agent")}
    assert found["name"] not in others, f"SVC-02: {found['name']} is another service's unit"
    assert isinstance(found.get("description"), str) and found["description"].strip(), found
    assert isinstance(found.get("command"), str) and found["command"].strip(), found


def test_SVC_15_SBX_07_hello_names_the_sandbox_and_its_sessions_ops_are_the_drivers_alone(sandbox):
    """SVC-15: hello names the service (sandbox) and the wire's version; SBX-07: the sessions' start,
    attach (a stream), prompt, stop and the rest are its ops, callable by the driver alone."""
    said = hello(sandbox)
    assert said.get("service") == "sandbox" and said.get("v") == 2, said
    ops = said["ops"]
    assert set(SESSIONS) <= set(ops), f"SBX-07: missing {sorted(set(SESSIONS) - set(ops))}"
    assert ops["attach"].get("stream") is True, ops["attach"]
    for name in (*SESSIONS, *[o for o in MORE_SESSIONS if o in ops], "open_run", "close_run"):
        if name in ops:
            assert ops[name]["callers"] == ["driver"], f"SBX-07: {name} callable by {ops[name]['callers']}"


def test_SBX_03_SBX_10_the_run_asks_for_its_container_by_one_op_of_the_drivers(sandbox):
    """SBX-03, SBX-10, SBX-31: `run_container` (ARCHITECTURE.md, Asking for the run's container), a stream both ways, the driver's alone, takes the run, whether its process is on
    a terminal, and, where it has them, that terminal's size, the bytes it has of each output and which projects and groups there are; the op `container`, which answered
    a command for the run's process to start, is no more."""
    ops = hello(sandbox)["ops"]
    assert "run_container" in ops, f"SBX-03: no op run_container: {sorted(ops)}"
    assert ops["run_container"]["stream"] is True and ops["run_container"]["callers"] == ["driver"], ops["run_container"]
    taken = {n: (a["type"], a["required"]) for n, a in ops["run_container"]["args"].items()}
    assert taken == {"run": ("string", True), "tty": ("boolean", True), "size": ("array", False), "start": ("object", False), "known": ("object", False)}, taken
    assert "container" not in ops, "SBX-03: the op `container` is still there"


def test_SBX_08_the_run_helpers_are_ops_a_plugin_or_the_agent_of_the_run_may_call(sandbox):
    """SBX-08: pass_env, pass_value, pass_mount, pass_feature, pass_port, pass_build_arg, pass_socket,
    sibling_pass, plugin_siblings, plugin_spec, workspace_mirror, runtime and register_container are ops,
    callable by a plugin and the agent of the run, never by a polling job, a run's container, an executor or a holder; and no op
    hands a plugin Docker itself (`sandbox_docker`, before the runtime port)."""
    ops = hello(sandbox)["ops"]
    assert set(HELPERS) <= set(ops), f"SBX-08: missing {sorted(set(HELPERS) - set(ops))}"
    assert "sandbox_docker" not in ops, "SBX-08: sandbox_docker is still an op"
    for name in HELPERS:
        callers = set(ops[name]["callers"])
        assert {"plugin", "agent"} <= callers and not {"poll", "container", "executor", "holder"} & callers, (name, ops[name])


@pytest.mark.parametrize("op", ["start", "list", "stop"])
def test_SBX_07_SVC_27_a_runs_plugin_calling_a_sessions_op_is_refused_naming_caller_and_op(sandbox, op):
    """SBX-07, SVC-27: plugin:p@<run> (a valid token) calling a sessions' op: refused, naming both."""
    ops = hello(sandbox)["ops"]
    identity = f"plugin:p@{RUN}"
    err = error(ask(sandbox.home, op, args_for(ops.get(op, {})), identity, name=SANDBOX[1]), "refused")
    assert identity in err["message"] and op in err["message"], err


@pytest.mark.parametrize("identity", ["plugin:p", "agent:mine"])
def test_SBX_08_SVC_27_a_caller_not_of_a_run_calling_a_run_helper_is_refused(sandbox, identity):
    """SBX-08, SVC-27: a polling job's token (plugin:p) calling pass_env or pass_socket: refused,
    naming the caller and the op; and the driver's sessions are none of its business."""
    ops = hello(sandbox)["ops"]
    for op in ("pass_env", "pass_socket"):
        assert op in ops, f"SBX-08: no op {op}"
        said = ask(sandbox.home, op, args_for(ops[op]), identity, name=SANDBOX[1])
        err = error(said, "refused")
        assert identity.split("@")[0] in err["message"] and op in err["message"], err


# --- SVC-37, SVC-38: a session outlives the daemon -----------------------------------------------------

DRIVER = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from interfaces.driver.host import sessions
held = sessions.connect()
if sys.argv[2] == "start":
    cwd, pidfile = sys.argv[3], sys.argv[4]
    argv = [sys.executable, "-c", "import os, time; open(%r, 'w').write(str(os.getpid())); time.sleep(300)" % pidfile]
    got = held.start(argv=argv, cwd=cwd, ui="chat", run_id="0a1b2c", key=f"{cwd}/0a1b2c",
                     meta={"project": "", "role": "coder"})["session"]
else:
    got = held.list()
print(json.dumps(got))
"""


def driver(home, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_STATE", "SANDBOX_")) and k != "INVOCATION_ID"}
    env.update(HOME=str(home), CLAUDE_SANDBOX_BROKER="")
    done = subprocess.run([sys.executable, "-c", DRIVER, str(REPO / "src"), *map(str, args)], env=env, cwd=home,
                          capture_output=True, text=True, timeout=90)
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def started_session(sandbox):
    up(sandbox)
    pidfile = sandbox.home / "session.pid"
    s = driver(sandbox.home, "start", sandbox.home, pidfile)
    assert until(lambda: pidfile.exists() and pidfile.read_text().strip(), 20), "the session's process never started"
    return s, int(pidfile.read_text())


def test_SVC_37_SVC_38_SBX_07_a_session_outlives_the_sandbox_daemons_restart(sandbox):
    """SVC-38, SBX-07: the sandbox service's daemon (the session daemon) killed: the session's process
    still runs; SVC-37: started again, it holds the session as before (listed by the driver)."""
    s, pid = started_session(sandbox)
    try:
        sandbox.kill()
        time.sleep(1)
        assert alive(pid), "SVC-38: the session's process ended with the daemon"
        sandbox.start()
        listed = driver(sandbox.home, "list")
        assert s["id"] in [it["id"] for it in listed], f"SVC-37: the session is not held again: {listed}"
        assert alive(pid)
    finally:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def user_manager() -> bool:
    env = {**os.environ}
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    try:
        return subprocess.run(["systemctl", "--user", "is-system-running"], env=env, capture_output=True,
                              timeout=10).returncode in (0, 1) and Path(env["XDG_RUNTIME_DIR"], "systemd").exists()
    except (OSError, subprocess.TimeoutExpired):
        return False


def needs_user_manager():
    if not user_manager():
        if os.environ.get("CI"):
            pytest.fail("no systemd user manager on CI's runner")
        pytest.skip("no systemd user manager here")


def cgroup(pid) -> str:
    return Path(f"/proc/{pid}/cgroup").read_text().strip()


def test_SVC_38_a_sessions_holder_runs_in_a_systemd_scope_of_its_own(sandbox):
    """SVC-38: the session's holder (and the process it holds) in a systemd scope of its own, outside
    the daemon's cgroup. Needs a systemd user manager (CI's runner has one)."""
    needs_user_manager()
    sandbox.env.setdefault("XDG_RUNTIME_DIR", os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    sandbox.start()
    s, pid = started_session(sandbox)
    try:
        mine = cgroup(pid)
        assert mine != cgroup(sandbox.proc.pid) and mine.endswith(".scope"), \
            f"SVC-38: the session's cgroup {mine!r} is no scope of its own (the daemon's: {cgroup(sandbox.proc.pid)!r})"
    finally:
        os.kill(pid, signal.SIGKILL)


# --- a run end to end: its job ------------------------------------------------------------------------

COMMON = '''
import json, os, subprocess, sys, time

def chain():
    pids, pid = [], os.getpid()
    while pid > 1:
        pids.append(pid)
        try:
            pid = int(open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    return pids

def log(**what):
    try:
        cg = open("/proc/self/cgroup").read().strip()
    except OSError:
        cg = ""
    with open(os.environ["LOG"], "a") as f:
        f.write(json.dumps({"pid": os.getpid(), "sid": os.getsid(0), "chain": chain(), "time": time.time(),
                            "cgroup": cg, **what}) + "\\n")

def identity(run):
    try:
        fd = run.token_fd()
        try:
            tok = os.read(fd, 4096).decode()
        finally:
            os.close(fd)
        return tok.rsplit(".", 1)[0]
    except Exception as e:
        return "failed: " + str(e)

def tried(fn):
    try:
        return {"ok": fn()}
    except Exception as e:
        return {"kind": getattr(e, "kind", None), "text": f"{type(e).__name__}: {e}"}
'''

LOGGER = COMMON + '''
def register(api):
    api.on_start(start)
    api.after_host_stages(lambda run: log(what="after", who=run.name))
    api.on_exit(lambda run: log(what="exit", who=run.name))

def start(run):
    log(what="start", who=run.name, identity=identity(run))
    run.pass_value("FROM_" + run.name.upper().replace("-", "_"), run.name)
'''

AGENT = COMMON + '''
def register(api):
    api.on_home(lambda run: log(what="home", who="mine", identity=identity(run)))
    api.on_start(start)
    api.after_host_stages(lambda run: log(what="after", who="mine"))
    api.on_exit(lambda run: log(what="exit", who="mine"))

def start(run):
    log(what="start", who="mine", identity=identity(run))
    run.pass_value("FROM_MINE", "mine")
'''


def entries(done_or_log, what=None):
    found = done_or_log.log if hasattr(done_or_log, "log") else done_or_log
    return [e for e in found if what is None or e.get("what") == what]


def service_run(sb, cwd=None):
    """The run's id on the services: RUN_ID, `-`, the first 8 hex digits of the SHA-256 of its directory."""
    import hashlib
    key = os.path.realpath(cwd or sb.cwd)
    return f"{sb.env['RUN_ID']}-{hashlib.sha256(key.encode()).hexdigest()[:8]}"


def daemon_pids(cred) -> set:
    s = cred.service
    return {d.proc.pid for d in (s.daemons if s is not None else []) if d.proc is not None}


def finish(cred, proc, timeout=120):
    out, err = proc.communicate(timeout=timeout)
    done = subprocess.CompletedProcess(proc.args, proc.returncode, out, err)
    return cred.finished(done)


def in_the_job(cred, logged, run_pid):
    """SBX-01, SEC-29: every hook logged ran in one process, not the run's (nor one it started), not a
    service daemon's, in a session of its own (SVC-41): its pid."""
    pids = {e["pid"] for e in logged}
    assert len(pids) == 1, f"SEC-29: the run's hooks ran in {len(pids)} processes: {sorted(pids)}"
    [job] = pids
    assert job != run_pid, "SBX-01: the hooks ran in the run's own process, not in a job of the sandbox service"
    assert all(run_pid not in e["chain"] for e in logged), \
        f"SBX-01: the hooks' process was started by the run's process ({run_pid}): {logged[0]['chain']}"
    assert job not in daemon_pids(cred), "SEC-29: the hooks ran in a service daemon's process"
    assert all(e["sid"] == job for e in logged), "SVC-41: the job is not in a session of its own"
    return job


def test_SBX_01_SEC_29_the_runs_hooks_run_in_one_job_in_the_order_AGT_75_PLG_18_AGT_76_PLG_19(cred, mine):
    """SBX-01, SEC-29: the agent's home hooks, each enabled plugin's host stage (priority order), the
    agent's host hooks and the after_host_stages functions all run in one process the sandbox service
    started (not the run's, not a daemon's), in that order (AGT-75, PLG-18, AGT-76, PLG-19)."""
    mine(AGENT)
    cred.plugin("second", LOGGER, priority=20)
    cred.plugin("first", LOGGER, priority=10)
    proc = cred("first", "second", popen=True, config=mine.config)
    done = finish(cred, proc)
    cred.ok(done)
    hooks = [e for e in done.log if e["what"] in ("home", "start", "after")]
    order = [(e["what"], e["who"]) for e in hooks]
    assert order[:4] == [("home", "mine"), ("start", "first"), ("start", "second"), ("start", "mine")], order
    assert sorted(order[4:]) == [("after", "first"), ("after", "mine"), ("after", "second")], order
    in_the_job(cred, hooks, proc.pid)


def test_SBX_02_each_hook_reaches_the_services_as_its_plugin_or_the_agent_of_the_run(cred, mine):
    """SBX-02: in the run's one job, each plugin's hooks hold the token of plugin:<name>@<run> and the
    agent's that of agent:mine@<run> (run.token_fd(), SVC-32)."""
    mine(AGENT)
    cred.plugin("first", LOGGER, priority=10)
    cred.plugin("second", LOGGER, priority=20)
    proc = cred("first", "second", popen=True, config=mine.config)
    done = cred.ok(finish(cred, proc))
    run = service_run(cred.sb)
    said = {(e["what"], e["who"]): e["identity"] for e in done.log if "identity" in e}
    assert said == {("home", "mine"): f"agent:mine@{run}", ("start", "first"): f"plugin:first@{run}",
                    ("start", "second"): f"plugin:second@{run}", ("start", "mine"): f"agent:mine@{run}"}, said
    in_the_job(cred, [e for e in done.log if "identity" in e], proc.pid)


def test_SBX_03_what_the_jobs_hooks_pass_reaches_the_container_built_after_the_after_host_stages(cred, mine):
    """SBX-03: what the hooks pass in the run's job (pass_value) is in the run's container; the image is
    built once the after_host_stages functions have returned (who builds and starts it:
    test_run_container.py)."""
    from support.harness import FakeDocker
    mine(AGENT)
    cred.plugin("first", LOGGER, priority=10)
    proc = cred("first", popen=True, config=mine.config)
    done = cred.ok(finish(cred, proc))
    in_the_job(cred, [e for e in done.log if e["what"] in ("home", "start", "after")], proc.pid)
    [create] = FakeDocker(cred.sb.tmp / "fake-docker").created()[-1:] or [None]
    assert create is not None, done.said
    env = create.get("Env") or []
    assert "FROM_FIRST=first" in env and "FROM_MINE=mine" in env, env
    afters = [e["time"] for e in done.log if e["what"] == "after"]
    assert done.built is None or done.built >= max(afters), "SBX-03: the image was built before the after_host_stages"


def test_SEC_29_two_runs_at_once_have_jobs_of_their_own(cred):
    """SEC-29: two runs at once: each run's hooks in a job of its own; no hook of one shares the
    other's process."""
    cred.plugin("first", LOGGER, priority=10)
    hold = cred.sb.tmp / "hold"
    one = cred("first", popen=True, HOLD=str(hold))
    try:
        assert until(lambda: (cred.sb.tmp / "up").exists() or one.poll() is not None, 90), "the first run never started"
        first = {e["pid"] for e in entries(cred.log(), "start")}
        cred.sb.env["RUN_ID"] = "0d1e2f"
        log2 = cred.sb.tmp / "log2.jsonl"
        two = cred("first", popen=True, LOG=str(log2), UP=str(cred.sb.tmp / "up2"), SEEN=str(cred.sb.tmp / "seen2.json"))
        out = two.communicate(timeout=120)
        assert two.returncode == 0, out
    finally:
        hold.touch()
    one.communicate(timeout=120)
    second = {json.loads(line)["pid"] for line in log2.read_text().splitlines() if json.loads(line)["what"] == "start"}
    assert first and second and not first & second, f"SEC-29: the runs' hooks share a process: {first} {second}"
    assert one.pid not in first and two.pid not in second, "SBX-01: a run's hooks ran in its own process"


# --- SBX-04, SBX-05: on_exit in the job -----------------------------------------------------------------

def test_SBX_04_once_the_container_is_gone_the_job_runs_the_on_exit_hooks_and_ends(cred):
    """SBX-04: the run's container gone: its on_exit hooks run in the run's job (the process its
    on_start ran in), after which the job ends."""
    cred.plugin("first", LOGGER, priority=10)
    proc = cred("first", popen=True)
    done = cred.ok(finish(cred, proc))
    [start] = entries(done, "start")
    [ended] = entries(done, "exit")
    assert ended["pid"] == start["pid"], "SBX-04: on_exit ran in another process than the run's job"
    job = in_the_job(cred, [start, ended], proc.pid)
    assert until(lambda: not alive(job), 15), "SBX-04: the run's job still runs after its on_exit hooks"


def test_SBX_04_SVC_34_the_runs_process_killed_the_job_runs_its_on_exit_hooks_all_the_same(cred):
    """SBX-04, SVC-34: the run's process killed (SIGKILL: no hook of its own runs): 8 to 10 s after its hold on the run
    ended the sandbox service has the run's job run its on_exit hooks, and the job ends."""
    cred.plugin("first", LOGGER, priority=10)
    hold = cred.sb.tmp / "hold"
    proc = cred("first", popen=True, HOLD=str(hold))
    try:
        assert until(lambda: (cred.sb.tmp / "up").exists() or proc.poll() is not None, 90), "the run never started"
        [start] = entries(cred.log(), "start")
        assert start["pid"] != proc.pid, "SBX-01: the hooks ran in the run's own process"
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate(timeout=30)
        killed = time.time()
        assert until(lambda: entries(cred.log(), "exit"), 40), "SBX-04: no on_exit hook ran once the run's process was killed"
        [ended] = entries(cred.log(), "exit")
        assert ended["pid"] == start["pid"] and 8 <= ended["time"] - killed + 0.5 and ended["time"] - killed < 25, ended
        assert until(lambda: not alive(start["pid"]), 15), "SBX-04: the run's job still runs"
    finally:
        hold.touch()


HANGS = COMMON + '''
def register(api):
    api.on_start(lambda run: log(what="start"))
    api.on_exit(tidy)

def tidy(run):
    child = subprocess.Popen(["sleep", "600"])
    log(what="exit", child=child.pid)
    time.sleep(600)
'''


def test_SBX_05_on_exit_hooks_not_done_in_60_s_have_the_job_killed_with_what_it_started(cred):
    """SBX-05: an on_exit hook that never returns (and a process it started): 60 s after the on_exit
    hooks started, the job and that process are killed (looked for until 80 s)."""
    cred.plugin("hangs", HANGS, priority=10)
    proc = cred("hangs", popen=True)
    try:
        assert until(lambda: entries(cred.log(), "exit"), 120), "the on_exit hook never ran"
        [start] = entries(cred.log(), "start")
        [ended] = entries(cred.log(), "exit")
        assert ended["pid"] == start["pid"] != proc.pid, "SBX-04: on_exit ran outside the run's job"
        assert until(lambda: not alive(ended["pid"]) and not alive(ended["child"]), 80, 0.5), \
            "SBX-05: the job or what its hook started still runs 80 s after on_exit began"
        assert time.time() - ended["time"] > 50, "SBX-05: the on_exit hooks had not their 60 s"
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate(timeout=30)
        for e in entries(cred.log(), "exit"):
            for pid in (e["pid"], e["child"]):
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass


# --- PLG-41, PLG-42 -----------------------------------------------------------------------------------

HUNG = COMMON + '''
def register(api):
    api.on_start(start)
    api.on_exit(tidy)

def start(run):
    log(what="start")
    if os.environ.get("HANG_IN_HOOK"):
        time.sleep(600)

def tidy(run):
    log(what="exit")
    time.sleep(1)
    log(what="exited")
'''


@pytest.mark.parametrize("block", ["in a hook", "waiting for the container"])
@pytest.mark.parametrize("sig", [signal.SIGHUP, signal.SIGINT, signal.SIGTERM], ids=["HUP", "INT", "TERM"])
def test_PLG_41_PLG_42_a_signal_to_the_runs_process_runs_the_on_exit_hooks_in_its_job_within_5_s(cred, sig, block):
    """PLG-41: the run's process gets SIGHUP, SIGINT or SIGTERM while a hook of its job hangs, or while
    it waits for the container: the on_exit hooks start in the run's job within 5 s; PLG-42: once the
    last has returned, the job and the run's process end within 5 s."""
    cred.plugin("hung", HUNG, priority=10)
    hold = cred.sb.tmp / "hold"
    extra = {"HANG_IN_HOOK": "1"} if block == "in a hook" else {"HOLD": str(hold)}
    proc = cred("hung", popen=True, **extra)
    try:
        ready = (lambda: entries(cred.log(), "start")) if block == "in a hook" else (lambda: (cred.sb.tmp / "up").exists())
        assert until(lambda: ready() or proc.poll() is not None, 90) and proc.poll() is None, "the run never got there"
        time.sleep(0.5)
        [start] = entries(cred.log(), "start")
        assert start["pid"] != proc.pid and proc.pid not in start["chain"], \
            "SBX-01: the hook ran in the run's own process, not its job"
        sent = time.time()
        os.kill(proc.pid, sig)
        assert until(lambda: entries(cred.log(), "exited"), 20), "PLG-41: the on_exit hooks never ran"
        [ended] = entries(cred.log(), "exit")
        [exited] = entries(cred.log(), "exited")
        assert ended["pid"] == start["pid"], "SBX-04: on_exit ran outside the run's job"
        assert ended["time"] - sent < 5, f"PLG-41: on_exit began {ended['time'] - sent:.1f} s after the signal"
        assert until(lambda: proc.poll() is not None and not alive(start["pid"]), 10), "PLG-42: the run or its job still runs"
        assert time.time() - exited["time"] < 7, "PLG-42"
    finally:
        hold.touch()
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate(timeout=30)
        for e in entries(cred.log(), "start"):
            try:
                os.kill(e["pid"], signal.SIGKILL)
            except ProcessLookupError:
                pass


# --- SBX-06, PLG-54: pass_socket --------------------------------------------------------------------

SOCKETS = COMMON + '''
SERVER = "import os, socket, sys\\ns = socket.socket(fileno=int(sys.argv[1]))\\nwhile True:\\n    c, _ = s.accept()\\n    c.sendall(b'served by ' + str(os.getpid()).encode())\\n    c.close()\\n"

def register(api):
    api.on_start(start)

def start(run):
    got = tried(lambda: run.pass_socket("probe.sock", "/run/probe"))
    if "ok" not in got:
        log(what="socket", **got)
        return
    handed = got["ok"]
    fd = handed if isinstance(handed, int) else handed.fileno()
    import socket as so
    s = so.socket(fileno=os.dup(fd))
    listening = s.getsockopt(so.SOL_SOCKET, so.SO_ACCEPTCONN)
    s.detach()
    child = subprocess.Popen([sys.executable, "-c", SERVER, str(fd)], pass_fds=(fd,), start_new_session=True)
    log(what="socket", ok=True, listening=listening, server=child.pid)
'''


def connect(path: Path) -> bytes:
    link = Path(tempfile.mkdtemp(prefix="s-", dir="/tmp")) / "d"
    link.symlink_to(path.parent)
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(10)
            s.connect(str(link / path.name))
            return s.recv(100)
    finally:
        link.unlink()
        link.parent.rmdir()


def test_SBX_06_PLG_54_pass_socket_hands_the_hook_a_listening_socket_in_a_directory_the_sandbox_service_makes_and_mounts(cred):
    """PLG-54, SBX-06, SEC-82: run.pass_socket(name, container_dir) hands the hook a listening unix socket (a
    descriptor a process it starts inherits and serves on); the socket `name` (mode 0600), which the plugin interface's
    helper made, is in a directory of the run's own (0700) the sandbox service made in its own (sessions/), mounted read-only at
    container_dir in the run's container; once the run is over, the directory is gone."""
    cred.plugin("sockets", SOCKETS, priority=10)
    hold = cred.sb.tmp / "hold"
    proc = cred("sockets", popen=True, HOLD=str(hold))
    server = None
    try:
        assert until(lambda: (cred.sb.tmp / "up").exists() or proc.poll() is not None, 90), "the run never started"
        [said] = entries(cred.log(), "socket") or [None]
        assert said is not None, f"the hook never ran: {proc.poll()}"
        assert said.get("ok") is True, f"PLG-54: run.pass_socket failed: {said}"
        server = said["server"]
        assert said["listening"] == 1, "SBX-06: the socket handed is not listening"
        seen = json.loads((cred.sb.tmp / "seen.json").read_text())
        mounts = [b.split(":") for b in seen["binds"] if b.split(":")[1:2] == ["/run/probe"]]
        assert len(mounts) == 1 and mounts[0][2:] == ["ro"], f"SBX-06: /run/probe not mounted read-only: {seen['binds']}"
        source = Path(mounts[0][0])
        assert (cred.sb.home / STATE / "sessions") in source.parents, f"SBX-06: {source} is not in the sandbox service's directory"
        assert stat.S_IMODE(source.stat().st_mode) == 0o700, f"SBX-06: {source} is {oct(source.stat().st_mode)}"
        sock = source / "probe.sock"
        assert stat.S_ISSOCK(sock.lstat().st_mode) and stat.S_IMODE(sock.lstat().st_mode) == 0o600, oct(sock.lstat().st_mode)
        assert connect(sock) == f"served by {server}".encode(), "SBX-06: the hook's process does not serve the socket"
    finally:
        hold.touch()
        proc.communicate(timeout=120)
        if server:
            try:
                os.kill(server, signal.SIGKILL)
            except ProcessLookupError:
                pass
    assert until(lambda: not source.exists(), 15), f"SBX-06: {source} is still there after the run"


# --- SVC-37, SVC-38: a run's job outlives the daemon ---------------------------------------------------

def test_SVC_37_SVC_38_a_runs_job_outlives_the_sandbox_daemons_restart_and_ends_the_run_as_before(cred):
    """SVC-38: the sandbox service's daemon killed while a run lasts: the run's job and the run go on;
    SVC-37: started again, it takes the run back, and once the container is gone the job runs its
    on_exit hooks (SBX-04) and the run ends well."""
    cred.plugin("first", LOGGER, priority=10)
    assert cred.service is not None and cred.service.sandbox is not None, \
        f"SBX-07, SVC-02: no sandbox service's daemon in this checkout ({manifest_file(SANDBOX[0])})"
    hold = cred.sb.tmp / "hold"
    proc = cred("first", popen=True, HOLD=str(hold))
    try:
        assert until(lambda: (cred.sb.tmp / "up").exists() or proc.poll() is not None, 90), "the run never started"
        [start] = entries(cred.log(), "start")
        cred.service.sandbox.kill()
        time.sleep(1)
        assert alive(start["pid"]) and proc.poll() is None, "SVC-38: the run or its job ended with the daemon"
        cred.service.sandbox.start()
        time.sleep(12)  # past SVC-34's 10 s: a run taken hold of again is not closed as lost
        assert alive(start["pid"]) and proc.poll() is None, "SVC-37: the run was not taken back"
        hold.touch()
        done = cred.ok(finish(cred, proc))
        [ended] = entries(done, "exit")
        assert ended["pid"] == start["pid"], "SBX-04"
    finally:
        hold.touch()
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)


def test_SVC_38_a_runs_job_runs_in_a_systemd_scope_of_its_own(cred):
    """SVC-38: the run's job in a systemd scope of its own, outside the sandbox daemon's cgroup and the
    run's process's. Needs a systemd user manager (CI's runner has one)."""
    needs_user_manager()
    if cred.service is not None:
        cred.service.extra.setdefault("XDG_RUNTIME_DIR", os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    cred.plugin("first", LOGGER, priority=10)
    proc = cred("first", popen=True)
    done = cred.ok(finish(cred, proc))
    [start] = entries(done, "start")
    assert start["pid"] != proc.pid, "SBX-01: the hooks ran in the run's own process"
    daemon = cred.service.sandbox if cred.service else None
    theirs = cgroup(daemon.proc.pid) if daemon and daemon.proc else ""
    assert start["cgroup"] != theirs and start["cgroup"].endswith(".scope"), \
        f"SVC-38: the job's cgroup {start['cgroup']!r} is no scope of its own (the daemon's: {theirs!r})"


# --- AGT-89: an init process as the container's PID 1 -------------------------------------------------

def test_AGT_89_the_runs_container_is_created_with_an_init_process_as_its_pid_1(cred):
    """AGT-89: the run's container is created with Docker's HostConfig.Init set, so that an init
    process is its PID 1 and reaps every process whose parent has exited (no zombie while the run goes on)."""
    from support.harness import FakeDocker
    done = cred.ok(cred())
    [create] = FakeDocker(cred.sb.tmp / "fake-docker").created()[-1:] or [None]
    assert create is not None, f"the run created no container:\n{done.said}"
    host = create.get("HostConfig") or {}
    assert host.get("Init") is True, \
        f"AGT-89: the run's container was created without HostConfig.Init (no init process as its PID 1): {host}"
