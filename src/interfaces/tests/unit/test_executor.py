"""src/interfaces/driver/host/executor.py: the job executor (JOB-01..JOB-13), in this process, over a service stood in for
(acceptance/services.py's StandIn) and a job command of the test's own (Job, below) in place of the driver interface's; and a
job's supervisor (SVC-42, JOB-11), a process of its own as the executor starts it."""
import base64
import contextlib
import json
import os
import queue
import signal
import socket
import subprocess
import sys
import threading
import time

import pytest
from support.imposter import ODD, Imposter

from acceptance.services import StandIn, alive, token, until
from interfaces.driver.host import executor

RUN = "0a1b2c-1a2b3c4d"
# The job command: `KIND ARG…`, each doing what its kind or its first argument says. A process it leaves notes its ID in $MARKS.
JOB = r'''
import fcntl, json, os, signal, subprocess, sys, termios, time
kind, args = sys.argv[1], sys.argv[2:]
marks = os.environ["MARKS"]

def note(name, pid=None):
    with open(f"{marks}/{name}.new", "w") as f:
        f.write(str(pid or os.getpid()))
    os.rename(f"{marks}/{name}.new", f"{marks}/{name}")

def escape(name, deaf=True):
    """A process that left its parent, its process group and its session, its descriptors closed."""
    if os.fork() == 0:
        os.setsid()
        if os.fork() == 0:
            os.closerange(0, 64)
            if deaf:
                signal.signal(signal.SIGTERM, signal.SIG_IGN)
            else:
                signal.signal(signal.SIGTERM, lambda *_: (note(name + "-told"), os._exit(0)))
            note(name)
            time.sleep(600)
        os._exit(0)
    os.wait()
    while not os.path.exists(f"{marks}/{name}"):
        time.sleep(0.01)

note(f"job-{kind}")
if kind == "worker":
    print("ready", flush=True)
    for line in sys.stdin:
        print(int(line) * "x", flush=True)
elif kind == "page-command":
    with open(f"{marks}/folder", "w") as f:
        f.write(f"{os.getcwd()}|{os.listdir()}")
    os.mkdir("left")
    open("left/behind", "w").close()
    if args[1]:
        time.sleep(600)
elif kind == "user-tree":
    left = int(args[0])
    while left:
        left -= os.write(1, b"x" * min(left, 65536))
elif kind in ("suggest", "gives"):
    what, arg = args
    if what == "say":
        said = {"args": args, "env": dict(os.environ), "sid": os.getsid(0) == os.getpid(), "cwd": os.getcwd(), "input": sys.stdin.read()}
        print(json.dumps(said), end="")
        sys.stderr.write("a warning")
        sys.exit(int(arg))
    if what == "flood":
        os.write(int(arg), b"x" * 300000)
    if what == "flood-then-answer":
        sys.stderr.write("x" * 300000)
        sys.stderr.flush()
        print("the answer", flush=True)
        time.sleep(600)
    if what == "leave":
        escape("escaped")
        subprocess.Popen(["sleep", "600"])
        print("null")
        sys.exit(0)
    if what == "escape":
        escape("escaped")
    time.sleep(600)
elif kind == "stage":
    with os.fdopen(int(os.environ["SANDBOX_SERVICE_TOKENS_FD"])) as f:
        tokens = f.read()
    def hooks(*_):
        print("exit hooks", flush=True)
        sys.exit(143)
    signal.signal(signal.SIGTERM, hooks)
    if "willing" in os.environ.get("LEAVES", ""):
        escape("willing", deaf=False)
    print(json.dumps({"tokens": tokens, "env": sorted(os.environ)}), flush=True)
    if os.environ.get("ENDS"):
        sys.exit(int(os.environ["ENDS"]))
    time.sleep(600)
elif kind == "page-server":
    print("listening", flush=True)
    while not os.path.exists(f"{marks}/away"):
        time.sleep(0.01)
    for n in range(40):
        os.write(1, b"%04d" % n * 25)
        while fcntl.ioctl(1, termios.FIONREAD, b"    ") != bytes(4):  # each is read by itself: what is kept goes by the parts that came
            time.sleep(0.001)
    note("printed")
    while not os.path.exists(f"{marks}/finish"):
        time.sleep(0.01)
    sys.exit(7)
'''


