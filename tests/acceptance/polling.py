"""A polling service over a world of the test's own (tests/support/poll.py's World: what each catalog, source and action
answers, whose job command stands in for the driver interface's): the service's daemon as its container starts it
(acceptance/services.py), and beside it a job executor of the test's own (JOB-01, JOB-05) that starts each job it is sent
with the world's job command in place of the driver interface's, but for the worker that follows what is saved (USR-04, USR-05), which is the real one.

    served = Served(tmp, monkeypatch, env)    `.world`, in `env`'s HOME (a driver's, whose views.connect() reaches it);
                                              `.client()` a client of it, `.stop()`, `.start()`"""
from __future__ import annotations

import base64
import os
import subprocess
import threading
from pathlib import Path

from support.poll import World

from acceptance.planning import asks_as
from acceptance.services import EXECUTOR, POLL, WATCHES, Daemon, Executor, has_executor, job_command, prepare


class Stand(threading.Thread):
    """The executor: takes the polling service's jobs and starts each as `command KIND ARG…`, for as long as the service
    runs; what it was started with goes on in its environment `env`."""

    def __init__(self, home, command: list[str], env: dict):
        super().__init__(daemon=True)
        self.home, self.command, self.env, self.procs, self.over = home, list(command), dict(env), {}, threading.Event()
        self.telling = threading.Lock()  # one `job` request at a time
        self.executor = Executor(home, POLL[1], plays_files=False).ok()
        self.start()

    def run(self) -> None:
        while not self.over.is_set() and not self.executor.ended.is_set():
            said = self.executor.said(0.2)
            if not isinstance(said, dict):
                continue
            if "start" in said:
                self.begin(said["start"])
            elif "say" in said and (proc := self.procs.get(said["say"]["id"])):  # one read: relay() takes out a job that is over
                try:
                    proc.stdin.write(said["say"]["line"].encode() + b"\n")
                    proc.stdin.flush()
                except OSError:
                    pass
            elif proc := self.procs.get(said.get("end")):
                proc.kill()
        for proc in list(self.procs.values()):
            proc.kill()

    def begin(self, job: dict) -> None:
        env = {**self.env, **asks_as(self.home, job)}
        command = job_command() if job["kind"] in WATCHES else self.command
        proc = subprocess.Popen([*command, job["kind"], *job["args"]], env=env, cwd="/", stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        self.procs[job["id"]] = proc
        if job["kind"] not in ("worker", *WATCHES):
            proc.stdin.close()
        threading.Thread(target=self.relay, args=(job["id"], proc), daemon=True).start()

    def relay(self, job: str, proc) -> None:
        def copy(stream, which):
            while data := os.read(stream.fileno(), 1 << 16):
                self.tell(job, **{which: base64.b64encode(data).decode()})
        err = threading.Thread(target=copy, args=(proc.stderr, "err"), daemon=True)
        err.start()
        copy(proc.stdout, "out")
        status = proc.wait()
        err.join(1)
        self.tell(job, exit=status, last=True)
        self.procs.pop(job, None)

    def tell(self, job: str, **what) -> None:
        with self.telling:
            try:
                self.executor.tell(job, **what)
            except (OSError, ValueError):
                pass

    def close(self) -> None:
        self.over.set()
        self.join(5)
        self.executor.close()


class Served:
    def __init__(self, tmp, monkeypatch, env: dict):
        from interfaces.driver.host import config, views
        self.world, self.env = World.made(Path(tmp), monkeypatch), {**os.environ, **env}
        self.world.projects, self.world.keep_files = config.projects_dir(env), True
        self.world.data["paths"] = views.identity(env)
        self.world.save()
        self.home = Path(env["HOME"])
        prepare(self.home, self.env)
        self.daemon = Daemon(self.home, self.env, name=POLL[1], folder=POLL[0])
        self.stand = None
        self.start()

    def start(self) -> None:
        assert has_executor(), f"JOB-01, POLL-31: no job executor ({EXECUTOR}): the polling service has none to run its jobs"
        self.daemon.start()
        self.stand = Stand(self.home, self.world.job, {**os.environ, **self.env})

    def client(self):
        from interfaces.driver.host import views
        return views.connect(env=self.env)

    def stop(self) -> None:
        """The service leaves (as one stopped, or killed, would); none answers until start()."""
        if self.stand is not None:
            self.stand.close()
            self.stand = None
        self.daemon.stop()
