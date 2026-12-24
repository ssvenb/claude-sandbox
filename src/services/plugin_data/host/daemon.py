#!/usr/bin/env python3
"""Layer 3, the plugin data service's daemon (REQUIREMENTS.md › Services › The plugin data service):
one per user, its systemd user unit's command (service.json). It keeps what plugins keep on the host
(the web UI's items they list, their own state) as entries, each a key and its data, each plugin's
apart, in one of two scopes (DATA-01):

    run      the plugin's entries of one run, kept when the run closes (SVC-35) and across its resumes and
             the daemon's restarts, until the run is deleted for good (forget_run, SVC-36; DATA-08)
    plugin   the plugin's own, across runs and projects, until it removes them

An entry is a log of the service's namespace of the storage port: of a run in the collection `run-entries`
(plugin, run, key), the plugin's own in `entries` (plugin, key).

Its ops, on the service interface (services/interface), each a plugin's (`plugin:<name>@<run>`) or
its polling job's (`plugin:<name>`), each on that plugin's entries alone (DATA-05, DATA-11):

    put(scope, key, data)        data (text) kept under key, replacing an entry of that key in one step
    get(scope, key)              the entry's data, None where there is none
    list(scope, prefix?)         the scope's keys, sorted (with a prefix: those that start with it)
    remove(scope, key)           the entry gone; none there: nothing changes
    append(scope, key, line)     the line (and a newline) added at the entry's end, made where there is none
    runs()                       {run: whether it is open here} of each run the plugin has an entry of (DATA-13)
    path(scope, key)             a working copy of the entry, for a host program that reads a file (DATA-04);
                                 None where there is none

Each takes an optional `run`, the run's id on the services: a run's plugin may leave it out (its own
run) and is refused any other (SVC-31); a polling job names it for an entry of a run, except for
`list` of the scope run, which without it answers its plugin's entries of every run, {run: [key, …]}.
A key that breaks DATA-06 is refused (bad_request), as a put or an append that would make an entry
larger than 16 MiB is (too_large, DATA-07), the entry left as it was.

A working copy is a file (0600, in directories of mode 0700) in the service's directory: runs/<run>/files/<plugin>/
for an entry of a run, files/<plugin>/ for the plugin's own, a '/' of its key a '+' (which no key holds). Once
path() answered it, each put, append and removal of its entry is made in it too before it is answered, until
the run closes or, for the plugin's own, the daemon ends. Of an open run, which entries have one is kept with
the run, so that a restarted daemon goes on with them.

The standard library alone.
"""
from __future__ import annotations

import os
import shutil
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

if __name__ == "__main__":  # as its unit runs it: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from services.interface import wire  # noqa: E402
from common.host import get_logger  # noqa: E402
from orchestration.host.storage import Storage  # noqa: E402
from services.interface.server import RUNS, Error, Service  # noqa: E402
from services.plugin_data.host.entries import ENTRY_MAX, SCOPES, SERVICE, key_ok  # noqa: E402

FILES = "files"  # the working copies: in the service's directory the plugins' own entries', in a run's its
CALLERS = ("plugin", "poll")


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


class Entry:
    """Where an entry of a plugin's is kept: its collection and key in the storage port (`at`), and its working
    copy's file (`copy`), which it need not have. `run` is None for one of the plugin's own."""

    def __init__(self, folder: Path, plugin: str, run: str | None, key: str):
        self.plugin, self.run, self.key = plugin, run, key
        self.at = {"collection": "entries", "key": [plugin, key]} if run is None else \
            {"collection": "run-entries", "key": [plugin, run, key]}
        self.copy = folder / plugin / key.replace("/", "+")


