"""Acceptance tests of a run's record on the host: REQUIREMENTS.md › Settings › Run branch, SET-82..SET-87
(what a run's record keeps: its project, the branch it works on, its role, its parent run and the time it
was last started; a resumed run's role and parent taken from it), and › Services, SBX-17, SVC-10 and SVC-69 (the
sandbox service keeps it; a record that cannot be read is an error).

Through a run as a session starts it (the driver interface's run), on this machine's settings directory,
against the stand-in docker: the record it leaves at ~/.local/state/claude-sandbox/runs/<RUN_ID>.json,
what the run says ("🎭 Role: …") and the sandbox's environment (ROLE_BRIEFING, which tells a run another
run started of that run). The requirements name no key of the record: the tests look for the values
(a project, a branch, a role, a run id of names no other field holds), wherever the record keeps them."""
import datetime
import json
import os
import stat
import time

import pytest

from acceptance.services import SANDBOX, STATE, ask, manifest
from interfaces.driver.host import records

PROJECT = "projx7"  # names no other field of a record holds
BRANCH = "feature/zz9"
ROLE = "reviewerq3"
PARENT = "0c0c0c"


def record_of(configured, run_id) -> dict:
    path = configured.sb.home / ".local/state/claude-sandbox/runs" / f"{run_id}.json"
    assert path.is_file(), f"no record of run {run_id} at {path}"
    return json.loads(path.read_text())


def flat(data, path=()) -> dict:
    """Every leaf of a record, by its path of keys."""
    if isinstance(data, dict):
        return {p: v for k, v in data.items() for p, v in flat(v, (*path, k)).items()}
    if isinstance(data, list):
        return {p: v for i, v in enumerate(data) for p, v in flat(v, (*path, i)).items()}
    return {path: data}


def paths_of(record, value) -> set:
    return {p for p, v in flat(record).items() if v == value}


