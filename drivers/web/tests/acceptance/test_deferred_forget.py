"""Acceptance tests of a run kept after its last session is deleted (deferred forget): REQUIREMENTS.md ›
Services › SVC-53..SVC-56, SVC-66, Agents › AGT-79, and Settings › SET-86 (the branch a run works on
where its record keeps none).

Through the web UI's delete of a run's last session (DELETE /api/sessions/{id}, WEB-104), in a HOME of
the test's own where the services run as their units start them (the polling service among them, from
a checkout of the test's own holding a plugin `lister` whose source lists what the test says): the run
itself was created by the driver interface's run of that checkout (on the stand-in docker), which
leaves its record at ~/.local/state/claude-sandbox/runs/<RUN_ID>.json; its session in the web server
is a chat on the stand-in run.sh resuming that run. Whether a run is kept or deleted for good is seen in
its record (kept: still there; deleted for good: gone, SVC-53) and in whether `run.sh --resume` of it
goes on (SVC-66) or is refused for want of its kept branch (SET-81). "Marked deleted" is the record's
`"deleted": true`, as the user fixed it."""
import json
import os
import shutil
import time

import pytest
from acceptance.services import host_environment
from support.web import STUB

from acceptance.checkout import checkout
from domain import sessions, state
from interfaces.driver.host import runs, views
from acceptance.services import needs_services

BRANCH = "feature/zz9"
PROJECT = "p"

# The plugin `lister`: its source answers what the answer file holds: "fail" (the call raises), an item
# {"branch", "status"} (a pull request on that branch: status "ok" open, "done" merged), else nothing.
LISTER = '''
import json, pathlib
ANSWER = pathlib.Path({answer!r})
def s(view):
    said = json.loads(ANSWER.read_text()) if ANSWER.exists() else "none"
    if said == "fail":
        raise RuntimeError("lister broke")
    items = [{{"title": "the PR", "url": "https://x/pull/1", "ref": "#1", **said}}] if isinstance(said, dict) else []
    return {{"lists": [{{"title": "Pull requests", "items": items}}]}}
def register(api):
    api.source("s", 3600, s)
'''

OPEN = {"branch": BRANCH, "status": "ok"}  # an open pull request on BRANCH
MERGED = {"branch": BRANCH, "status": "done"}


