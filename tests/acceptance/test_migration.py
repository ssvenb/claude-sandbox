"""An update from an earlier version, over a host of stand-ins (installers.py) whose Docker broker and services are stack_stub.py's (REQUIREMENTS.md › Services › The services' containers: STK-12, STK-19, STK-20): the user units of before are removed, and the sessions that run on the sandbox service of before are ended first, all at once, once there is a new host image. From
real earlier versions, on a real Docker: test_stack_update.py.

What does it is migrating.py's to say, and no other file depends on this one: the user has decided that a script of its own is to move an installation over, whose requirements are being written."""
import json
import os
import re
import socket
import threading
import time

import pytest

from acceptance.installers import EXECUTOR_UNIT, SWEEP_UNITS, calls
from acceptance.migrating import moved_over
from acceptance.services import SANDBOX_UNIT
from acceptance.stack_stub import IN_THE_STACK, Service

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="it runs as a user that is not root")
OLD_UNITS = [f"claude-sandbox-{n}.service" for n in IN_THE_STACK]  # an earlier version's (STK-12), the sandbox service's among them
CHANGES = ("image.build", "image.remove", "stack.up", "stack.restart")
STATE = ".local/state/claude-sandbox"


def ok(done):
    assert done.returncode == 0, f"exit status {done.returncode}\n{done.stdout[-1500:]}{done.stderr[-2500:]}"
    return done


# --- STK-12: the units -----------------------------------------------------------------------------------------------------------------------------------------------

def test_STK_12_an_earlier_versions_units_are_removed_before_the_stack_comes_up(user):
    """STK-12, STK-01, JOB-03, SVC-63: the seven services' user units of an earlier version, the user's executor's and the sweep's timer with its service, none with a session that runs, are stopped, disabled and removed, before `stack.up`, those of the sweep first; the services' directories stay as they are; none
    of them is registered or started; of sessions nothing is said."""
    of_before = [*OLD_UNITS, EXECUTOR_UNIT, *sorted(SWEEP_UNITS)]
    units = with_units(user, *of_before)
    kept = user.home / STATE / "agent/homes"
    kept.mkdir(parents=True)
    for folder in (kept.parent, kept.parent.parent):
        folder.chmod(0o700)
    (kept / "file").write_text("kept")
    there = []
    answer = user.stack._answer
    user.stack._answer = lambda op, *a: (there.append([u for u in of_before if (units / u).exists()]) if op == "stack.up" else None) or answer(op, *a)
    done = ok(moved_over(user))
    assert there == [[]], f"STK-12: as the stack was brought up, these were there still: {there}"
    assert not [p for p in units.rglob("*") if p.name in of_before], "STK-12: a unit's file or link is left"
    at = {}
    for unit in of_before:
        ended = [(i, c) for i, c in enumerate(done.log) if c.startswith(("systemctl --user disable", "systemctl --user stop")) and unit in c.split()]
        stops = [i for i, c in ended if "stop" in c or "--now" in c]
        assert stops and [c for _, c in ended if "disable" in c], f"STK-12: {unit}: {ended}"
        at[unit] = min(stops)
        assert not [c for c in calls(done, "systemctl --user enable", "systemctl --user restart", "systemctl --user start") if unit in c], f"STK-01, STK-30: {unit} was registered or started"
    assert max(at[u] for u in SWEEP_UNITS) < min(at[u] for u in of_before if u not in SWEEP_UNITS), f"STK-12: the sweep's not first: {at}"
    assert (kept / "file").read_text() == "kept"
    assert "/workspace" not in done.stdout + done.stderr, "STK-20: it speaks of sessions it ends, and there is none"


# --- STK-19, STK-20, STK-12: the sessions of before ------------------------------------------------------------------------------------------------------------

def with_units(user, *names: str):
    """The user units of an earlier version, there: those named, else each service's; their folder."""
    units = user.user_units()
    units.mkdir(parents=True, exist_ok=True)
    for unit in names or OLD_UNITS:
        (units / unit).write_text("[Service]\nExecStart=/of/an/earlier/version\n")
    return units


