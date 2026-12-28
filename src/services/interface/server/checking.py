"""What a driver reads and saves of what the user has entered (USR-19), for the service that keeps it: the worker `settings` of the stack's executor (the driver
interface's settings_job.py) knows what the manifests declare. It is handed what was asked with all that the service keeps, and answers what the driver is to hear
and what is to be kept from then on; the service opens no manifest and looks at neither.

    checking = Checking(jobs, "settings")       which of the two services asks: `settings` (the sandbox's) or `authentications` (the credentials')
    checking.ask(what, held, keep)              the worker's answer to `what`; `held()` what there is, `keep(…)` keeps what it says, whole, by what there was then. Error with
                                                its kind and message where it refused, `failed` where no executor is there (JOB-06) or it went meanwhile (JOB-07)

One worker does all that is asked, started at the first need and again once it has ended. Each request has an id of its own, by which its answer is
known: whoever asks waits for no other's, and is never given one."""
from __future__ import annotations

import itertools
import json
import queue
import threading

from ..wire import Error
from .jobs import CONNECT, Jobs, Talking

ANSWER = 30.0  # seconds the worker has for an answer


class Checking:
    def __init__(self, jobs: Jobs, whose: str):
        self.jobs, self.whose = jobs, whose
        self.lock = threading.Lock()  # over which worker there is, and who waits for it
        self.saving, self.saves = threading.Lock(), 0  # over what is kept, and how many saves there were: one that went by what another has changed meanwhile is asked again
        self.worker: Talking | None = None
        self.waiting: dict[str, queue.Queue] = {}  # by id: where the answer goes
        self.ids = itertools.count(1)

    def ask(self, what: dict, held, keep):
        while True:
            with self.saving:
                seen, there = self.saves, held()
            said = self._asked(what, there)  # without the lock: it may wait for an executor
            if not said.get("keep"):
                return said["ok"]
            with self.saving:
                if self.saves == seen:
                    keep(said["keep"])
                    self.saves += 1
                    return said["ok"]

    def _asked(self, what: dict, held: dict) -> dict:
        answer: queue.Queue = queue.Queue()
        with self.lock:
            if self.worker is None or not self.worker.alive:
                self.worker, self.waiting = Talking(self.jobs, "settings", [], None), {}
                threading.Thread(target=self._read, args=(self.worker, self.waiting), daemon=True, name="settings").start()
            worker, asked = self.worker, str(next(self.ids))
            self.waiting[asked] = answer
            worker.say(json.dumps({**what, "id": asked, "of": self.whose, "held": held}))
        try:
            said = answer.get(timeout=CONNECT + ANSWER)
        except queue.Empty:
            worker.stop()
            raise Error("timeout", f"the stack's executor did not answer settings within {ANSWER:g} s") from None
        if isinstance(said, Error):
            raise Error(said.kind, said.message)
        if "ok" in said:
            return said
        error = said.get("error")
        error = error if isinstance(error, dict) else {}
        raise Error(str(error.get("kind")), str(error.get("message") or "the stack's executor did not say what it came to"))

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
