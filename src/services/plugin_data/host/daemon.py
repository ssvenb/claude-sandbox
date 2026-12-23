#!/usr/bin/env python3
"""Layer 3, the plugin data service's daemon (REQUIREMENTS.md › Services › The plugin data service):
one per user, its systemd user unit's command (service.json). It keeps what plugins keep on the host
(the web UI's items they list, their own state) as entries, each a key and its data, each plugin's
apart, in one of two scopes (DATA-01):

    run      the plugin's entries of one run: runs/<run>/entries/<plugin>/, kept when the run closes
             (SVC-35) and across its resumes and the daemon's restarts, until the run is deleted for
             good (forget_run, SVC-36; DATA-08)
    plugin   the plugin's own, across runs and projects: plugins/<plugin>/, until it removes them

An entry is a file of its own (mode 0600, in directories of mode 0700: DATA-12), named by its key
with each '/' made a '+' (which no key holds, DATA-06), so that "logs" and "logs/a" are two entries.

Its ops, on the service interface (services/interface), each a plugin's (`plugin:<name>@<run>`) or
its polling job's (`plugin:<name>`), each on that plugin's entries alone (DATA-05, DATA-11):

    put(scope, key, data)        data (text) kept under key, replacing an entry of that key in one step
    get(scope, key)              the entry's data, None where there is none
    list(scope, prefix?)         the scope's keys, sorted (with a prefix: those that start with it)
    remove(scope, key)           the entry gone; none there: nothing changes
    append(scope, key, line)     the line (and a newline) added at the entry's end, made where there is none
    path(scope, key)             the file the entry is kept in, for a host program that reads one; None
                                 where there is none

Each takes an optional `run`, the run's id on the services: a run's plugin may leave it out (its own
run) and is refused any other (SVC-31); a polling job names it for an entry of a run, except for
`list` of the scope run, which without it answers its plugin's entries of every run, {run: [key, …]}.
A key that breaks DATA-06 is refused (bad_request), as a put or an append that would make an entry
larger than 16 MiB is (too_large, DATA-07), the entry left as it was.

The standard library alone.
"""
from __future__ import annotations

import os
import stat
import sys
import threading
from pathlib import Path

if __name__ == "__main__":  # as its unit runs it: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from services.interface import wire  # noqa: E402
from common.host import get_logger  # noqa: E402
from services.interface.server import Error, Service  # noqa: E402
from services.plugin_data.host.entries import ENTRY_MAX, SCOPES, SERVICE, key_ok  # noqa: E402

ENTRIES = "entries"  # in a run's directory: its plugins' entries, kept when it closes (SVC-35)
PLUGINS = "plugins"  # in the service's directory: each plugin's own entries
CALLERS = ("plugin", "poll")


def file_name(key: str) -> str:
    return key.replace("/", "+")


def key_of(name: str) -> str:
    return name.replace("+", "/")


def check(scope, key=None) -> None:
    if scope not in SCOPES:
        raise Error("bad_request", f"a scope is one of {', '.join(SCOPES)}, not {scope!r}")
    if key is not None and not key_ok(key):
        raise Error("bad_request", f"{key!r} is no key: 1 to 200 letters, digits, '_', '.', '-' and '/', not starting "
                                   "with '.', '-' or '/', and holding no '..' or '//'")


def text(value, what: str) -> bytes:
    """An entry's data (or a line of it) as the bytes kept: text, in UTF-8."""
    try:
        return value.encode("utf-8")
    except UnicodeEncodeError:
        raise Error("bad_request", f"{what} is text (UTF-8)") from None