class Service(StandIn):
    """A service with jobs for an executor: `.start(kind, *args, …)` hands it one: its id; `.over(id)` its end once told;
    `.refusing` what `jobs` is answered instead, and `.untold` what `job` is; `.connected` how many times one was taken."""

    def __init__(self, home, name="poll", ops=None):
        super().__init__(home, name, ops, answer=self.answered)
        self.told, self.changed, self.connected = {}, threading.Condition(), 0
        self.events: queue.Queue = queue.Queue()
        self.refusing = self.untold = None

    def answered(self, request):
        if request["op"] == "jobs":
            if self.refusing:
                return {"error": {"kind": self.refusing, "message": f"it is {self.refusing}"}}
            return self.stream()
        if self.untold:
            return {"error": {"kind": self.untold, "message": "it runs no such job"}}
        said = request["args"]
        with self.changed:
            job = self.told.setdefault(said["id"], {"out": b"", "err": b"", "last": False})
            for which in ("out", "err"):
                job[which] += base64.b64decode(said.get(which) or "")
            job.update({k: said[k] for k in ("exit", "error", "last") if k in said})
            self.changed.notify_all()
        return {"ok": None}

    def stream(self):
        mine = self.events = queue.Queue()
        yield {"ok": {}}
        self.connected += 1
        while (event := mine.get()) is not None:
            yield {"event": event}

    def start(self, kind, *args, tokens=None, **more) -> str:
        job = f"job-{time.monotonic_ns()}"
        self.events.put({"start": {"id": job, "kind": kind, "args": list(args), "tokens": tokens or {}, **more}})
        return job

    def when(self, job, test, within=30) -> dict:
        with self.changed:
            assert self.changed.wait_for(lambda: job in self.told and test(self.told[job]), within), f"never so: {self.told.get(job)}"
            return dict(self.told[job])

    def over(self, job, within=30) -> dict:
        return self.when(job, lambda told: told["last"], within)


@pytest.fixture
def world(services_home, declared_ops, monkeypatch, tmp_path):
    """The executors' job command the test's, one service each; `world(identity, name)`: such an executor, serving in a
    thread of its own, connected to a Service of that name; `.pid(name)` the ID a process noted."""
    (tmp_path / "job.py").write_text(JOB)
    marks = tmp_path / "marks"
    marks.mkdir()
    monkeypatch.setattr(executor, "COMMAND", [sys.executable, "-I", "-S", str(tmp_path / "job.py")])
    monkeypatch.setattr(executor, "AGAIN", 0.05)
    made = []

    class World:
        env = {**services_home.env, "MARKS": str(marks)}
        kept = tmp_path / "marks"

        def __call__(self, identity="executor", name="poll", connected=True, **more):
            monkeypatch.setattr(executor, "RUNS" if "@" in identity else "USERS", (name,))
            service = Service(services_home.path, name, declared_ops(name))
            service.__enter__()
            it = executor.Executor(token(services_home.path, identity), {**self.env, **more})
            it.thread = threading.Thread(target=it.serve, daemon=True)
            made.append((it, service))
            it.thread.start()
            assert not connected or until(lambda: service.connected, 20, 0.01), "the executor did not connect"
            return it, service

        def noted(self, name):
            return until(lambda: (marks / name).exists() and int((marks / name).read_text()), 20, 0.01)

        def mark(self, name):
            (marks / name).write_text("")

        def has(self, name):
            return (marks / name).exists()
    yield World()
    for it, service in made:
        it.stop()
        service.events.put(None)
        service.__exit__()
    for file in marks.iterdir():  # what a failing test left
        with contextlib.suppress(OSError, ValueError):
            os.kill(int(file.read_text()), signal.SIGKILL)


def gone(pid) -> bool:
    return until(lambda: not alive(pid), 20, 0.02)


# --- a job, its environment and its answer (JOB-05, SVC-44, SVC-45) ---------------------------------------------

def test_a_job_runs_with_its_input_and_token_in_a_session_of_its_own_and_what_it_said_is_told(world):
    """JOB-05: what it printed, on each stream, and its status; SVC-44: a job without a run has the executor's own environment;
    SVC-45: its one token where a program finds it (SVC-32)."""
    _, service = world(SEEN="the executor's", SANDBOX_SERVICE_TOKEN="another's")
    said = service.over(service.start("suggest", "say", "3", input='{"a": 1}', tokens={"plugin:p": "its token"}))
    assert (said["exit"], said["err"]) == (3, b"a warning") and "error" not in said
    out = json.loads(said["out"])
    assert (out["args"], out["sid"], out["cwd"], out["input"]) == (["say", "3"], True, "/", '{"a": 1}')
    assert out["env"]["SEEN"] == "the executor's" and out["env"]["SANDBOX_SERVICE_TOKEN"] == "its token"