class OfBefore:
    """The sandbox service of before part 4.3b2, played: it answers `list` and `stop` as it does, in version 2 of the wire at its address, or, as one of before stage 3 (`version=1`), a request of version 1 a connection, without a token, on `sessions/daemon.sock`, with nobody at its address until the stack is
    brought up. `live`: how many sessions run beside one that has ended. A session that is told to stop ends `takes` seconds later (None: never), and the record of its run goes half as long after that, as its hooks have run. `.log` what happened, in its order: ("stop", id), ("over", run) and what the broker and
    systemctl were asked by then."""

    def __init__(self, user, version: int, live: int = 2, takes: float | None = 1.0):
        self.user, self.takes, self.log, self.lock = user, takes, [], threading.Lock()
        self.sessions = {f"{n:08x}": {"id": f"{n:08x}", "ui": "chat", "run_id": f"{n:06x}", "key": f"widget/{n:06x}", "meta": {"project": f"widget-{n}", "kind": "run", "role": "", "branch": ""}, "started": 1.0, "exit": 0 if n == 0 else None, "status": "idle",
                                          "ready": True, "title": f"the title of {n}", "tool": None, "said": "", "cost": None, "context": None, "waiting": 0, "todos": [], "info": {}, "lost": False, "events": 1} for n in range(live + 1)}
        self.folder = user.home / STATE / "sessions"
        self.folder.mkdir(parents=True)
        (user.home / STATE).chmod(0o700), self.folder.chmod(0o700)
        for s in self.sessions.values():
            if s["exit"] is None:
                self.record(s).mkdir(parents=True)
                (self.record(s) / "run.json").write_text(json.dumps({"id": self.record(s).name, "args": {"env": {}}}))
        user.stack.answering.pop("sandbox").__exit__()
        self.threads, answer = [], user.stack._answer
        service = Service(user.home, "sandbox", {"hello": OP, "ping": OP, "list": OP, "stop": {**OP, "args": {"id": {"type": "string", "required": True}}}, "remove": {**OP, "args": {"id": {"type": "string", "required": True}}}}, answer=self.answer)
        if version == 2:
            user.stack.answering["sandbox"] = service.__enter__()
        else:
            self.server = socket.socket(socket.AF_UNIX)
            self.server.bind(str(self.folder / "daemon.sock"))
            self.server.listen(8)
            threading.Thread(target=self.version_1, daemon=True).start()

        def answered(op, *a):
            if op in CHANGES:
                self.note(op, "")
                if op == "stack.up" and "sandbox" not in user.stack.answering:
                    user.stack.answering["sandbox"] = service.__enter__()  # the new one, in its container
            return answer(op, *a)
        user.stack._answer = answered

    def record(self, s: dict):
        return self.folder / "runs" / f"{s['run_id']}-1a2b3c4d"

    def note(self, what: str, of: str) -> None:
        """What happened, and which units of the services' had been ended by then."""
        with self.lock:
            asked = [ln for ln in self.user.logfile.read_text().splitlines() if ln.startswith("systemctl --user") and {"stop", "disable", "--now", "kill"} & set(ln.split()) and any(u in ln for u in (*OLD_UNITS, EXECUTOR_UNIT)) and "enable" not in ln.split()]
            self.log.append((what, of, asked))

    def answer(self, request: dict):
        op, args = request.get("op"), request.get("args") or {}
        if op == "list":
            return {"ok": list(self.sessions.values())}
        if op == "stop":
            self.note("stop", args["id"])
            if self.takes is not None:
                self.threads.append(threading.Thread(target=self.ends, args=(self.sessions[args["id"]],), daemon=True))
                self.threads[-1].start()
            return {"ok": {}}
        return {"ok": None}

    def ends(self, s: dict) -> None:
        time.sleep(self.takes)
        s["exit"] = 0
        time.sleep(self.takes / 2)
        self.note("over", s["id"])
        (self.record(s) / "run.json").unlink()

    def version_1(self) -> None:
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            with conn, conn.makefile("rwb") as f:
                for line in f:
                    request = json.loads(line)
                    said = {"ok": {"service": "claude-sandbox-sandbox.service", "v": 1, "ops": {}}} if request["op"] == "hello" else self.answer(request) if request.get("v") == 1 and "token" not in request else \
                        {"error": {"kind": "bad_request", "message": "of another version"}}
                    f.write(json.dumps(said).encode() + b"\n")
                    f.flush()

    def did(self, what: str) -> list[int]:
        return [i for i, (w, _, _) in enumerate(self.log) if w == what]


OP = {"args": {}, "stream": False, "callers": ["driver"]}


@pytest.fixture
def before(host, short_tmp, request):
    """The host `user` has, its HOME's path short, as a user's is: a socket's address has room for 107 bytes."""
    host.home = short_tmp / "home"
    host.home.mkdir()
    return request.getfixturevalue("user")