class Machine:
    """This machine: its settings (group g of project p, lister switched on for p; roles r, and lead,
    which orchestrates g), its services in sb's HOME, a run of the test's checkout (`.run(*args)`), a
    session of the web server on a run (`.session(run_id, …)`) and its delete (`.delete(s)`)."""

    def __init__(self, sb, tmp_path, monkeypatch, credentials_service):
        self.sb = sb
        self.copy = checkout(sb.tmp / "checkout")
        credentials_service.root = self.copy.root
        self.answer_file = sb.tmp / "answer.json"
        self.copy.plugin("lister", {"scope": "project", "priority": 50},
                         LISTER.format(answer=str(self.answer_file)))
        # An agent `marker` beside the shipped ones, which no run runs: its forget-run hook (AGT-79) logs
        # each RUN_ID it is handed to `forgot`, as every agent's is handed a run deleted for good.
        self.forgot = sb.tmp / "forgot"
        self.copy.agent("marker", {"name": "marker", "title": "Marker", "scope": "project", "section": "agents"},
                        f"def register(api):\n    api.forget_run(lambda run_id: open({str(self.forgot)!r}, 'a').write(run_id + '\\n'))\n")
        sb.roots(agents_dir=self.copy.agents)
        settings = sb.home / ".config/claude-sandbox"
        (settings / "groups").mkdir(parents=True, exist_ok=True)
        (settings / "projects").mkdir(exist_ok=True)
        (settings / "settings.json").write_text(json.dumps({"groups": ["g"], "agents": {"claude": {
            "homeMount": False, "profiles": [{"name": "p", "auth": "tok", "agentVersion": "1.2.3"}]}}}))
        (settings / "roles.json").write_text(json.dumps({"r": {}, "lead": {"groupSettings": {"g": {"orchestrates": True}}}}))
        (settings / "auth.json").write_text(json.dumps({"tok": {"type": "claude-token", "token": "t"}}))
        (settings / "auth.json").chmod(0o600)
        (settings / "groups/g.json").write_text(json.dumps({"agentProfile": "p"}))
        (settings / f"projects/{PROJECT}.json").write_text(json.dumps(
            {"group": "g", "repo": "https://example.com/o/p.git", "plugins": {"lister": {"enabled": True}}}))
        for name in ("RUN_ID", "RUN_DATE", "RESUME"):
            sb.env.pop(name, None)
        sb.env["TMPDIR"] = str(sb.tmp)
        # The web server in this process: this machine's HOME, its polling service and its settings.
        stub = tmp_path / "stub/run.sh"
        stub.parent.mkdir()
        shutil.copy(STUB, stub)
        stub.chmod(0o755)
        monkeypatch.setattr(runs, "command", lambda: [str(stub)])
        monkeypatch.setattr(views, "JOB", self.copy.job)
        monkeypatch.setenv("HOME", str(sb.home))
        monkeypatch.delenv("SANDBOX_SETTINGS_DIR", raising=False)
        monkeypatch.delenv("XDG_STATE_HOME", raising=False)
        monkeypatch.setenv("PATH", sb.env["PATH"])
        monkeypatch.setenv("STUB_BOOT", "0.05")
        host_environment(sb.home, os.environ)
        self.started = []
        self.monkeypatch = monkeypatch

    def answer(self, what):
        self.answer_file.write_text(json.dumps(what))

    def run(self, *args):
        """A run of the test's checkout (the driver interface's run, run.sh's), on the stand-in docker."""
        import subprocess
        self.sb.docker()
        done = subprocess.run([*self.copy.command, *args], cwd=self.sb.cwd, env=self.sb._env({}),
                              capture_output=True, text=True, timeout=120, check=False)
        for name in ("FAKE_DOCKER", "DOCKER_HOST"):  # the server's stop of a session asks the same docker
            self.monkeypatch.setenv(name, self.sb.env[name])
        return done

    def created(self, *args):
        done = self.run(*args)
        assert done.returncode == 0, f"exit {done.returncode}\n{done.stdout}\n{done.stderr}"
        return done

    def forgotten(self):
        """The RUN_IDs the agents' forget-run hooks were handed (AGT-79)."""
        return self.forgot.read_text().split() if self.forgot.exists() else []

    def record(self, run_id):
        path = self.sb.home / ".local/state/claude-sandbox/runs" / f"{run_id}.json"
        return json.loads(path.read_text()) if path.is_file() else None

    def session(self, run_id, project=PROJECT, group=None):
        """The web server's session of run `run_id` (a chat on the stand-in run.sh), up."""
        s = sessions.start(project, "resume", run_id, group=group)
        self.started.append(s)
        for _ in range(500):
            with state.lock:
                if s.run_id == run_id:
                    break
            time.sleep(0.02)
        return s

    def delete(self, s):
        """The web UI's delete of session s: what failed."""
        from api.sessions import delete_session
        return delete_session(s.id)["failed"]

    def refreshed(self):
        """The project's view, its sources called again (POLL-17): what the delete would look at."""
        return views.connect(env=dict(os.environ)).refresh(PROJECT)


@pytest.fixture
def machine(sb, tmp_path, monkeypatch, credentials_service):
    needs_services()
    m = Machine(sb, tmp_path, monkeypatch, credentials_service)
    yield m
    for s in list(state.sessions.values()):
        try:
            s.stop()
        except Exception:  # noqa: BLE001  gone already
            pass
    state.sessions.clear()


def resumable(machine, run_id, *args):
    """Whether `run.sh --resume run_id` goes on (not refused for want of the run's kept branch, SET-81)."""
    done = machine.run(*args, "--resume", run_id)
    return done.returncode == 0, done.stdout + done.stderr


# --- SVC-53: nothing keeps it: deleted for good -------------------------------------------------------------

def test_SVC_53_AGT_79_no_open_item_on_its_branch_the_run_is_deleted_for_good(machine):
    """SVC-53 (AGT-79): run 0a1c01 on feature/zz9, its project's view listing a merged (done) pull request
    on that branch alone: its last session deleted, the run is deleted for good: its record gone, so it
    can no longer be resumed (SET-81)."""
    machine.answer(MERGED)
    machine.created("--project", PROJECT, "--run-id", "0a1c01", "--branch", BRANCH)
    s = machine.session("0a1c01")
    assert machine.delete(s) == []
    assert machine.record("0a1c01") is None, f"SVC-53: the run's record is still there: {machine.record('0a1c01')}"
    assert "0a1c01" in machine.forgotten(), "AGT-79: the agents' forget-run hooks were not run for the run deleted for good"