def test_a_job_with_an_environment_has_that_one_alone_and_the_executors_debug(world):
    """SVC-44: a run's job has the run's environment, and nothing of the executor's or of another's: no token where it was
    handed none; LOG-13: debug on in the service's unit is debug on in its jobs."""
    _, service = world(f"executor@{RUN}", "credentials", SEEN="the executor's", CLAUDE_SANDBOX_LOG="debug")
    env = {"PATH": os.environ["PATH"], "MARKS": world.env["MARKS"], "OF_THE_RUN": "yes", "SANDBOX_SERVICE_TOKEN": "a stale one"}
    out = json.loads(service.over(service.start("gives", "say", "0", env=env))["out"])
    mine = {k: v for k, v in out["env"].items() if k != "LC_CTYPE"}  # Python's own, of a job started in the C locale
    assert mine == {"PATH": env["PATH"], "MARKS": env["MARKS"], "OF_THE_RUN": "yes", "CLAUDE_SANDBOX_LOG": "debug"}


def test_the_runs_jobs_several_tokens_are_on_a_descriptor_and_not_in_its_environment(world):
    """SVC-45: its hooks are the agent's and each plugin's: none finds another's token in the environment."""
    tokens = {f"agent:a@{RUN}": "one", f"plugin:p@{RUN}": "two"}
    it, service = world(f"executor@{RUN}", "sandbox")
    job = service.start("stage", RUN, env={**world.env}, tokens=tokens)
    out = json.loads(service.when(job, lambda told: b"\n" in told["out"])["out"])
    assert json.loads(out["tokens"]) == tokens and "SANDBOX_SERVICE_TOKEN" not in out["env"]


# --- JOB-09 -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind, args", [
    ("no-such-kind", []), ("still-there", ["project", "p"]), ("../../bin/sh", ["-c"]), (None, []), ("suggest", ["one"]),
    ("suggest", ["one", "two", "three"]), ("page-command", ["one"]), ("suggest", ["one", 2]), ("suggest", ["one", "a\0b"]),
    ("suggest", None)])
def test_JOB_09_a_kind_there_is_not_or_arguments_it_does_not_take_start_nothing(world, kind, args):
    """Answered bad_request, no status, nothing started; the next job is run."""
    _, service = world()
    service.events.put({"start": {"id": "wrong", "kind": kind, "args": args, "tokens": {}}})
    said = service.over("wrong")
    assert said["error"]["kind"] == "bad_request" and str(kind) in said["error"]["message"] and "exit" not in said
    assert not world.has(f"job-{kind}".replace("/", ""))
    assert service.over(service.start("suggest", "say", "0"))["exit"] == 0


@pytest.mark.parametrize("identity, name, kind, args", [
    ("executor", "sandbox", "user-tree", ["1"]), ("executor", "credproxy", "user-login", ["/x"]), ("executor", "poll", "mint", ["a", "b", "c"]),
    (f"executor@{RUN}", "credentials", "stage", [RUN]), (f"executor@{RUN}", "sandbox", "gives", ["say", "0"]), (f"executor@{RUN}", "credentials", "catalog", ["p"])])
def test_JOB_09_a_kind_that_is_another_services_or_the_other_executors_starts_nothing(world, identity, name, kind, args):
    _, service = world(identity, name)
    said = service.over(service.start(kind, *args))
    assert said["error"]["kind"] == "bad_request" and kind in said["error"]["message"] and name in said["error"]["message"]
    assert not world.has(f"job-{kind}")


def test_every_kind_there_is_a_command_for_is_some_services_and_no_other():
    """JOB-09: what the driver interface can run and what an executor takes are the same kinds."""
    from interfaces.driver.host import jobs
    assert set(executor.KINDS) == set(jobs.JOBS) and not set(executor.OF_A_RUN) & set(executor.OF_THE_USER)
    assert all(set(how.of) <= set(executor.RUNS) for how in executor.OF_A_RUN.values()) and all(set(how.of) <= set(executor.USERS) for how in executor.OF_THE_USER.values())


