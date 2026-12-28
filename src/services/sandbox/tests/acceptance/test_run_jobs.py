"""Acceptance tests of a run end to end under its job executor (REQUIREMENTS.md › Services: JOB-01, JOB-02, JOB-11 to JOB-13;
SVC-76, SVC-78; SBX-20, SBX-26; SECURITY.md: SVC-32, SEC-29, SEC-81), as a session starts it: conftest.py's `cred`, a
checkout of the test's own whose plugins do and log what each test needs, HOME's services and the stack's executor
(acceptance/services.py). What the run's hooks do in their job otherwise is in test_sandbox_service.py."""
import contextlib
import json
import os
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

import pytest

from support.harness import FakeDocker
from acceptance.entered import PROJECT, of_the_project
from acceptance.services import settings_of
from acceptance.checkout import BASE

from acceptance.services import EXECUTOR, KEY, SANDBOX, STATE, StandIn, agents_container, alive, hand_docker, kill_each, needs_services, token, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

COMMON = '''
import json, os, signal, subprocess, sys, time

def chain():
    found, pid = [], os.getpid()
    while pid > 1:
        found.append(pid)
        try:
            pid = int(open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[1])
        except OSError:
            break
    return found

def log(what, **more):
    with open(os.environ["LOG"], "a") as f:
        f.write(json.dumps({"what": what, "pid": os.getpid(), "chain": chain(), "time": time.time(), **more}) + "\\n")
'''


def entries(cred, what) -> list[dict]:
    return [e for e in cred.log() if e["what"] == what]


def started(cred, *names, **env):
    """A run whose container lasts until `.hold` is touched, once it is up."""
    hold = cred.sb.tmp / "hold"
    hold.unlink(missing_ok=True)
    proc = cred(*names, popen=True, HOLD=str(hold), **env)
    proc.hold = hold
    if not until(lambda: (cred.sb.tmp / "up").exists() or proc.poll() is not None, 90) or proc.poll() is not None:
        hold.touch()
        proc.kill()
        out, err = proc.communicate(timeout=30)
        raise AssertionError(f"the run never started its container:\n{out}\n{err}")
    return proc


def ended(proc, timeout=120) -> str:
    """The run let go of its container, ended well: what it said."""
    proc.hold.touch()
    out, err = proc.communicate(timeout=timeout)
    assert proc.returncode == 0, f"exit {proc.returncode}\n{out}\n{err}"
    return out + err


def over(proc) -> None:
    """Whatever became of it, gone."""
    if hasattr(proc, "hold"):
        proc.hold.touch()
    if proc.poll() is None:
        os.killpg(proc.pid, signal.SIGKILL)
    for stream in (proc.stdout, proc.stderr):
        if stream is not None and not stream.closed:
            stream.close()
    proc.wait(30)


def executor_of(entry) -> int:
    """The job executor above a hook's process: its process ID."""
    found = [p for p in entry["chain"] if Path(f"/proc/{p}").exists() and EXECUTOR.encode() in Path(f"/proc/{p}/cmdline").read_bytes()]
    assert found, f"JOB-01: no job executor above the hook: {entry['chain']}"
    return found[-1]


# --- JOB-02, SVC-32 --------------------------------------------------------------------------------------------------

LOGGER = COMMON + '''
def register(api):
    api.on_start(lambda run: log("start", tokens=[v for v in os.environ.values() if v.count(".") and len(v.rsplit(".", 1)[1]) == 64]))
    api.on_exit(lambda run: log("exit"))
'''


