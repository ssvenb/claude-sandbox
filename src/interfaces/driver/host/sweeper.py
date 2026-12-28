#!/usr/bin/env python3
"""The sweep's program, the container `sweep` of the stack (SVC-63, STK-30): the sweep of the kept runs (records.py), once an hour, for the first time within an hour
of its start, and each time the sandbox service hands it a request for one (SBX-55), of `run.sh --sweep-runs`. It is the driver's own code, with the driver's token, and
no other program sweeps (SVC-65). Two sweeps at once keep out of each other's way by themselves (SVC-62).

Its environment is the environment file's over its image's (INST-90). It listens nowhere; it says that it is ready (STK-06) as the stack's executor does."""
from __future__ import annotations

import os
import signal
import sys
import threading
from pathlib import Path

if __name__ == "__main__":  # as its container runs it: the core's packages, from the same checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from common.host import Die, Repeated, get_logger  # noqa: E402
from interfaces.driver.host import environment, records  # noqa: E402
from interfaces.service.host.client import Error  # noqa: E402
from interfaces.service.host.sandbox import sweep_requests, sweep_said  # noqa: E402

FIRST = 600.0  # seconds after its start until the first sweep of its own accord
EVERY = 3600.0  # and between two
LINES = "sudo journalctl -t claude-sandbox-sweep"  # where its own lines are
AGAIN = 0.5  # seconds between two tries to reach the sandbox service

log = get_logger("sweep")


def sweep(say) -> int:
    """One sweep, each line it says logged and handed to `say`: its exit status."""
    def said(line: str) -> None:
        log.info(line)
        say(line)
    try:
        return records.sweep_deleted_runs(dict(os.environ), said)
    except Die as e:
        said(str(e))
    except Exception as e:  # noqa: BLE001 - logged; the next one comes in its time
        log.error(f"the sweep failed: {type(e).__name__}: {e}")
        log.debug("the sweep failed", exc_info=True)  # LOG-06
        say(f"The sweep failed: see {LINES}")
    return 1


def asked(id: str) -> None:
    """The sweep that somebody asked for, its lines and its end told as they come. Who asked may have gone: it is swept all the same."""
    def tell(**what) -> None:
        try:
            sweep_said(id, **what)
        except Error as e:
            log.debug(f"the sweep {id}: nobody hears of it any more: {e.message}")
    tell(exit=sweep(lambda line: tell(line=line)))


def requests(ending: threading.Event) -> None:
    """Connected to the sandbox service for as long as this runs."""
    failing = Repeated(log, "taking requests for a sweep")
    while not ending.is_set():
        try:
            with sweep_requests() as stream:
                environment.ready(True)
                failing.succeeded("connected")
                for said in stream:
                    if "event" in said:
                        threading.Thread(target=asked, args=(said["event"]["sweep"],), daemon=True).start()
        except Error as e:
            failing.failed(e.message, "it tries again")
        finally:
            environment.ready(False)
        ending.wait(AGAIN)


def main() -> int:
    environment.start(log)
    ending = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda *_: ending.set())
    threading.Thread(target=requests, args=(ending,), daemon=True).start()
    log.info("sweeps the kept runs once an hour, and when it is asked to")
    wait = FIRST
    while not ending.wait(wait):
        sweep(lambda line: None)
        wait = EVERY
    return 0


if __name__ == "__main__":
    sys.exit(main())
