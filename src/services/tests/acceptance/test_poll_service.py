"""Acceptance tests of part 4 of the services' redesign for the polling service (REQUIREMENTS.md ›
Polling service: POLL-01, POLL-10, POLL-11, POLL-23, POLL-31..POLL-38, POLL-02 removed; › Services ›
Jobs: SVC-41; SECURITY.md: SEC-30, SEC-81, SVC-43 for a source's job worker).

The polling service started as its systemd user unit starts it (src/services/poll/service.json's
command, acceptance/services.py's Daemon), in a checkout of the test's own (acceptance/checkout.py)
with plugin.py plugins of the test's own, its settings directory named in HOME's environment file
(INST-88, INST-90); spoken to on its socket as the driver (no token) over the service interface's wire,
hello first. What a plugin's code did (its module loaded, a register, a call, an action, each with
its process id) it writes to a folder of the test's (`marks`).

A source's job worker lasts while a want names the source (POLL-37): a test that looks at one across
calls holds a want open (`poll.want()`) and asks for its calls with `refresh`."""
import json
import os
import signal
import stat
import time
from pathlib import Path

import pytest

from acceptance.checkout import checkout
from acceptance.services import ENVIRONMENT, POLL, STATE, Daemon, Wire, alive, manifest, manifest_file, token, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

OPS = ("get", "subscribe", "want", "refresh", "action")
PROJECT = "project"

PRELUDE = '''
import json, os, pathlib, subprocess, sys, time
MARKS = pathlib.Path({marks!r})
NAME = {name!r}
def mark(*what):
    with open(MARKS / "log", "a") as f:
        f.write(" ".join(str(w) for w in what) + "\\n")
def todo(source):
    p = MARKS / (NAME + "." + source + ".json")
    return json.loads(p.read_text()) if p.exists() else None
def item(title):
    return {{"lists": [{{"title": "s", "items": [{{"title": title, "url": "https://x/" + title}}]}}]}}
mark("load", NAME, os.getpid())
'''

# A plugin of sources (each `name: timeout`) and an action `act`. A call does what the file
# `<plugin>.<source>.json` in the marks folder says, once: "hang" (a child of its session, then
# sleeps on), "child" (a child of a session of its own, left running, then answers), "slow" (sleeps
# 3 s, then answers), "err40" (writes 40 MiB to its standard error, then answers), "err70" (a child of
# its session, then 70 MiB to its standard error, then answers); else it answers at once.
PLUGIN = '''
def make(source):
    def call(view):
        mark("call", NAME, source, os.getpid())
        what = todo(source)
        (MARKS / (NAME + "." + source + ".json")).unlink(missing_ok=True)
        if what == "hang":
            child = subprocess.Popen(["sleep", "300"])
            mark("child", NAME, source, child.pid)
            time.sleep(300)
        if what == "child":
            child = subprocess.Popen(["sleep", "300"], start_new_session=True)
            mark("child", NAME, source, child.pid)
        if what == "slow":
            time.sleep(3)
        if what in ("err40", "err70"):
            if what == "err70":
                child = subprocess.Popen(["sleep", "300"])
                mark("child", NAME, source, child.pid)
            chunk = "x" * (1 << 20)
            for _ in range(40 if what == "err40" else 70):
                sys.stderr.write(chunk)
            sys.stderr.flush()
        return item(NAME + "-" + source)
    return call
def act(view, arg):
    mark("action", NAME, os.getpid())
    return {{"done": True}}
def register(api):
    mark("register", NAME, os.getpid())
    for source, timeout in {sources!r}.items():
        api.source(source, 3600, make(source), timeout=timeout)
    api.action("act", act)
'''