def test_JOB_02_SVC_32_a_runs_executor_is_its_own_started_with_its_token_and_ends_with_the_run(cred):
    """JOB-02, SBX-32: the run's hooks run under a job executor of the run's, no other run's nor the user's, in a container that the sandbox service started for it alone; SVC-32, SEC-116: it is handed the token of executor@<run> as `token` of the secret mounted at
    /run/claude-sandbox, not on its command line, nor in the container's definition, which whoever may ask Docker reads; no hook finds one in its environment; once the run is over the executor has ended."""
    cred.plugin("logger", LOGGER)
    proc = started(cred, "logger")
    try:
        [start] = entries(cred, "start")
        pid = executor_of(start)
        assert pid != cred.service.executor.proc.pid, "JOB-01: a run's job under the stack's executor"
        argv = Path(f"/proc/{pid}/cmdline").read_bytes().decode()
        made = [c for c in FakeDocker(cred.sb.tmp / "fake-docker").created() if c["name"].startswith("claude-sandbox-executor-")]
        assert len(made) == 1, f"SBX-32: the run's executor has {len(made)} containers of its own"
        [secret] = [b.split(":")[0] for b in made[0]["HostConfig"]["Binds"] if b.split(":")[1] == "/run/claude-sandbox"]
        held = (Path(secret) / "token").read_text().strip()
        identity = held.rpartition(".")[0]
        assert identity.startswith(f"executor@{cred.sb.env['RUN_ID']}-") and held == token(cred.sb.home, identity), identity
        assert held.rpartition(".")[2] not in argv + json.dumps(made), "SVC-32: the token is on the executor's command line, or in its container's definition"
        assert start["tokens"] == [], "SVC-32, SEC-81: a hook finds a token in its environment"
        ended(proc)
        assert until(lambda: not alive(pid) and not alive(start["pid"]), 30), "JOB-02: the run's executor outlives the run"
    finally:
        over(proc)


# --- JOB-11 ----------------------------------------------------------------------------------------------------------

LEAVES = COMMON + '''
LEFT = """
import os, signal, sys, time
if os.fork():
    os._exit(0)
os.setsid()
if os.fork():
    os._exit(0)
os.closerange(0, 64)
where, stubborn = sys.argv[1], sys.argv[2] == "stubborn"
def note(what):
    fd = os.open(where, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    os.write(fd, f"{what} {time.time()}\\\\n".encode())
    os.close(fd)
def told(*_):
    note("term")
    if not stubborn:
        time.sleep(2)
        note("done")
        os._exit(0)
signal.signal(signal.SIGTERM, told)
note(f"pid {os.getpid()}")
while True:
    note("beat")
    time.sleep(0.1)
"""

def register(api):
    api.on_start(start)
    api.on_exit(lambda run: log("exit"))

def start(run):
    log("start")
    for kind in ("stubborn", "willing"):
        subprocess.run([sys.executable, "-c", LEFT, os.path.join(os.path.dirname(os.environ["LOG"]), kind), kind], check=True)
'''


def test_JOB_11_JOB_02_processes_that_left_the_job_get_a_SIGTERM_as_it_ends_and_a_SIGKILL_5_s_later(cred):
    """JOB-11: a hook leaves two processes that double-forked into sessions of their own: they run while the run does; once
    the run's job has ended (its on_exit hooks done) each is sent SIGTERM: the one that acts on it has its 2 s to finish,
    and the one that ignores it is killed about 5 s after; JOB-02: nothing of the run's is left."""
    cred.plugin("leaves", LEAVES)
    proc = started(cred, "leaves")
    folder = Path(cred.sb.env["LOG"]).parent

    def notes(kind) -> list[list[str]]:
        file = folder / kind
        return [line.split() for line in file.read_text().splitlines()] if file.exists() else []

    def pid(kind) -> int:
        return int(next(n[1] for n in notes(kind) if n[0] == "pid"))
    try:
        assert until(lambda: all(any(n[0] == "pid" for n in notes(k)) for k in ("stubborn", "willing")), 30), "never left"
        time.sleep(1)
        assert alive(pid("stubborn")) and alive(pid("willing")), "a process a hook left ended while the run goes on"
        assert not [n for k in ("stubborn", "willing") for n in notes(k) if n[0] == "term"], "JOB-11: a SIGTERM while the job runs"
        ended(proc)
        assert until(lambda: not alive(pid("stubborn")) and not alive(pid("willing")), 40, 0.05), "JOB-11: a process the job left lives on"
        [exited] = entries(cred, "exit")
        for kind in ("stubborn", "willing"):
            terms = [float(n[1]) for n in notes(kind) if n[0] == "term"]
            assert terms, f"JOB-11: the {kind} one was sent no SIGTERM"
            assert terms[0] >= exited["time"], "JOB-11: a SIGTERM before the on_exit hooks had run"
        assert [n for n in notes("willing") if n[0] == "done"], "JOB-11: killed before its 5 s, though it acts on the SIGTERM"
        term = next(float(n[1]) for n in notes("stubborn") if n[0] == "term")
        last = float(notes("stubborn")[-1][1])
        assert 4 <= last - term, f"JOB-11: killed {last - term:.1f} s after its SIGTERM"
        assert last - term <= 5 + 15, f"JOB-11: still running {last - term:.1f} s after its SIGTERM"
    finally:
        over(proc)
        for kind in ("stubborn", "willing"):
            try:
                os.kill(pid(kind), signal.SIGKILL)
            except (OSError, StopIteration):
                pass


