"""Acceptance tests of the sweep of kept runs (REQUIREMENTS.md › Services: SVC-57..SVC-63, SVC-65, SVC-69, SVC-70; SBX-55),
through its one interface, `run.sh --sweep-runs` (SVC-61): its output, its exit status, and which
runs' records on this machine (~/.local/state/claude-sandbox/runs/<RUN_ID>.json, SET-82) are there
after it. The sweep runs in the sweep's container (`machine.sweeper`, a process of the test's: acceptance/sweeping.py), which
run.sh asks through the sandbox service; what goes over the wire for it: src/services/sandbox/tests/acceptance/test_sweep_requests.py.

The runs are real ones: started by the driver interface of a checkout of the test's own (against
the stand-in docker), which keeps each run's record (its project, the branch it works on, its parent:
SET-82, SET-83). The project's view comes from the test's polling service (the autouse daemon) over a
plugin of the test's own, `lister`, whose source answers what the file WORLD holds for the project
(its run items: an open pull request on a branch, status `pending`; a merged one, status `done`), or
fails where that is "fail" (POLL-39), or waits for the file GO where it says "wait".

A run is made a kept run (its last session deleted while an open item was listed on its branch,
SVC-54) by marking its record deleted (`mark_kept`): no command line deletes a session, and the web
UI's and the orchestrator's deletes need their whole drivers. The mark is the record's
`"deleted": true`, as the user fixed it (KEPT_MARK)."""
import contextlib
import json
import os
import signal
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest

from acceptance.checkout import checkout
from acceptance import sealed
from acceptance.sweeping import LINES, Sweeper
from acceptance.services import (ENVIRONMENT, Address, Wire, drop_block, needs_services, new_block, shown, token, where_to_look)
from support.harness import FakeDocker

KEPT_MARK = "deleted"  # the record's deleted mark (SVC-54): `"deleted": true`, as the user fixed it

LISTER = '''
import json, pathlib, time
WORLD = pathlib.Path({world!r})
GO = pathlib.Path({go!r})
CALLED = pathlib.Path({called!r})
def s(view):
    said = json.loads(WORLD.read_text()).get(view.project, {{}}) if WORLD.exists() else {{}}
    with open(CALLED, "a") as f:
        f.write(view.project + "\\n")
    if said == "fail":
        raise RuntimeError("lister broke for " + view.project)
    if said == "wait":
        end = time.time() + 80
        while not GO.exists() and time.time() < end:
            time.sleep(0.1)
        return {{}}
    return said
def register(api):
    api.source("s", 3600, s, timeout=90)
'''


def open_pr(branch: str, n: int = 1) -> dict:
    """An open pull request on `branch`, as a forge's source lists it: a run item not done."""
    return {"ref": f"#{n}", "title": f"pr {n}", "url": f"https://x/{n}", "branch": branch, "status": "pending"}


def merged_pr(branch: str, n: int = 1) -> dict:
    return {"ref": f"#{n}", "title": f"pr {n}", "url": f"https://x/{n}", "branch": branch, "note": "Merged",
            "status": "done", "status_text": "Merged"}


