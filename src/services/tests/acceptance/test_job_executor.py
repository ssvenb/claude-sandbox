"""Acceptance tests of the job executor (REQUIREMENTS.md › Services › Jobs: JOB-01, JOB-04, JOB-05, JOB-08 to JOB-11, JOB-13 and SVC-42
to SVC-45, SVC-85 as the executor has them; SECURITY.md: SVC-43, SEC-98, SEC-100): the program the user's executor's unit runs
(acceptance/services.py's executor_command), a process of its own in a checkout of the test's own with a plugin `worker`
whose code does what each job's argument says, connected to a polling service of the test's (Service, below), which hands it
jobs as the service interface has them (services.py's docstring) and keeps what it sends back.

What a job leaves behind is told by a file each process of it writes its ID to; a process that leaves its parent, its
process group and its session is a double fork with a session of its own, its descriptors closed (ESCAPE)."""
import base64
import contextlib
import json
import os
import queue
import signal
import threading
import time
from pathlib import Path

import pytest

from acceptance.checkout import checkout
from acceptance.services import (ADDRESSES, ENVIRONMENT, EXECUTOR, SANDBOX, TOKENS, Daemon, RunsExecutor, StandIn, UsersExecutor,
                                 alive, has_executor, token, until)

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

PROJECT, RUN = "project", "0a1b2c-1a2b3c4d"
OPS = {"jobs": {"args": {"running": {"type": "array", "required": False}}, "stream": True, "callers": ["executor"]},
       "job": {"args": {"id": {"type": "string", "required": True}, "out": {"type": "string", "required": False},
                        "err": {"type": "string", "required": False}, "exit": {"type": "integer", "required": False},
                        "error": {"type": "object", "required": False}, "last": {"type": "boolean", "required": False}},
               "stream": False, "callers": ["executor"]}}


class Service(StandIn):
    """A service with jobs for an executor: `.send(event)` to the one connected, `.start(kind, *args, …)` a job, its id;
    `.over(id)` waits for its end: {"out", "err", "exit" | "error"}; `.connected(n)` whether `jobs` was asked n times.
    `.refusing`: the kind `jobs` is refused with (`.reason` why), or "hang up"; `.taken` each `jobs` that was not. Any other op
    of `ops` is left unanswered while the service is there."""

    def __init__(self, home, name="poll", ops=None, **how):
        super().__init__(home, name, ops or OPS, answer=self.answered, **how)
        self.reason, self.taken, self.gone = "another executor is connected", [], threading.Event()
        self.events: queue.Queue = queue.Queue()
        self.told: dict = {}
        self.refusing: str | None = None
        self.changed = threading.Condition()

    def answered(self, request):
        if request["op"] == "jobs":
            if self.refusing:
                return None if self.refusing == "hang up" else {"error": {"kind": self.refusing, "message": self.reason}}
            self.taken.append(request)
            return self.stream()
        if request["op"] != "job":
            self.gone.wait()
            return None
        said = request["args"]
        with self.changed:
            job = self.told.setdefault(said["id"], {"out": b"", "err": b"", "last": False, "parts": []})
            for which in ("out", "err"):
                job[which] += base64.b64decode(said.get(which) or "")
            job["parts"].append(len(json.dumps(request)))
            job.update({k: said[k] for k in ("exit", "error") if said.get(k) is not None}, last=job["last"] or bool(said.get("last")))
            self.changed.notify_all()
        return {"ok": None}

    def __exit__(self, *a) -> None:
        self.gone.set()
        super().__exit__(*a)

    def stream(self):
        mine = self.events = queue.Queue()
        yield {"ok": {}}
        while (event := mine.get()) is not None:
            yield {"event": event}

    def connected(self, times: int = 1, within: float = 30) -> bool:
        return bool(until(lambda: len(self.asked("jobs")) >= times, within, 0.05))

    def send(self, event: dict) -> None:
        self.events.put(event)

    def start(self, kind: str, *args, tokens=None, **more) -> str:
        job = f"job-{len(self.told)}-{time.monotonic_ns()}"
        self.send({"start": {"id": job, "kind": kind, "args": list(args), "tokens": tokens or {}, **more}})
        return job

    def over(self, job: str, within: float = 60) -> dict:
        with self.changed:
            assert self.changed.wait_for(lambda: self.told.get(job, {}).get("last"), within), \
                f"JOB-05: the job's end was not told within {within:g} s: {self.told.get(job)}"
            return dict(self.told[job])

    def said(self, job: str, words: bytes, within: float = 30) -> bool:
        with self.changed:
            return self.changed.wait_for(lambda: words in self.told.get(job, {}).get("out", b""), within)