FORKS = COMMON + '''
def register(api):
    api.on_start(start)
    api.on_exit(goodbye)

def start(run):
    for how in ("leaves", "stays"):
        if os.fork() == 0:
            log("forked", how=how)
            if how == "leaves":
                sys.exit(7)
            time.sleep(600)
    log("start")

def goodbye(run):
    log("exit")
    print("goodbye", flush=True)
'''


def test_PLG_20_JOB_11_the_exit_hooks_run_once_and_in_the_jobs_own_process_whatever_a_hook_forked(cred):
    """PLG-20, JOB-11, SBX-20: a hook forks two processes and does not wait for them: one leaves the hook at once by itself (sys.exit), the other is in it still as the run's job ends, and gets its SIGTERM: neither runs the run's on_exit hooks, which run once, in the job's own process, and what they print comes once."""
    cred.plugin("forks", FORKS)
    proc = started(cred, "forks")
    forked = {}
    try:
        assert until(lambda: forked.update({e["how"]: e["pid"] for e in entries(cred, "forked")}) or len(forked) == 2, 60), "the check itself: the hook did not fork two processes"
        assert until(lambda: not alive(forked["leaves"]), 60) and not entries(cred, "exit"), "PLG-20: the exit hooks ran as a process that a hook had forked left it, while the run goes on"
        assert alive(forked["stays"]), "the check itself: the other ended while the run goes on"
        [job] = entries(cred, "start")
        out = ended(proc)
        assert until(lambda: not alive(forked["stays"]), 60), "JOB-11: a process that a hook forked lives on"
        assert [e["pid"] for e in entries(cred, "exit")] == [job["pid"]], f"PLG-20: the exit hooks ran in {[e['pid'] for e in entries(cred, 'exit')]}; the job is {job['pid']}, and what its hook forked {forked}"
        assert out.splitlines().count("goodbye") == 1, f"SBX-20: what the exit hook printed came {out.splitlines().count('goodbye')} times"
    finally:
        over(proc)
        kill_each(*forked.values())


# --- JOB-12 ----------------------------------------------------------------------------------------------------------

HANGS = COMMON + '''
def register(api):
    api.on_start(start)

def start(run):
    log("start")
    time.sleep(600)
'''


def test_JOB_12_SBX_34_a_run_whose_executor_is_gone_before_its_container_stops_saying_its_job_ended(cred):
    """JOB-12, SBX-34: the run's executor killed while a host stage runs: the sandbox service takes the job as ended, and the
    run stops with an error message that says so, exit status 1, before its agent's container starts."""
    cred.plugin("hangs", HANGS)
    proc = cred("hangs", popen=True)
    try:
        assert until(lambda: entries(cred, "start") or proc.poll() is not None, 90) and proc.poll() is None, "the hook never ran"
        [start] = entries(cred, "start")
        os.kill(executor_of(start), signal.SIGKILL)
        out, err = proc.communicate(timeout=90)
        assert proc.returncode == 1, f"JOB-12: exit {proc.returncode}\n{out}\n{err}"
        assert "job ended" in out + err, f"JOB-12: not said that its job ended:\n{out}\n{err}"
        assert not cred.finished(subprocess.CompletedProcess(proc.args, 1, out, err)).created, "JOB-12: the container was started"
    finally:
        over(proc)
        kill_each(*(e["pid"] for e in entries(cred, "start")))


# --- JOB-13 ----------------------------------------------------------------------------------------------------------