class Poll:
    """The polling service of `home` in a checkout of the test's own (`.copy`), and the project
    "project" of the settings directory `.settings`, in which `.enable(...)` switches plugins on."""

    def __init__(self, home: Path, tmp: Path):
        self.home, self.tmp = home, tmp
        self.copy = checkout(tmp / "co")
        self.settings, self.marks = tmp / "settings", tmp / "marks"
        self.marks.mkdir()
        (self.settings / "projects").mkdir(parents=True)
        (self.settings / "groups").mkdir()
        (self.settings / "settings.json").write_text(json.dumps({"groups": ["test"]}))
        (self.settings / "groups/test.json").write_text(json.dumps({"plugins": {}}))
        self.project_file.write_text(json.dumps({"group": "test"}))
        auth = self.settings / "auth.json"
        auth.write_text("{}")
        auth.chmod(0o600)
        # HOME's environment file as install.sh writes it (INST-88): the daemon's settings directory.
        env = home / ENVIRONMENT
        env.write_text(f"PATH={os.environ['PATH']}\nSANDBOX_SETTINGS_DIR={self.settings}\n")
        env.chmod(0o600)
        self.env = {"PATH": os.environ["PATH"], "HOME": str(home), "LANG": "C.UTF-8",
                    "SANDBOX_SETTINGS_DIR": str(self.settings), "TMPDIR": str(tmp)}
        self.daemon = Daemon(home, self.env, name=POLL[1], root=self.copy.root, folder=POLL[0])
        self.held: list[Wire] = []

    @property
    def project_file(self) -> Path:
        return self.settings / "projects" / f"{PROJECT}.json"

    def plugin(self, name: str, sources: dict | None = None):
        """A plugin `name` of the checkout, with its sources ({name: timeout}; one `s` of 30 s by default)."""
        code = PRELUDE.format(marks=str(self.marks), name=name) + PLUGIN.format(sources=sources or {"s": 30})
        self.copy.plugin(name, {"priority": 50, "scope": "group"}, code)

    def enable(self, *names):
        (self.settings / "groups/test.json").write_text(json.dumps({"plugins": {n: {"enabled": True} for n in names}}))

    def start(self, **extra) -> "Poll":
        assert manifest(POLL[0], self.copy.root) is not None, \
            f"POLL-01, SVC-02: the polling service's unit is missing: {manifest_file(POLL[0])}"
        self.daemon.start(**extra)
        return self

    def wire(self, tok=None, timeout: float = 60) -> Wire:
        """A connection, hello said (SVC-15)."""
        w = Wire(self.daemon.socket, tok, timeout=timeout)
        try:
            said = w.call("hello")
            assert isinstance(said, dict) and "ok" in said, f"SVC-15: hello answered {said}"
        except BaseException:
            w.close()
            raise
        return w

    def call(self, op: str, args: dict, timeout: float = 60):
        with self.wire(timeout=timeout) as w:
            said = w.call(op, args)
        assert isinstance(said, dict) and "ok" in said, f"POLL-01: {op} {args} answered {said}"
        return said["ok"]

    def refresh(self, **which):
        return self.call("refresh", {"project": PROJECT, **which})

    def want(self, **which) -> Wire:
        """A want held open (POLL-06, POLL-07) until the test ends or it is closed."""
        w = self.wire()
        said = w.call("want", {"project": PROJECT, **which})
        assert isinstance(said, dict) and "ok" in said, f"POLL-06: want answered {said}"
        self.held.append(w)
        return w

    def todo(self, plugin: str, source: str, what: str):
        (self.marks / f"{plugin}.{source}.json").write_text(json.dumps(what))

    def log(self) -> list[list[str]]:
        f = self.marks / "log"
        return [line.split() for line in f.read_text().splitlines()] if f.exists() else []

    def pids(self, kind: str, plugin: str, source: str | None = None) -> list[int]:
        """The process ids of what `kind` (load, register, call, action, child) of `plugin` marked, in order."""
        return [int(m[-1]) for m in self.log()
                if m[0] == kind and m[1] == plugin and (source is None or m[2] == source)]

    def catalogs(self, plugin: str) -> list[int]:
        """The process ids of the catalogs that ran `plugin`'s register: its registers in no process
        a call or an action of it ran in (a job worker may run register too, to find its source)."""
        others = set(self.pids("call", plugin)) | set(self.pids("action", plugin))
        return [p for p in self.pids("register", plugin) if p not in others]

    def close(self):
        for w in self.held:
            w.close()
        self.daemon.stop()
        for m in self.log():  # whatever a plugin's code left (its workers, their children), gone with the test
            try:
                pid = int(m[-1])
                argv = Path(f"/proc/{pid}/cmdline").read_bytes()
                if str(self.copy.root).encode() in argv or argv.startswith(b"sleep\0300"):
                    os.kill(pid, signal.SIGKILL)
            except (OSError, ValueError):
                pass


