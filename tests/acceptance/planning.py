"""A run's plan worked out by the user's executor (USR-02, USR-04; ARCHITECTURE.md, A run's plan, Jobs and their executors), for the tests that start a run as a driver does: a session of the sandbox
service, which asks the user's executor for the job `plan`.

    runs_as(argv, root)    from now on what a chat session runs in the place of a run: `argv`, before the run's arguments. The run's program is the host image's (STK-07), here
                           that of the checkout `root` which the test's sandbox service runs from (by default the one services.py made for it, Block.tree): its file there is
                           replaced, whoever says which command a session runs; without `--chat` it is the run itself still
    Planner(home, …)       the stack's executor for the sandbox service alone (or for the one `name` names), a thread of the test's: it starts each job as the real one does (views.py job KIND), and connects
                           again whenever the service is back (JOB-05). For a HOME in which another stand-in is the polling service's executor (polling.py's Stand): a
                           real one would connect there too, and be the second (JOB-10)
    Asked(home, argv, …)   a driver of the test's own, a process `argv` that asks for a run, while the test itself is the user's executor of the sandbox service:
      .planning()          the job `plan` it is sent for it: its `start`; the test fails at once where the driver ended without one
      .work(job, …)        that job worked out, as the real executor would start it: (its exit status, what it printed, its complaint)
      .tell(job, …)        what came of it, or whatever else the test says, told to the service as the job's end
      .over()              the driver's end: (its exit status, what it said)
    plan_in(printed)       the plan in what such a job printed: the object of ARCHITECTURE.md's table, wherever in it that is
    Opened(folder)         what the Python programs started with its `.env` open or list: `.below(place, …)`
    texts(value)           every text in a JSON value, its keys too: what is looked for in a message whose own form no document gives

What the driver calls the parts of its `start`, and the service those of the job's input and answer, no document says: nothing here goes by a name of theirs."""
from __future__ import annotations

import base64
import contextlib
import json
import os
import subprocess
import threading
import time
from pathlib import Path

from support.harness import REPO

from acceptance import services
from acceptance.services import SANDBOX, Carried, Executor, job_command

PLAN = {"run", "files", "paths", "user", "follow"}  # ARCHITECTURE.md, A run's plan: its fields
PROGRAM = "src/interfaces/driver/host/__main__.py"  # a run as a process of its own
RUNS_AS = """#!/usr/bin/env python3
import os, sys
argv = %(argv)r if "--chat" in sys.argv else [sys.executable, %(itself)r]
os.execvp(argv[0], [*argv, *sys.argv[1:]])
"""


def runs_as(argv: list, root: Path | None = None) -> None:
    file = (services.BLOCKS[-1].tree() if root is None else Path(root)) / PROGRAM
    assert not file.resolve().is_relative_to(REPO.resolve()), "never this checkout's own program"
    itself, argv = file.with_name("run_itself.py"), [str(word) for word in argv]
    if not itself.exists():
        itself.write_text(file.read_text())
    new = file.with_name(".run.new")  # replaced whole: a session may be starting it just now
    new.write_text(RUNS_AS % {"argv": argv, "itself": str(itself)})
    new.chmod(0o755)
    os.replace(new, file)


class Planner(threading.Thread):
    def __init__(self, home, env: dict | None = None, root: Path = REPO, name: str = SANDBOX[1]):
        super().__init__(daemon=True)
        self.home, self.env, self.root, self.name_ = home, dict(os.environ if env is None else env), root, name
        self.over, self.jobs = threading.Event(), {}
        self.start()

    def run(self) -> None:
        while not self.over.is_set():
            try:
                executor = Executor(self.home, self.name_, plays_files=False)
            except (OSError, AssertionError):  # the service is away
                self.over.wait(0.2)
                continue
            with_first = isinstance(executor.first, dict) and "ok" in executor.first
            while with_first and not self.over.is_set() and not executor.ended.is_set():
                self.take(executor, executor.said(0.2))
            for job in self.jobs.values():
                job.end()
            self.jobs = {}
            executor.close()
            self.over.wait(0.2)

    def take(self, executor: Executor, said) -> None:
        if not isinstance(said, dict):
            return
        if "start" in said:
            job = said["start"]
            self.jobs[job["id"]] = carried = Carried(executor, job, self.env, self.root)
            if job["kind"] not in (*services.WATCHES, "settings"):  # workers, which read on (USR-19)
                fed(carried.proc, job.get("input"))
        elif "say" in said and said["say"]["id"] in self.jobs:
            try:
                self.jobs[said["say"]["id"]].say(said["say"]["line"])
            except OSError:  # it ended
                pass
        elif said.get("end") in self.jobs:
            self.jobs.pop(said["end"]).end()

    def stop(self) -> None:
        self.over.set()
        self.join(20)


def fed(proc, input: str | None) -> None:
    """A job's input, and its end."""
    try:
        proc.stdin.write((input or "").encode())
        proc.stdin.close()
    except OSError:  # it ended without reading it
        pass


def the_only_one(home, within: float = 30) -> Executor:
    """The test's own executor connected to the sandbox service: the service has to notice first that the one before it has gone (JOB-10)."""
    end = time.monotonic() + within
    while True:
        executor = Executor(home, SANDBOX[1])
        if (executor.first or {}).get("error", {}).get("kind") != "conflict" or time.monotonic() > end:
            return executor.ok()
        executor.close()
        time.sleep(0.05)


