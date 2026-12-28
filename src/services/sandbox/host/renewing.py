"""Layer 3, the sandbox service, host side: what of a run's plan is renewed while the run is open (USR-13): the token signed for each authentication on the sandbox's own
identity that the run mints with, of which the credentials service signs another long before it ends. The stack's executor tells of it (the worker `watch`), and is asked for the
new one, which is put in the plan.

    renewing.follow(run)        what its state names (`follow`: [{entry, path, version, key}], planned.py's), watched from the version the plan has
    renewing.again(run)         what there is now put anew, though nothing told of a change
    renewing.connected()        the stack's executor is connected
"""
from __future__ import annotations

import base64
import threading

from services.interface.server.jobs import Failed, Watching
from services.interface.wire import Error

AGAIN = 2.0  # seconds until it is tried again where the stack's executor did not answer


class Renewing:
    def __init__(self, service):
        self.service = service
        self.watching = Watching(service.jobs, self._told)
        self.due: dict[str, threading.Event] = {}  # by run: something of its plan is to be put anew

    def connected(self) -> None:
        self.watching.connected()

    def follow(self, run) -> None:
        following = run.state.get("follow") or []
        if not following:
            return
        due = self.due[run.id] = threading.Event()
        threading.Thread(target=self._renew, args=(run, due), daemon=True, name=f"plan {run.id}").start()
        # One watched for another run already is told of its changes since then alone, and this plan may have been made before the last.
        if self.watching.watch({f"auth:{f['entry']}": f["version"] for f in following}):
            due.set()

    def again(self, run) -> None:
        if (due := self.due.get(run.id)) is not None:
            due.set()

    def _told(self, name: str, version) -> None:
        for run in list(self.service.runs.values()):
            if any(name == f"auth:{f['entry']}" for f in run.state.get("follow") or []) and (due := self.due.get(run.id)) is not None:
                due.set()

    def _renew(self, run, due: threading.Event) -> None:
        """As long as the run is open."""
        said = None  # why it failed last: said once
        while not (run.closed.is_set() or self.service.stopping.is_set()):
            if not due.wait(AGAIN):
                continue
            due.clear()
            try:
                self._put(run)
                said = None
            except Error as e:
                if e.message != said:
                    said = e.message
                    self.service.log.warning(f"run {run.id}: a token signed anew could not be put in its plan: {said}; the run goes on with the one it has")
                if not isinstance(e, Failed):  # the executor is away: what cannot be had is told of again once it is another
                    due.set()
                    run.closed.wait(AGAIN)
        if self.due.get(run.id) is due:
            del self.due[run.id]

    def _put(self, run) -> None:
        """Each of them: one for which nothing is signed any more keeps no other from it, and is said once all are through."""
        failed = None
        for one in run.state["follow"]:
            try:
                token = base64.b64decode(self.watching.token(one["entry"]))
            except Failed as e:
                failed = e
                continue
            with run.lock:
                if run.closed.is_set():
                    return
                self.service.renew(run, one["key"], token)
        if failed:
            raise failed