@pytest.fixture
def poll(home, short_tmp):
    p = Poll(home, short_tmp)
    yield p
    p.close()


def gone(pid: int) -> bool:
    return not alive(pid)


def worker_of(poll, plugin, source="s") -> int:
    """The process the last call of the source ran in."""
    found = poll.pids("call", plugin, source)
    assert found, f"no call of {plugin}'s {source}: {poll.log()}"
    return found[-1]


def lasting(poll, plugin, source="s", calls=2) -> int:
    """The source's job worker: `calls` refreshes under an open want, each in one and the same process,
    which is still there after them (POLL-10)."""
    poll.want(plugin=plugin, source=source)
    for _ in range(calls):
        poll.refresh(plugin=plugin, source=source)
    pids = poll.pids("call", plugin, source)[-calls:]
    assert len(pids) == calls and len(set(pids)) == 1, \
        f"POLL-10: the calls of {plugin}'s {source} ran in one job worker, not each in a process of its own: {pids}"
    assert alive(pids[0]), f"POLL-10, POLL-37: the job worker {pids[0]} ended while a want names its source"
    return pids[0]


# --- POLL-01, POLL-02 (removed) ----------------------------------------------------------------------

def test_POLL_01_the_polling_service_declares_its_user_unit_in_its_own_service_json():
    """POLL-01, SVC-02: src/services/poll/service.json names its user unit, a description and a command."""
    found = manifest(POLL[0])
    assert found is not None, f"POLL-01: {manifest_file(POLL[0])} is missing"
    assert isinstance(found.get("name"), str) and found["name"].endswith(".service"), found
    assert isinstance(found.get("description"), str) and found["description"].strip(), found
    assert isinstance(found.get("command"), str) and found["command"].strip(), found


def test_POLL_01_its_ops_are_get_subscribe_want_refresh_action_for_the_driver_alone(poll):
    """POLL-01 (SVC-15, SVC-27): hello lists the ops get, subscribe, want, refresh and action, each
    callable by the driver alone; a polling job's caller (`plugin:<name>`) is refused them."""
    poll.plugin("a")
    poll.enable("a")
    poll.start()
    with poll.wire() as w:
        said = w.call("hello")
    ops = said["ok"].get("ops") if isinstance(said.get("ok"), dict) else None
    assert isinstance(ops, dict), f"SVC-15: hello lists no ops: {said}"
    for op in OPS:
        assert op in ops, f"POLL-01: no op {op} in {sorted(ops)}"
        assert ops[op].get("callers") == ["driver"], f"POLL-01: {op} is the driver's alone: {ops[op]}"
    with poll.wire(token(poll.home, "plugin:a")) as w:
        said = w.call("get", {"project": PROJECT})
    assert isinstance(said, dict) and isinstance(said.get("error"), dict) and said["error"].get("kind") == "refused", \
        f"POLL-01: plugin:a may not call get: {said}"


def test_POLL_01_POLL_02_removed_the_service_lasts_with_no_client(poll):
    """POLL-01 (one long-running process per user, its unit's), POLL-02 removed: with no client
    connected the service does not leave (not even where the old idle count was made 1 s)."""
    poll.plugin("a")
    poll.enable("a")
    poll.start(SANDBOX_POLL_IDLE="1")
    poll.call("get", {"project": PROJECT})
    time.sleep(5)
    assert poll.daemon.proc.poll() is None, f"POLL-02 is removed: the service left with no client:\n{poll.daemon.said()}"
    assert poll.daemon.answers()


# --- POLL-23 ----------------------------------------------------------------------------------------