ESCAPE = '''
import json, os, signal, subprocess, sys, time

ESCAPED = """
import os, signal, sys, time
if os.fork():
    os._exit(0)
os.setsid()
if os.fork():
    os._exit(0)
os.closerange(0, 64)
signal.signal(signal.SIGTERM, signal.SIG_IGN)
signal.signal(signal.SIGHUP, signal.SIG_IGN)
fd = os.open(sys.argv[1], os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
os.write(fd, (str(os.getpid()) + "\\\\n").encode())
time.sleep(600)
"""

def note(name):
    with open(os.path.join({marks!r}, name), "a") as f:
        f.write(str(os.getpid()) + "\\n")

def escape(name):
    """A process that has left its parent, its process group and its session, and ignores SIGTERM and SIGHUP."""
    subprocess.run([sys.executable, "-c", ESCAPED, os.path.join({marks!r}, name)], check=True)
    while not os.path.exists(os.path.join({marks!r}, name)):
        time.sleep(0.02)
'''
PLUGIN = ESCAPE + '''
def act(view, arg):
    what = json.loads(arg)
    note("job")
    subprocess.Popen(["sleep", "600"])
    if what.get("escape"):
        escape("escaped")
    if what.get("say"):
        with open("/proc/self/cmdline") as f:
            argv = f.read()
        return {{"env": dict(os.environ), "argv": argv, "sid": os.getsid(0), "pid": os.getpid()}}
    if what.get("flood"):
        if what["to"] == "output":  # its answer, which the job prints
            return {{"big": "x" * (what["flood"] << 20)}}
        for _ in range(what["flood"]):
            os.write(2, b"x" * (1 << 20))
    if what.get("sleep"):
        time.sleep(what["sleep"])
    return {{"done": True}}

def source(view):
    note("worker")
    if not os.path.exists(os.path.join({marks!r}, "escaped")):
        escape("escaped")
    return {{"notes": ["called"]}}

def register(api):
    api.action("act", act)
    api.source("s", 3600, source)
'''


@pytest.fixture
def marks(tmp_path):
    (tmp_path / "marks").mkdir()
    return tmp_path / "marks"


@pytest.fixture
def tree(tmp_path, marks, home):
    """The checkout, and HOME's settings: project `project` with the plugin `worker` enabled."""
    copy = checkout(tmp_path / "checkout")
    copy.plugin("worker", {"priority": 50, "scope": "project"}, PLUGIN.format(marks=str(marks)))
    settings = home / ".config/claude-sandbox"
    (settings / "projects").mkdir(parents=True)
    (settings / "groups").mkdir()
    (settings / "settings.json").write_text(json.dumps({"groups": ["test"]}))
    (settings / "groups/test.json").write_text("{}")
    (settings / "projects/project.json").write_text(json.dumps({"group": "test", "plugins": {"worker": {"enabled": True}}}))
    (settings / "auth.json").write_text("{}")
    (settings / "auth.json").chmod(0o600)
    assert has_executor(copy.root), f"JOB-01, JOB-03: there is no job executor ({EXECUTOR})"
    return copy


@pytest.fixture
def poll(home):
    with Service(home) as service:
        yield service