@pytest.mark.parametrize("timeout", [30, 0.5], ids=["that ends", "killed at its timeout"])
def test_MIR_07_a_page_command_has_an_empty_directory_of_its_own_which_goes_with_it(world, timeout):
    _, service = world(f"executor@{RUN}", "sandbox")
    job = service.start("page-command", "leaves", "wait" if timeout < 1 else "", timeout=timeout)
    said = service.over(job)
    [folder, there] = (world.kept / "folder").read_text().split("|")
    assert folder.startswith("/tmp/sandbox-job-") and there == "[]" and ("exit" in said) == (timeout > 1), said
    assert until(lambda: not os.path.exists(folder), 10, 0.02)


def test_a_job_that_cannot_be_started_fails_saying_why(world, monkeypatch):
    _, service = world()
    monkeypatch.setattr(executor, "SUPERVISOR", ["/no/such/program"])
    said = service.over(service.start("suggest", "say", "0"))
    assert said["error"]["kind"] == "failed" and "could not start" in said["error"]["message"]


# --- its timeout, its limits, its end (SVC-42, SVC-43) -----------------------------------------------------------------

def test_SVC_42_a_job_past_its_timeout_is_ended_with_a_process_that_left_its_session(world):
    _, service = world()
    job = service.start("suggest", "escape", "", timeout=1.0)
    escaped = world.noted("escaped")
    said = service.over(job)
    assert said["error"] == {"kind": "timeout", "message": "the job ran longer than 1.0 s, and was killed"} and "exit" not in said
    assert gone(escaped) and gone(world.noted("job-suggest"))


def test_SVC_42_what_a_job_that_answered_and_ended_left_behind_is_ended_too(world):
    """What double-forked out of its session, deaf to SIGTERM; and a child that holds the job's output open keeps its answer from
    nobody."""
    _, service = world()
    said = service.over(service.start("suggest", "leave", ""))
    assert (said["exit"], said["out"]) == (0, b"null\n") and gone(world.noted("escaped"))


@pytest.mark.parametrize("fd", ["1", "2"])
def test_SVC_43_a_job_that_writes_more_than_the_limit_on_either_stream_is_killed(world, monkeypatch, fd):
    monkeypatch.setattr(executor, "LIMIT", 200000)
    _, service = world()
    said = service.over(service.start("suggest", "flood", fd))
    assert said["error"]["kind"] == "too_large" and gone(world.noted("job-suggest"))
    assert len(said["out"] + said["err"]) <= 200000


def test_SVC_43_what_a_job_prints_once_it_is_to_be_killed_is_nobodys(world, monkeypatch):
    """Regression: one past the limit that answered before its kill arrived was taken as answered (POLL-35: its call's note was missing)."""
    monkeypatch.setattr(executor, "LIMIT", 200000)
    ask = executor.Job._ask
    monkeypatch.setattr(executor.Job, "_ask", lambda self, what: threading.Timer(0.5, ask, (self, what)).start())  # a kill that takes its time
    _, service = world()
    said = service.over(service.start("suggest", "flood-then-answer", ""))
    assert said["error"]["kind"] == "too_large" and b"the answer" not in said["out"]


def test_SVC_43_a_copy_has_a_limit_of_its_own_and_is_passed_on_as_the_service_takes_it(world, monkeypatch):
    """user-tree: past what any other job may print; no more of it held here than HELD while the service takes none."""
    monkeypatch.setattr(executor, "LIMIT", 1000)
    monkeypatch.setattr(executor, "HELD", 100_000)
    _, service = world(name="agent")
    said = service.over(service.start("user-tree", "3000000"))
    assert said["exit"] == 0 and len(said["out"]) == 3_000_000
    monkeypatch.setitem(executor.KINDS, "user-tree", executor.KINDS["user-tree"]._replace(limit=1_000_000))
    said = service.over(service.start("user-tree", "3000000"))
    assert said["error"]["kind"] == "too_large" and len(said["out"]) <= 1_000_000


def test_a_worker_is_sent_lines_and_its_answers_are_counted_anew_for_each(world, monkeypatch):
    """POLL-10, SVC-43: three answers, each under the limit, the three over it; then one that is over it alone."""
    monkeypatch.setattr(executor, "LIMIT", 50000)
    _, service = world()
    job = service.start("worker", "p", "q", "s")
    service.when(job, lambda told: told["out"] == b"ready\n")
    at = len(b"ready\n")
    for _ in range(3):
        service.events.put({"say": {"id": job, "line": "30000"}})
        at += 30001
        service.when(job, lambda told: len(told["out"]) == at)
    service.events.put({"say": {"id": job, "line": "60000"}})
    assert service.over(job)["error"]["kind"] == "too_large"


