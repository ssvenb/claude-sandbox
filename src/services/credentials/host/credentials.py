"""Layer 3, the credentials service, host side, for a plugin.py: register_credential, as
credentials.sh beside this file has it for a host.sh. A credential is minted on the HOST once every
host stage is done (and fails the run if it fails), then again every INTERVAL seconds for the life
of the run, into the run's one directory of credentials (credentials.sh's credentials_dir, mounted
at /run/credentials whichever language registered what): the container only ever sees the result.

    register_credential(helpers, "github-token", 2400, mint)   # helpers: the sandbox service's (spec.py)

`mint()` returns the credential (a str, or bytes); what it raises, or an empty one, is a failed
mint, which leaves the previous file in place. It runs in a thread of the run's process while the
run lasts, so it asks the stage's shell for nothing (no helper). The deadline is wall-clock, checked
every minute, so a suspended host does not outlive a credential; a failed refresh is logged and
retried a minute later.
"""
from __future__ import annotations

import os
import re
import sys
import threading
import time
import weakref
from datetime import datetime
from pathlib import Path

from services.sandbox.host.spec import Refused

NAME = re.compile(r"[a-z0-9][a-z0-9.-]*")
TICK = 60  # seconds between two looks at the deadlines

# Each run's credentials, by its stage: one directory, one refresher for every plugin.py of it.
_runs: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def register_credential(helpers, name: str, interval: int, mint) -> None:
    """Has `mint()` minted into /run/credentials/<name> once every host stage is done, and every
    `interval` seconds (at least 60) after."""
    if not isinstance(name, str) or not NAME.fullmatch(name):
        helpers.die(f"credential name '{name}' must be lowercase letters, digits, '.' and '-'.")
    if isinstance(interval, bool) or not isinstance(interval, int) or interval < 60:
        helpers.die(f"credential '{name}' needs a refresh interval of at least 60 seconds.")
    if not callable(mint):
        helpers.die(f"credential '{name}' names {mint!r}, which is not a function.")
    run = _runs.get(helpers.stage)
    if run is None:
        # Minted once every host stage has run, however many registered one.
        run = _runs[helpers.stage] = Credentials(helpers)
        helpers.after_host_stages(run.start)
    run.entries.append((name, interval, mint, helpers.who))  # a failed mint names who registered it


def mint_into(directory: Path, name: str, mint) -> None:
    """One credential into place; what fails raises, the previous file untouched."""
    value = mint()
    data = value.encode() if isinstance(value, str) else bytes(value or b"")
    if not data:
        raise ValueError("it minted nothing")
    tmp = directory / f".{name}.tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        os.chmod(tmp, 0o644)
        os.replace(tmp, directory / name)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


class Credentials:
    """A run's credentials registered by its plugin.py hooks."""

    def __init__(self, helpers):
        self.helpers = helpers
        self.entries: list[tuple[str, int, object, str]] = []  # name, interval, mint, who registered it
        self.stopped = threading.Event()
        self.directory: Path | None = None
        self.log: Path | None = None

    def start(self) -> None:
        """Mints everything registered, starts the refresher: after every host stage."""
        stage = self.helpers.stage
        stage.call("credentials_dir")
        self.directory = Path(stage.get("CREDENTIALS_DIR")[0])
        self.log = Path(stage.get("CREDENTIALS_LOG")[0])
        self.helpers.on_exit(self.stopped.set)
        for name, _, mint, who in self.entries:
            try:
                mint_into(self.directory, name, mint)
            except Exception as e:  # the plugin that registered it named, not the one that started the minting
                raise Refused(f"{who}: Could not mint credential '{name}':\n{e or type(e).__name__}") from e
        threading.Thread(target=self.refresh, daemon=True, name="credentials").start()
        print(f"🔑 Credentials: {' '.join(entry[0] for entry in self.entries)} (refresh log: {self.log})", flush=True)

    def refresh(self, clock=time.time) -> None:
        """Every credential again once its interval is up, until the run is over."""
        due = {name: clock() + interval for name, interval, *_ in self.entries}
        while not self.stopped.wait(TICK):
            if not self.directory.is_dir():
                return
            self.refresh_due(due, clock())

    def refresh_due(self, due: dict, now: float) -> None:
        """Mints those whose time (`due`, by name) has come; a failed one is tried again at the
        next look, a minute later."""
        for name, interval, mint, _ in self.entries:
            if now < due[name]:
                continue
            try:
                mint_into(self.directory, name, mint)
                due[name] = now + interval
                self.say(f"refreshed {name}")
            except Exception as e:
                self.say(f"could not refresh {name}; retrying in a minute ({e or type(e).__name__})")

    def say(self, line: str) -> None:
        try:
            with open(self.log, "a") as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {line}\n")
        except OSError as e:  # the run is ending, its directory going
            print(f"⚠️  credentials: {e}", file=sys.stderr)