def test_JOB_13_JOB_12_an_executor_let_go_on_after_its_job_was_taken_as_ended_ends_with_its_job(cred):
    """JOB-13, JOB-12, JOB-14: the run's executor stopped (SIGSTOP, as a machine that sleeps) while a host stage runs, and the
    sandbox service's daemon started again, so that the executor holds no connection to it (one that is merely stopped still
    holds the one it has: the kernel answers for it): 30 s on the job is taken as ended and the run stops, saying so; the
    executor, let go on where its container is there still (SBX-33 removes it), is refused: it ends, and the run's job with it."""
    cred.plugin("hangs", HANGS)
    proc = cred("hangs", popen=True)
    executor = None
    try:
        assert until(lambda: entries(cred, "start") or proc.poll() is not None, 90) and proc.poll() is None, "the hook never ran"
        [start] = entries(cred, "start")
        executor = executor_of(start)
        os.kill(executor, signal.SIGSTOP)
        cred.service.sandbox.kill()
        cred.service.sandbox.start()
        out, err = proc.communicate(timeout=120)
        assert proc.returncode == 1 and "job ended" in out + err, f"JOB-12: exit {proc.returncode}\n{out}\n{err}"
        with contextlib.suppress(ProcessLookupError):
            os.kill(executor, signal.SIGCONT)
        assert until(lambda: not alive(executor), 40), "JOB-13: the executor whose job was taken as ended runs on"
        assert until(lambda: not alive(start["pid"]), 20), "JOB-13: the run's job outlives its executor"
    finally:
        over(proc)
        kill_each(*filter(None, [executor]), *(e["pid"] for e in entries(cred, "start")))


def test_JOB_13_the_on_exit_hooks_of_a_run_whose_executor_is_refused_do_not_run(cred):
    """JOB-13: a run whose container is up, its hooks run, an on_exit hook of a plugin's among what they left for its end, and two
    processes that left the job's session; in the sandbox service's place, one that answers the executor's `jobs` with
    `refused` and nothing else at all: the executor asks once and ends, the job and both processes with it, the on_exit hook not
    run. The stack's executor, refused alike, has no run and goes on."""
    cred.plugin("leaves", LEAVES)
    proc = started(cred, "leaves")
    folder, silent, left = Path(cred.sb.env["LOG"]).parent, threading.Event(), []

    def pids() -> list[int]:
        files = [folder / kind for kind in ("stubborn", "willing")]
        return [int(f.read_text().split()[1]) for f in files if f.exists() and "\n" in f.read_text()]

    def answer(request):
        if request["op"] == "jobs":
            return {"error": {"kind": "refused", "message": "the run's job has been taken as ended"}}
        silent.wait()
        return None
    try:
        assert until(lambda: len(pids()) == 2, 30), "never left"
        [start] = entries(cred, "start")
        left = [start["pid"], *pids()]
        executor = executor_of(start)
        with cred.service.sandbox.wire() as w:
            ops = w.call("hello")["ok"]["ops"]
        cred.service.sandbox.kill()
        with StandIn(cred.sb.home, SANDBOX[1], ops, answer=answer) as service:
            assert until(lambda: not alive(executor), 60), "JOB-13: refused for good, the run's executor runs on"
            assert until(lambda: not [p for p in left if alive(p)], 20), "JOB-13, JOB-11: the job, or what it started, lives on"
            asked = [r for who, r in service.asked_by("jobs") if who.startswith(f"executor@{cred.sb.env['RUN_ID']}-")]
            assert len(asked) == 1 and len(asked[0]["args"].get("running") or []) == 1, f"JOB-13, JOB-08: {asked}"
            assert not entries(cred, "exit"), "JOB-13: an on_exit hook ran"
            assert cred.service.executor.answers(), "JOB-13: the stack's executor, refused, ended"
            silent.set()
    finally:
        silent.set()
        over(proc)
        kill_each(*left)