@pytest.fixture
def executor(home, tree, poll, marks):
    """The user's executor, connected to the polling service."""
    ex = UsersExecutor(home, {"PATH": os.environ["PATH"], "HOME": str(home), "INHERITED": "the executor's own"}, root=tree.root)
    ex.start()
    assert poll.connected(), f"JOB-05: the executor did not connect:\n{ex.said()}"
    yield ex
    ex.stop()
    reap(marks)


def reap(marks) -> None:
    for file in marks.iterdir():
        for pid in pids(file):
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)


def pids(file: Path) -> list[int]:
    return [int(line) for line in file.read_text().split()] if file.exists() else []


def act(poll, timeout=60, tokens=None, **what) -> str:
    """A job of the plugin's action, doing `what`."""
    return poll.start("action", PROJECT, "worker", "act", json.dumps(what), timeout=timeout,
                      tokens=tokens or {"plugin:worker": token(poll.home, "plugin:worker")})


def all_gone(*files, within: float = 20) -> bool:
    """Whether every process whose ID is in `files` has ended, at least one having been noted in each."""
    found = [pids(f) for f in files]
    assert all(found), f"the job's processes were never started: {dict(zip(files, found))}"
    return bool(until(lambda: not [p for ps in found for p in ps if alive(p)], within, 0.05))


# --- JOB-05, JOB-04, SVC-44, SVC-45 --------------------------------------------------------------------------------

def test_JOB_05_JOB_01_a_job_runs_in_a_process_and_a_session_of_its_own_and_its_answer_comes_back(executor, poll):
    """JOB-05: the executor takes the job on its connection and sends back what it printed and its exit status; JOB-01: the
    job is a process of its own, in a session of its own, under the executor; JOB-04, SVC-44: with the executor's own
    environment, which is the environment file's over what it inherited; SVC-45, SVC-32: the token it was sent is in the
    job's environment, not on its command line, and no other token, the executor's own among them, is."""
    said = poll.over(act(poll, say=True))
    assert said.get("exit") == 0, said
    answer = json.loads(said["out"])["ok"]
    assert answer["pid"] != executor.proc.pid and answer["sid"] not in (os.getsid(0), os.getsid(executor.proc.pid)), answer["sid"]
    env = answer["env"]
    mine = token(poll.home, "plugin:worker")
    assert env.get("SANDBOX_SERVICE_TOKEN") == mine, f"SVC-45: {env.get('SANDBOX_SERVICE_TOKEN')}"
    assert env.get("INHERITED") == "the executor's own" and env.get("HOME") == str(poll.home), "SVC-44"
    held = json.dumps(env) + answer["argv"]
    for identity in ("driver", "executor"):
        assert token(poll.home, identity).rpartition(".")[2] not in held, f"the job holds the token of {identity}"
    assert mine.rpartition(".")[2] not in answer["argv"], "SVC-32: the token is on the job's command line"


def test_JOB_05_the_executor_listens_nowhere_and_shows_its_service_its_own_token(executor, poll):
    """JOB-05: it listens on no address and no socket; it connects as `executor`, with its own token (SEC-99)."""
    from support.harness import load
    listening = load("src/services/tests/acceptance/test_addresses.py").listening
    poll.over(act(poll))
    tcp, unix = listening(executor.proc.pid)
    assert not tcp and not unix, f"JOB-05: it listens on {tcp or unix}"
    assert {r["token"] for r in poll.heard if r["op"] in ("jobs", "job")} == {token(poll.home, "executor")}