class Machine:
    """This machine: its settings (groups g; projects p and q of g, lister on; roles `c` and `lead`,
    lead orchestrating g), a checkout of the test's own, its runs and its sweep."""

    def __init__(self, sb, short_tmp, copy):
        self.sb, self.copy = sb, copy
        self.world, self.go, self.called = sb.tmp / "world.json", sb.tmp / "go", sb.tmp / "called"
        self.runs_dir = sb.home / ".local/state/claude-sandbox/runs"
        sb.env["TMPDIR"] = str(short_tmp)
        for name in ("RUN_ID", "RUN_DATE", "RESUME"):
            sb.env.pop(name, None)
        settings = sb.home / ".config/claude-sandbox"
        (settings / "groups").mkdir(parents=True, exist_ok=True)
        (settings / "projects").mkdir(exist_ok=True)
        (settings / "settings.json").write_text(json.dumps({"groups": ["g"], "agents": {"claude": {
            "homeMount": False, "profiles": [{"name": "p", "auth": "tok", "agentVersion": "1.2.3"}]}}}))
        (settings / "roles.json").write_text(json.dumps({"c": {}, "lead": {"groupSettings": {"g": {"orchestrates": True}}}}))
        (settings / "auth.json").write_text(json.dumps({"tok": {"type": "claude-token", "token": "t"}}))
        (settings / "auth.json").chmod(0o600)
        (settings / "groups/g.json").write_text(json.dumps({"agentProfile": "p"}))
        for project in ("p", "q"):
            (settings / f"projects/{project}.json").write_text(json.dumps(
                {"group": "g", "plugins": {"lister": {"enabled": True}}}))
        copy.plugin("lister", {"priority": 50, "scope": "project"},
                    LISTER.format(world=str(self.world), go=str(self.go), called=str(self.called)))
        self.say({})
        self.sweeper: Sweeper | None = None

    def swept_by(self, **extra) -> Sweeper:
        """The sweep's container (STK-30), started; `extra` in its environment."""
        self.sweeper = Sweeper(self.sb.home, self.sb._env(extra), root=self.copy.root).start()
        return self.sweeper

    def say(self, world: dict) -> None:
        """What lister's source answers, per project: {"p": {"run_items": […]}, "q": "fail", …}."""
        new = self.world.with_name("world.new")
        new.write_text(json.dumps(world))
        new.replace(self.world)

    def run(self, *args) -> subprocess.CompletedProcess:
        """A run of the checkout's driver interface, as a session starts it, done."""
        self.sb.docker()
        done = subprocess.run([*self.copy.command, *args], cwd=self.sb.cwd, env=self.sb._env({}),
                              capture_output=True, text=True, timeout=120, check=False)
        assert done.returncode == 0, f"the run {args} failed:\n{done.stdout}\n{done.stderr}"
        return done

    def started(self, run_id: str, *args) -> str:
        """A run created (`args`: run.sh's), its record there: its id."""
        self.run("--run-id", run_id, *args)
        assert self.record(run_id) is not None, f"run {run_id} kept no record in {self.runs_dir}"
        return run_id

    def record_file(self, run_id: str) -> Path:
        return self.runs_dir / f"{run_id}.json"

    def record(self, run_id: str):
        f = self.record_file(run_id)
        return json.loads(f.read_text()) if f.exists() else None

    def mark_kept(self, run_id: str) -> None:
        """The run kept after its last session was deleted (SVC-54): its record marked deleted."""
        found = self.record(run_id)
        found[KEPT_MARK] = True
        self.record_file(run_id).write_text(json.dumps(found))

    def kept(self, run_id: str, *args) -> str:
        self.started(run_id, *args)
        self.mark_kept(run_id)
        return run_id

    def there(self, *run_ids) -> dict:
        """Which of the runs still have a record on this machine."""
        return {r: self.record_file(r).exists() for r in run_ids}

    @property
    def sweep_argv(self) -> list:
        return [str(self.copy.root / "run.sh"), "--sweep-runs"]

    def sweep(self, timeout=180) -> subprocess.CompletedProcess:
        """`run.sh --sweep-runs` without a terminal, done; the sweep's container started where it is not."""
        if self.sweeper is None:
            self.swept_by()
        return subprocess.run(self.sweep_argv, cwd=self.sb.cwd, env=self.sb._env({}), stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=timeout, check=False)

    def sweep_started(self) -> subprocess.Popen:
        if self.sweeper is None:
            self.swept_by()
        return subprocess.Popen(self.sweep_argv, cwd=self.sb.cwd, env=self.sb._env({}), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def until_called(self, project: str, sweep: subprocess.Popen, within=60) -> None:
        """Until the sweep `sweep` has the polling service call lister's source for `project`."""
        end = time.monotonic() + within
        while time.monotonic() < end:
            if sweep.poll() is not None:
                raise AssertionError(f"SVC-57: run.sh --sweep-runs ended (exit {sweep.returncode}) without refreshing"
                                     f" project {project}:\n{sweep.stdout.read()}")
            if self.called.exists() and project in self.called.read_text().split():
                return
            time.sleep(0.1)
        raise AssertionError(f"lister's source was not called for {project} within {within} s")


@pytest.fixture
def machine(sb, short_tmp, credentials_service):  # noqa: F811  the fixture, by name
    needs_services()
    copy = checkout(sb.tmp / "checkout")
    if credentials_service is not None:  # the services' jobs (the polling service's sources) are that checkout's
        credentials_service.root = copy.root
    made = Machine(sb, short_tmp, copy)
    yield made
    if made.sweeper is not None:
        made.sweeper.stop()


def said(done) -> str:
    return (done.stdout or "") + (done.stderr or "")


# --- SVC-57, SVC-61: a project's kept runs, deleted for good where nothing open is on their branch ------

def test_SVC_57_SVC_61_the_sweep_deletes_for_good_the_kept_runs_with_nothing_open_on_their_branch(machine):
    """SVC-57, SVC-61: kept runs of project p on feature/open (an open pull request listed), on
    feature/merged (only a merged one, status done) and on feature/none (nothing listed): run.sh
    --sweep-runs, without a terminal, deletes for good the last two (their records gone), keeps the
    first, prints each run it deleted for good, and exits with status 0."""
    machine.say({"p": {"run_items": [open_pr("feature/open", 1), merged_pr("feature/merged", 2)]}})
    kept_open = machine.kept("a1a1a1", "--project", "p", "--role", "c", "--branch", "feature/open")
    merged = machine.kept("a2a2a2", "--project", "p", "--role", "c", "--branch", "feature/merged")
    nothing = machine.kept("a3a3a3", "--project", "p", "--role", "c", "--branch", "feature/none")
    done = machine.sweep()
    assert done.returncode == 0, f"SVC-61: exit {done.returncode}\n{said(done)}"
    assert machine.there(kept_open, merged, nothing) == {kept_open: True, merged: False, nothing: False}, \
        f"SVC-57: {said(done)}"
    assert merged in said(done) and nothing in said(done), f"SVC-61: the runs deleted for good not printed:\n{said(done)}"
    assert kept_open not in said(done).replace("feature/open", ""), \
        f"SVC-61: the run kept is printed as if deleted:\n{said(done)}"


def test_SVC_57_the_sweep_has_the_polling_service_refresh_the_project_first(machine):
    """SVC-57 (POLL-17): a first sweep keeps the run on feature/x (its pull request open); the pull
    request is merged meanwhile (lister's source says so now; its interval is an hour); a second sweep
    right after refreshes the project, sees nothing open on feature/x and deletes the run for good."""
    machine.say({"p": {"run_items": [open_pr("feature/x")]}})
    run = machine.kept("b1b1b1", "--project", "p", "--role", "c", "--branch", "feature/x")
    first = machine.sweep()
    assert first.returncode == 0, f"SVC-61: exit {first.returncode}\n{said(first)}"
    assert machine.there(run) == {run: True}, f"SVC-57: its pull request is open:\n{said(first)}"
    machine.say({"p": {"run_items": [merged_pr("feature/x")]}})
    second = machine.sweep()
    assert second.returncode == 0, f"SVC-61: exit {second.returncode}\n{said(second)}"
    assert machine.there(run) == {run: False}, f"SVC-57: the project was not refreshed:\n{said(second)}"


def test_SVC_57_the_sweep_leaves_runs_that_are_not_kept_alone(machine):
    """SVC-57: the sweep is of the kept runs alone: a run whose record is not marked deleted (its
    session listed), nothing on its branch, keeps its record; the kept one beside it goes."""
    machine.say({"p": {}})
    live = machine.started("c1c1c1", "--project", "p", "--role", "c", "--branch", "feature/live")
    kept = machine.kept("c2c2c2", "--project", "p", "--role", "c", "--branch", "feature/gone")
    done = machine.sweep()
    assert done.returncode == 0, f"SVC-61: exit {done.returncode}\n{said(done)}"
    assert machine.there(live, kept) == {live: True, kept: False}, f"SVC-57: {said(done)}"


# --- SVC-58, SVC-61: a view the sweep cannot trust ---------------------------------------------------------

def test_SVC_58_SVC_61_a_project_whose_source_failed_is_skipped_saying_why_and_the_next_project_swept(machine):
    """SVC-58, SVC-61 (POLL-39): lister's source fails for project p; a kept run of p with nothing on its
    branch is not deleted, the sweep says it skipped p and why, goes on with project q (whose kept run,
    nothing on its branch, it deletes for good) and exits with status 0."""
    machine.say({"p": "fail", "q": {}})
    on_p = machine.kept("d1d1d1", "--project", "p", "--role", "c", "--branch", "feature/p")
    on_q = machine.kept("d2d2d2", "--project", "q", "--role", "c", "--branch", "feature/q")
    done = machine.sweep()
    assert done.returncode == 0, f"SVC-61: exit {done.returncode}\n{said(done)}"
    assert machine.there(on_p, on_q) == {on_p: True, on_q: False}, f"SVC-58: {said(done)}"
    skipped = [line for line in said(done).splitlines() if " p" in f" {line}" and on_p not in line]
    assert skipped and any("fail" in line.lower() or "broke" in line.lower() for line in skipped), \
        f"SVC-61: the sweep did not say it skipped project p and why (its source failed):\n{said(done)}"


def test_SVC_61_SVC_58_the_polling_service_not_answering_deletes_nothing_and_exits_1(machine, credentials_service):
    """SVC-61, SVC-58: the polling service does not answer: the sweep deletes no kept run (nothing on
    its branch or not) and exits with status 1."""
    machine.say({"p": {}})
    run = machine.kept("e1e1e1", "--project", "p", "--role", "c", "--branch", "feature/e")
    assert credentials_service is not None and credentials_service.poll is not None, "no polling service to stop"
    credentials_service.poll.stop()
    done = machine.sweep()
    assert done.returncode == 1, f"SVC-61: exit {done.returncode}, not 1\n{said(done)}"
    assert "unknown argument" not in said(done).lower() and "usage" not in said(done).lower(), \
        f"SVC-61: run.sh does not take --sweep-runs:\n{said(done)}"
    assert "poll" in said(done).lower(), f"SVC-61: the sweep does not say the polling service did not answer:\n{said(done)}"
    assert machine.there(run) == {run: True}, f"SVC-58: {said(done)}"


# --- SVC-69: the runs' records cannot be read ----------------------------------------------------------------

def test_SVC_69_the_sweep_deletes_nothing_and_fails_while_the_sandbox_service_does_not_answer(machine, credentials_service):
    """SVC-69 (SVC-08, SBX-17): the sandbox service, which keeps the runs' records, does not answer: run.sh
    --sweep-runs fails, exit status 1, naming the service and where to look; the kept run with nothing on its branch
    has its record, still marked deleted, and is not said deleted."""
    machine.say({"p": {}})
    run = machine.kept("e2e2e2", "--project", "p", "--role", "c", "--branch", "feature/e")
    credentials_service.sandbox.stop()
    done = machine.sweep()
    assert machine.there(run) == {run: True}, f"SVC-69: deleted for good on a record that could not be read:\n{said(done)}"
    assert machine.record(run).get(KEPT_MARK) is True, machine.record(run)
    assert done.returncode == 1, f"SVC-69: exit {done.returncode}, not 1\n{said(done)}"
    assert "sandbox service" in said(done) and all(command in said(done) for command in where_to_look("sandbox")), \
        f"SVC-69: the message does not name the service and where to look:\n{said(done)}"
    assert run not in said(done), f"SVC-69: the run is said deleted:\n{said(done)}"


# --- SVC-59: an orchestrator run kept while a run it started is ------------------------------------------

def test_SVC_59_an_orchestrator_run_is_kept_while_its_kept_child_is_and_goes_with_it_in_one_sweep(machine):
    """SVC-59: lead's group run (no project) started run k on project p (its parent, SET-83), both kept.
    While k's pull request is open, the sweep keeps both; once it is merged, one sweep deletes k for
    good and then the orchestrator run too."""
    machine.say({"p": {"run_items": [open_pr("feature/k")]}})
    lead = machine.kept("f1f1f1", "--group", "g", "--role", "lead")
    child = machine.kept("f2f2f2", "--project", "p", "--role", "c", "--branch", "feature/k", "--parent", lead)
    first = machine.sweep()
    assert first.returncode == 0, f"SVC-61: exit {first.returncode}\n{said(first)}"
    assert machine.there(lead, child) == {lead: True, child: True}, f"SVC-59: {said(first)}"
    machine.say({"p": {"run_items": [merged_pr("feature/k")]}})
    second = machine.sweep()
    assert second.returncode == 0, f"SVC-61: exit {second.returncode}\n{said(second)}"
    assert machine.there(lead, child) == {lead: False, child: False}, \
        f"SVC-59: the orchestrator run is not deleted in the same sweep as its last kept child:\n{said(second)}"


def test_SVC_59_a_kept_orchestrator_run_whose_child_still_has_a_session_is_kept(machine):
    """SVC-59 (SVC-56): lead's kept group run started run m on p, which is not kept (its session
    listed, its record not marked) and has nothing on its branch: the sweep keeps lead (and m)."""
    machine.say({"p": {}})
    lead = machine.kept("f3f3f3", "--group", "g", "--role", "lead")
    child = machine.started("f4f4f4", "--project", "p", "--role", "c", "--branch", "feature/m", "--parent", lead)
    done = machine.sweep()
    assert done.returncode == 0, f"SVC-61: exit {done.returncode}\n{said(done)}"
    assert machine.there(lead, child) == {lead: True, child: True}, f"SVC-59: {said(done)}"


def test_SVC_59_a_kept_run_of_no_project_with_no_child_is_deleted_for_good(machine):
    """SVC-59: a kept group run started on no project, no run started by it: deleted for good."""
    lead = machine.kept("f5f5f5", "--group", "g", "--role", "lead")
    done = machine.sweep()
    assert done.returncode == 0, f"SVC-61: exit {done.returncode}\n{said(done)}"
    assert machine.there(lead) == {lead: False}, f"SVC-59: {said(done)}"
    assert lead in said(done), f"SVC-61: the run deleted for good not printed:\n{said(done)}"


# --- SVC-60, SVC-70, SVC-62: a resume during a sweep, of a run it is deleting, two sweeps at once -----------

def test_SVC_60_a_kept_run_resumed_while_the_sweep_runs_is_not_deleted(machine):
    """SVC-60 (SVC-66): a kept run of p, nothing on its branch; the sweep is refreshing p (lister's
    source waits); the run is resumed meanwhile (`--resume`, which clears its deleted mark); the
    refresh then answers nothing on its branch: the sweep keeps the run's record."""
    machine.say({"p": "wait"})
    run = machine.kept("a0a0a0", "--project", "p", "--role", "c", "--branch", "feature/r")
    sweep = machine.sweep_started()
    try:
        machine.until_called("p", sweep)
        machine.run("--resume", run)
        assert machine.record(run) is not None and not machine.record(run).get(KEPT_MARK), \
            f"SVC-66: the resumed run's record is still marked deleted: {machine.record(run)}"
        machine.go.touch()
        out, _ = sweep.communicate(timeout=180)
    finally:
        machine.go.touch()
        if sweep.poll() is None:
            sweep.kill()
    assert sweep.returncode == 0, f"SVC-61: exit {sweep.returncode}\n{out}"
    assert machine.there(run) == {run: True}, f"SVC-60: the run resumed during the sweep was deleted:\n{out}"


@contextlib.contextmanager
def held_at_forget_run(service):
    """While it lasts, a relay of the test's own listens at the address of `service` (a Daemon) and passes every request
    on to it, moved to another port, but forget_run: that one it never answers. Yields the event set once a forget_run has
    come."""
    told, over = threading.Event(), threading.Event()
    home, where = service.home, service.address
    own, spare = (home / ENVIRONMENT).read_text(), new_block()
    real = Address(("127.0.0.1", spare.ports[service.service]), service.service)

    def serve(plain):
        named = []

        def key(identity):  # it has the user's service key, as no attacker has: each end's handshake is with the relay (SEC-97)
            named.append(token(home, identity))
            return sealed.key(named[-1], service.service)
        with contextlib.suppress(OSError), plain, sealed.server(plain, key) as conn, Wire(real, named[-1], timeout=None) as onward:
            for line in conn.makefile("rb"):
                if json.loads(line)["op"] == "forget_run":
                    told.set()
                    over.wait()
                    return
                onward.send(line)
                if json.loads(line)["op"] == "hold_run":  # a stream: whatever comes, until either end goes
                    while (said := onward.recv_raw()):
                        conn.sendall(said)
                    return
                conn.sendall(onward.recv_raw())

    def accept():
        with contextlib.suppress(OSError):  # the listener closed
            while True:
                threading.Thread(target=serve, args=(listener.accept()[0],), daemon=True).start()

    service.stop()
    (home / ENVIRONMENT).write_text(own.replace(f"{service.service}={shown(where)}", f"{service.service}={shown(real)}"))
    service.start()  # its environment file's address, which it alone reads now (INST-90)
    listener = socket.create_server(where)
    try:
        threading.Thread(target=accept, daemon=True).start()
        yield told
    finally:
        over.set()
        with contextlib.suppress(OSError):
            listener.shutdown(socket.SHUT_RDWR)
        listener.close()
        service.stop()
        (home / ENVIRONMENT).write_text(own)
        service.start()
        drop_block(spare)


def test_SVC_70_a_run_the_sweep_is_deleting_for_good_is_not_resumed(machine, credentials_service):
    """SVC-70 (SVC-57): the sweep's container, deleting a kept run of p for good, is killed as it tells the plugin data service so,
    which leaves the run's record marked by it, whatever the mark is; `--resume` of the run then says that the run is
    being deleted for good and cannot be resumed, exit status 1, creates and starts no container, and leaves the
    record as it was."""
    machine.say({"p": {}})
    run = machine.kept("a7a7a7", "--project", "p", "--role", "c", "--branch", "feature/z")
    machine.swept_by()
    with held_at_forget_run(credentials_service.data) as told:
        sweep = subprocess.Popen(machine.sweep_argv, cwd=machine.sb.cwd, env=machine.sb._env({}), stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
        try:
            end = time.monotonic() + 120
            while not told.wait(0.2) and sweep.poll() is None and time.monotonic() < end:
                pass
        finally:
            machine.sweeper.kill()
            with contextlib.suppress(ProcessLookupError):
                os.killpg(sweep.pid, signal.SIGKILL)
            out, _ = sweep.communicate(timeout=30)
        assert told.is_set(), f"SVC-57: the sweep told the plugin data service of no run deleted for good:\n{out}"
    assert machine.there(run) == {run: True}, f"SVC-70: the record is gone before every service was told:\n{out}"
    before = machine.record_file(run).read_bytes()
    docker = FakeDocker(machine.sb.tmp / "fake-docker")

    def containers() -> list:
        return [c for c in docker.calls() if c[0] in ("create", "start", "run")]
    had = containers()
    done = subprocess.run([*machine.copy.command, "--resume", run], cwd=machine.sb.cwd, env=machine.sb._env({}),
                          capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 1, f"SVC-70: resumed, exit {done.returncode}, though the sweep is deleting it:\n{said(done)}"
    assert "being deleted for good" in said(done) and "cannot be resumed" in said(done), f"SVC-70: {said(done)}"
    assert containers() == had, f"SVC-70: a container was made or started: {containers()[len(had):]}"
    assert machine.record_file(run).read_bytes() == before, f"SVC-70: the record was changed: {before!r}, now {machine.record(run)}"


def test_SVC_62_a_second_sweep_while_one_runs_says_so_deletes_nothing_and_exits_0(machine):
    """SVC-62: a sweep is refreshing p (lister's source waits); `run.sh --sweep-runs` run meanwhile
    says that another sweep runs, deletes nothing (q's kept run, nothing on its branch, is still there)
    and exits with status 0."""
    machine.say({"p": "wait", "q": {}})
    on_p = machine.kept("b0b0b0", "--project", "p", "--role", "c", "--branch", "feature/p")
    on_q = machine.kept("b9b9b9", "--project", "q", "--role", "c", "--branch", "feature/q")
    first = machine.sweep_started()
    try:
        machine.until_called("p", first)
        if not machine.there(on_q)[on_q]:
            pytest.skip("the first sweep took project q before p; the second's deleting nothing is not seen")
        second = machine.sweep(timeout=60)
        still = machine.there(on_q, on_p)  # before GO: once released, the first sweep may rightly delete p's (SVC-57)
    finally:
        machine.go.touch()
        first.communicate(timeout=180) if first.poll() is None else None
    assert second.returncode == 0, f"SVC-62: exit {second.returncode}\n{said(second)}"
    assert still == {on_q: True, on_p: True}, f"SVC-62: the second sweep deleted a run:\n{said(second)}"
    text = said(second).lower()
    assert "sweep" in text and any(w in text for w in ("already", "another", "running", "runs")), \
        f"SVC-62: the second sweep does not say that another sweep runs:\n{said(second)}"


# --- SVC-61, SBX-55, SVC-63: the sweep's container ------------------------------------------------------------------------

def test_SVC_61_SBX_55_SVC_65_without_the_sweeps_container_nothing_is_swept_and_run_sh_says_where_to_look(machine):
    """SVC-61, SBX-55, SVC-65: no sweep's container is connected: run.sh, which sweeps nothing itself, ends with status 1 after the 10 s one may take to connect, naming the command that shows its lines; the kept run with nothing on its branch is there still. With the
    container there, the next one deletes it."""
    machine.say({"p": {}})
    run = machine.kept("ab0001", "--project", "p", "--role", "c", "--branch", "feature/a")
    began = time.monotonic()
    done = subprocess.run(machine.sweep_argv, cwd=machine.sb.cwd, env=machine.sb._env({}), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120, check=False)
    took = time.monotonic() - began
    assert machine.there(run) == {run: True}, f"SVC-65: run.sh swept by itself:\n{said(done)}"
    assert done.returncode == 1 and LINES in said(done), f"SVC-61, SBX-55: exit {done.returncode}\n{said(done)}"
    assert took >= 9, f"SBX-55: given up after {took:.1f} s, though a container that was just made anew may take 10 s to connect"
    done = machine.sweep()
    assert done.returncode == 0 and machine.there(run) == {run: False}, f"SVC-61: exit {done.returncode}\n{said(done)}"


def test_SVC_61_AGT_81_a_deletion_that_reported_a_failure_is_exit_status_1(machine):
    """SVC-61 (AGT-81): the claude agent's forget-run hook raises as the kept run is deleted for good: what failed is printed, and the exit status is 1; the run is gone."""
    file = machine.copy.root / "agents/claude/agent.py"
    file.write_text(file.read_text() + "\n_as_shipped = register\n\n\ndef register(api):\n    _as_shipped(api)\n    api.forget_run(_fails)\n\n\ndef _fails(run_id):\n    raise RuntimeError('its shelf is locked')\n")
    machine.say({"p": {}})
    run = machine.kept("ab0002", "--project", "p", "--role", "c", "--branch", "feature/b")
    done = machine.sweep()
    assert "its shelf is locked" in said(done) and machine.there(run) == {run: False}, f"AGT-81: {said(done)}"
    assert done.returncode == 1, f"SVC-61: exit {done.returncode}\n{said(done)}"


FAKETIME = next((p for p in (os.environ.get("FAKETIME_LIB"), "/usr/lib/x86_64-linux-gnu/faketime/libfaketimeMT.so.1", "/usr/lib/aarch64-linux-gnu/faketime/libfaketimeMT.so.1") if p and os.path.exists(p)), None)


def test_SVC_63_the_sweeps_container_sweeps_by_itself_within_an_hour_of_its_start_and_once_every_hour(machine):
    """SVC-63: nobody asks for a sweep; the container's clock goes 60 times as fast (libfaketime), so that its hour is a minute: a kept run with nothing on its branch is deleted for good, and one that is kept after that too, at the next hour's; and it sweeps no more often than that: between two
    sweeps lies more than half of its hour."""
    if FAKETIME is None:
        assert not os.environ.get("CI"), "libfaketime is missing: CI installs it (apt-get install faketime)"
        pytest.skip("no libfaketime: apt-get install faketime, or name it in FAKETIME_LIB")
    machine.say({"p": {}})
    first = machine.kept("ab0003", "--project", "p", "--role", "c", "--branch", "feature/c")
    machine.swept_by(LD_PRELOAD=FAKETIME, FAKETIME="+0 x60")
    gone = []
    for run in (first, "ab0004"):
        if run != first:
            machine.kept(run, "--project", "p", "--role", "c", "--branch", "feature/d")
        end = time.monotonic() + 300  # five of its hours: a request that its fast clock gives up on is made again in the next
        while machine.there(run)[run] and time.monotonic() < end:
            assert machine.sweeper.answers(), f"SVC-63: the sweep's container ended:\n{machine.sweeper.said()}"
            time.sleep(0.5)
        assert machine.there(run) == {run: False}, f"SVC-63: not swept within five of its hours:\n{machine.sweeper.said()[-2500:]}"
        gone.append(time.monotonic())
    assert gone[1] - gone[0] > 25, f"SVC-63: two sweeps within {gone[1] - gone[0]:.0f} s of its hour of 60"


# --- SVC-65: only the sweep deletes a kept run for good -----------------------------------------------------

def test_SVC_65_a_kept_run_outlives_other_runs_and_the_polling_service_and_only_the_sweep_deletes_it(machine):
    """SVC-65: a kept run of p, nothing on its branch: another run of p started and ended deletes it
    not; `run.sh --sweep-runs` then does."""
    machine.say({"p": {}})
    kept = machine.kept("c0c0c0", "--project", "p", "--role", "c", "--branch", "feature/old")
    machine.started("c9c9c9", "--project", "p", "--role", "c", "--branch", "feature/new")
    assert machine.there(kept) == {kept: True}, "SVC-65: a kept run deleted other than by the sweep"
    done = machine.sweep()
    assert done.returncode == 0, f"SVC-61: exit {done.returncode}\n{said(done)}"
    assert machine.there(kept) == {kept: False}, f"SVC-57: {said(done)}"