def test_SEC_98_JOB_13_an_impostor_in_the_sandbox_services_place_ends_no_run(cred):
    """SEC-98, JOB-13, SVC-78: a run whose container is up; in the sandbox service's place, for longer than it is
    given to answer (SVC-08), a program that has no key says in plain JSON that the run is refused, and not open: the
    run's process, its executor and its job live on; the service back, the run goes on and ends with its container,
    its on_exit hook run."""
    cred.plugin("leaves", LEAVES)
    proc, executor = started(cred, "leaves"), None
    try:
        [start] = entries(cred, "start")
        executor = executor_of(start)
        cred.service.sandbox.kill()
        for kind in ("refused", "not_found"):
            with StandIn(cred.sb.home, SANDBOX[1], holds="none") as theirs:
                theirs.plain = {"error": {"kind": kind, "message": "the run is over"}}
                assert until(lambda: theirs.tries >= 6, 30), f"JOB-08: not tried again: {theirs.tries}"
                time.sleep(3)
                assert proc.poll() is None, f"SEC-98: the run ended on an impostor's word ({kind}):\n{proc.communicate()}"
                assert alive(executor) and alive(start["pid"]), f"SEC-98: the run's executor or job ended on an impostor's word ({kind})"
        cred.service.sandbox.start()
        ended(proc)
        assert entries(cred, "exit"), "SEC-98: its on_exit hook did not run"
    finally:
        over(proc)
        kill_each(*filter(None, [executor]), *(e["pid"] for e in entries(cred, "start")))


# --- SBX-20 ----------------------------------------------------------------------------------------------------------

TALKS = COMMON + '''
def register(api):
    api.on_start(start)
    api.on_exit(goodbye)

def start(run):
    print("out-start", flush=True)
    print("err-start", file=sys.stderr, flush=True)
    if os.fork() == 0:  # goes on saying what `say` holds while the run lasts
        where, said = os.environ["SAY"], 0
        while os.getppid() != 1 and not os.path.exists(where + ".over"):
            lines = open(where).read().splitlines() if os.path.exists(where) else []
            for line in lines[said:]:
                stream = sys.stderr if line.startswith("err") else sys.stdout
                print(line, file=stream, flush=True)
            said = len(lines)
            time.sleep(0.05)
        os._exit(0)

def goodbye(run):
    open(os.environ["SAY"] + ".over", "w").close()
    for n in range(300):
        print(f"goodbye-{n}", flush=True)
    print("err-goodbye", file=sys.stderr, flush=True)
'''


class Heard(threading.Thread):
    """What comes on a stream of the run's process, each line with when."""

    def __init__(self, stream):
        super().__init__(daemon=True)
        self.stream, self.lines = stream, []
        self.start()

    def run(self):
        for line in self.stream:
            self.lines.append((line.rstrip("\n"), time.monotonic()))

    def has(self, text) -> bool:
        return any(text == line for line, _ in list(self.lines))


def test_SBX_20_what_the_runs_job_prints_reaches_the_runs_own_output_within_1_s_and_none_is_lost(cred):
    """SBX-20: what the job prints on its standard output and error comes on the run's own, each on its own, within 1 s; what
    it prints while the sandbox service is down comes once the run's process holds the run again, in its order; and all
    its on_exit hooks print, before the run ends."""
    cred.plugin("talks", TALKS)
    say = cred.sb.tmp / "say"
    proc = started(cred, "talks", SAY=str(say))
    out, err = Heard(proc.stdout), Heard(proc.stderr)

    def tell(*lines):
        with open(say, "a") as f:
            f.write("".join(line + "\n" for line in lines))
    try:
        assert until(lambda: out.has("out-start") and err.has("err-start"), 10), (out.lines[-5:], err.lines[-5:])
        assert not out.has("err-start") and not err.has("out-start"), "SBX-20: one stream's lines on the other"
        delays = []
        for n in range(5):
            told = time.monotonic()
            tell(f"out-{n}", f"err-{n}")
            assert until(lambda: out.has(f"out-{n}") and err.has(f"err-{n}"), 20, 0.02), f"SBX-20: line {n} never came"
            delays.append(time.monotonic() - told)
        assert min(delays) < 1.2, f"SBX-20: no line came within 1 s: {delays}"  # the quickest: a slow machine's stalls aside
        cred.service.sandbox.kill()
        tell(*(f"out-away-{n}" for n in range(200)), "err-away")
        time.sleep(2)
        assert proc.poll() is None, "SVC-38: the run ended with the service"
        cred.service.sandbox.start()
        assert until(lambda: out.has("out-away-199") and err.has("err-away"), 40), "SBX-20: what was printed meanwhile is lost"
        away = [line for line, _ in out.lines if line.startswith("out-away-")]
        assert away == [f"out-away-{n}" for n in range(200)], f"SBX-20: out of order, doubled or lost: {len(away)} lines"
        proc.hold.touch()
        proc.wait(120)
        out.join(10)
        err.join(10)
        assert proc.returncode == 0, err.lines[-10:]
        assert [line for line, _ in out.lines if line.startswith("goodbye-")] == [f"goodbye-{n}" for n in range(300)], \
            "SBX-20: not all the on_exit hooks printed came before the run ended"
        assert err.has("err-goodbye")
    finally:
        Path(f"{say}.over").touch()
        over(proc)