def test_a_job_that_is_no_longer_wanted_is_killed(world):
    """The service's `end`; one of a job it does not run changes nothing."""
    _, service = world()
    job = service.start("suggest", "escape", "")
    escaped = world.noted("escaped")
    service.events.put({"end": "another"})
    service.events.put({"say": {"id": "another", "line": "1"}})
    service.events.put({"end": job})
    assert service.over(job)["error"] == {"kind": "failed", "message": "the job was ended"} and gone(escaped)


def test_a_job_the_service_has_given_up_is_ended(world):
    """The service answers what the job printed with not_found: nobody wants more of it."""
    it, service = world()
    service.untold = "not_found"
    service.start("worker", "p", "q", "s")
    assert gone(world.noted("job-worker"))


# --- a service that goes (JOB-08) -----------------------------------------------------------------------------------

def test_JOB_08_a_service_that_goes_takes_its_jobs_along_and_is_connected_to_again(world):
    it, service = world()
    service.start("suggest", "escape", "")
    pids = world.noted("job-suggest"), world.noted("escaped")
    service.__exit__()
    assert all(gone(p) for p in pids)
    service.__enter__()
    assert until(lambda: service.connected == 2, 20, 0.02), "it does not connect again"
    assert service.asked("jobs")[-1]["args"] == {}  # it runs none
    assert service.over(service.start("suggest", "say", "0"))["exit"] == 0


def test_JOB_08_a_page_server_runs_on_while_its_service_is_away_the_last_it_printed_kept(world, monkeypatch):
    """Its last AWAY bytes, told once the service is back, which hears that it still runs; then how it ended."""
    monkeypatch.setattr(executor, "AWAY", 1000)
    it, service = world(f"executor@{RUN}", "sandbox")
    job = service.start("page-server", "p", env=world.env)
    service.when(job, lambda told: told["out"] == b"listening\n")
    pid = world.noted("job-page-server")
    service.events.put(None)
    service.__exit__()
    assert until(lambda: not it.links[0].connected.is_set(), 20, 0.01)
    world.mark("away")
    world.noted("printed")
    assert alive(pid)
    [kept] = it.links[0].running()
    assert until(lambda: kept.parts and kept.parts[-1][1].endswith(b"0039" * 25), 20, 0.02) and kept.size <= 1000, kept.size
    with service.changed:
        service.told.clear()
    service.__enter__()
    assert until(lambda: service.connected == 2, 20, 0.02)
    assert service.asked("jobs")[-1]["args"] == {"running": [job]}
    world.mark("finish")
    said = service.over(job)
    printed = b"".join(b"%04d" % n * 25 for n in range(40))
    assert said["exit"] == 7 and printed.endswith(said["out"][-1000:]) and 1000 <= len(said["out"]) < len(printed), len(said["out"])


# --- a run's executor (JOB-02, SBX-26, JOB-13) ------------------------------------------------------------------------

def test_JOB_02_a_runs_executor_ends_once_the_runs_job_has_and_its_service_knows(world):
    it, service = world(f"executor@{RUN}", "sandbox")
    said = service.over(service.start("stage", RUN, env={**world.env, "ENDS": "3"}))
    it.thread.join(20)
    assert said["exit"] == 3 and not it.thread.is_alive() and it.done() and it.status == 0


def test_SBX_26_a_second_job_of_the_run_is_not_started_beside_the_first(world):
    _, service = world(f"executor@{RUN}", "sandbox")
    first = service.start("stage", RUN, env=world.env)
    service.when(first, lambda told: b"\n" in told["out"])
    said = service.over(service.start("stage", RUN, env=world.env))
    assert said["error"] == {"kind": "failed", "message": "a job of the run is still ending"} and alive(world.noted("job-stage"))


def test_SBX_05_a_run_that_is_over_has_its_jobs_exit_hooks_run_and_killed_once_they_take_too_long(world, monkeypatch):
    """Told to end, the run's job is not killed (it hears of the run's end itself): it has EXIT_HOOKS seconds."""
    it, service = world(f"executor@{RUN}", "sandbox")
    monkeypatch.setattr(executor, "EXIT_HOOKS", 1.0)
    job = service.start("stage", RUN, env=world.env)
    service.when(job, lambda told: b"\n" in told["out"])
    began = time.monotonic()
    service.events.put({"end": job})
    said = service.over(job)
    assert said["error"]["kind"] == "timeout" and "exit hooks ran longer than 1 s" in said["error"]["message"]
    assert time.monotonic() - began >= 1 and gone(world.noted("job-stage"))


