"""Layer 5, the driver interface: a run's container, started by the run's process (SBX-10). It runs the
sandbox service's container program, on the command the service answered it with (stages.RunJob.container),
on its own standard input, output and error (its terminal, where it has one), hands it what it is to
start on a descriptor (SEC-91), and passes on to it each signal it gets.

    running = Container(command, asked)
    status = running.wait()     the program's exit status; a SIGHUP, SIGINT or SIGTERM meanwhile raises,
                                once the program ended or WAIT seconds after, so that the run's exit hooks
                                start in time (PLG-41)
    running.end(remove)         the program that outlived that wait ended with its container (`remove()`)
"""
from __future__ import annotations

import json
import os
import signal
import subprocess

PASSED = (signal.SIGHUP, signal.SIGINT, signal.SIGTERM, signal.SIGQUIT)  # SBX-10
WAIT = 1.5  # seconds the program has to end after a signal before the run's exit hooks start: 3 more go to the
# containers tied to the session (SBX-14), and PLG-41 gives 5 in all
END = 10  # seconds it has once its container is removed


class Container:
    def __init__(self, command: list[str], asked: dict):
        self.signalled = None  # the first signal that ends the run
        # Handled before it is started: none that comes meanwhile is lost (it is passed on once there is one).
        self.before = {sig: signal.signal(sig, self._pass) for sig in PASSED}
        self.before[signal.SIGALRM] = signal.signal(signal.SIGALRM, self._waited)
        self.program, self.missed = None, []
        fd = os.memfd_create("claude-sandbox-run")
        try:
            data = memoryview(json.dumps(asked).encode())
            while data:
                data = data[os.write(fd, data):]
            os.lseek(fd, 0, os.SEEK_SET)
            self.program = subprocess.Popen([*command, str(fd)], pass_fds=(fd,))
        except BaseException:
            self._restore()
            raise
        finally:
            os.close(fd)
        for sig in self.missed:
            self.program.send_signal(sig)

    def _pass(self, signum, _frame):
        if signum != signal.SIGQUIT and self.signalled is None:
            self.signalled = signum
            signal.setitimer(signal.ITIMER_REAL, WAIT)
        if self.program is None:
            self.missed.append(signum)
        elif self.program.poll() is None:
            self.program.send_signal(signum)

    def _waited(self, _signum, _frame):
        raise SystemExit(128 + self.signalled)

    def _restore(self):
        signal.setitimer(signal.ITIMER_REAL, 0)
        for sig, handler in self.before.items():
            signal.signal(sig, handler)

    def wait(self) -> int:
        try:
            code = self.program.wait()
        finally:
            self._restore()
        return code if code >= 0 else 128 - code

    def end(self, remove) -> None:
        if self.program.poll() is not None:
            return
        try:
            remove()
            self.program.wait(END)
        except Exception:  # noqa: BLE001 - the container could not be removed, or it hangs: the program goes all the same
            self.program.kill()
            self.program.wait()
