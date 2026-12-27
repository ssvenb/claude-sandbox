"""Layer 3, the sandbox service, host side: the sweep of the kept runs asked of the sweep's container, which is connected here for that (SBX-55), by `run.sh --sweep-runs`.
Three ops, the driver's identity's alone:

    sweep_requests     a stream, the container's, as long as it lives: {"sweep": id} for each sweep that somebody asks for
    sweep_said         what the sweep `id` prints, a `line` at a time, and last its `exit` status
    sweep_now          a stream, of who asks: {"line": …} each as it is said, last {"exit": …}; failed where no container is connected within CONNECT s, or
                       where the one that sweeps goes
"""
from __future__ import annotations

import queue
import secrets
import threading
import time

from services.interface.wire import Error

CONNECT = 10.0  # seconds the sweep's container has to be connected
LOOK = 0.2  # seconds between two looks at whether who asked, or who sweeps, is still there
LINES = "sudo journalctl -t claude-sandbox-sweep"


class Sweeps:
    def __init__(self, service):
        self.service = service
        self.changed = threading.Condition()
        self.container: queue.Queue | None = None  # what the container that connected last is told
        self.asked: dict[str, queue.Queue] = {}  # by id: what who asked is told of it

    def requests(self, call):
        told: queue.Queue = queue.Queue()
        with self.changed:
            self.container = told  # one made anew comes in the place of the one before, whose connection may not have ended yet
            self.changed.notify_all()
        handed = []
        try:
            yield {}
            while not call.closed.is_set() and not self.service.stopping.is_set():
                try:
                    sweep = told.get(timeout=LOOK)
                except queue.Empty:
                    continue
                handed.append(sweep)
                yield {"sweep": sweep}
        finally:
            with self.changed:
                if self.container is told:
                    self.container = None
                while not told.empty():
                    handed.append(told.get())
                for sweep in handed:
                    if (its := self.asked.get(sweep)) is not None:
                        its.put(Error("failed", f"the sweep's container went before the sweep was over: see {LINES}"))

    def said(self, call, id, line=None, exit=None):
        with self.changed:
            its = self.asked.get(id)
        if its is None:
            raise Error("not_found", f"nobody waits for a sweep {id}")
        if line is not None:
            its.put({"line": line})
        if exit is not None:
            its.put({"exit": exit})

    def now(self, call):
        yield {}
        its: queue.Queue = queue.Queue()
        sweep, until = secrets.token_hex(8), time.monotonic() + CONNECT
        try:
            with self.changed:
                while self.container is None:
                    if call.closed.is_set() or self.service.stopping.is_set():
                        return
                    if time.monotonic() >= until:
                        raise Error("failed", f"the sweep's container is not connected to the sandbox service, and it alone sweeps: see {LINES}")
                    self.changed.wait(LOOK)
                self.asked[sweep] = its
                self.container.put(sweep)
            while not call.closed.is_set() and not self.service.stopping.is_set():
                try:
                    said = its.get(timeout=LOOK)
                except queue.Empty:
                    continue
                if isinstance(said, Error):
                    raise said
                yield said
                if "exit" in said:
                    return
        finally:
            with self.changed:
                self.asked.pop(sweep, None)