def test_POLL_23_the_socket_is_0600_in_HOMEs_poll_directory_0700_whatever_XDG_STATE_HOME_says(poll):
    """POLL-23 (SVC-10): $HOME/.local/state/claude-sandbox/poll/daemon.sock, mode 0600, its directory
    0700, with XDG_STATE_HOME naming elsewhere."""
    poll.plugin("a")
    poll.enable("a")
    elsewhere = poll.tmp / "xdg"
    poll.start(XDG_STATE_HOME=str(elsewhere))
    folder = poll.home / STATE / "poll"
    sock = folder / "daemon.sock"
    assert stat.S_ISSOCK(sock.lstat().st_mode), f"POLL-23: no socket at {sock}"
    assert stat.S_IMODE(sock.lstat().st_mode) == 0o600
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert not elsewhere.exists() or not list(elsewhere.rglob("*.sock")), "POLL-23: a socket under XDG_STATE_HOME"


def unsafe(poll, kind) -> Path:
    folder = poll.home / STATE / "poll"
    folder.parent.mkdir(parents=True, exist_ok=True)
    if kind == "link":
        (real := poll.tmp / "real").mkdir(mode=0o700)
        folder.symlink_to(real)
    elif kind == "file":
        folder.write_text("")
    else:
        folder.mkdir()
        folder.chmod(0o750 if kind == "group" else 0o707)
    return folder


@pytest.mark.parametrize("kind, what", [("link", "link"), ("file", "not a directory"), ("group", "open"),
                                        ("others", "open")])
def test_POLL_23_an_unsafe_directory_stops_the_service_naming_it_with_exit_status_1(poll, kind, what):
    """POLL-23: HOME's poll directory a link, not a directory, or open to its group or others: the
    service started as its unit does not start, names the directory and what is wrong, exit status 1."""
    poll.plugin("a")
    folder = unsafe(poll, kind)
    assert manifest(POLL[0], poll.copy.root) is not None, f"POLL-01: {manifest_file(POLL[0])} is missing"
    poll.daemon.start(wait=False)
    until(lambda: poll.daemon.proc.poll() is not None, 20, 0.2)
    status = poll.daemon.proc.poll()
    said = poll.daemon.said()
    assert status == 1, f"POLL-23: exit status {status} with its directory {kind}:\n{said}"
    assert str(folder) in said and what in said.lower(), said
    assert not (poll.tmp / "real/daemon.sock").exists()


# --- POLL-10, POLL-33, SEC-30: a job worker per source -------------------------------------------------

def test_POLL_10_POLL_33_a_sources_calls_run_in_one_job_worker_that_loaded_its_plugin_once(poll):
    """POLL-10, POLL-33: under a want, three calls of a source run one after another in one process,
    the source's job worker, started for the first of them and not the catalog's process, which
    loaded the source's plugin once; no call starts a process of its own."""
    poll.plugin("a")
    poll.enable("a")
    poll.start()
    worker = lasting(poll, "a", calls=3)
    assert poll.catalogs("a") and worker not in poll.catalogs("a"), "POLL-33: the source's calls ran in the catalog's process"
    assert poll.pids("load", "a").count(worker) == 1, \
        f"POLL-10: the job worker loads its plugin once: {poll.pids('load', 'a')} (worker {worker})"


def test_POLL_10_the_catalog_and_each_action_run_in_a_job_of_their_own_apart_from_the_worker(poll):
    """POLL-10: the catalog and each of two actions ran in processes of their own, none the source's
    job worker's, and each such job ended once it returned."""
    poll.plugin("a")
    poll.enable("a")
    poll.start()
    worker = lasting(poll, "a")
    for _ in range(2):
        assert poll.call("action", {"project": PROJECT, "plugin": "a", "name": "act", "arg": ""}) is not None
    catalog, actions = poll.catalogs("a"), poll.pids("action", "a")
    assert catalog and len(actions) == 2, poll.log()
    pids = [catalog[-1], *actions, worker]
    assert len(set(pids)) == len(pids), f"POLL-10: catalog, actions and worker each a process of its own: {pids}"
    until(lambda: all(gone(p) for p in [catalog[-1], *actions]), 10)
    assert all(gone(p) for p in [catalog[-1], *actions]), "POLL-10: a catalog's or an action's job outlived its return"