def test_JOB_05_JOB_08_it_connects_again_when_the_service_is_back_and_ends_what_it_ran_for_it(executor, poll, marks, home):
    """JOB-08: the service gone (its connection ended, nothing at its address): the jobs the executor ran for it are killed,
    with a process that left its parent, its group and its session; JOB-05: it tries again at least every second: connected
    within a few seconds of the service's return, it says of no job that it still runs, and takes the next."""
    act(poll, sleep=600, escape=True)
    assert until(lambda: pids(marks / "job") and pids(marks / "escaped"), 60), "the job never got going"
    poll.__exit__()
    assert all_gone(marks / "job", marks / "escaped"), "JOB-08: the job, or a process it started, outlives its service"
    time.sleep(3)
    assert executor.answers(), f"JOB-05: the executor ended with the service:\n{executor.said()}"
    with Service(home) as back:
        began = time.monotonic()
        assert back.connected(within=20), "JOB-05: it does not connect again"
        assert time.monotonic() - began < 10, f"JOB-05: connected only after {time.monotonic() - began:.1f} s"
        assert not back.asked("jobs")[0]["args"].get("running"), f"JOB-08: {back.asked('jobs')[0]}"
        assert back.over(act(back)).get("exit") == 0


def test_JOB_10_refused_as_a_second_executor_it_takes_no_job_and_tries_again(home, tree, poll, marks):
    """JOB-10: the service refuses it, `conflict`: the executor goes on trying, and once it is taken it runs the jobs sent."""
    poll.refusing = "conflict"
    ex = UsersExecutor(home, {"PATH": os.environ["PATH"], "HOME": str(home)}, root=tree.root).start()
    try:
        assert poll.connected(3), f"JOB-05: it does not try again:\n{ex.said()}"
        poll.refusing = None
        before = len(poll.asked("jobs"))
        assert poll.connected(before + 1)
        assert poll.over(act(poll)).get("exit") == 0
    finally:
        ex.stop()


def test_SVC_85_the_connection_of_its_answers_is_opened_with_the_first_of_them(executor, poll):
    """SVC-85, JOB-05: connected and sent no job, the executor holds the one connection it asked for its jobs on, none on which
    it has only said hello (SEC-102); each it opens for its `job` requests brings the first of them at once."""
    time.sleep(2)  # one opened beside the first, with nothing to say yet, would be there by now
    assert [r["op"] for r in poll.heard] == ["hello", "jobs"], f"SVC-85: {[r['op'] for r in poll.heard]}"
    for _ in range(2):
        assert poll.over(act(poll)).get("exit") == 0
    said = [r["op"] for r in poll.heard]
    asked = [op for before, op in zip(said, said[1:]) if before == "hello"]
    assert said[-1] == "job" and set(asked) <= {"jobs", "job"}, f"SVC-85: a connection that said hello and asked nothing: {said}"


# --- JOB-09 ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind, args", [("no-such-kind", []), ("../../bin/sh", ["-c", "true"]), ("catalog", []), ("action", ["p"]), ("paths", ["--help"])],
                         ids=["unknown", "a-path", "too-few", "too-few-of-an-action", "too-many"])
def test_JOB_09_a_kind_there_is_not_or_arguments_it_does_not_take_start_nothing(executor, poll, kind, args):
    """JOB-09: answered `bad_request`, naming the kind; no exit status, for nothing was started; the next job is run."""
    said = poll.over(poll.start(kind, *args, timeout=30))
    assert (said.get("error") or {}).get("kind") == "bad_request" and kind in said["error"].get("message", ""), f"JOB-09: {said}"
    assert "exit" not in said and not said["out"], f"JOB-09: something was started: {said}"
    after = poll.over(poll.start("paths", timeout=30))
    assert after.get("exit") == 0 and "ok" in json.loads(after["out"]), after


# --- SVC-42, JOB-11, SVC-43: ended with everything it started ----------------------------------------------------------

def test_SVC_42_a_job_past_its_timeout_is_killed_with_a_process_that_left_its_parent_group_and_session(executor, poll, marks):
    """SVC-42: a job held to 3 s that has started a child, and a process that double-forked into a session of its own, let
    go of every descriptor and ignores SIGTERM, runs on: the service is told `timeout`, and not one of the three lives on."""
    began = time.monotonic()
    said = poll.over(act(poll, timeout=3, sleep=600, escape=True))
    took = time.monotonic() - began
    assert (said.get("error") or {}).get("kind") == "timeout", f"SVC-42: {said}"
    assert 3 <= took < 40, f"SVC-42: ended after {took:.1f} s"
    assert all_gone(marks / "job", marks / "escaped"), "SVC-42: a process the job started outlives its timeout"