class Asked:
    def __init__(self, home, argv: list, env: dict, cwd, jobs_env: dict | None = None, root: Path = REPO):
        self.home, self.jobs_env, self.root = home, {"HOME": str(home), "PATH": os.environ["PATH"], **(jobs_env or {})}, root
        self.executor = the_only_one(home)
        self.driver = subprocess.Popen([str(a) for a in argv], env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def planning(self, within: float = 60) -> dict:
        end = time.monotonic() + within
        while time.monotonic() < end:
            gone = self.driver.poll() is not None  # looked at first: a job sent before it went is there by now
            said = self.executor.said(0.2)
            if isinstance(said, dict) and "start" in said:
                assert said["start"].get("kind") == "plan", f"USR-02, USR-04: the user's executor is asked for {said['start'].get('kind')!r}, not for the run's plan"
                return said["start"]
            assert not gone, f"USR-02: the driver ended, exit status {self.driver.returncode}, and the user's executor was not asked for the run's plan:\n{self.over()[1][-1500:]}"
        raise AssertionError(f"USR-02: the user's executor was not asked for the run's plan within {within:g} s")

    def work(self, job: dict, **env) -> tuple[int, str, str]:
        done = subprocess.run([*job_command(self.root), job["kind"], *job["args"]], input=job.get("input") or "", env={**self.jobs_env, **env}, cwd="/",
                              capture_output=True, text=True, timeout=120, check=False)
        return done.returncode, done.stdout, done.stderr

    def tell(self, job: dict, status: int, out: str = "", err: str = "") -> None:
        for which, text in (("out", out), ("err", err)):
            data = text.encode()
            for at in range(0, len(data), 1 << 19):  # a request is at most 1 MiB (SVC-22)
                self.executor.tell(job, **{which: base64.b64encode(data[at:at + (1 << 19)]).decode()})
        self.executor.tell(job, exit=status, last=True)

    @contextlib.contextmanager
    def beside(self, does):
        """`does()` in a thread of its own meanwhile; what it came to is the answer of what this gives, once over."""
        came: list = []
        doing = threading.Thread(target=lambda: came.append(does()), daemon=True)
        doing.start()
        yield lambda: came[0]
        doing.join(60)
        assert came, "it is not answered within 60 s"

    def over(self, within: float = 60) -> tuple[int, str]:
        out, _ = self.driver.communicate(timeout=within)
        return self.driver.returncode, out

    def close(self) -> None:
        if self.driver.poll() is None:
            self.driver.kill()
        self.driver.communicate()
        self.executor.close()

    def __enter__(self) -> "Asked":
        return self

    def __exit__(self, *_) -> None:
        self.close()


def plan_in(printed: str) -> dict:
    looking = [json.loads(printed)]
    while looking:
        one = looking.pop()
        if isinstance(one, dict) and PLAN <= set(one):
            return one
        looking += one.values() if isinstance(one, dict) else one if isinstance(one, list) else []
    raise AssertionError(f"USR-02: the job `plan` printed no plan, an object with {sorted(PLAN)}: {printed[:1500]}")


def texts(value) -> list[str]:
    if isinstance(value, dict):
        return [text for key, one in value.items() for text in (key, *texts(one))]
    return [value] if isinstance(value, str) else [text for one in value for text in texts(one)] if isinstance(value, list) else []


# --- what a Python program opens ------------------------------------------------------------------------------------------------------

WATCH = '''
import os, sys
def _heard(event, args, log=os.environ.get("OPENED_LOG"), fd=[None]):
    if event in ("open", "os.listdir", "os.scandir", "os.remove", "os.rename", "os.mkdir", "os.chmod") and args and isinstance(args[0], (str, bytes)) and log:
        where = os.path.abspath(os.fsdecode(args[0]))
        if where == log:
            return
        if fd[0] is None:
            fd[0] = -1
            fd[0] = os.open(log, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        if fd[0] >= 0:
            os.write(fd[0], (where.replace(chr(10), " ") + chr(10)).encode(errors="replace"))
sys.addaudithook(_heard)
'''


class Opened:
    """What the Python programs started with the variables `.env` open, list, make, rename or remove from then on, whether it is there or not (a look at whether there is such a file is not heard): `.below(*places)`
    each path of these places' among them. A job, which the executor starts apart from every variable (`python -I`), is not among them."""

    def __init__(self, folder: Path):
        folder.mkdir()
        (folder / "sitecustomize.py").write_text(WATCH)
        self.log = folder / "opened"
        self.env = {"PYTHONPATH": str(folder), "OPENED_LOG": str(self.log)}

    def heard(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []

    def below(self, *places) -> list[str]:
        assert self.heard(), "the check itself: nothing at all was heard"
        places = {os.path.abspath(p) for p in places} | {os.path.realpath(p) for p in places}
        return sorted({one for one in self.heard() if any(one == p or one.startswith(f"{p}/") for p in places)})


def of_the_agents(home: Path) -> list[Path]:
    """The places in HOME `home` of the user's own files that this checkout's agents declare (`userFiles` in their manifests)."""
    found = [f["default"] for file in (REPO / "agents").glob("*/agent.json") for f in json.loads(file.read_text()).get("userFiles", [])]
    assert found, "the check itself: no agent of this checkout declares a file of the user's"
    return [Path(one.replace("~", str(home), 1)) for one in found]