def moment(value):
    """The time a leaf says, where it is a time of day (an epoch in s or ms, an ISO date and time), else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        for scale in (1, 1000):
            try:
                at = datetime.datetime.fromtimestamp(value / scale, datetime.timezone.utc)
            except (OverflowError, OSError, ValueError):
                continue
            if 2020 <= at.year <= 2100:
                return at
        return None
    if isinstance(value, str) and ("T" in value or ":" in value):
        try:
            at = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return at if at.tzinfo else at.replace(tzinfo=datetime.timezone.utc)
    return None


def near_now(record) -> dict:
    now = datetime.datetime.now(datetime.timezone.utc)
    return {p: at for p, v in flat(record).items() if (at := moment(v)) and abs((now - at).total_seconds()) < 600}


def setup(configured):
    configured.projects = {PROJECT: {"group": "g"}}
    configured.roles = {"r": {}, ROLE: {}, "lead": {"groupSettings": {"g": {"orchestrates": True}}}}
    return configured


# --- SET-82: the project and the branch the run works on ------------------------------------------------

def test_SET_82_a_projects_run_keeps_its_project_and_the_branch_it_works_on(configured):
    """SET-82: `--project projx7 --branch feature/zz9`, created: its record keeps the project projx7 and
    the branch it works on, feature/zz9 (the branch run.sh --branch names), beside its own branch name."""
    setup(configured)
    configured.run("--project", PROJECT, "--run-id", "0a1b50", "--branch", BRANCH).ok()
    record = record_of(configured, "0a1b50")
    assert paths_of(record, PROJECT), f"SET-82: the run's project is not in its record: {record}"
    assert paths_of(record, BRANCH), f"SET-82: the branch the run works on is not in its record: {record}"


def test_SET_82_a_projects_run_and_a_groups_run_on_a_project_keep_them_alike(configured):
    """SET-82: a project's run and a project group's run started on that project (ORC-231), each on
    feature/zz9: both records keep the project and the branch the run works on, and alike (where one
    keeps them, the other does)."""
    setup(configured)
    configured.run("--project", PROJECT, "--run-id", "0a1b51", "--branch", BRANCH).ok()
    configured.run("--group", "g", "--project", PROJECT, "--role", "lead", "--run-id", "0a1b52", "--branch", BRANCH).ok()
    own, group = record_of(configured, "0a1b51"), record_of(configured, "0a1b52")
    for value, what in ((PROJECT, "project"), (BRANCH, "branch the run works on")):
        assert paths_of(own, value) and paths_of(own, value) & paths_of(group, value), \
            f"SET-82: the {what} kept alike for a project's run and a project group's run:\n{own}\n{group}"


def test_SET_82_without_branch_the_branch_it_works_on_is_its_own_branch_kept_as_such(configured):
    """SET-82: no --branch: the branch the run works on is its own branch name (RUN_BRANCH, SET-80): kept
    where the run of feature/zz9 keeps the branch it works on."""
    setup(configured)
    configured.run("--project", PROJECT, "--run-id", "0a1b53", "--branch", BRANCH).ok()
    done = configured.run("--project", PROJECT, "--run-id", "0a1b54").ok()
    on = paths_of(record_of(configured, "0a1b53"), BRANCH)
    assert on, f"SET-82: the branch the run works on is not in its record: {record_of(configured, '0a1b53')}"
    own = record_of(configured, "0a1b54")
    assert on & paths_of(own, done.env["RUN_BRANCH"]), \
        f"SET-82: the run's own branch ({done.env['RUN_BRANCH']}) kept as the branch it works on: {own}"


# --- SET-83: its role and its parent ---------------------------------------------------------------------

def test_SET_83_a_run_keeps_its_role_and_its_parent_run(configured):
    """SET-83: `--role reviewerq3 --parent 0c0c0c`, created: its record keeps the role and the parent run's
    RUN_ID."""
    setup(configured)
    configured.run("--project", PROJECT, "--role", ROLE, "--parent", PARENT, "--run-id", "0a1b55").ok()
    record = record_of(configured, "0a1b55")
    assert paths_of(record, ROLE), f"SET-83: the run's role is not in its record: {record}"
    assert paths_of(record, PARENT), f"SET-83: the run's parent is not in its record: {record}"


# --- SET-84, SET-85: the role and the parent a resumed run takes -------------------------------------------

def test_SET_84_resumed_without_a_role_it_runs_as_its_kept_role_with_its_kept_parent(configured):
    """SET-84: created as reviewerq3 by 0c0c0c; resumed given no role and no parent (as a pull request's
    Resume does): it runs as reviewerq3, not the first role (r), and is told it was started by 0c0c0c."""
    setup(configured)
    configured.run("--project", PROJECT, "--role", ROLE, "--parent", PARENT, "--run-id", "0a1b56").ok()
    again = configured.run("--project", PROJECT, "--resume", "0a1b56").ok()
    assert f"🎭 Role: {ROLE}" in again.said, f"SET-84: resumed as another role:\n{again.said}"
    assert f"run {PARENT}" in again.env.get("ROLE_BRIEFING", ""), \
        f"SET-84: resumed without its parent: ROLE_BRIEFING={again.env.get('ROLE_BRIEFING')!r}"


def test_SET_84_resumed_given_another_role_it_still_runs_as_its_kept_role(configured):
    """SET-84: created as reviewerq3; resumed with --role r: it runs as reviewerq3, whatever role the
    resume is given."""
    setup(configured)
    configured.run("--project", PROJECT, "--role", ROLE, "--run-id", "0a1b57").ok()
    again = configured.run("--project", PROJECT, "--resume", "0a1b57", "--role", "r").ok()
    assert f"🎭 Role: {ROLE}" in again.said and "🎭 Role: r\n" not in again.said, \
        f"SET-84: resumed as the role given, not the kept one:\n{again.said}"


def older_record(configured, run_id):
    """The run's record as one created before runs kept their role: any field holding the role taken out."""
    path = configured.sb.home / ".local/state/claude-sandbox/runs" / f"{run_id}.json"
    record = json.loads(path.read_text())

    def strip(d):
        if isinstance(d, dict):
            return {k: strip(v) for k, v in d.items() if v != ROLE}
        return d
    path.write_text(json.dumps(strip(record)))