def test_SVC_42_POLL_36_a_job_that_ended_by_itself_leaves_no_process_either(executor, poll, marks):
    """SVC-42, POLL-36: a job that answered and exited, having started such a process: its answer is told, and once it has
    ended nothing of it lives on."""
    said = poll.over(act(poll, escape=True))
    assert said.get("exit") == 0 and json.loads(said["out"]) == {"ok": {"done": True}}, said
    assert all_gone(marks / "job", marks / "escaped"), "SVC-42: a process the job started outlives it"


def test_POLL_36_what_another_job_that_still_runs_has_started_is_left_alone(executor, poll, marks):
    """POLL-36: a job runs on, with a process that left its session; two others run and end meanwhile, one after the other: the
    executor looks for what each left among the descendants of its own supervisor alone, and the first job's all live."""
    act(poll, sleep=600, escape=True)
    assert until(lambda: pids(marks / "job") and pids(marks / "escaped"), 60), "the job never got going"
    first = pids(marks / "job") + pids(marks / "escaped")
    for _ in range(2):
        assert poll.over(act(poll)).get("exit") == 0
    assert all(alive(p) for p in first), "POLL-36: a job's end took a process of another job with it"


@pytest.mark.parametrize("to", ["output", "standard error"])
def test_SVC_43_a_job_writing_more_than_64_MiB_is_killed_with_what_it_started(executor, poll, marks, to):
    """SVC-43 (SECURITY.md): 70 MiB on its standard output or error: the service is told `too_large`, and the job and the
    process that left it are gone; no part of what it wrote is a request longer than the wire's 1 MiB (SVC-22)."""
    said = poll.over(act(poll, timeout=120, flood=70, to=to, sleep=600, escape=True), 110)
    assert (said.get("error") or {}).get("kind") == "too_large", f"SVC-43: {({k: v for k, v in said.items() if k in ('exit', 'error')})}"
    assert all_gone(marks / "job", marks / "escaped"), "SVC-43: a process the job started outlives it"
    assert max(said["parts"]) <= 1024 * 1024, f"SVC-22: a part of {max(said['parts'])} bytes"


def test_POLL_10_a_worker_takes_lines_and_is_killed_with_what_its_calls_started_once_it_is_no_longer_wanted(executor, poll, marks):
    """POLL-10, POLL-36, SVC-42: a source's job worker is sent a line for each call (`say`) and answers each on its output;
    the process a call left stays while the worker lasts; the service no longer wanting it (`end`), both are gone."""
    job = poll.start("worker", PROJECT, "worker", "s", tokens={"plugin:worker": token(poll.home, "plugin:worker")})
    assert poll.said(job, b'"ready"'), f"POLL-10: the worker never got ready: {poll.told.get(job)}"
    for n in (1, 2):
        poll.send({"say": {"id": job, "line": json.dumps({"seconds": 30})}})
        assert until(lambda: poll.told[job]["out"].count(b"\n") >= 1 + n, 30, 0.05), poll.told[job]
    assert len(set(pids(marks / "worker"))) == 1 and len(pids(marks / "worker")) == 2, "POLL-10: a call in another process"
    [escaped] = pids(marks / "escaped")
    assert alive(escaped), "POLL-36: a process a call left was swept after the call was answered"
    poll.send({"end": job})
    assert all_gone(marks / "worker", marks / "escaped"), "POLL-36: what the worker's call started outlives it"
    assert poll.over(job)["last"] is True


# --- a run's executor --------------------------------------------------------------------------------------------------