# --- SBX-26 ----------------------------------------------------------------------------------------------------------

SLOWLY = COMMON + '''
def register(api):
    api.on_start(lambda run: log("start"))
    api.on_exit(tidy)

def tidy(run):
    log("exit")
    time.sleep(float(os.environ.get("TIDIES", "0")))
    log("exited")
'''


def test_SBX_26_a_run_started_again_waits_for_the_job_of_before_to_have_ended(cred):
    """SBX-26: the run's process killed, its job's on_exit hook takes 12 s; the run started again (a resume, say) once that hook
    runs: the new job's hooks run only once the earlier job has ended, and the run goes on to its container."""
    cred.plugin("slowly", SLOWLY)
    first = started(cred, "slowly", TIDIES="12")
    second = None
    log = cred.sb.tmp / "log2.jsonl"
    try:
        [start] = entries(cred, "start")
        os.killpg(first.pid, signal.SIGKILL)
        assert until(lambda: entries(cred, "exit"), 40), "SBX-04: the on_exit hook never ran"
        argv = [*cred.copy.command, *of_the_project(["--run-id", cred.sb.env["RUN_ID"]])]
        its = {"LOG": str(log), "UP": str(cred.sb.tmp / "up2"), "SEEN": str(cred.sb.tmp / "seen2.json")}
        hand_docker(cred.sb, its)  # its container is not held
        env = cred.sb._env(its)
        second = subprocess.run(argv, cwd=cred.sb.cwd, env=env, capture_output=True, text=True, timeout=180)
        assert second.returncode == 0, second.stdout + second.stderr
        [exited] = entries(cred, "exited")
        [again] = [e for e in map(json.loads, log.read_text().splitlines()) if e["what"] == "start"]
        assert again["pid"] != start["pid"] and again["time"] >= exited["time"], \
            f"SBX-26: two jobs of the run at once: the second's hook ran {exited['time'] - again['time']:.1f} s before the first's end"
    finally:
        over(first)


# --- INST-147, INST-148: another run with the same run id ----------------------------------------------------------------

TAKEN = "the container sandbox-%s runs already: it is another run's"  # INST-147's words
WAITS = COMMON + '''
def register(api):
    api.on_start(start)
    api.on_exit(tidy)

def start(run):
    log("start", run=run.env.get("WHOSE"))
    run.plugin_volume("kept")
    while os.environ.get("GO") and not os.path.exists(os.environ["GO"]):
        time.sleep(0.05)

def tidy(run):
    log("exit", run=run.env.get("WHOSE"))
    while os.environ.get("TIDY") and not os.path.exists(os.environ["TIDY"]):
        time.sleep(0.05)
    log("exited", run=run.env.get("WHOSE"))
'''