def test_POLL_10_SEC_30_each_source_has_a_worker_of_its_own_and_the_service_loads_no_plugin(poll):
    """POLL-10, SEC-30, SEC-81: two plugins' sources (and two sources of one plugin) each in a job
    worker of its own, all apart from the service's process, which never loaded a plugin's code."""
    poll.plugin("a", {"s": 30, "t": 30})
    poll.plugin("b")
    poll.enable("a", "b")
    poll.start()
    poll.want()
    for _ in range(2):
        poll.refresh()
    workers = {}
    for plugin, source in (("a", "s"), ("a", "t"), ("b", "s")):
        pids = poll.pids("call", plugin, source)[-2:]
        assert len(pids) == 2 and pids[0] == pids[1], f"POLL-10: {plugin}'s {source}: one worker for its calls: {pids}"
        workers[(plugin, source)] = pids[0]
    assert len(set(workers.values())) == 3, f"POLL-10, SEC-30: a job worker per source: {workers}"
    assert all(alive(p) for p in workers.values()), f"POLL-10: the workers last while a want names them: {workers}"
    daemon = poll.daemon.proc.pid
    loads = [int(m[-1]) for m in poll.log() if m[0] == "load"]
    assert daemon not in loads and daemon not in workers.values(), \
        f"SEC-30: the polling service ({daemon}) loaded a plugin's code: {loads}"


def test_POLL_31_SVC_41_a_job_worker_is_the_driver_interfaces_job_command_in_a_session_of_its_own(poll):
    """POLL-31, SVC-41: the source's job worker runs the job command the driver interface (of the
    checkout the service runs from) names, in a session of its own, as a job of the job runner."""
    poll.plugin("a")
    poll.enable("a")
    poll.start()
    worker = lasting(poll, "a")
    assert os.getsid(worker) == worker, f"SVC-41: the job worker {worker} is not in a session of its own"
    argv = [a.decode(errors="replace") for a in Path(f"/proc/{worker}/cmdline").read_bytes().split(b"\0")]
    job = str(poll.copy.root / "src/interfaces/driver/host/views.py")  # the daemon's checkout's (job_command())
    assert job in argv and argv[argv.index(job) + 1:argv.index(job) + 2] == ["job"], \
        f"POLL-31: the job worker is not the driver interface's job command ({job} job): {argv}"


def test_POLL_32_a_sources_call_runs_as_plugin_name_and_reaches_its_plugins_data(poll):
    """POLL-32 (DATA-05): a source's call, in its job worker, puts an entry of its plugin's in the
    plugin data service; plugin:a finds it there."""
    from acceptance.services import DATA, ask, data_daemon
    poll.copy.plugin("a", {"priority": 50, "scope": "group"},
                     PRELUDE.format(marks=str(poll.marks), name="a") + '''
def s(view):
    mark("call", NAME, "s", os.getpid())
    view.data.put("plugin", "seen", "by-a")
    return item("a")
def register(api):
    api.source("s", 3600, s)
''')
    poll.enable("a")
    data = data_daemon(poll.home, poll.env, root=poll.copy.root)
    try:
        poll.start()
        view = poll.refresh()
        assert not [n for n in view.get("notes", []) if "'a'" in n], view
        got = ask(poll.home, "get", {"scope": "plugin", "key": "seen"}, "plugin:a", name=DATA)
        assert got == {"ok": "by-a"}, f"POLL-32: the call's put as plugin:a: {got}"
    finally:
        if data is not None:
            data.stop()


# --- POLL-11, POLL-35: a call killed, a worker gone -------------------------------------------------

def test_POLL_11_a_call_past_its_timeout_kills_its_worker_and_what_it_started_and_no_other_worker(poll):
    """POLL-11 (POLL-12): source a's call (timeout 2 s) starts a process and hangs: its job worker
    and that process are killed near the timeout, and the view says why; source b's job worker,
    the same process before and after, is left."""
    poll.plugin("a", {"s": 2})
    poll.plugin("b")
    poll.enable("a", "b")
    poll.start()
    a, b = lasting(poll, "a"), lasting(poll, "b")
    poll.todo("a", "s", "hang")
    started = time.monotonic()
    view = poll.refresh(plugin="a")
    assert time.monotonic() - started < 20, "POLL-11: the call was not killed near its timeout"
    [child] = poll.pids("child", "a")
    until(lambda: gone(a) and gone(child), 10)
    assert gone(a) and gone(child), f"POLL-11: the worker {a} or its process {child} outlived the call's timeout"
    assert any("'a'" in n and "'s'" in n for n in view.get("notes", [])), view.get("notes")
    assert alive(b), "POLL-11: another source's job worker was killed"
    poll.refresh(plugin="b")
    assert worker_of(poll, "b") == b, "POLL-11: another source's job worker was replaced"