def test_JOB_01_SVC_44_a_runs_job_has_the_runs_environment_and_nothing_of_the_executors(home, tree, marks):
    """JOB-01, JOB-02: the same program with the token of executor@<run> in its environment is the run's executor: it shows
    the credentials service that token; SVC-44: a job sent with an environment has that alone, nothing of the executor's
    own or of another run's, its token among it."""
    code = PLUGIN.format(marks=str(marks)) + '''
    api.credential("seen", 60, lambda run: json.dumps(dict(os.environ)), timeout=30)
'''
    (tree.plugins / "worker/plugin.py").write_text(code)
    mine = token(home, f"plugin:worker@{RUN}")
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "OF_THE_RUN": "yes", "RUN_ID": "0a1b2c"}
    with Service(home, "credentials") as service:
        ex = RunsExecutor(home, RUN, {"PATH": os.environ["PATH"], "OF_THE_EXECUTOR": "no"}, root=tree.root).start()
        try:
            assert service.connected(), f"JOB-05: the run's executor did not connect:\n{ex.said()}"
            assert service.asked("jobs")[0]["token"] == token(home, f"executor@{RUN}")
            said = service.over(service.start("mint", "plugin", "worker", "seen", env=env, timeout=30, tokens={f"plugin:worker@{RUN}": mine}))
            assert said.get("exit") == 0, said
            got = json.loads(json.loads(said["out"]))
            assert {k: got.get(k) for k in env} == env and got.get("SANDBOX_SERVICE_TOKEN") == mine, got
            assert "OF_THE_EXECUTOR" not in got and token(home, f"executor@{RUN}") not in json.dumps(got), "SVC-44: the executor's own"
        finally:
            ex.stop()


# --- JOB-13 -----------------------------------------------------------------------------------------------------------

# A run's plugin that, as the run's job loads it, starts a process that leaves its session and ignores SIGTERM (`escaped`) and one
# that notes a SIGTERM and ends (`willing`, `told`): the job then waits for the service, whatever it asks it.
HOOKED = ESCAPE + '''
WILLING = """
import os, signal, sys, time
def told(*_):
    open(sys.argv[2], "w").close()
    os._exit(0)
signal.signal(signal.SIGTERM, told)
with open(sys.argv[1], "a") as f:
    f.write(str(os.getpid()) + "\\\\n")
time.sleep(600)
"""

def register(api):
    note("stage")
    escape("escaped")
    subprocess.Popen([sys.executable, "-c", WILLING, os.path.join({marks!r}, "willing"), os.path.join({marks!r}, "told")])
    api.on_exit(lambda run: note("exit"))
'''
REASON = f"the job of run {RUN} has been taken as ended"


class Runs:
    """The sandbox service, stood in for with the ops the checkout's own has, and the executor of RUN; `.stage()` the run's job."""

    def __init__(self, home, tree, marks):
        self.home, self.marks = home, marks
        tree.plugin("hooked", {"priority": 50, "scope": "project"}, HOOKED.format(marks=str(marks)))
        real = Daemon(home, name=SANDBOX[1], folder=SANDBOX[0], root=tree.root).start()
        with real.wire(None) as w:
            ops = w.call("hello")["ok"]["ops"]
        real.stop()
        self.service = Service(home, "sandbox", ops=ops)
        self.service.reason = REASON
        self.executor = RunsExecutor(home, RUN, {"PATH": os.environ["PATH"], "HOME": str(home)}, root=tree.root)

    def stage(self) -> str:
        assert self.service.connected(), f"JOB-05: the run's executor did not connect:\n{self.executor.said()}"
        env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "RUN_ID": RUN[:6], "RUN_DATE": "20261224", "AGENT": "claude",
               "ENABLED_PLUGINS": "hooked", ADDRESSES: os.environ[ADDRESSES]}
        job = self.service.start("stage", RUN, env=env, tokens={i: token(self.home, i) for i in (f"agent:claude@{RUN}", f"plugin:hooked@{RUN}")})
        files = [self.marks / name for name in ("stage", "escaped", "willing")]
        assert until(lambda: all(pids(f) for f in files), 60), f"SBX-01: the run's job never got going:\n{self.executor.said()}\n{self.service.told}"
        return job

    def tries(self, service, op: str = "jobs") -> int:
        """How often the run's executor asked `service` for its jobs, or said hello."""
        mine = f"executor@{RUN}"
        return len([r for r in service.asked(op) if (r["args"].get("identity") if op == "hello" else r["token"].rpartition(".")[0]) == mine])