class PluginData(Service):
    def __init__(self):
        super().__init__(SERVICE, log=get_logger("plugin data service"))
        self.locks: dict = {}  # (plugin, run or None): held as an entry of it and its working copy change
        self.locks_lock = threading.Lock()
        self.copied: set = set()  # (plugin, run or None, key): the entries that have a working copy
        keyed = {"scope": "string", "key": "string", "run": ("string", False)}

        def op(name, **how):  # an agent's code has no entries, whatever a plugin is called
            def declared(fn):
                def ask(call, **args):
                    call.caller.plugin_only(name)
                    return fn(call, **args)
                self.op(name, callers=CALLERS, **how)(ask)
            return declared
        op("put", args={**keyed, "data": "string"})(self.put)
        op("get", args=keyed)(self.get)
        op("list", args={"scope": "string", "prefix": ("string", False), "run": ("string", False)})(self.list)
        op("remove", args=keyed)(self.remove)
        op("append", args={**keyed, "line": "string"})(self.append)
        op("path", args=keyed)(self.path)
        op("runs")(self.its_runs)

    def namespace(self, env):
        return Storage("plugin-data", {**RUNS, "run-entries": ("log", 3), "entries": ("log", 2)}, env)

    def working(self, run_id):
        return [FILES]

    # --- a run (its working copies, DATA-04) ---------------------------------------------------------

    def restore(self) -> None:
        """What the daemon before this one had copied of the plugins' own entries, and of runs that had closed,
        is nobody's any more; an open run's copies are taken up again (opened)."""
        shutil.rmtree(self.dir / FILES, ignore_errors=True)
        for run in {run for _, run, _ in self.kept("log.list", collection="run-entries")}:
            shutil.rmtree(self.run_dir(run) / FILES, ignore_errors=True)
        super().restore()

    def opened(self, run, restored):
        for plugin, key in run.state.get("copies") or []:  # one taken back: its programs have their paths
            entry = Entry(run.dir / FILES, plugin, run.id, key)
            with self.changing(entry):
                self.copied.add((plugin, run.id, key))
                self.refresh(entry)
        return None

    def closing(self, run) -> None:
        self.uncopied(run.id)  # before its working files go: no change on its way makes a copy anew

    def uncopied(self, run_id: str) -> None:
        for plugin, run, key in tuple(self.copied):
            if run == run_id:
                with self.changing(Entry(self.run_dir(run_id) / FILES, plugin, run_id, key)):
                    self.copied.discard((plugin, run, key))

    def forgetting(self, run_id: str) -> None:
        self.uncopied(run_id)
        for key in self.of_run(run_id):
            self.kept("log.remove", collection="run-entries", key=key)

    def of_run(self, run_id: str) -> list:
        """The keys of every plugin's entries of the run."""
        return [key for key in self.kept("log.list", collection="run-entries") if key[1] == run_id]

    @contextmanager
    def changing(self, entry: Entry):
        with self.locks_lock:
            lock = self.locks.setdefault((entry.plugin, entry.run), threading.Lock())
        with lock:
            yield

    def refresh(self, entry: Entry) -> None:
        """The entry's working copy as the entry is now, where it has one. Called as it is changing()."""
        if (entry.plugin, entry.run, entry.key) not in self.copied:
            return
        found = self.kept("log.read", **entry.at)
        try:
            if found is None:
                entry.copy.unlink(missing_ok=True)
                return
            for folder in reversed([entry.copy.parent, *[p for p in entry.copy.parent.parents if self.dir in p.parents]]):
                folder.mkdir(mode=0o700, exist_ok=True)
            beside = entry.copy.with_name(f".{entry.copy.name}")
            beside.unlink(missing_ok=True)
            with os.fdopen(os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as f:
                f.write(found["data"])
            beside.replace(entry.copy)
        except OSError as e:
            raise Error("failed", f"the working copy of '{entry.key}' could not be brought up to date: {e.strerror}") from None

    # --- where a caller's entries are ---------------------------------------------------------------

    def run_named(self, call, run: str | None) -> str:
        """The run whose entries a caller asks of (DATA-05): its own of a run's plugin, the one it names of a
        polling job; for one that never opened here, or is deleted for good, not_found, where the op is not
        one that holds of no entries too (list, remove)."""
        if call.run is not None:  # a run's plugin: its own run (another refused already, SVC-31)
            return call.run.id
        if run is None:
            raise Error("bad_request", f"{call.op}: a polling job names the run of an entry of the scope run (run)")
        if not wire.RUN_ID.fullmatch(run):
            raise Error("bad_request", f"{call.op}: {run!r} is no run's id")
        if call.op not in ("list", "remove") and run not in self.runs and not self.of_run(run):
            raise Error("not_found", f"{call.op}: run {run} has no entries on the plugin data service")
        return run

    def entry(self, call, scope, key, run) -> Entry:
        check(scope, key)
        if scope == "plugin":
            return Entry(self.dir / FILES, call.caller.name, None, key)
        named = self.run_named(call, run)
        return Entry(self.run_dir(named) / FILES, call.caller.name, named, key)

    # --- the ops (DATA-02..DATA-04) -------------------------------------------------------------------

    def put(self, call, scope, key, data, run=None):
        entry, raw = self.entry(call, scope, key, run), text(data, "an entry's data")
        if len(raw) > ENTRY_MAX:
            raise Error("too_large", f"put: an entry holds at most 16 MiB, not {len(raw)} bytes")
        with self.changing(entry):
            self.kept("log.put", **entry.at, data=raw)
            self.refresh(entry)
        return None

    def get(self, call, scope, key, run=None):
        found = self.kept("log.read", **self.entry(call, scope, key, run).at)
        return None if found is None else found["data"].decode("utf-8", "replace")

    def list(self, call, scope, prefix=None, run=None):
        check(scope)
        plugin, prefix = call.caller.name, prefix or ""
        if scope == "plugin":
            return [k for _, k in self.kept("log.list", collection="entries", under=[plugin]) if k.startswith(prefix)]
        every = call.run is None and run is None  # a polling job's: every run's (DATA-05)
        under = [plugin] if every else [plugin, self.run_named(call, run)]
        found: dict = {}
        for _, of, key in self.kept("log.list", collection="run-entries", under=under):
            if key.startswith(prefix):
                found.setdefault(of, []).append(key)
        return found if every else next(iter(found.values()), [])

    def its_runs(self, call):
        """DATA-13: the runs the caller's plugin has an entry of, each with whether it is open."""
        found = {run for _, run, _ in self.kept("log.list", collection="run-entries", under=[call.caller.name])}
        return {run: run in self.runs for run in sorted(found)}

    def remove(self, call, scope, key, run=None):
        entry = self.entry(call, scope, key, run)
        with self.changing(entry):
            self.kept("log.remove", **entry.at)
            self.refresh(entry)
        return None

    def append(self, call, scope, key, line, run=None):
        entry, raw = self.entry(call, scope, key, run), text(line, "a line")
        if not raw.endswith(b"\n"):
            raw += b"\n"
        with self.changing(entry):
            try:
                self.kept("log.append", **entry.at, data=raw, limit=ENTRY_MAX)
            except Error as e:
                if e.kind == "too_large":
                    raise Error("too_large", f"append: '{key}' would hold more than 16 MiB") from None
                raise
            self.refresh(entry)
        return None

    def path(self, call, scope, key, run=None):
        entry = self.entry(call, scope, key, run)
        with self.changing(entry):
            if self.kept("log.read", **entry.at, most=0) is None:
                return None
            if call.run is not None and call.run.closed.is_set():
                raise Error("refused", f"{call.caller.identity} may not call path: its run closed")
            self.copied.add((entry.plugin, entry.run, entry.key))
            self.refresh(entry)
        open_ = self.runs.get(entry.run) if entry.run else None
        if open_ is not None:
            with open_.lock:
                copies = open_.state.setdefault("copies", [])
                if [entry.plugin, entry.key] not in copies:
                    copies.append([entry.plugin, entry.key])
                    self.save(open_)
        return str(entry.copy)


if __name__ == "__main__":
    sys.exit(PluginData().main())