def test_POLL_35_a_worker_killed_mid_call_fails_that_call_and_the_next_goes_to_a_new_worker(poll):
    """POLL-35, POLL-33 (POLL-12): the source's job worker killed while it runs a call: that call is
    taken as failed (a note naming the plugin and the source), and the next call runs in a new job
    worker, which lasts for the calls after it."""
    poll.plugin("a")
    poll.enable("a")
    poll.start()
    first = lasting(poll, "a")
    poll.todo("a", "s", "slow")
    before = len(poll.pids("call", "a"))  # the calls so far, the want's own among them
    with poll.wire() as w:
        w.send(w.request("refresh", {"project": PROJECT, "plugin": "a"}))
        assert until(lambda: len(poll.pids("call", "a")) > before, 10), "the slow call never began"
        os.kill(first, signal.SIGKILL)  # mid-call: the slow call has begun and not returned
        said = w.recv()
    assert isinstance(said, dict) and "ok" in said, said
    assert any("'a'" in n and "'s'" in n for n in said["ok"].get("notes", [])), \
        f"POLL-35: the killed call is taken as failed: {said['ok'].get('notes')}"
    poll.refresh(plugin="a")
    poll.refresh(plugin="a")
    after = poll.pids("call", "a")[-2:]
    assert after[0] != first and after[0] == after[1], \
        f"POLL-35: the next calls go to one new job worker: {after} (killed {first})"


# --- SVC-43: a worker's 64 MiB, counted per call ------------------------------------------------------

def test_SVC_43_a_worker_writing_40_MiB_in_each_of_two_calls_is_not_killed(poll):
    """SVC-43 (POLL-10): a source's job worker writes 40 MiB to its standard error in each of two
    calls under one want: 80 MiB in all, but under 64 MiB in each call, counted anew from each call:
    both calls answer, in one and the same worker, which lasts."""
    poll.plugin("a")
    poll.enable("a")
    poll.start()
    worker = lasting(poll, "a")
    for _ in range(2):
        poll.todo("a", "s", "err40")
        view = poll.refresh(plugin="a")
        assert not [n for n in view.get("notes", []) if "'a'" in n], f"SVC-43: a call under 64 MiB failed: {view}"
    after = poll.pids("call", "a")[-2:]
    assert after == [worker, worker], f"SVC-43: the worker was killed for 80 MiB over two calls: {after} (worker {worker})"
    assert alive(worker)


def test_SVC_43_POLL_35_a_worker_writing_over_64_MiB_in_one_call_is_killed_and_the_call_failed(poll):
    """SVC-43, POLL-35 (POLL-12): a source's job worker writes 70 MiB to its standard error in one
    call: it is killed with the process it started, the call is taken as failed (a note naming the
    plugin and the source), and the next call goes to a new worker."""
    poll.plugin("a")
    poll.enable("a")
    poll.start()
    worker = lasting(poll, "a")
    poll.todo("a", "s", "err70")
    view = poll.refresh(plugin="a")
    [child] = poll.pids("child", "a")
    until(lambda: gone(worker) and gone(child), 10)
    assert gone(worker) and gone(child), f"SVC-43: the worker {worker} or its process {child} outlived 70 MiB in one call"
    assert any("'a'" in n and "'s'" in n for n in view.get("notes", [])), \
        f"SVC-43, POLL-35: the call is taken as failed: {view.get('notes')}"
    poll.refresh(plugin="a")
    assert worker_of(poll, "a") != worker, "POLL-35: the next call went to no new worker"


# --- POLL-34: a catalog made anew -----------------------------------------------------------------