@pytest.fixture
def runs(home, tree, marks):
    r = Runs(home, tree, marks)
    with r.service:
        yield r
        r.executor.stop()
    reap(marks)


def ends_itself(runs) -> None:
    """The executor has exited with status 1 and an error message naming the run and the service's reason."""
    proc = runs.executor.proc
    assert until(lambda: proc.poll() is not None, 40), f"JOB-13: refused for good, the executor runs on:\n{runs.executor.said()}"
    assert proc.returncode == 1, f"JOB-13: exit {proc.returncode}\n{runs.executor.said()}"
    assert RUN in runs.executor.said() and REASON in runs.executor.said(), f"JOB-13: not said why:\n{runs.executor.said()}"


def test_JOB_13_JOB_11_refused_by_the_sandbox_service_it_ends_the_runs_job_and_all_it_started_and_exits(runs):
    """JOB-13: the run's job runs, one process of it out of its session; the executor's connection ends, and its next `jobs`,
    which names the job, is refused: it asks no more, the job ends, its on_exit hooks not run, and every process it
    started, sent SIGTERM first (JOB-11); the executor exits with status 1, naming the run and the service's reason."""
    runs.executor.start()
    job = runs.stage()
    runs.service.refusing = "refused"
    runs.service.hang_up("jobs")
    ends_itself(runs)
    asked = runs.service.asked("jobs")
    assert len(asked) == 2, f"JOB-13: asked again after it was refused: {len(asked) - 1} times"
    assert asked[1]["args"].get("running") == [job], f"JOB-08: {asked[1]}"
    assert all_gone(*(runs.marks / name for name in ("stage", "escaped", "willing"))), "JOB-13, JOB-11: a process of the run's job lives on"
    assert (runs.marks / "told").exists(), "JOB-11: what the job started was sent no SIGTERM"
    assert not (runs.marks / "exit").exists(), "JOB-13: an on_exit hook ran"


def test_JOB_13_refused_with_no_job_yet_it_exits_too(runs):
    """JOB-13: the very first `jobs` of a run's executor refused (the service no longer keeps the run): it exits at once."""
    runs.service.refusing = "refused"
    runs.executor.start(wait=False)
    ends_itself(runs)
    assert len(runs.service.asked("jobs")) == 1, "JOB-13: asked again after it was refused"


@pytest.mark.parametrize("how", ["conflict", "failed", "hang up", "a wrong proof", "refused by the credentials service"])
def test_JOB_13_JOB_08_anything_else_leaves_the_runs_job_running_and_is_tried_again(runs, how):
    """JOB-13, JOB-08, JOB-05: the executor's connection ends, and the sandbox service answers its `jobs` with another kind,
    hangs up on it or proves itself wrongly; or the credentials service refuses it (the run is not open there): the run's
    job and what it started live on, the executor goes on trying, and is taken again, naming the job it kept."""
    runs.executor.start()
    job = runs.stage()
    service = runs.service
    kept = [p for name in ("stage", "escaped", "willing") for p in pids(runs.marks / name)]

    def lives_on():
        assert runs.executor.answers(), f"JOB-13: {how}: the executor ended:\n{runs.executor.said()}"
        assert all(alive(p) for p in kept), f"JOB-13: {how}: a process of the run's job ended"
        assert not service.told.get(job, {}).get("last"), f"JOB-13: {how}: the job's end was told"
    if how == "refused by the credentials service":
        with Service(runs.home, "credentials") as credentials:
            credentials.refusing, credentials.reason = "refused", REASON
            assert until(lambda: runs.tries(credentials) >= 3, 30), "JOB-05: the credentials service is not asked again"
            lives_on()
        assert len(service.asked("jobs")) == 1, "JOB-13: the sandbox service's connection was given up"
        return
    op = "hello" if how == "a wrong proof" else "jobs"
    if how == "a wrong proof":
        service.proof = "wrong"
    else:
        service.refusing = how
    before = runs.tries(service, op)
    service.hang_up("jobs")
    assert until(lambda: runs.tries(service, op) >= before + 3, 30), f"JOB-13: {how}: not tried again"
    lives_on()
    service.refusing, service.proof = None, "right"
    assert until(lambda: len(service.taken) == 2, 30), f"JOB-08: {how}: not connected again"
    assert service.taken[1]["args"].get("running") == [job], f"JOB-08: {service.taken[1]}"
    lives_on()


