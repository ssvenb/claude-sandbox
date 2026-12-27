"""Layer 3, the sandbox service, host side: the user's settings as a driver reads and saves them (USR-19, SEC-126), through the worker `settings` of the
user's executor (the driver interface's settings_job.py). The service passes on what it was asked and what the worker answers, and opens no file.

    settings = Settings(jobs)
    settings.ask(what)      the worker's answer to `what`; Error with its kind and message where it refused, `failed` where no executor is there
                            (JOB-06) or it went meanwhile (JOB-07)

One worker does all that is asked, started at the first need and again once it has ended. Each request has an id of its own, by which its answer is
known: whoever asks waits for no other's, and is never given one."""
from __future__ import annotations

import itertools
import json
import queue
import threading

from services.interface.server.jobs import CONNECT, Jobs, Talking
from services.interface.wire import Error

ANSWER = 30.0  # seconds the worker has for an answer


class Settings:
    def __init__(self, jobs: Jobs):
        self.jobs = jobs
        self.lock = threading.Lock()  # over which worker there is, and who waits for it
        self.worker: Talking | None = None
        self.waiting: dict[str, queue.Queue] = {}  # by id: where the answer goes
        self.ids = itertools.count(1)

    def ask(self, what: dict):
        answer: queue.Queue = queue.Queue()
        with self.lock:
            if self.worker is None or not self.worker.alive:
                self.worker, self.waiting = Talking(self.jobs, "settings", [], None), {}
                threading.Thread(target=self._read, args=(self.worker, self.waiting), daemon=True, name="settings").start()
            worker, asked = self.worker, str(next(self.ids))
            self.waiting[asked] = answer
            worker.say(json.dumps({"id": asked, **what}))
        try:
            said = answer.get(timeout=CONNECT + ANSWER)
        except queue.Empty:
            worker.stop()
            raise Error("timeout", f"the user's executor did not answer settings within {ANSWER:g} s: it may have been carried out") from None
        if isinstance(said, Error):
            raise Error(said.kind, said.message)
        if "ok" in said:
            return said["ok"]
        error = said.get("error")
        error = error if isinstance(error, dict) else {}
        raise Error(str(error.get("kind")), str(error.get("message") or "the user's executor did not say what it came to"))

    def _read(self, worker: Talking, waiting: dict) -> None:
        """What the worker answers, until it ends: each to whoever asked, and its end to all who still wait."""
        while True:
            try:
                said = worker.line(float("inf"), "answer")
            except Error as e:
                why = e
                break
            if isinstance(said, dict) and (answer := waiting.pop(str(said.get("id")), None)) is not None:
                answer.put(said)
        with self.lock:
            left = list(waiting.values())
            waiting.clear()
        for answer in left:
            answer.put(why)