def test_POLL_34_a_catalog_made_anew_sends_later_calls_to_a_new_worker_and_ends_the_old(poll):
    """POLL-34 (POLL-05): once the project's file changes and its catalog is made anew, the source's
    calls go to a new job worker made from it, and the old one ends."""
    poll.plugin("a")
    poll.enable("a")
    poll.start()
    old = lasting(poll, "a")
    catalogs = len(poll.catalogs("a"))
    later = time.time() + 5  # the file written anew, a later change
    poll.project_file.write_text(poll.project_file.read_text() + "\n")
    os.utime(poll.project_file, (later, later))
    until(lambda: len(poll.catalogs("a")) > catalogs, 20, 0.5)
    assert len(poll.catalogs("a")) > catalogs, "POLL-05: the catalog was not made anew"
    poll.refresh(plugin="a")
    new = worker_of(poll, "a")
    assert new != old, f"POLL-34: a call after the new catalog ran in the old job worker {old}"
    until(lambda: gone(old), 10)
    assert gone(old), f"POLL-34: the old job worker {old} did not end"


# --- POLL-36, POLL-37: what a worker left, and a worker no want names ----------------------------------

def test_POLL_36_a_process_a_call_left_is_not_swept_after_the_answered_call_only_when_its_worker_ends(poll):
    """POLL-36, POLL-37: a call starts a process of a session of its own and answers: that process is
    left while the job worker lasts (no look for leftovers after an answered call); once no want
    names the source, the worker ends and the process with it."""
    poll.plugin("a")
    poll.enable("a")
    poll.start()
    worker = lasting(poll, "a")
    poll.todo("a", "s", "child")
    poll.refresh(plugin="a")
    [child] = poll.pids("child", "a")
    assert worker_of(poll, "a") == worker
    time.sleep(3)
    assert alive(child), "POLL-36: a process the call left was swept after the call was answered"
    assert alive(worker), "POLL-10: the job worker ended after an answered call while a want names it"
    for w in poll.held:
        w.close()
    until(lambda: gone(worker) and gone(child), 15)
    assert gone(worker), f"POLL-37: the job worker {worker} lasts with no want naming its source"
    assert gone(child), f"POLL-36, POLL-37: the process {child} its worker started outlived it"


def test_POLL_37_a_worker_with_no_call_and_no_want_ends_with_every_process_it_started(poll):
    """POLL-37, POLL-33: the want naming the source closed while its job worker runs no call: the
    worker ends; a later call goes to a new worker."""
    poll.plugin("a", {"s": 30})
    poll.enable("a")
    poll.start()
    worker = lasting(poll, "a")
    poll.held[0].close()
    poll.held.clear()
    until(lambda: gone(worker), 15)
    assert gone(worker), f"POLL-37: the job worker {worker} lasts with no want naming its source"
    poll.refresh(plugin="a")
    assert worker_of(poll, "a") != worker, "POLL-33: a call after the worker ended went to no new worker"


# --- POLL-38: a project gone, the service gone ------------------------------------------------------

def test_POLL_38_a_projects_file_gone_ends_its_sources_workers(poll):
    """POLL-38 (POLL-27): the project's file removed: the job workers of its sources end, with the
    processes they started."""
    poll.plugin("a")
    poll.enable("a")
    poll.start()
    worker = lasting(poll, "a")
    poll.todo("a", "s", "child")
    poll.refresh(plugin="a")
    [child] = poll.pids("child", "a")
    poll.project_file.unlink()
    until(lambda: gone(worker) and gone(child), 15)
    assert gone(worker), f"POLL-38: the job worker {worker} of a project whose file is gone lasts"
    assert gone(child), f"POLL-38: the process {child} the worker started lasts"


def test_POLL_38_the_services_daemon_exiting_ends_every_worker(poll):
    """POLL-38: the service's daemon told to stop (SIGTERM, as systemd does): every job worker ends,
    though each is in a session of its own (SVC-41)."""
    poll.plugin("a")
    poll.plugin("b")
    poll.enable("a", "b")
    poll.start()
    workers = [lasting(poll, "a"), lasting(poll, "b")]
    poll.daemon.kill(signal.SIGTERM)
    until(lambda: all(gone(p) for p in workers), 15)
    assert all(gone(p) for p in workers), f"POLL-38: job workers outlived the daemon: {[p for p in workers if alive(p)]}"