# --- SEC-98, SEC-100, JOB-04 --------------------------------------------------------------------------------------------

def test_SEC_98_an_impostor_in_a_services_place_is_sent_no_token_and_sends_no_job(home, tree):
    """SEC-98: what answers at the service's address proves nothing: the executor says hello alone and asks for no jobs."""
    with Service(home, proof="wrong") as theirs:
        ex = UsersExecutor(home, {"PATH": os.environ["PATH"], "HOME": str(home)}, root=tree.root).start()
        try:
            assert until(lambda: len(theirs.heard) >= 3, 30), f"JOB-05: it does not try again: {theirs.heard}"
            assert {r["op"] for r in theirs.heard} == {"hello"}, f"SEC-98: {theirs.heard}"
            assert token(home, "executor").rpartition(".")[2] not in json.dumps(theirs.heard)
        finally:
            ex.stop()


@pytest.mark.parametrize("how", ["missing", "a link", "open to others"])
def test_SEC_100_the_users_executor_without_a_sound_token_says_which_file_and_connects_to_nothing(home, tree, poll, how):
    """SEC-100: executor.token missing, a link, or open to others: an error naming the file and ./install.sh, and no
    connection."""
    file = home / TOKENS["executor"]
    if how == "open to others":
        file.chmod(0o644)
    else:
        file.rename(home / "real.token")
        if how == "a link":
            file.symlink_to(home / "real.token")
    ex = UsersExecutor(home, {"PATH": os.environ["PATH"], "HOME": str(home)}, root=tree.root)
    ex.start(wait=False)
    try:
        assert until(lambda: str(file) in ex.said() and "./install.sh" in ex.said(), 30), f"SEC-100:\n{ex.said()}"
        assert poll.heard == [], f"SEC-100: it connected: {poll.heard}"
    finally:
        ex.stop()


def test_JOB_04_the_environment_files_settings_are_the_jobs(home, tree, poll):
    """JOB-04, POLL-21: SANDBOX_SETTINGS_DIR inherited but not in the environment file is unset; the file's PATH is the
    job's: the settings directory `paths` answers is HOME's default."""
    file = home / ENVIRONMENT
    file.write_text(f"PATH={home}/of-the-file:{os.environ['PATH']}\n{ADDRESSES}={os.environ[ADDRESSES]}\n")
    ex = UsersExecutor(home, {"PATH": "/nowhere:" + os.environ["PATH"], "HOME": str(home), "SANDBOX_SETTINGS_DIR": str(home / "inherited")},
                       root=tree.root).start()
    try:
        assert poll.connected(), ex.said()
        said = poll.over(poll.start("paths", timeout=30))
        assert json.loads(said["out"])["ok"]["settings_dir"] == str((home / ".config/claude-sandbox").resolve()), said
        env = json.loads(poll.over(act(poll, say=True))["out"])["ok"]["env"]
        assert f"{home}/of-the-file" in env["PATH"] and "/nowhere" not in env["PATH"], f"JOB-04: {env['PATH']}"
    finally:
        ex.stop()