@pytest.mark.parametrize("version", [2, 1], ids=["version 2 of the wire", "version 1, before stage 3"])
def test_STK_19_STK_20_STK_12_the_sessions_of_before_are_stopped_all_at_once_before_a_service_ends(before, version):
    """STK-19, STK-20, STK-12: two sessions run on the sandbox service of before, a third has ended: once the host image is built install.sh has it stop the two, both before the first has ended, and none twice; not before each has ended and its run's record is gone does it stop a service's unit, or the user's executor's, which the runs' exit hooks may need as well, or bring the stack up;
    it asks nothing. It prints one line that says that two sessions end and that what is not pushed from /workspace is lost, and after it each of the two by its id, project and title, and that it can be resumed; of the ended one nothing."""
    units, old = with_units(before, *OLD_UNITS, EXECUTOR_UNIT, *SWEEP_UNITS), OfBefore(before, version)
    done = ok(moved_over(before))
    order = [(what, of) for what, of, _ in old.log]
    assert sorted(of for what, of in order if what == "stop") == ["00000001", "00000002"], f"STK-19: told to stop were {order}"
    assert order[0][0] == "image.build" and max(old.did("stop")) < min(old.did("over")), f"STK-19: not once the image is built, or not all at once: {order}"
    assert len(old.did("over")) == 2 and max(old.did("over")) < min(old.did("stack.up")), f"STK-19: the stack was brought up while a run was ending: {order}"
    ended = {(what, of): asked for what, of, asked in old.log if what in ("stop", "over") and asked}
    assert not ended, f"STK-12, STK-19: a service's unit was ended while a session's hooks may ask it: {ended}"
    assert not [u for u in (*OLD_UNITS, EXECUTOR_UNIT, *SWEEP_UNITS) if (units / u).exists()], "STK-12: a unit of before is there still"
    lines = done.stdout.splitlines()
    [said] = [i for i, line in enumerate(lines) if "/workspace" in line] or [None]
    assert said is not None and re.search(r"\b2\b", lines[said]) and "lost" in lines[said], f"STK-20: {done.stdout[-2500:]}"
    for n in (1, 2):
        named = [i for i, line in enumerate(lines) if all(word in line for word in (f"0000000{n}", f"widget-{n}", f"the title of {n}"))]
        assert named and named[0] > said, f"STK-20: the session {n} is not named after that by its id, project and title:\n{done.stdout[-2500:]}"
    assert "resume" in done.stdout[done.stdout.index("/workspace"):] and "the title of 0" not in done.stdout, f"STK-20: {done.stdout[-2500:]}"


def test_STK_19_a_session_that_does_not_end_is_waited_for_120_s_and_no_longer(before):
    """STK-19: one session never ends: install.sh goes on 120 s after it asked: the units of before are ended and the stack is brought up, by whose sandbox service the rest is done (SBX-49); exit status 0."""
    units, old = with_units(before), OfBefore(before, 2, live=1, takes=None)
    asked, answer = [], old.answer
    before.stack.answering["sandbox"].reply = lambda r: (asked.append(time.monotonic()) if r.get("op") == "stop" else None) or answer(r)
    up, stack = [], before.stack._answer
    before.stack._answer = lambda op, *a: (up.append(time.monotonic()) if op == "stack.up" else None) or stack(op, *a)
    ok(moved_over(before))
    assert asked and up, f"STK-19: told to stop: {len(asked)}, brought up: {len(up)}"
    assert up[0] - asked[0] >= 115, f"STK-19: it waited {up[0] - asked[0]:.0f} s"
    assert not [u for u in OLD_UNITS if (units / u).exists()], "STK-12: a unit of before is there still"


def test_STK_19_an_old_service_that_does_not_answer_holds_nothing_up(before):
    """STK-19 ("and that service answers"), STK-12: the sandbox service's unit of before is there, and nothing answers, at its address or on its socket: install.sh ends the units and brings the stack up, whose sandbox service ends what is left (SBX-49); exit status 0."""
    units = with_units(before)
    old = OfBefore(before, 1)
    old.server.close()
    (old.folder / "daemon.sock").unlink()
    ok(moved_over(before))
    assert not old.did("stop") and old.did("stack.up") and not [u for u in OLD_UNITS if (units / u).exists()], old.log


def test_STK_19_an_install_after_the_update_ends_no_session(before):
    """STK-19, STK-12 ("when install.sh is to remove the sandbox service's systemd user unit"), SVC-38: no unit of the sandbox service's is there: the service that answers is the stack's: install.sh, with a new image to build, stops no session and speaks of none."""
    old = OfBefore(before, 2)
    done = ok(moved_over(before))
    assert old.did("image.build") and old.did("stack.up") and not old.did("stop"), f"STK-19: an update ended sessions: {old.log}"
    assert "/workspace" not in done.stdout, done.stdout[-1500:]


STOPS = {"no Docker broker": lambda u: u.stack.env.update(CLAUDE_SANDBOX_BROKER=str(u.tmp / "none.sock")), "no compose file": lambda u: setattr(u.stack, "template", None),
         "a compose file of before": lambda u: setattr(u.stack, "template", u.stack.template - 1), "an older engine": lambda u: setattr(u.stack, "engine", "27.5.1"),
         "a build that fails": lambda u: u.stack.fails.update({"image.build": {"exit": 1}}), "no lingering": lambda u: u.linger("no")}


@pytest.mark.parametrize("why", STOPS)
def test_STK_19_an_install_that_stops_before_the_image_is_built_ends_no_session(before, why):
    """STK-19 ("once the host image is built"), STK-09 ("before it ends a session"), STK-15, STK-05, SVC-04: install.sh stops, for each reason it may have before there is a new image: exit status 1, no session was told to stop, and the sandbox service's unit of before is as it was."""
    units, old = with_units(before), OfBefore(before, 2)
    STOPS[why](before)
    done = moved_over(before)
    assert done.returncode == 1, f"the check itself: with {why}: exit status {done.returncode}\n{done.stderr[-1500:]}"
    assert not old.did("stop"), f"STK-19: with {why} the sessions were ended for nothing: {old.log}"
    assert (units / SANDBOX_UNIT).exists() and not [c for c in calls(done, "systemctl --user stop", "systemctl --user disable") if SANDBOX_UNIT in c], f"STK-12: with {why} the unit was ended"