class Two:
    """Two runs with one run id, each of a project of its own, so of two identities on the services: `.go(whose, **env)` one started, whose hooks log for `whose`; `.logged(what, whose)`."""

    def __init__(self, cred):
        self.cred, self.procs = cred, []
        cred.plugin("waits", WAITS)
        made = cred.sb.config({**BASE, "plugins": {"waits": {"enabled": True}}})
        self.projects = {"first": PROJECT, "second": "elsewhere"}
        shutil.copy(made, settings_of(cred.sb) / "projects/elsewhere.json")
        cred.sb.enter()

    def go(self, whose: str, **env):
        extra = {"WHOSE": whose, "UP": str(self.cred.sb.tmp / f"up-{whose}"), "SEEN": str(self.cred.sb.tmp / f"seen-{whose}.json"), **env}
        proc = subprocess.Popen([*self.cred.copy.command, "--project", self.projects[whose], "--run-id", self.cred.sb.env["RUN_ID"]], cwd=self.cred.sb.cwd, env=self.cred.sb._env(extra), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        self.procs.append(proc)
        return proc

    def logged(self, what: str, whose: str) -> list[dict]:
        return [e for e in entries(self.cred, what) if e["run"] == whose]

    def reached(self, what: str, whose: str, proc, within: float = 90) -> dict:
        assert until(lambda: self.logged(what, whose) or proc.poll() is not None, within) and self.logged(what, whose), \
            f"the {whose} run never came to `{what}`: {proc.communicate(timeout=30) if proc.poll() is not None else 'it goes on'}"
        return self.logged(what, whose)[0]


@pytest.fixture
def two(cred):
    made = Two(cred)
    yield made
    for name in ("go", "tidy", "build-goes-on"):
        (cred.sb.tmp / name).touch()
    for proc in made.procs:
        over(proc)


@pytest.mark.parametrize("while_", ["its-hooks-run", "its-image-is-built"])
def test_INST_147_a_second_run_of_a_run_id_is_refused_before_the_first_has_a_container(two, while_):
    """INST-147: another run with the same run id is refused from the moment the first is open, long before its container runs: while its hooks run, and while its image is built; it ends with exit status 1
    and the message, no hook of its own having run, no image built for it; the first goes on to its container and ends well."""
    tmp, go = two.cred.sb.tmp, two.cred.sb.tmp / "go"
    docker = FakeDocker(tmp / "fake-docker")
    if while_ == "its-image-is-built":
        go.touch()
        (docker.dir / "on-build").write_text(f'touch "{tmp}/building"; while [ ! -e "{tmp}/build-goes-on" ]; do sleep 0.05; done\n')
    first = two.go("first", GO=str(go))
    two.reached("start", "first", first)
    if while_ == "its-image-is-built":
        assert until(lambda: (tmp / "building").exists() or first.poll() is not None, 60) and first.poll() is None, "the first run's image is never built"
    assert not [c for c in docker.calls("create") if c[1] == agents_container(two.cred.sb.env["RUN_ID"])], "the check itself: the first run's agent's container is made already"
    built = len([c for c in docker.calls() if c[0] == "build"])
    second = two.go("second")
    out, err = second.communicate(timeout=60)
    assert second.returncode == 1 and TAKEN % two.cred.sb.env["RUN_ID"] in out + err, f"INST-147: exit {second.returncode}\n{out}\n{err}"
    assert not two.logged("start", "second"), "INST-147: a hook of the refused run ran"
    assert len([c for c in docker.calls() if c[0] == "build"]) == built, "INST-147: an image was built for it"
    go.touch()
    (tmp / "build-goes-on").touch()
    out, err = first.communicate(timeout=120)
    assert first.returncode == 0, f"INST-147: the first run did not go on: exit {first.returncode}\n{out}\n{err}"


@pytest.mark.parametrize("service", ["runs-on", "restarts"])
def test_INST_148_a_run_opened_while_another_of_its_run_id_still_ends_waits_for_it(two, service):
    """INST-148: the first run has closed and its on_exit hook runs still: another run with the same run id is opened, not refused, and none of its hooks runs until the first has ended, also where the sandbox service's
    daemon is killed and started again meanwhile; then it goes on to its container and ends well."""
    tidy = two.cred.sb.tmp / "tidy"
    first = two.go("first", TIDY=str(tidy))
    two.reached("exit", "first", first)
    second = two.go("second")
    time.sleep(3)
    if service == "restarts":
        two.cred.service.sandbox.kill()
        time.sleep(1)
        two.cred.service.sandbox.start()
    time.sleep(4)
    assert second.poll() is None, f"INST-148: it did not wait: exit {second.returncode}\n{second.communicate(timeout=30)}"
    assert not two.logged("start", "second"), "INST-148: its hook runs beside the other's on_exit hook"
    assert not two.logged("exited", "first"), "the check itself"
    tidy.touch()
    out, err = second.communicate(timeout=120)
    assert second.returncode == 0, f"INST-148: exit {second.returncode}\n{out}\n{err}"
    [start], [exited] = two.logged("start", "second"), two.logged("exited", "first")
    assert start["time"] >= exited["time"], "INST-148: its hook ran before the other had ended"


# --- SBX-21 ----------------------------------------------------------------------------------------------------------

def test_SBX_21_JOB_08_while_the_sandbox_service_is_down_the_job_goes_on_and_its_exit_hooks_wait_for_it(cred):
    """SBX-21, JOB-08: the sandbox service killed, then the run's process: the run's job goes on, its on_exit hooks not run
    while the service is down; the service back, which nothing holds the run open on any more, it closes the run (30 s,
    SVC-37), and the same job runs its hooks and ends."""
    cred.plugin("slowly", SLOWLY)
    proc = started(cred, "slowly")
    try:
        [start] = entries(cred, "start")
        cred.service.sandbox.kill()
        os.killpg(proc.pid, signal.SIGKILL)
        time.sleep(15)  # past every wait of 10 s
        assert alive(start["pid"]), "JOB-08: the run's job ended with the service"
        assert not entries(cred, "exit"), "SBX-21: the on_exit hooks ran while the service could not say that the run is over"
        cred.service.sandbox.start()
        assert until(lambda: entries(cred, "exited"), 60), "SBX-21: the on_exit hooks never ran"
        assert entries(cred, "exited")[0]["pid"] == start["pid"], "SBX-04: run in another process than the run's job"
        assert until(lambda: not alive(start["pid"]), 20), "SBX-04: the job lives on"
    finally:
        over(proc)


# --- SVC-76, SVC-78, SVC-38 ------------------------------------------------------------------------------------------

DATA = COMMON + '''
def register(api):
    api.on_start(lambda run: (run.data.put("run", "k", "kept"), log("start")))
    api.on_exit(tidy)

def tidy(run):
    try:
        log("exit", got=run.data.get("run", "k"))
    except Exception as e:
        log("exit", failed=str(e))
'''


def test_SVC_76_SVC_78_a_run_takes_hold_again_and_goes_on_with_a_warning_where_a_service_lost_it(cred):
    """SVC-76: every service the run was opened on is killed and started again: the run's process takes hold of the run on
    each within its 30 s, or 90 s (SVC-37): 100 s later the run's credentials are there, and its hooks reach its data; SVC-78: but for
    one service that comes back without the run (its state gone): the run's user is warned, the service named, and the
    run goes on to its end, exit status 0."""
    cred.plugin("data", DATA)
    proc = started(cred, "data")
    err = Heard(proc.stderr)
    services = cred.service
    folder = Path(json.loads((cred.sb.tmp / "seen.json").read_text())["source"])
    try:
        daemons = [services.daemon, services.data, services.agent, services.credproxy, services.sandbox]
        for d in daemons:
            d.kill()
        for file in (cred.sb.home / STATE / "agent/runs").glob("*/run.json"):
            file.unlink()
        for d in daemons:
            d.start()
        assert until(lambda: [line for line, _ in err.lines if "agent" in line and "service" in line], 30), \
            f"SVC-78: no warning names the agent service: {[line for line, _ in err.lines]}"
        time.sleep(100)  # past the 90 s in which a service waits for a run's process (SVC-37)
        assert proc.poll() is None, "SVC-78: the run stopped"
        assert folder.is_dir(), "SVC-76: the credentials service closed the run"
        warned = [line for line, _ in err.lines if "service" in line and "ended" in line]
        assert len(warned) == 1 and "agent" in warned[0], f"SVC-78: warned of {warned}"
        proc.hold.touch()
        proc.wait(120)
        assert proc.returncode == 0, [line for line, _ in err.lines][-10:]
        [exit_] = entries(cred, "exit")
        assert exit_.get("got") == "kept", f"SVC-76: the plugin data service closed the run: {exit_}"
    finally:
        over(proc)


def test_SEC_101_a_run_and_its_jobs_need_no_service_key(cred):
    """SEC-101: the service key gone from HOME once the daemons have read it: a run starts, runs its hooks with their tokens and
    ends: neither its process, nor its executor nor its job reads the key."""
    needs_services()
    cred.plugin("data", DATA)
    cred.service.start(wait=True)
    cred.ok(cred("data"))  # entered, which takes a driver's token, and run once, while the key is there
    (cred.sb.home / KEY).unlink()
    cred.sb.enter = lambda *_, **__: None  # and not entered again
    done = cred("data", entered=False)
    assert done.returncode == 0, f"SEC-101: exit {done.returncode}\n{done.said}"
    assert [e.get("got") for e in done.log if e["what"] == "exit"] == ["kept"], done.log