def test_an_executor_that_is_stopped_has_the_runs_job_run_its_exit_hooks(world):
    """A SIGTERM to a run's executor (main's `told`): the job hears it, and what its hooks print is told to the last."""
    it, service = world(f"executor@{RUN}", "sandbox")
    job = service.start("stage", RUN, env=world.env)
    service.when(job, lambda told: b"\n" in told["out"])
    it.stage.terminate()
    said = service.over(job)
    assert said["exit"] == 143 and said["out"].endswith(b"exit hooks\n")


def test_JOB_13_a_runs_executor_the_sandbox_service_refuses_ends_its_jobs_and_itself(world, capfd):
    """The run's job killed without its exit hooks; what it started told to end first (a SIGTERM), within LEAVES seconds; an
    error logged naming the run; no service asked again; its status 1."""
    it, service = world(f"executor@{RUN}", "sandbox")
    job = service.start("stage", RUN, env={**world.env, "LEAVES": "willing"})
    service.when(job, lambda told: b"\n" in told["out"])
    pids = world.noted("job-stage"), world.noted("willing")
    service.refusing = "refused"
    service.events.put(None)
    service.hang_up()
    it.thread.join(20)
    assert not it.thread.is_alive() and it.status == 1 and it.ending.is_set()
    assert all(gone(p) for p in pids) and world.noted("willing-told")
    assert b"exit hooks" not in service.told[job]["out"]
    assert f"the run {RUN}: the sandbox service refuses its job executor: it is refused" in capfd.readouterr().err


@pytest.mark.parametrize("identity, name, kind", [
    (f"executor@{RUN}", "sandbox", "conflict"), (f"executor@{RUN}", "sandbox", "failed"), (f"executor@{RUN}", "credentials", "refused"),
    ("executor", "sandbox", "refused"), ("executor", "poll", "refused")])
def test_JOB_13_nothing_else_ends_an_executor(world, identity, name, kind):
    """Another connected already (JOB-10), a service that fails, a run that is not open yet on another service than the sandbox's,
    the user's own executor refused: each is asked again."""
    it, service = world(identity, name, connected=False)
    service.refusing = kind
    service.hang_up()
    asked = len(service.asked("jobs"))
    assert until(lambda: len(service.asked("jobs")) >= asked + 3, 20, 0.02), "it does not ask again"
    assert it.thread.is_alive() and it.status == 0 and not it.ending.is_set()
    service.refusing = None
    assert until(lambda: service.connected, 20, 0.02)


@pytest.mark.parametrize("answer", ODD.values(), ids=ODD.keys())
def test_JOB_13_what_answers_in_its_place_meanwhile_ends_no_job_and_no_link(world, services_home, answer):
    """Regression: the link's thread ended, and no job was taken from the service any more."""
    it, service = world(f"executor@{RUN}", "sandbox")
    job = service.start("stage", RUN, env=world.env)
    service.when(job, lambda told: b"\n" in told["out"])
    service.events.put(None)
    service.__exit__()
    with Imposter(services_home.path, "sandbox", answer) as other:
        assert until(lambda: len(other.met) >= 3, 20, 0.01)
    service.__enter__()
    assert until(lambda: service.connected == 2, 20, 0.01), "it does not connect again"
    assert service.asked("jobs")[-1]["args"]["running"] == [job] and alive(world.noted("job-stage")) and it.status == 0


def test_an_event_it_cannot_take_does_not_end_the_link(world):
    it, service = world("executor", "poll")
    service.events.put({"start": {"kind": "suggest", "args": ["say", "0"]}})  # a job without an ID
    assert until(lambda: service.connected >= 2, 20, 0.01), "it does not connect again"
    assert service.over(service.start("suggest", "say", "0", input=""))["exit"] == 0


