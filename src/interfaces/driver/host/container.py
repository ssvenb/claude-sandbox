"""Layer 5, the driver interface: a run's container, as the run's process has it (SBX-10). The sandbox service builds its image, starts it and
carries it; this asks for it, writes what it prints to this process's own output, and hands it what comes on this process's input, its terminal's
size and each signal it gets. Where the service goes meanwhile it asks again, twice a second, and goes on from the byte it had reached in each
output, saying again what of the input the service had not said it took.

    running = Container(service, run, tty, known, began)     asked for from here on; `known`: the projects and project groups there are (INST-136),
                                `began`: when the run's start began (time.monotonic(): LOG-26)
    status = running.wait()     the container's exit status (the build's, where that failed); a SIGHUP, SIGINT or SIGTERM meanwhile raises,
                                once the container ended or WAIT seconds after, so that the run's exit hooks
                                start in time (PLG-41); Die with why there is no container
    running.end()               it is asked for no more: what the run's close leaves of it is the service's
"""
from __future__ import annotations

import base64
import collections
import os
import queue
import signal
import termios
import threading
import time
import tty as terminals

from common.host import Die, say
from interfaces.service.host.client import Error, TimedOut, Unreachable

from .terminal import size_of

PASSED = (signal.SIGHUP, signal.SIGINT, signal.SIGTERM, signal.SIGQUIT)  # SBX-10
WAIT = 1.5  # seconds the container has to end after a signal before the run's exit hooks start: 3 more go to the
# containers tied to the session (SBX-14), and PLG-41 gives 5 in all
AGAIN = 0.5  # seconds between two askings (SBX-10: at least one a second)
UNTAKEN = 1 << 20  # bytes of input read ahead of the container


