"""A run's host stage, in the run's job (SBX-01): one Python process, no shell, alive as long as the
run is. Whoever composes a run (the driver interface, layer 5) runs its hooks (an agent.py's and the
plugin.py ones', SEC-29) with the stage's spec (the service client's HookSpec, or in the run's job the RemoteSpec
whose helpers are the sandbox service's ops: what they hand the sandbox), then what they left for
after every host stage (after_host_stages), and once the run's container is gone (or the run failed,
or was interrupted) has the stage finish(): its exit hooks run, once each.

    stage = Stage(env, spec)
    try:
        ...the hooks, with stage.spec...
        stage.after_host_stages()
        ...the image, the container, with stage.spec.entries and stage.spec.build...
    finally:
        stage.finish()

A SIGHUP, SIGINT or SIGTERM is acted on at once, whatever the stage is doing (a hook, what a hook
started): the process's handler raises (runs.py's take_signals: SystemExit, KeyboardInterrupt for
SIGINT), which brings it to finish() (PLG-41). While the run waits for its container that
is handed such a signal (container.py), and the run goes on to finish() once the
container is gone, or soon after. While the exit hooks run, such a signal waits for them: once the last has
returned, it acts, and the process ends (PLG-42). One that comes as finish() begins, before it holds
signals, does not keep the exit hooks from running: they run, then it acts. On a SIGKILL no exit
hook runs, so an exit hook is best-effort, and what it would clean up must be bounded or expire by
itself (PLG-20's note).
"""
from __future__ import annotations

import contextlib
import os
import signal
import sys
import threading
from pathlib import Path

from interfaces.service.host.helpers import HookSpec

ENDING = (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)


def with_python(env: dict) -> dict:
    """`env` with this Python first on PATH: what the stage's hooks start as python3 is this one, in
    the checkout's uv environment, with its packages."""
    path = os.pathsep.join(filter(None, [str(Path(sys.executable).parent), env.get("PATH")]))
    return {**env, "PATH": path}


class Stage:
    """A run's host stage: its environment (`env`, what its hooks are handed) and its one spec."""

    def __init__(self, env: dict, spec: HookSpec | None = None):
        self.env = dict(env)
        self.spec = spec if spec is not None else HookSpec()
        self._finished = False
        self._process = os.getpid()

    def after_host_stages(self) -> None:
        """What the hooks left for after every host stage, in the order registered, those it adds
        meanwhile too. What one raises stops the run."""
        i = 0
        while i < len(self.spec.afters):
            self.spec.afters[i]()
            i += 1

    def finish(self) -> None:
        """The exit hooks, each once, in the order registered (those one adds meanwhile too): the run
        is over. A signal meanwhile waits for them, then acts; one that came before signals were held
        (as finish() began) is raised once they are done. They are the run's process's alone: one that a hook forked, and
        that comes here as it leaves the hook, runs none."""
        early = None
        while not self._finished:
            try:
                with signals_deferred():
                    self._finished = True  # only once signals are held: until then, a signal brings it back here
                    while self.spec.exits and os.getpid() == self._process:
                        self.spec.exits.pop(0)()
            except BaseException as e:
                if self._finished:
                    raise
                early = early or e  # the exit hooks have not begun: they run all the same, then it goes on
        if early is not None:
            raise early


@contextlib.contextmanager
def signals_deferred():
    """SIGHUP, SIGINT and SIGTERM held while the block runs, then the first of them that came raised
    again, to its handler as it was (in the main thread alone: no other one takes a signal)."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    heard = []
    previous = {}
    try:
        # Held while the handlers are swapped: none comes to a handler half of them replaced. Not while
        # the block runs: what it starts would inherit the mask.
        signal.pthread_sigmask(signal.SIG_BLOCK, ENDING)
        try:
            for sig in ENDING:
                previous[sig] = signal.getsignal(sig)
                signal.signal(sig, lambda signum, _frame: heard.append(signum))
        finally:
            signal.pthread_sigmask(signal.SIG_UNBLOCK, ENDING)
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler if handler is not None else signal.SIG_DFL)
        if heard:
            signal.raise_signal(heard[0])
