"""Layer 3, the sandbox service, host side: what of a run's plan is renewed while the run is open (USR-13): the further files of a federated Google
credential, an hour's token or a certificate, which the user's own programs renew. The user's executor watches them (`user-files`), and once it tells
of a change it is asked for what a plan made now would hold, which is put in the plan (planned.py's renew).

    renewing.follow(run)        the files its state names (`follow`: {files: [{entry, path, version}], user, held: planned.py's `files`}), watched from the version the
                                plan has
    renewing.again(run)         what they hold now put anew, though nothing told of a change
    renewing.connected()        the user's executor is connected
"""
from __future__ import annotations

import threading

from services.interface.server.jobs import Failed, UserFiles
from services.interface.wire import Error
from services.sandbox.host import planned

AGAIN = 2.0  # seconds until it is tried again where the user's executor did not answer


class Renewing:
    def __init__(self, service):
        self.service = service
        self.files = UserFiles(service.jobs, self._told)
        self.due: dict[str, threading.Event] = {}  # by run: something of its plan is to be put anew

    def connected(self) -> None:
        self.files.connected()

    def follow(self, run) -> None:
        following = (run.state.get("follow") or {}).get("files") or []
        if not following:
            return
        due = self.due[run.id] = threading.Event()
        threading.Thread(target=self._renew, args=(run, due), daemon=True, name=f"plan {run.id}").start()
        # One watched for another run already is told of its changes since then alone, and this plan may have been read before the last.
        if self.files.watch({f["path"]: f["version"] for f in following}):
            due.set()

    def again(self, run) -> None:
        if (due := self.due.get(run.id)) is not None:
            due.set()

    def _told(self, path: str, version) -> None:
        for run in list(self.service.runs.values()):
            if any(f["path"] == path for f in (run.state.get("follow") or {}).get("files") or []) and (due := self.due.get(run.id)) is not None:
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
                    self.service.log.warning(f"run {run.id}: a renewed file of its plan could not be put there: {said}; the run goes on with the one it has")
                if not isinstance(e, Failed):  # the executor is away: a file that cannot be read is told of again once it is another
                    due.set()
                    run.closed.wait(AGAIN)
        if self.due.get(run.id) is due:
            del self.due[run.id]

    def _put(self, run) -> None:
        following = run.state["follow"]
        for entry in dict.fromkeys(f["entry"] for f in following["files"]):
            now = self.files.planned(entry, following["user"].get("settings_dir"), following["user"].get("host_files"))
            with run.lock:
                if run.closed.is_set():
                    return
                if planned.renew({"files": following["held"]}, now, lambda key, data: self.service.renew(run, key, data)):
                    self.service.log.info(f"run {run.id}: the files of the authentication {entry} put anew in its plan")
                else:
                    self.service.log.warning(f"run {run.id}: the credential of the authentication {entry} is another now than at the run's start; the run goes on with that one")