def test_JOB_13_the_executors_own_end_does_not_overtake_the_grace(world, monkeypatch):
    """Regression: `ending` set wakes the thread that stops the executor, whose `kill`, first, took the grace away."""
    it, service = world(f"executor@{RUN}", "sandbox")
    job = service.start("stage", RUN, env={**world.env, "LEAVES": "willing"})
    service.when(job, lambda told: b"\n" in told["out"])
    pids = world.noted("job-stage"), world.noted("willing")
    stopped, real = threading.Event(), it._end_all

    def end_all(*how):  # refused()'s comes last, as where its thread is slow
        if threading.current_thread() in it.links:
            assert stopped.wait(20)
        real(*how)
        stopped.set()
    monkeypatch.setattr(it, "_end_all", end_all)
    stopping = threading.Thread(target=lambda: (it.thread.join(), it.stop()), daemon=True)  # as main() does
    stopping.start()
    service.refusing = "refused"
    service.events.put(None)
    service.hang_up()
    stopping.join(30)
    assert not stopping.is_alive() and it.status == 1 and all(gone(p) for p in pids) and world.has("willing-told")
    assert b"exit hooks" not in service.told[job]["out"]


# --- how it starts (JOB-04, SEC-99, SEC-100) ---------------------------------------------------------------------------

def test_the_users_executor_starts_with_its_own_files_token_and_not_without(services_home, monkeypatch, capfd):
    """JOB-04: its environment the environment file's; SEC-100: a token file open to others is not taken: an error naming it."""
    file = services_home.path / ".local/state/claude-sandbox/executor.token"
    monkeypatch.setenv("HOME", str(services_home.path))
    monkeypatch.delenv(executor.TOKEN_VARIABLE, raising=False)
    started, made = [], []
    monkeypatch.setattr(executor.environment, "start", lambda service, log: started.append(service))
    monkeypatch.setattr(executor.signal, "signal", lambda *_: None)

    class Made:
        status = 0

        def __init__(self, token, environ):
            made.append((token, environ.get(executor.TOKEN_VARIABLE)))
        serve = stop = lambda self: None
    monkeypatch.setattr(executor, "Executor", Made)
    assert executor.main() == 0
    assert started == ["the job executor"] and made == [(file.read_text(), None)]
    file.chmod(0o644)
    assert executor.main() == 1
    assert len(made) == 1 and f"cannot start: {file} is open to its group or others" in capfd.readouterr().err
    # A run's: its token in its environment, from which it is gone before anything starts (JOB-02).
    monkeypatch.setenv(executor.TOKEN_VARIABLE, "executor@r.mac")
    assert executor.main() == 0 and made[1:] == [("executor@r.mac", None)] and len(started) == 2
    assert executor.TOKEN_VARIABLE not in os.environ


@pytest.mark.parametrize("planned", [True, False])
def test_JOB_02_a_runs_executor_takes_its_token_of_its_containers_secret_and_lays_out_the_plan_it_was_handed(tmp_path, monkeypatch, planned):
    """SEC-116, SEC-117: before a job of its runs; it reads no environment file and no token of a HOME's. One without a plan has none to lay out."""
    monkeypatch.delenv(executor.TOKEN_VARIABLE, raising=False)
    monkeypatch.setenv(executor.plan.HANDED, str(tmp_path))
    for name, text in {"token": "executor@r.mac\n", **({"plan": '{"files": [], "paths": {}}'} if planned else {})}.items():
        (tmp_path / name).write_text(text)
        (tmp_path / name).chmod(0o600)
    did = []
    monkeypatch.setattr(executor.environment, "start", lambda *_: pytest.fail("it is no user's"))
    monkeypatch.setattr(executor.plan, "laid_out", lambda plan: did.append(plan))
    monkeypatch.setattr(executor.signal, "signal", lambda *_: None)
    monkeypatch.setattr(executor, "Executor", lambda token, environ: type("Made", (), {
        "status": 3, "serve": lambda self: did.append(token), "stop": lambda self: did.append("stopped")})())
    assert executor.main() == 3
    assert did == [*([{"files": [], "paths": {}}] if planned else []), "executor@r.mac", "stopped"]


# --- a job's supervisor (SVC-42, JOB-11) -------------------------------------------------------------------------------

WATCHED = r"""
import os, signal, subprocess, sys, time
where, *what = sys.argv[1:]
def note(name):
    open(f"{where}/{name}.new", "w").write(str(os.getpid()))
    os.rename(f"{where}/{name}.new", f"{where}/{name}")
def on_term(name, ends):
    signal.signal(signal.SIGTERM, lambda *_: (note(name + "-termed"), ends and os._exit(9)))
if os.fork() == 0:
    os.setsid()
    if os.fork() == 0:
        os.closerange(0, 64)
        on_term("left", "left-deaf" not in what)
        note("left")
        while True:
            time.sleep(600)
    os._exit(0)
os.wait()
on_term("job", True)
while not os.path.exists(f"{where}/left"):
    time.sleep(0.01)
note("job")
if "ends" in what:
    sys.exit(5)
time.sleep(600)
"""