def test_SET_85_a_record_of_no_role_resumes_as_the_role_given(configured):
    """SET-85: a run created as reviewerq3 whose record keeps no role (created before runs kept one:
    the role taken out of it), resumed with --role lister5: it runs as lister5, neither the role it was
    created as nor the first role (r)."""
    setup(configured)
    configured.roles["lister5"] = {}
    configured.run("--project", PROJECT, "--role", ROLE, "--run-id", "0a1b58").ok()
    older_record(configured, "0a1b58")
    again = configured.run("--project", PROJECT, "--resume", "0a1b58", "--role", "lister5").ok()
    assert "🎭 Role: lister5\n" in again.said, f"SET-85: not run as the role the resume is given:\n{again.said}"


def test_SET_85_a_record_of_no_role_resumed_without_one_takes_the_first_role(configured):
    """SET-85: a run whose record keeps no role, resumed given none: it runs as the first role of
    roles.json (r, WEB-29)."""
    setup(configured)
    configured.run("--project", PROJECT, "--role", ROLE, "--run-id", "0a1b59").ok()
    older_record(configured, "0a1b59")
    again = configured.run("--project", PROJECT, "--resume", "0a1b59").ok()
    assert "🎭 Role: r\n" in again.said, f"SET-85: not run as the first role:\n{again.said}"


# --- SET-87: the time it was last started or resumed -------------------------------------------------------

def test_SET_87_the_record_keeps_the_time_the_run_was_last_started_or_resumed(configured):
    """SET-87: created, its record keeps a time of now; resumed a few seconds later, that time is the
    resume's (later than the first)."""
    setup(configured)
    configured.run("--project", PROJECT, "--run-id", "0a1b5a").ok()
    first = near_now(record_of(configured, "0a1b5a"))
    assert first, f"SET-87: no time of the run's start in its record: {record_of(configured, '0a1b5a')}"
    time.sleep(2.1)
    configured.run("--project", PROJECT, "--resume", "0a1b5a").ok()
    again = near_now(record_of(configured, "0a1b5a"))
    assert any(p in again and again[p] > at for p, at in first.items()), \
        f"SET-87: the time kept is not the resume's: {first} then {again}"


# --- SBX-17, SVC-10: who keeps it, and where ---------------------------------------------------------------

def test_SBX_17_SVC_10_SEC_93_a_runs_record_is_the_sandbox_services_for_the_user_alone(configured):
    """SBX-17, SVC-10, SEC-93: a run created, then resumed, under a umask that leaves files readable to others: the
    sandbox service answers the driver its record (`records`, the storage port's record.get), which lies in
    runs/<RUN_ID>.json, that file 0600 and its directory 0700: it may hold the run's secrets. Only records lie there."""
    before = os.umask(0o022)
    try:
        setup(configured)
        configured.run("--project", PROJECT, "--run-id", "0a1b5a", "--branch", BRANCH).ok()
        configured.run("--project", PROJECT, "--resume", "0a1b5a").ok()
    finally:
        os.umask(before)
    record = record_of(configured, "0a1b5a")
    folder = configured.sb.home / STATE / "runs"
    assert oct(stat.S_IMODE((folder / "0a1b5a.json").stat().st_mode)) == "0o600", "SEC-93"
    assert oct(stat.S_IMODE(folder.stat().st_mode)) == "0o700", "SEC-93"
    said = ask(configured.sb.home, "records", {"op": "record.get", "args": {"collection": "run-records", "key": ["0a1b5a"]}}, name=SANDBOX[1])
    assert said.get("ok", {}).get("value") == record, f"SBX-17: the sandbox service answers {said}, its file holds {record}"