# --- SVC-54: an open item on its branch keeps it --------------------------------------------------------------

def test_SVC_54_an_open_pull_request_on_its_branch_keeps_the_run_marked_deleted(machine):
    """SVC-54: run 0a1c02 works on feature/zz9 (run.sh --branch, its record's, SET-82); its project's
    view lists an open pull request on feature/zz9: its last session deleted, the run is kept: its
    record still there, marked deleted (something added to it), and nothing told it is gone for good."""
    machine.answer(OPEN)
    machine.created("--project", PROJECT, "--run-id", "0a1c02", "--branch", BRANCH)
    s = machine.session("0a1c02")
    machine.delete(s)
    kept = machine.record("0a1c02")
    assert kept is not None, "SVC-54: the run's record is gone though an open pull request is on its branch"
    assert kept.get("deleted") is True, f"SVC-54: the kept run's record is not marked deleted (\"deleted\": true): {kept}"


def test_SVC_54_AGT_79_a_kept_run_is_handed_to_no_agents_forget_run_hook(machine):
    """SVC-54, AGT-79: run 0a1c07 kept (an open pull request on its branch) after its last session was
    deleted: no agent's forget-run hook is run with its RUN_ID (it is not deleted for good), and its
    record is still there."""
    machine.answer(OPEN)
    machine.created("--project", PROJECT, "--run-id", "0a1c07", "--branch", BRANCH)
    machine.delete(machine.session("0a1c07"))
    assert "0a1c07" not in machine.forgotten(), "AGT-79, SVC-54: the kept run was handed to the agents' forget-run hooks"
    assert machine.record("0a1c07") is not None, "SVC-54: the run's record is gone though an open pull request is on its branch"


def test_SVC_54_SVC_66_a_kept_run_can_be_resumed_and_its_deleted_mark_is_cleared(machine):
    """SVC-54, SVC-66: run 0a1c03 kept (an open pull request on its branch) after its last session was
    deleted; `run.sh --resume 0a1c03` goes on (not refused as a run of no kept branch, SET-81), and its
    record's deleted mark (what the keep added to it) is cleared."""
    machine.answer(OPEN)
    machine.created("--project", PROJECT, "--run-id", "0a1c03", "--branch", BRANCH)
    machine.delete(machine.session("0a1c03"))
    kept = machine.record("0a1c03")
    assert kept is not None, "SVC-54: the run's record is gone though an open pull request is on its branch"
    ok, said = resumable(machine, "0a1c03", "--project", PROJECT)
    assert ok, f"SVC-66: the kept run could not be resumed:\n{said}"
    after = machine.record("0a1c03")
    assert kept.get("deleted") is True, f"SVC-54: the kept run's record is not marked deleted (\"deleted\": true): {kept}"
    assert not after.get("deleted"), f"SVC-66: the deleted mark is still on the resumed run's record: {after}"


def test_SVC_54_an_open_pull_request_on_another_branch_keeps_nothing(machine):
    """SVC-54 (SVC-53): the open pull request is on feature/zz9, run 0a1c04 works on its own branch:
    its last session deleted, it is deleted for good (its record gone)."""
    machine.answer(OPEN)
    machine.created("--project", PROJECT, "--run-id", "0a1c04")
    machine.delete(machine.session("0a1c04"))
    assert machine.record("0a1c04") is None, f"SVC-54: kept for another branch's pull request: {machine.record('0a1c04')}"


# --- SVC-55: a view it cannot trust keeps it ------------------------------------------------------------------

def test_SVC_55_a_failed_source_keeps_the_run(machine):
    """SVC-55: run 0a1c05 on feature/zz9; its project's source's last call failed (POLL-39): its last
    session deleted, the run is kept (its record there): a failed view never counts as listing nothing."""
    machine.answer("fail")
    machine.created("--project", PROJECT, "--run-id", "0a1c05", "--branch", BRANCH)
    machine.delete(machine.session("0a1c05"))
    assert machine.record("0a1c05") is not None, "SVC-55: deleted for good on a view whose source failed"


