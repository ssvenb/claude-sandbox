"""A run held open on each service it was opened on, by the run's process (REQUIREMENTS.md › Services › Runs on a
service, SVC-76): a connection to the service that lasts as long as the process, made again where it ends.

    hold = Hold("agent", client, run)     held from here on; `heard(event)` is told what comes on it
    hold.closing()                        the run is to close there: from here on, the hold's end is no loss
    hold.finish()                         the run closed there: what the service still had to say heard, then let go

A service that answers that the run is not open there has lost it: the run's user is warned, and the run goes on
without it (SVC-78).
"""
from __future__ import annotations

import threading
import time

from common.host import warn
from interfaces.service.host.client import Client, Error, Unreachable

AGAIN = 0.5  # seconds between two tries to take hold of the run again (SVC-76: at least one a second)
LAST = 5.0  # seconds the service has to say its last once the run is closed


class Hold:
    def __init__(self, client: Client, run: str, heard=None):
        self.run, self.heard = run, heard or (lambda event: None)
        self.again = Client(client.service, client.token, client.env, wait=0)
        self.lock = threading.Lock()
        self.finishing = threading.Event()
        self.stream = client.stream("hold_run", run=run)
        self.thread = threading.Thread(target=self._hold, daemon=True, name=f"hold {client.service}")
        self.thread.start()

    def _hold(self) -> None:
        while True:
            for said in self.stream:
                if isinstance(said, dict) and "event" in said:
                    self.heard(said["event"])
            while True:
                if self.finishing.is_set():
                    return
                time.sleep(AGAIN)
                try:
                    self.stream = self.again.stream("hold_run", run=self.run)
                    break
                except Unreachable:
                    continue
                except Error as e:
                    if self.finishing.is_set():
                        return
                    if e.kind == "not_found":
                        warn("sandbox", f"the {self.again.service} service lost the run (it is not open there any more): "
                                        "what it did for the run has ended; the run goes on")
                        return

    def closing(self) -> None:
        self.finishing.set()

    def finish(self) -> None:
        self.closing()
        self.thread.join(LAST)
        self.stream.close()