@pytest.fixture
def supervised(tmp_path):
    """supervised(grace, *what): a job under its supervisor: it has started a process that double-forked out of its
    session; `.ask(word)`, `.said()` what it told the executor until it ended, `.pid(name)`."""
    started = []

    class Supervised:
        def __init__(self, grace, *what):
            ours, theirs = socket.socketpair()
            self.control = ours
            self.proc = subprocess.Popen([*executor.SUPERVISOR, str(theirs.fileno()), str(grace), "", sys.executable, "-I", "-S", "-c", WATCHED,
                                          str(tmp_path), *what], pass_fds=[theirs.fileno()], start_new_session=True)
            theirs.close()
            started.append(self)
            assert self.pid("job") and self.pid("left")

        def pid(self, name):
            return until(lambda: (tmp_path / name).exists() and int((tmp_path / name).read_text()), 20, 0.01)

        def termed(self, name):
            return (tmp_path / f"{name}-termed").exists()

        def ask(self, word):
            self.control.sendall(word.encode() + b"\n")

        def said(self):
            self.control.settimeout(20)
            said = b""
            while data := self.control.recv(100):
                said += data
            assert self.proc.wait(20) == 0
            return said.decode()
    yield Supervised
    for one in started:
        one.control.close()
        for name in ("job", "left"):
            with contextlib.suppress(OSError):
                os.kill(int((tmp_path / name).read_text()), signal.SIGKILL)
        one.proc.wait(20)


def all_gone(it) -> bool:
    return not alive(it.pid("job")) and not alive(it.pid("left"))


def test_kill_ends_the_job_and_all_it_started_at_once(supervised):
    it = supervised(5.0, "left-deaf")
    it.ask("kill")
    assert it.said() == "exit -9\n" and all_gone(it) and not it.termed("job") and not it.termed("left")


def test_term_is_the_jobs_own_to_act_on_and_what_it_left_has_its_grace(supervised):
    """JOB-11: the job alone hears `term`; once it has ended, what it left is told by a SIGTERM."""
    it = supervised(20.0)
    it.ask("term")
    assert it.said() == "exit 9\n" and all_gone(it) and it.termed("job") and it.termed("left")


def test_drop_kills_the_job_and_gives_what_it_started_a_sigterm_first(supervised):
    """JOB-13: the run's job without its exit hooks, whatever its grace."""
    it = supervised(0)
    it.ask("drop")
    assert it.said() == "exit -9\n" and all_gone(it) and not it.termed("job") and it.termed("left")


def test_a_job_without_grace_that_ends_leaves_nothing_and_what_it_left_is_not_asked(supervised):
    it = supervised(0, "ends")
    assert it.said() == "exit 5\n" and all_gone(it) and not it.termed("left")


def test_what_is_deaf_to_sigterm_is_killed_once_the_grace_is_over(supervised):
    began = time.monotonic()
    it = supervised(1.0, "ends", "left-deaf")
    assert it.said() == "exit 5\n" and all_gone(it) and it.termed("left") and time.monotonic() - began >= 1


def test_a_supervisor_whose_executor_went_waits_out_the_grace_without_spinning(monkeypatch):
    """Regression: each look answered at once that the executor is gone, a processor kept busy for the whole grace."""
    ours, theirs = socket.socketpair()
    reads, wake = os.pipe()
    monkeypatch.setattr(executor, "WOKEN", reads)
    it = executor.Supervisor(theirs, 5.0)
    ours.close()
    assert it.asked(20.0) == "gone"
    began = time.monotonic()
    assert it.asked(0.2) == "" and time.monotonic() - began >= 0.2
    theirs.close(), os.close(reads), os.close(wake)


@pytest.mark.parametrize("grace, asked", [(0, False), (20.0, True)])
def test_an_executor_that_goes_takes_the_job_along(supervised, grace, asked):
    """JOB-11: its connection's end; a run's job's leavings (the job among them) have their grace, any other's are killed."""
    it = supervised(grace)
    it.control.shutdown(socket.SHUT_WR)
    it.said()
    assert all_gone(it) and it.termed("left") is asked and it.termed("job") is asked


def test_a_supervisor_that_is_killed_takes_the_job_along(supervised):
    """The job dies with its supervisor (PR_SET_PDEATHSIG)."""
    it = supervised(0)
    it.proc.kill()
    assert gone(it.pid("job"))