def test_SVC_55_a_polling_service_that_does_not_answer_keeps_the_run(machine, credentials_service):
    """SVC-55: run 0a1c06 on feature/zz9; the polling service does not answer: its last session
    deleted, the run is kept (its record there)."""
    machine.answer("none")
    machine.created("--project", PROJECT, "--run-id", "0a1c06", "--branch", BRANCH)
    s = machine.session("0a1c06")
    credentials_service.poll.stop()
    machine.delete(s)
    assert machine.record("0a1c06") is not None, "SVC-55: deleted for good while the polling service did not answer"


# --- SVC-56: a kept child keeps its parent ---------------------------------------------------------------------

def test_SVC_56_a_kept_child_run_keeps_its_orchestrator_run(machine):
    """SVC-56: orchestrator run 0a1c10 (group g as lead) started run 0a1c11 (--parent 0a1c10, on
    feature/zz9); 0a1c11's last session deleted while an open pull request is on its branch (kept,
    SVC-54); then 0a1c10's last session deleted: 0a1c10 is kept too (its record there), as a run it
    started is."""
    machine.answer(OPEN)
    machine.created("--group", "g", "--role", "lead", "--run-id", "0a1c10")
    machine.created("--project", PROJECT, "--run-id", "0a1c11", "--branch", BRANCH, "--parent", "0a1c10")
    child = machine.session("0a1c11")
    machine.delete(child)
    assert machine.record("0a1c11") is not None, "SVC-54: the child run is not kept"
    parent = machine.session("0a1c10", project="", group="g")
    machine.delete(parent)
    assert machine.record("0a1c10") is not None, "SVC-56: the orchestrator run deleted for good while a run it started is kept"


def test_SVC_56_a_listed_session_of_a_child_run_keeps_its_orchestrator_run(machine):
    """SVC-56: orchestrator run 0a1c12 (group g as lead) started run 0a1c13 (--parent 0a1c12, on its
    own branch, no open item on it), whose session is still listed; 0a1c12's last session deleted (the
    child's session not deleted with it): 0a1c12 is kept (its record there) while 0a1c13 has a record."""
    machine.answer(OPEN)
    machine.created("--group", "g", "--role", "lead", "--run-id", "0a1c12")
    machine.created("--project", PROJECT, "--run-id", "0a1c13", "--parent", "0a1c12")
    machine.session("0a1c13")
    machine.delete(machine.session("0a1c12", project="", group="g"))
    assert machine.record("0a1c13") is not None, "the child run, its session listed, lost its record"
    assert machine.record("0a1c12") is not None, \
        "SVC-56: the orchestrator run deleted for good while a run it started has a record"


def test_SVC_56_with_no_child_left_the_orchestrator_run_is_deleted_for_good(machine):
    """SVC-56 (SVC-53): orchestrator run 0a1c14 started run 0a1c15 (on its own branch, no open item on
    it); 0a1c15's last session deleted (deleted for good), then 0a1c14's: 0a1c14 is deleted for good."""
    machine.answer(OPEN)
    machine.created("--group", "g", "--role", "lead", "--run-id", "0a1c14")
    machine.created("--project", PROJECT, "--run-id", "0a1c15", "--parent", "0a1c14")
    machine.delete(machine.session("0a1c15"))
    machine.delete(machine.session("0a1c14", project="", group="g"))
    assert machine.record("0a1c15") is None and machine.record("0a1c14") is None, \
        f"SVC-56: kept with nothing keeping them: {machine.record('0a1c14')} {machine.record('0a1c15')}"


# --- SET-86: a record of no branch it works on ------------------------------------------------------------------

def test_SET_86_SVC_54_a_record_of_no_working_branch_is_matched_on_its_own_branch(machine):
    """SET-86 (SVC-54): run 0a1c20 created on its own branch, its record then cut back to what runs kept
    before SET-82 (agent, profile, model, effort, created, its own branch name, services); an open pull
    request on that own branch: its last session deleted, the run is kept (the branch it works on
    taken as its own branch)."""
    machine.created("--project", PROJECT, "--run-id", "0a1c20")
    record = machine.record("0a1c20")
    own = record["branch"]
    path = machine.sb.home / ".local/state/claude-sandbox/runs/0a1c20.json"
    path.write_text(json.dumps({k: v for k, v in record.items()
                                if k in ("agent", "profile", "model", "effort", "created", "branch", "services")}))
    machine.answer({"branch": own, "status": "ok"})
    machine.delete(machine.session("0a1c20"))
    assert machine.record("0a1c20") is not None, "SET-86: an open pull request on the run's own branch did not keep it"