class Container:
    def __init__(self, service, run: str, tty: bool, known: dict | None = None, began: float | None = None):
        self.service, self.run, self.tty, self.known, self.began = service, run, tty, known, began
        self.start = {"out": 0, "err": 0}  # the bytes of each output written
        self.code, self.error = None, None  # how it ended, or why there is none
        self.done = threading.Event()  # one of the two is known, or nobody asks any more
        self.stream, self.up = None, False  # the asking there is now, and whether its container takes what it is sent
        self.changed = threading.Condition()  # over the next three, and those two
        self.typed: collections.deque = collections.deque()  # what came on the input and is not said to be taken, a piece each
        self.sent, self.taken = 0, 0  # how many of them this asking was sent, and how many it has said it took
        self.told: collections.deque = collections.deque()  # sizes and signals, before any of those
        self.signalled = None  # the first signal that ends the run
        self.raw = None  # how the terminal was before
        self.wanted: queue.SimpleQueue = queue.SimpleQueue()  # what a signal's handler asks for: it may take no lock
        handled = [*PASSED, *([signal.SIGWINCH] if tty else [])]
        self.before = {sig: signal.signal(sig, self._heard) for sig in handled}
        self.before[signal.SIGALRM] = signal.signal(signal.SIGALRM, self._waited)
        for work in (self._ask, self._send, self._wants):
            threading.Thread(target=work, daemon=True, name=f"container {work.__name__}").start()

    # --- signals (the main thread) -------------------------------------------------------------------------

    def _heard(self, signum, _frame):
        if signum in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM) and self.signalled is None:
            self.signalled = signum
            signal.setitimer(signal.ITIMER_REAL, WAIT if self.up else 0.01)  # not there yet: nothing to wait for
        self.wanted.put(signum)

    def _waited(self, _signum, _frame):
        raise SystemExit(128 + self.signalled)

    def _wants(self) -> None:
        while (signum := self.wanted.get()) is not None:
            size = size_of(0) if signum == signal.SIGWINCH else None
            with self.changed:
                if signum != signal.SIGWINCH:
                    self.told.append({"signal": int(signum)})
                elif size:
                    self.told.append({"size": size})
                self.changed.notify_all()

    # --- the service -----------------------------------------------------------------------------------------

    def _ask(self) -> None:
        while not self.done.is_set():
            try:
                stream = self.service.run_container(self.run, self.tty, size_of(0) if self.tty else None, dict(self.start), self.known)
            except (Unreachable, TimedOut):  # it restarts: the container goes on (SVC-38)
                self.done.wait(AGAIN)
                continue
            except Error as e:
                self._over(error=e.message)
                return
            with self.changed:
                self.stream = stream
            try:
                for said in stream:
                    if isinstance(said.get("ok"), dict):
                        name = said["ok"].get("name")
                    elif "error" in said:
                        self._over(error=str(said["error"].get("message")))
                    elif isinstance(said.get("event"), dict):
                        self._event(said["event"], name)
            finally:
                with self.changed:
                    self.stream, self.up, self.sent, self.taken = None, False, 0, 0
                stream.close()
            self.done.wait(AGAIN)

    def _event(self, event: dict, name: str = "") -> None:
        [(what, value)] = event.items()
        if what in self.start:
            data = base64.b64decode(value)
            _write(what, data)
            self.start[what] += len(data)
        elif what == "build":
            _write("out", base64.b64decode(value))
        elif what == "started":
            if self.raw is None:  # the first time
                took = "" if self.began is None else f" (the run's start took {time.monotonic() - self.began:.0f} s)"
                say(f"📦 Starting the container {name}{took}")  # LOG-04, LOG-26
            self._on_terminal()
            with self.changed:
                self.up = True
                self.changed.notify_all()
        elif what == "took":
            with self.changed:
                for _ in range(value - self.taken):
                    if self.typed and self.sent:
                        self.typed.popleft()
                        self.sent -= 1
                self.taken = value
                self.changed.notify_all()
        elif what == "exit":
            self._over(code=value)
        elif what == "failed":
            self._over(error=str(value.get("message")))

    def _over(self, code: int | None = None, error: str | None = None) -> None:
        if not self.done.is_set():
            self.code, self.error = code, error
            self.done.set()
            with self.changed:
                self.changed.notify_all()

    # --- what it is handed ---------------------------------------------------------------------------------------

    def _on_terminal(self) -> None:
        """Once the container first runs: this process's terminal in raw mode, whose keys go to the container as they are, and its input read."""
        with self.changed:
            if self.raw is not None or self.done.is_set():
                return
            self.raw = []
            if self.tty and os.isatty(0):
                self.raw = termios.tcgetattr(0)
                terminals.setraw(0, termios.TCSADRAIN)  # not its default, which throws away what was typed meanwhile
        threading.Thread(target=self._read, daemon=True, name="container input").start()

    def _read(self) -> None:
        while not self.done.is_set():
            with self.changed:
                self.changed.wait_for(lambda: sum(map(len, self.typed)) < UNTAKEN or self.done.is_set())
            try:
                data = os.read(0, 1 << 16)
            except OSError:
                data = b""
            if not data:  # its end is not the container's to hear of (ARCHITECTURE.md, No end of input)
                return
            with self.changed:
                self.typed.append(data)
                self.changed.notify_all()

    def _send(self) -> None:
        """What there is for the container sent, one after the other, while an asking has it up."""
        while True:
            with self.changed:
                self.changed.wait_for(lambda: self.done.is_set() or self.up and (self.told or self.sent < len(self.typed)))
                if self.done.is_set():
                    return
                stream = self.stream
                if self.told:
                    message = self.told.popleft()
                else:
                    message = {"in": base64.b64encode(self.typed[self.sent]).decode()}
                    self.sent += 1
            stream.send(message)  # one that does not go: its stream ends, and what of the input was not taken is sent on the next

    # --- the run's process ---------------------------------------------------------------------------------------

    def wait(self) -> int:
        try:
            while not self.done.wait(1.0):  # a signal is acted on in between
                pass
        finally:
            self._restore()
        if self.error is not None:
            raise Die(self.error)
        return self.code

    def _restore(self) -> None:
        signal.setitimer(signal.ITIMER_REAL, 0)
        with self.changed:
            raw, self.raw = self.raw, []
        if raw:
            try:
                termios.tcsetattr(0, termios.TCSADRAIN, raw)
            except (termios.error, OSError):
                pass  # the terminal is gone
        for sig, handler in self.before.items():
            signal.signal(sig, handler)

    def end(self) -> None:
        self._over()
        self.wanted.put(None)
        with self.changed:
            stream = self.stream
        if stream is not None:
            stream.close()


def _write(which: str, data: bytes) -> None:
    fd = 1 if which == "out" else 2
    try:
        while data:
            data = data[os.write(fd, data):]
    except OSError:
        pass  # nobody reads it any more