class PluginData(Service):
    def __init__(self):
        super().__init__(SERVICE, log=get_logger("plugin data service"))
        self.locks: dict[str, threading.Lock] = {}
        self.locks_lock = threading.Lock()
        keyed = {"scope": "string", "key": "string", "run": ("string", False)}
        self.op("put", args={**keyed, "data": "string"}, callers=CALLERS)(self.put)
        self.op("get", args=keyed, callers=CALLERS)(self.get)
        self.op("list", args={"scope": "string", "prefix": ("string", False), "run": ("string", False)},
                callers=CALLERS)(self.list)
        self.op("remove", args=keyed, callers=CALLERS)(self.remove)
        self.op("append", args={**keyed, "line": "string"}, callers=CALLERS)(self.append)
        self.op("path", args=keyed, callers=CALLERS)(self.path)

    def keep(self) -> tuple:
        return (ENTRIES,)  # a run's entries outlast its close, till forget_run (DATA-08)

    # --- where a caller's entries are ---------------------------------------------------------------

    def lock_of(self, folder: Path) -> threading.Lock:
        with self.locks_lock:
            return self.locks.setdefault(str(folder), threading.Lock())

    def folder(self, call, scope: str, run: str | None) -> Path | None:
        """The directory the caller's plugin keeps its entries of `scope` in (DATA-05): of its own run
        for a run's plugin, of the run it names for a polling job. None where there is no such run
        here (a polling job's run that never opened, or is deleted for good)."""
        name = call.caller.name
        if scope == "plugin":
            return self.dir / PLUGINS / name
        if call.run is not None:  # a run's plugin: its own run (another refused already, SVC-31)
            return call.run.dir / ENTRIES / name
        if run is None:
            raise Error("bad_request", f"{call.op}: a polling job names the run of an entry of the scope run (run)")
        if not wire.RUN_ID.fullmatch(run):
            raise Error("bad_request", f"{call.op}: {run!r} is no run's id")
        found = self.run_dir(run)
        return found / ENTRIES / name if found.is_dir() else None

    def made(self, call, scope: str, run: str | None) -> Path:
        """The caller's directory of `scope`, made where it is not yet (0700 down from the service's
        own, DATA-12); not_found for a run that is not here."""
        folder = self.folder(call, scope, run)
        if folder is None:
            raise Error("not_found", f"{call.op}: run {run} has no entries on the plugin data service")
        for d in reversed([folder, *[p for p in folder.parents if self.dir in p.parents]]):
            d.mkdir(mode=0o700, exist_ok=True)
            if stat.S_IMODE(d.lstat().st_mode) != 0o700:
                d.chmod(0o700)
        return folder

    # --- the ops (DATA-02..DATA-04) -------------------------------------------------------------------

    def put(self, call, scope, key, data, run=None):
        check(scope, key)
        raw = text(data, "an entry's data")
        if len(raw) > ENTRY_MAX:
            raise Error("too_large", f"put: an entry holds at most 16 MiB, not {len(raw)} bytes")
        folder = self.made(call, scope, run)
        with self.lock_of(folder):
            tmp = folder / f".put-{threading.get_ident()}"
            try:
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(raw)
                os.chmod(tmp, 0o600)
                os.replace(tmp, folder / file_name(key))
            except BaseException:
                tmp.unlink(missing_ok=True)
                raise
        return None

    def get(self, call, scope, key, run=None):
        check(scope, key)
        folder = self.folder(call, scope, run)
        if folder is None:
            raise Error("not_found", f"get: run {run} has no entries on the plugin data service")
        try:
            return (folder / file_name(key)).read_bytes().decode("utf-8", "replace")
        except FileNotFoundError:
            return None

    def list(self, call, scope, prefix=None, run=None):
        check(scope)
        prefix = prefix or ""
        if scope == "run" and call.run is None and run is None:  # a polling job's: every run's (DATA-05)
            found = {}
            runs = self.dir / "runs"
            for directory in sorted(runs.iterdir()) if runs.is_dir() else []:
                keys = self.keys(directory / ENTRIES / call.caller.name, prefix)
                if keys:
                    found[directory.name] = keys
            return found
        folder = self.folder(call, scope, run)
        return self.keys(folder, prefix) if folder is not None else []

    @staticmethod
    def keys(folder: Path, prefix: str) -> list:
        try:
            names = [e.name for e in os.scandir(folder) if e.is_file(follow_symlinks=False)]
        except (FileNotFoundError, NotADirectoryError):
            return []
        return sorted(k for k in map(key_of, names) if not k.startswith(".") and k.startswith(prefix))

    def remove(self, call, scope, key, run=None):
        check(scope, key)
        folder = self.folder(call, scope, run)
        if folder is not None:
            with self.lock_of(folder):
                (folder / file_name(key)).unlink(missing_ok=True)
        return None

    def append(self, call, scope, key, line, run=None):
        check(scope, key)
        raw = text(line, "a line")
        if not raw.endswith(b"\n"):
            raw += b"\n"
        folder = self.made(call, scope, run)
        with self.lock_of(folder):
            fd = os.open(folder / file_name(key), os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "ab") as f:
                size = os.fstat(f.fileno()).st_size
                if size + len(raw) > ENTRY_MAX:
                    raise Error("too_large", f"append: '{key}' would hold {size + len(raw)} bytes, more than 16 MiB")
                f.write(raw)
        return None

    def path(self, call, scope, key, run=None):
        check(scope, key)
        folder = self.folder(call, scope, run)
        if folder is None:
            raise Error("not_found", f"path: run {run} has no entries on the plugin data service")
        file = folder / file_name(key)
        return str(file) if file.is_file() else None


if __name__ == "__main__":
    sys.exit(PluginData().main())