# --- SVC-69: the sandbox service does not answer --------------------------------------------------------------

class Unanswered:
    """Run 0a1b5b of projx7 with a record, then the sandbox service stopped: the environment a driver asks the driver
    interface with (`env`), the run's `record`, and `names(text)`: whether a text says so (SVC-08). Made in the test's
    body: the services answer from there on (acceptance/services.py)."""

    def __init__(self, configured, services):
        setup(configured)
        configured.run("--project", PROJECT, "--run-id", "0a1b5b", "--branch", BRANCH).ok()
        self.env, self.record = configured.sb._env({}), record_of(configured, "0a1b5b")
        self.unit = manifest(SANDBOX[0])["name"]
        services.sandbox.stop()

    def names(self, text) -> bool:
        return "sandbox service" in text and f"systemctl --user status {self.unit}" in text


def test_SVC_69_a_record_that_cannot_be_read_is_an_error_naming_the_service_never_no_record(configured, credentials_service):
    """SVC-69: the driver interface asked for a run's record, for all of them, and to change one while the sandbox
    service does not answer: each fails with SVC-08's message, none says there is no such run."""
    unanswered = Unanswered(configured, credentials_service)
    asked = {"record": lambda: records.record(unanswered.env, "0a1b5b"), "records": lambda: records.records(unanswered.env),
             "amend": lambda: records.amend(unanswered.env, "0a1b5b", lambda rec: rec.update(x=1))}
    for what, ask_ in asked.items():
        try:
            said = ask_()
        except Exception as e:  # noqa: BLE001 - which it is, its message says
            assert unanswered.names(str(e)), f"SVC-69: {what}: {type(e).__name__}: {e}"
        else:
            raise AssertionError(f"SVC-69: {what} was answered {said!r} while the sandbox service does not answer")


def test_SVC_69_SVC_53_no_run_is_deleted_for_good_on_a_record_that_could_not_be_read(configured, credentials_service):
    """SVC-69, SVC-53: a run's last session deleted while the sandbox service does not answer: the driver interface
    says why it failed, tells no other service that the run is gone (its open run's state on the plugin data
    service is there), and the run's record is as it was."""
    unanswered = Unanswered(configured, credentials_service)
    [service_run] = unanswered.record["services"]
    who = f"plugin:p@{service_run}"
    home = configured.sb.home
    assert "ok" in ask(home, "open_run", {"run": service_run, "pid": os.getpid(), "env": {}})
    assert "ok" in ask(home, "put", {"scope": "run", "key": "k", "data": "kept"}, who)
    try:
        said = " ".join(records.delete_run(unanswered.env, "0a1b5b", PROJECT))
    except Exception as e:  # noqa: BLE001
        said = str(e)
    assert unanswered.names(said), f"SVC-69: the deletion said {said!r}"
    assert ask(home, "get", {"scope": "run", "key": "k"}, who) == {"ok": "kept"}, "SVC-69: the run is forgotten on the plugin data service"
    assert record_of(configured, "0a1b5b") == unanswered.record


@pytest.mark.parametrize("run_id", ["0a1b5b", "0f0f0f"], ids=["one with a record", "one without"])
def test_SVC_69_a_resume_while_the_records_cannot_be_read_stops_with_the_services_error(configured, credentials_service, run_id):
    """SVC-69, SVC-09: `--resume` of a run while the sandbox service does not answer stops with SVC-08's message, exit
    status 1, whether or not the run has a record: never as a run that kept none (SET-81)."""
    unanswered = Unanswered(configured, credentials_service)
    done = configured.run("--project", PROJECT, "--resume", run_id).refused()
    assert unanswered.names(done.said), f"SVC-69: {done.said}"
    assert "cannot be resumed" not in done.said, f"SVC-69: taken for a run of no record: {done.said}"
